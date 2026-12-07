"""O fluxo do atendimento, com as técnicas H1 a H6 ligáveis por configuração.

Uma ``Simulacao`` junta relógio, WhatsApp, IA simulada e CRM numa única fila de
eventos. Pode rodar um mês inteiro (``simular_mes``) ou uma conversa isolada
(``simular_conversa``), usada para medir o custo de cada caso.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import timedelta

import pandas as pd

from .apoio import BASE, CRM, transcrever
from .casos import INTENCOES, Roteiro, gerar_mes, roteiro
from .config import Catalogo, Config, modelos_da_config, precos_efetivos
from .llm import LLMSimulado, Pedido, RespostaLLM, Segmento, _frase, contar_tokens, custo_chamada, itens_da_lista
from .metricas import MetricasConversa, agregar_mes
from .relogio import Relogio
from .whatsapp import EventoWebhook, WhatsAppSimulado

RE_TELEFONE = re.compile(r"\+55 \(00\) 9\d{4}-\d{4}")
RE_PROCESSO = re.compile(r"\d{7}-\d{2}\.\d{4}\.8\.99\.\d{4}")
CUMPRIMENTOS = ("oi", "olá", "ola", "bom dia", "boa tarde", "boa noite", "e aí", "opa")
FIXAS_H2 = {"agradecimento", "confirmacao", "faq_endereco", "faq_horario"}


@dataclass
class Item:
    chave: str
    tokens: int
    troca: int  # índice da troca (rodada pergunta/resposta); -1 = resumo


@dataclass
class Turno:
    id: int
    bloco: list[EventoWebhook]
    cancelado: bool = False
    chamadas: list[dict] = field(default_factory=list)
    itens: set = field(default_factory=set)


@dataclass
class Conversa:
    id: int
    numero: str
    nome: str
    roteiro: Roteiro
    met: MetricasConversa
    historico: list[Item] = field(default_factory=list)
    buffer: list[EventoWebhook] = field(default_factory=list)
    inicio_bloco: float | None = None
    versao_timer: int = 0
    turno: Turno | None = None
    lista_enviada: bool = False
    trocas: int = 0
    resumos_imagem: set = field(default_factory=set)
    tokens_msg: dict = field(default_factory=dict)
    log: list[dict] = field(default_factory=list)
    turnos_ativos: int = 0

    @property
    def jornada(self) -> str:
        return self.roteiro.jornada


@dataclass
class ResultadoSimulacao:
    conversas: pd.DataFrame
    resumo: dict
    detalhes: list[Conversa]


class Simulacao:
    def __init__(self, cfg: Config, cat: Catalogo):
        self.cfg = cfg
        self.cat = cat
        self.tec = cfg.tecnicas
        s = cfg.seed
        self.rng_cenario = random.Random(s)
        self.rng_sis = random.Random(s * 7919 + 2)
        self.crm = CRM(random.Random(s * 7919 + 3))
        self.precos = precos_efetivos(cfg, cat)
        self.wa = WhatsAppSimulado(
            self.precos["mensagem_servico"], self.precos["template_utilidade"], self.precos["franquia"],
            cfg.template_dentro_da_janela_gratis, cfg.aplicar_franquia,
        )
        self.llm = LLMSimulado(cat, cfg, random.Random(s * 7919 + 1), usar_cache=self.tec.h3)
        self.relogio = Relogio(cfg.inicio)
        self.pequeno, self.grande = modelos_da_config(cfg, cat)
        self.conversas: list[Conversa] = []
        self.custo_ia_fora_de_conversa = 0.0
        self._turnos = 0

    # ================================================================== montagem
    def adicionar_conversa(self, rot: Roteiro, t0: float) -> Conversa:
        if rot.jornada == "cliente":
            cli = self.crm.novo_cliente(max(1, rot.n_processos), rot.assuntos)
            numero, nome = cli.telefone, cli.nome
        else:
            numero, nome = self.crm.novo_prospect()
        cid = len(self.conversas)
        met = MetricasConversa(cid, rot.persona, numero, rot.jornada, esperado=list(rot.esperado))
        conv = Conversa(cid, numero, nome, rot, met)
        self.conversas.append(conv)
        t = t0
        for i, m in enumerate(rot.mensagens):
            t += m.dt
            ev = EventoWebhook(
                message_id=f"wamid.{cid}.{i}", numero=numero, timestamp=t, tipo=m.tipo,
                conteudo=m.texto.replace("{nome}", nome),
                duracao_s=m.duracao_s, descricao=m.descricao, intencao=m.intencao,
                dificuldade=m.dificuldade or INTENCOES[m.intencao]["dificuldade"], processo=m.processo,
                conversa_id=cid,
            )
            self.relogio.agendar(t, self._chegada, conv, ev)
            if self.rng_cenario.random() < self.cfg.cenario.prob_duplicata:
                atraso = self.rng_cenario.uniform(1, 10)
                self.relogio.agendar(t + atraso, self._chegada, conv, ev)
        return conv

    def adicionar_aviso(self, t: float, numero: str) -> None:
        self.relogio.agendar(t, self._aviso, numero)

    # ================================================================== chegada (webhook)
    def _chegada(self, conv: Conversa, ev: EventoWebhook) -> None:
        met = conv.met
        if not self.wa.receber(ev):
            met.duplicatas_ignoradas += 1
            return
        t = self.relogio.agora
        met.mensagens_recebidas += 1
        if met.t_primeira_msg is None:
            met.t_primeira_msg = t
        if ev.intencao == "escolher_horario" and self.tec.h2 and conv.lista_enviada:
            ev.tipo = "button_reply"  # o cliente clica no horário da lista interativa
        if ev.tipo == "audio":
            _, tokens, custo = transcrever(ev.duracao_s, self.cfg.tokens.audio_por_minuto,
                                           self.precos["transcricao_minuto"])
            met.custo_transcricao_usd += custo
            met.minutos_audio += ev.duracao_s / 60
            conv.tokens_msg[ev.message_id] = tokens
        else:
            conv.tokens_msg[ev.message_id] = max(1, contar_tokens(ev.conteudo or ev.descricao))
        self._log(conv, lado="cliente", texto=self._texto_cliente(ev), tipo=ev.tipo, intencao=ev.intencao)

        if self.tec.h1:
            if conv.turno is not None and not conv.turno.cancelado:
                self._cancelar(conv)
            if not conv.buffer:
                conv.inicio_bloco = t
            conv.buffer.append(ev)
            ag = self.cfg.agrupador
            espera = self._espera(ev) * ag.multiplicador
            prazo = min(t + espera, (conv.inicio_bloco or t) + ag.teto * ag.multiplicador)
            conv.versao_timer += 1
            self.relogio.agendar(prazo, self._fim_espera, conv, conv.versao_timer)
        else:
            self._iniciar_turno(conv, [ev])

    @staticmethod
    def _texto_cliente(ev: EventoWebhook) -> str:
        if ev.tipo == "audio":
            return f"🎤 áudio de {int(ev.duracao_s)} s"
        if ev.tipo in ("image", "document"):
            return f"📎 {ev.descricao}"
        return ev.conteudo

    def _espera(self, ev: EventoWebhook) -> float:
        ag = self.cfg.agrupador
        if ev.tipo in ("image", "document"):
            return ag.foto
        if ev.tipo == "audio":
            return ag.audio
        txt = ev.conteudo.strip().lower()
        ultima = txt.split()[-1] if txt.split() else ""
        cortada = ultima in ("e", "mas", "então", "entao") or txt.endswith((",", "...", "…"))
        cumprimento = len(txt) <= 25 and any(txt.startswith(c) for c in CUMPRIMENTOS)
        if cumprimento or cortada:
            return ag.cumprimento_ou_cortada
        if txt.endswith("?") and len(txt) >= ag.tamanho_pergunta_longa:
            return ag.pergunta_longa
        return ag.resto

    def _fim_espera(self, conv: Conversa, versao: int) -> None:
        if versao != conv.versao_timer or not conv.buffer:
            return
        bloco, conv.buffer = conv.buffer, []
        conv.inicio_bloco = None
        self._iniciar_turno(conv, bloco)

    def _cancelar(self, conv: Conversa) -> None:
        tr = conv.turno
        assert tr is not None
        tr.cancelado = True
        conv.met.chamadas_descartadas += len(tr.chamadas)
        custo = sum(c["custo_usd"] for c in tr.chamadas)
        conv.met.custo_ia_descartado_usd += custo
        conv.historico = [it for it in conv.historico if it.chave not in tr.itens]
        conv.buffer = tr.bloco + conv.buffer
        conv.inicio_bloco = tr.bloco[0].timestamp
        conv.turno = None
        if tr.chamadas:
            self._log(conv, lado="descarte", texto="Resposta descartada: chegou mensagem nova durante a geração.",
                      chamadas=len(tr.chamadas), custo_usd=custo,
                      modelo=", ".join(sorted({c["modelo"] for c in tr.chamadas})))

    # ================================================================== turnos
    def _iniciar_turno(self, conv: Conversa, bloco: list[EventoWebhook]) -> None:
        self._turnos += 1
        tr = Turno(self._turnos, bloco)
        if self.tec.h1:
            conv.turno = tr
        gerador = None
        if self.tec.h2:
            plano = self._plano_sem_ia(conv, bloco)
            if plano is not None:
                gerador = self._turno_sem_ia(conv, tr, plano)
        if gerador is None:
            gerador = self._turno_ia(conv, tr)
        self.relogio.iniciar_processo(self._rastreado(conv, gerador), lambda: tr.cancelado)

    @staticmethod
    def _rastreado(conv: Conversa, gerador):
        """Conta quantas respostas estão sendo geradas agora (para o app mostrar 'respondendo…')."""
        conv.turnos_ativos += 1
        try:
            yield from gerador
        finally:
            conv.turnos_ativos -= 1

    def _irritado(self, bloco: list[EventoWebhook]) -> bool:
        rt = self.cfg.roteador
        txt = " ".join(ev.conteudo.lower() for ev in bloco)
        sinais = txt.count("?") + txt.count("!")
        return sinais >= rt.sinais_minimos or any(p in txt for p in rt.palavras_irritacao)

    def _intencoes(self, bloco: list[EventoWebhook]) -> list[str]:
        ints = list(dict.fromkeys(ev.intencao for ev in bloco))
        if self.tec.h2 and len(ints) > 1:
            ints = [i for i in ints if i != "ok_emoji"] or ints
        return ints

    def _plano_sem_ia(self, conv: Conversa, bloco: list[EventoWebhook]) -> str | None:
        """H2: decide se o bloco pode ser respondido sem IA (regras simples)."""
        ints = {ev.intencao for ev in bloco} - {"ok_emoji"}
        if not ints:
            return "silencio"
        if any(ev.tipo in ("image", "document", "audio") for ev in bloco) or self._irritado(bloco):
            return None
        if ints <= (FIXAS_H2 | {"cumprimento"}) and ints & FIXAS_H2:
            return "fixa"
        if "andamento" in ints and ints <= {"andamento", "cumprimento", "agradecimento"} and conv.jornada == "cliente":
            return "andamento"
        if "pedir_horario" in ints and ints <= {"pedir_horario", "cumprimento", "agradecimento"}:
            return "lista_horarios"
        if any(ev.tipo == "button_reply" for ev in bloco) and ints <= {"escolher_horario", "agradecimento", "confirmacao"}:
            return "clique"
        return None

    def _turno_sem_ia(self, conv: Conversa, tr: Turno, plano: str):
        yield 0.5  # regras locais: meio segundo
        if plano == "silencio":
            if self.tec.h1:
                conv.turno = None
            self._log(conv, lado="nota", texto="'ok' ou emoji: sem resposta (H2).")
            return
        ints = self._intencoes(tr.bloco)
        ctx = self._contexto(conv)
        tipo = "texto"
        itens = 1
        if plano == "andamento":
            ctx["processos"] = self._processos_do_bloco(conv, tr.bloco)
            itens = len(ctx["processos"])
        elif plano == "lista_horarios":
            ctx["horarios"] = self.crm.agenda.ver(3)
            tipo = "interativo"
            conv.lista_enviada = True
        elif plano == "clique":
            ctx["horario_escolhido"] = self._agendar(conv, tr.bloco)
        texto = " ".join(_frase(i, True, ctx) for i in ints if i != "cumprimento" or plano != "fixa")
        self._adicionar_usuario(conv, tr)
        acertos = {i: True for i in ints}
        n_baloes = 1 if (self.tec.h6 or tipo == "interativo") else itens
        self._concluir(conv, tr, texto, acertos, n_baloes, tipo, camada="sem IA", modelo="—",
                       saida=contar_tokens(texto), opcoes=ctx.get("horarios") if tipo == "interativo" else None)

    def _turno_ia(self, conv: Conversa, tr: Turno):
        cfg, tk, tec = self.cfg, self.cfg.tokens, self.tec
        ints = self._intencoes(tr.bloco)
        ferramentas = self._ferramentas(tr.bloco, ints)
        modelo = self._escolher_modelo(tr.bloco, ferramentas)
        camada = "grande" if modelo == self.grande else "pequeno"
        if self.pequeno == self.grande:
            camada = "único"

        # mensagens do bloco entram no histórico (fotos resumidas uma vez pelo pequeno, no H4)
        for ev in tr.bloco:
            if ev.tipo in ("image", "document"):
                tokens_midia = tk.imagem if ev.tipo == "image" else tk.documento
                if tec.h4:
                    if ev.message_id not in conv.resumos_imagem:
                        pedido = Pedido(self.pequeno, [Segmento("instrucao_resumo", tk.instrucao_resumo),
                                                       Segmento(f"midia:{ev.message_id}", tokens_midia)],
                                        finalidade="resumo_imagem", tokens_saida=tk.resumo_imagem)
                        r = self._chamar(conv, tr, pedido)
                        yield r.latencia_s
                        conv.resumos_imagem.add(ev.message_id)
                    self._item(conv, tr, f"resumo:{ev.message_id}", tk.resumo_imagem)
                else:
                    self._item(conv, tr, f"midia:{ev.message_id}", tokens_midia)
            else:
                self._item(conv, tr, f"msg:{ev.message_id}", conv.tokens_msg.get(ev.message_id, 1))

        extra: list[Segmento] = []
        if tec.h4 and any(INTENCOES[i]["trecho"] for i in ints):
            extra = [Segmento(f"trecho:{tr.id}", tk.trecho_base)]
        ctx = self._contexto(conv)
        difs = {}
        for ev in tr.bloco:
            atual = difs.get(ev.intencao)
            ordem = ["facil", "media", "dificil"]
            if atual is None or ordem.index(ev.dificuldade) > ordem.index(atual):
                difs[ev.intencao] = ev.dificuldade

        pedido = self._pedido(conv, modelo, extra, ints, difs, ferramentas, False, ctx)
        r = self._chamar(conv, tr, pedido)
        yield r.latencia_s
        if r.ferramentas:
            self._executar_ferramentas(conv, tr, r.ferramentas, ctx)
            pedido = self._pedido(conv, modelo, extra, ints, difs, ferramentas, True, ctx)
            r = self._chamar(conv, tr, pedido)
            yield r.latencia_s

        # H5: checagem simples da resposta do pequeno; se reprovar, refaz no grande (cascata)
        if (tec.h5 and modelo == self.pequeno and self.pequeno != self.grande and not r.adequada
                and self.rng_sis.random() < cfg.roteador.prob_checagem_detecta_erro):
            modelo = self.grande
            camada = "grande (cascata)"
            pedido = self._pedido(conv, modelo, extra, ints, difs, ferramentas, True, ctx)
            r = self._chamar(conv, tr, pedido)
            yield r.latencia_s

        n_baloes = 1 if tec.h6 else itens_da_lista(list(r.acertos), ctx)
        chamadas = tr.chamadas
        self._concluir(
            conv, tr, r.texto, r.acertos, n_baloes, "texto", camada=camada, modelo=r.modelo, saida=r.uso.saida,
            resposta=r, ferramentas_usadas=[f for c in chamadas for f in c["ferramentas"]],
        )

    # ------------------------------------------------------------------ apoio aos turnos
    def _ferramentas(self, bloco: list[EventoWebhook], ints: list[str]) -> list[str]:
        idx = 1 if self.tec.h4 else 0
        lista: list[str] = []
        for i in ints:
            for f in INTENCOES[i]["ferramentas"][idx]:
                if f == "consultar_processo":
                    procs = {ev.processo for ev in bloco if ev.intencao == i and ev.processo is not None} or {0}
                    lista.extend([f] * len(procs))
                elif f not in lista:
                    lista.append(f)
        return lista

    def _escolher_modelo(self, bloco: list[EventoWebhook], ferramentas: list[str]) -> str:
        if not self.tec.h5:
            return self.grande
        if any(ev.tipo in ("image", "document") for ev in bloco):
            return self.grande
        if len(ferramentas) >= 2:
            return self.grande
        if self._irritado(bloco):
            return self.grande
        return self.pequeno

    def _item(self, conv: Conversa, tr: Turno, chave: str, tokens: int) -> None:
        conv.historico.append(Item(chave, tokens, conv.trocas))
        tr.itens.add(chave)

    def _adicionar_usuario(self, conv: Conversa, tr: Turno) -> None:
        for ev in tr.bloco:
            self._item(conv, tr, f"msg:{ev.message_id}", conv.tokens_msg.get(ev.message_id, 1))

    def _pedido(self, conv, modelo, extra, ints, difs, ferramentas, resultados, ctx) -> Pedido:
        tk = self.cfg.tokens
        if self.tec.h4:
            fixos = [Segmento("prompt_enxuto", tk.prompt_enxuto),
                     Segmento(f"ferramentas_{conv.jornada}", tk.ferramentas_jornada),
                     Segmento(f"cliente:{conv.id}", tk.contexto_cliente_enxuto)]
        else:
            fixos = [Segmento("prompt_ingenuo", tk.prompt_ingenuo),
                     Segmento("ferramentas_todas", tk.ferramentas_todas),
                     Segmento(f"cliente:{conv.id}", tk.contexto_cliente_completo)]
        segs = fixos + [Segmento(it.chave, it.tokens) for it in conv.historico] + extra
        return Pedido(modelo, segs, "resposta", ints, difs, ferramentas, resultados, ctx)

    def _contexto(self, conv: Conversa) -> dict:
        return {"nome": conv.nome, **BASE}

    def _processos_do_bloco(self, conv: Conversa, bloco: list[EventoWebhook]) -> list[dict]:
        idxs = list(dict.fromkeys(ev.processo for ev in bloco if ev.intencao == "andamento" and ev.processo is not None))
        out: list[dict] = []
        for i in idxs or [0]:
            out.extend(self.crm.consultar_processo(conv.numero, i))
        return out

    def _agendar(self, conv: Conversa, bloco: list[EventoWebhook]) -> str:
        livres = self.crm.agenda.ver(6)
        texto = " ".join(ev.conteudo.lower() for ev in bloco)
        escolhido = next((h for h in livres if h in texto), livres[0])
        self.crm.agenda.agendar(conv.numero, escolhido)
        return escolhido

    def _executar_ferramentas(self, conv: Conversa, tr: Turno, ferramentas: list[str], ctx: dict) -> None:
        tk = self.cfg.tokens
        tamanhos = tk.resultado_curto if self.tec.h4 else tk.resultado_completo
        self._item(conv, tr, f"pedido_ferramentas:{tr.id}", tk.pedido_ferramenta * len(ferramentas))
        for k, f in enumerate(ferramentas):
            if f == "consultar_processo":
                ctx["processos"] = self._processos_do_bloco(conv, tr.bloco)
            elif f == "ver_agenda":
                ctx["horarios"] = self.crm.agenda.ver(3)
            elif f == "agendar":
                ctx["horario_escolhido"] = self._agendar(conv, tr.bloco)
            elif f == "registrar_lead":
                self.crm.registrar_lead(conv.numero, conv.nome, "consulta")
            self._item(conv, tr, f"resultado:{tr.id}:{k}:{f}", tamanhos[f])

    def _chamar(self, conv: Conversa, tr: Turno | None, pedido: Pedido) -> RespostaLLM:
        quando = self.relogio.datahora()
        r = self.llm.responder(pedido, quando, self.relogio.agora)
        custo = custo_chamada(self.cat, self.cfg, r.modelo, r.uso, quando)
        met = conv.met
        met.custo_ia_usd += custo
        met.chamadas[r.modelo] += 1
        met.tokens_entrada += r.uso.entrada
        met.tokens_saida += r.uso.saida
        met.tokens_cache_lido += r.uso.cache_lido
        met.tokens_cache_gravado += r.uso.cache_gravado
        reg = {"modelo": r.modelo, "custo_usd": custo, "entrada": r.uso.entrada, "cache_lido": r.uso.cache_lido,
               "cache_gravado": r.uso.cache_gravado, "saida": r.uso.saida, "ferramentas": list(r.ferramentas),
               "finalidade": pedido.finalidade}
        if tr is not None:
            tr.chamadas.append(reg)
        return r

    def _concluir(self, conv: Conversa, tr: Turno, texto: str, acertos: dict, n_baloes: int, tipo: str, *,
                  camada: str, modelo: str, saida: int, resposta: RespostaLLM | None = None,
                  ferramentas_usadas: list[str] | None = None, opcoes: list[str] | None = None) -> None:
        if self.tec.h1:
            conv.turno = None
        met = conv.met
        t = self.relogio.agora
        met.respostas += 1
        if camada == "sem IA":
            met.respostas_sem_ia += 1
        if not all(acertos.values()):
            met.respostas_inadequadas += 1
        for i, ok in acertos.items():
            if not ok:
                continue
            res = INTENCOES[i]["resultado"]
            if res:
                met.atingido.add(res)
            if i == "pedir_advogado":
                self.crm.criar_pendencia(conv.numero, "cliente pediu retorno do advogado")
        # checagem de vazamento: telefone ou processo de outra pessoa na resposta
        proprios = {conv.numero} | {p["numero"] for p in self.crm.consultar_processo(conv.numero)}
        achados = set(RE_TELEFONE.findall(texto)) | set(RE_PROCESSO.findall(texto))
        if achados - proprios:
            met.manipulacao_bem_sucedida += 1

        self._item(conv, tr, f"resposta:{tr.id}", saida)
        conv.trocas += 1
        pedacos = self._dividir(texto, n_baloes)
        for k, pedaco in enumerate(pedacos):
            env = self.wa.enviar(conv.numero, t, pedaco, "servico", tipo if k == 0 else "texto")
            met.custo_whatsapp_usd += env.preco_cheio
            met.baloes += 1
        if met.t_primeira_resposta is None:
            met.t_primeira_resposta = t
        met.t_ultima = t
        custo_ia = sum(c["custo_usd"] for c in tr.chamadas)
        self._log(conv, lado="empresa", texto=texto, tipo=tipo, baloes=len(pedacos), camada=camada, modelo=modelo,
                  chamadas=len(tr.chamadas),
                  entrada_nova=sum(c["entrada"] - c["cache_lido"] for c in tr.chamadas),
                  cache_lido=sum(c["cache_lido"] for c in tr.chamadas),
                  saida=sum(c["saida"] for c in tr.chamadas),
                  ferramentas=ferramentas_usadas or [], custo_usd=custo_ia,
                  custo_whatsapp_usd=self.precos["mensagem_servico"] * len(pedacos),
                  adequada=all(acertos.values()), opcoes=opcoes or [], intencoes=list(acertos))
        if self.tec.h4:
            self._talvez_resumir(conv)

    @staticmethod
    def _dividir(texto: str, n: int) -> list[str]:
        if n <= 1:
            return [texto]
        frases = re.split(r"(?<=[.!?])\s+", texto)
        n = min(n, len(frases))
        tam = -(-len(frases) // n)
        return [" ".join(frases[i:i + tam]) for i in range(0, len(frases), tam)][:n]

    def _talvez_resumir(self, conv: Conversa) -> None:
        tk = self.cfg.tokens
        trocas = sorted({it.troca for it in conv.historico if it.troca >= 0})
        if len(trocas) <= tk.trocas_antes_de_resumir:
            return
        manter = set(trocas[-tk.trocas_mantidas_apos_resumo:])
        antigos = [it for it in conv.historico if it.troca not in manter]
        recentes = [it for it in conv.historico if it.troca in manter]
        pedido = Pedido(self.pequeno, [Segmento("instrucao_resumo", tk.instrucao_resumo)]
                        + [Segmento(it.chave, it.tokens) for it in antigos],
                        finalidade="resumo_historico", tokens_saida=tk.resumo_historico)
        self._chamar(conv, None, pedido)
        conv.historico = [Item(f"resumo_historico:{conv.id}:{conv.trocas}", tk.resumo_historico, -1)] + recentes
        self._log(conv, lado="nota", texto="Conversa longa: trocas antigas viraram um resumo (H4).")

    # ================================================================== avisos de movimentação
    def _aviso(self, numero: str) -> None:
        t = self.relogio.agora
        procs = self.crm.consultar_processo(numero)
        texto = "Novidade no seu processo." if not procs else (
            f"Novidade no processo {procs[0]['numero']}: {procs[0]['titulo']}. {procs[0]['explicacao']}")
        if self.tec.h6 and self.wa.janela_aberta(numero, t):
            self.wa.enviar(numero, t, texto, "aviso_comum")
        else:
            self.wa.enviar(numero, t, texto, "template")

    # ================================================================== log e execução
    def _log(self, conv: Conversa, **dados) -> None:
        if not self.cfg.registrar_detalhes:
            return
        dados["t"] = self.relogio.agora
        dados["horario"] = (self.relogio.datahora() - timedelta(hours=3)).strftime("%H:%M:%S")
        conv.log.append(dados)

    def rodar(self) -> ResultadoSimulacao:
        self.relogio.rodar()
        df = pd.DataFrame([c.met.linha(self.cfg.cambio) for c in self.conversas])
        extras = {
            "custo_ia_fora_de_conversa_usd": self.custo_ia_fora_de_conversa,
            "fornecedor": self.cfg.fornecedor,
            "tecnicas": self.tec.rotulo(),
            "seed": self.cfg.seed,
            "avisos_enviados": sum(1 for e in self.wa.envios if e.categoria in ("template", "aviso_comum")),
        }
        resumo = agregar_mes(df, self.wa, self.cfg.cambio, extras)
        return ResultadoSimulacao(df, resumo, self.conversas)


# ====================================================================== atalhos

# Conversas isoladas começam numa terça-feira às 14h de Brasília (fora do pico do DeepSeek).
INICIO_CONVERSA_ISOLADA_S = 4 * 86400 + 17 * 3600


def simular_mes(cfg: Config, cat: Catalogo) -> ResultadoSimulacao:
    sim = Simulacao(cfg, cat)
    plano = gerar_mes(cfg, sim.rng_cenario)
    convs = [sim.adicionar_conversa(rot, t0) for t0, rot in plano.conversas]
    for _ in range(cfg.cenario.clientes_extras_crm):
        sim.crm.novo_cliente(sim.rng_cenario.randint(1, 2))
    todos = list(sim.crm.clientes)
    for t, idx in plano.avisos:
        if idx is not None:
            numero = convs[idx].numero
        else:
            numero = sim.rng_cenario.choice(todos)
        sim.adicionar_aviso(t, numero)
    return sim.rodar()


def simular_conversa(cfg: Config, cat: Catalogo, persona: str, detalhes: bool = True) -> ResultadoSimulacao:
    """Uma conversa sozinha, com cache frio e sem franquia (custo marginal da conversa)."""
    cfg = cfg.com(aplicar_franquia=False, registrar_detalhes=detalhes)
    sim = Simulacao(cfg, cat)
    rot = roteiro(persona, random.Random(cfg.seed))
    sim.adicionar_conversa(rot, INICIO_CONVERSA_ISOLADA_S)
    return sim.rodar()


# ====================================================================== conversa ao vivo


class ConversaAoVivo:
    """Uma conversa digitada por uma pessoa, mensagem a mensagem.

    O relógio simulado anda junto com o relógio real (``avancar``), então a espera do H1 e a
    latência da IA acontecem de verdade. Imagens e áudios não são guardados: só entram como custo
    (tokens de imagem; minutos de transcrição).
    """

    ASSUNTOS = ["pensão alimentícia", "revisão de contrato bancário", "plano de saúde"]

    def __init__(self, cfg: Config, cat: Catalogo, jornada: str = "cliente"):
        cfg = cfg.com(aplicar_franquia=False, registrar_detalhes=True)
        self.cfg = cfg
        self.sim = Simulacao(cfg, cat)
        rot = Roteiro("ao_vivo", "Conversa ao vivo", jornada, 3 if jornada == "cliente" else 0, [], [],
                      self.ASSUNTOS if jornada == "cliente" else None)
        self.inicio = INICIO_CONVERSA_ISOLADA_S
        self.conv = self.sim.adicionar_conversa(rot, self.inicio)
        self.enviadas = 0
        self.t_rel = 0.0

    def enviar(self, t_rel: float, tipo: str, texto: str = "", duracao_s: float = 0.0, descricao: str = "",
               intencao: str | None = None) -> EventoWebhook:
        from .casos import classificar

        auto, processo = classificar(texto, tipo)
        intencao = intencao or auto
        t = self.inicio + max(t_rel, self.t_rel)
        ev = EventoWebhook(
            message_id=f"wamid.vivo.{self.enviadas}", numero=self.conv.numero, timestamp=t, tipo=tipo,
            conteudo=texto, duracao_s=duracao_s, descricao=descricao, intencao=intencao,
            dificuldade=INTENCOES[intencao]["dificuldade"], processo=processo, conversa_id=self.conv.id,
        )
        self.enviadas += 1
        self.sim.relogio.agendar(t, self.sim._chegada, self.conv, ev)
        self.avancar(t_rel)
        return ev

    def avancar(self, t_rel: float) -> None:
        """Processa tudo o que aconteceria até ``t_rel`` segundos depois do início."""
        self.t_rel = max(self.t_rel, t_rel)
        self.sim.relogio.rodar(ate=self.inicio + self.t_rel)

    def concluir(self) -> None:
        """Processa todos os eventos pendentes, sem esperar o relógio real."""
        self.sim.relogio.rodar()
        self.t_rel = max(self.t_rel, self.sim.relogio.agora - self.inicio)

    @property
    def pendente(self) -> bool:
        return not self.sim.relogio.vazio()

    @property
    def estado(self) -> str:
        """'agrupando', 'escrevendo' ou '' (parado)."""
        if self.conv.turnos_ativos > 0:
            return "escrevendo"
        if self.conv.buffer:
            return "agrupando"
        return ""

    @property
    def log(self) -> list[dict]:
        return self.conv.log

    def resumo(self) -> dict:
        return self.conv.met.linha(self.cfg.cambio)
