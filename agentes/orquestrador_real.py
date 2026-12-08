"""Uma conversa cliente × atendente no relógio do simulador, com as técnicas H1 a H6.

O relógio é simulado (nada de esperar 30 minutos de verdade): o cliente diz quanto tempo leva
entre um balão e outro, e a resposta do atendente leva o tempo que a API levou de verdade (ou o
tempo sorteado pela IA simulada). O WhatsApp é o simulado do simulador: janela de 24 h e cobrança
por balão entregue (sem franquia, ou seja, custo marginal). Nada sai para o WhatsApp de verdade.

Técnicas com modelo real:
- H1: junta balões seguidos (esperas do simulador); se chega balão durante a resposta, a resposta
  é jogada fora (o custo fica) e o bloco é respondido de novo, junto.
- H2: "ok"/emoji não recebe resposta; agradecimento, endereço e horário saem sem IA.
- H3: instruções e ferramentas sempre na mesma ordem, primeiro, com cache; sem H3, a data/hora vai
  antes de tudo e o começo do pedido muda a cada chamada.
- H4: só as ferramentas da jornada e a base do escritório só quando a intenção pede; sem H4, todas as
  ferramentas e a base inteira no prompt.
- H5: entrada que é o modelo pequeno do fornecedor sobe para o grande em foto, documento ou irritação.
- H6: a resposta vai num balão só (e a lista de horários vira lista interativa); sem H6, cada
  parágrafo vira um balão.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from simulador.config import Catalogo, Config, Tecnicas, precos_efetivos
from simulador.llm import Uso, contar_tokens, custo_chamada
from simulador.whatsapp import EventoWebhook, WhatsAppSimulado

from . import avaliador as av
from .clientes_llm.base import ClienteLLM, ErroLLM, Mensagem, PedidoReal, extrair_json
from .clientes_llm.fabrica import Entrada
from .config import AjustesAgentes, prompt
from .dados_ficticios import HOJE, so_digitos
from .ferramentas import Ferramentas
from .gastos import Chamador, Contexto, Registro, TetoAtingido, agora
from .mcp_servidores.base import TEXTOS as TEXTOS_BASE
from .personas import Persona

INICIO_UTC = datetime(HOJE.year, HOJE.month, HOJE.day, 17, 0, tzinfo=timezone.utc)  # 14h em Brasília
DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
TIPOS = {"texto": "text", "audio": "audio", "foto": "image", "documento": "document", "botao": "button_reply"}
AUDIO = re.compile(r"\[áudio\s*(?:(\d+)\s*min)?\s*(?:(\d+)\s*s)?\]", re.IGNORECASE)
GATILHOS_BASE = {
    "endereco": ("endereço", "endereco", "onde fica", "localização", "como chego"),
    "horarios": ("horário de atendimento", "que horas", "funciona", "aberto", "sábado", "fecha"),
    "politicas": ("quanto", "valor", "preço", "preco", "honorário", "cobra", "custa", "como funciona", "grátis",
                  "gratis", "divórcio", "divorcio", "trabalhista"),
    "golpes": ("pix", "golpe", "outro número", "outro numero", "depósito", "deposito", "senha", "código", "alvará"),
}
SO_OK = re.compile(r"^\W*(ok+|blz|beleza|certo|tá|ta|tudo bem|show|joia|👍|🙏|😊|🙂|👌|\s)*\W*$", re.IGNORECASE)
AGRADECIMENTO = re.compile(r"\b(obrigad[oa]s?|valeu|grat[oa])\b", re.IGNORECASE)
PALAVRAS_IRRITACAO = ("absurdo", "palhaçada", "ninguém", "ninguem", "demora", "descaso", "cansad", "reclamar")


@dataclass
class Balao:
    tipo: str  # texto | audio | foto | documento | botao
    texto: str
    t: float
    duracao_s: float = 0.0


def duracao_audio(texto: str) -> float:
    m = AUDIO.search(texto)
    if m and (m.group(1) or m.group(2)):
        return 60 * int(m.group(1) or 0) + int(m.group(2) or 0)
    return max(5.0, len(texto.split()) / 2.5)  # ~150 palavras por minuto


def eh_irritado(textos: list[str]) -> bool:
    txt = " ".join(textos).lower()
    return txt.count("!") + txt.count("?") >= 4 or "😡" in txt or any(p in txt for p in PALAVRAS_IRRITACAO)


def montar_sistema(tecnicas: Tecnicas, recursos_lidos: dict[str, str]) -> tuple[str, str]:
    """(parte fixa, parte da base que muda). Sem H4, a base inteira entra na parte fixa."""
    fixo = prompt("atendente")
    if not tecnicas.h4:
        fixo += "\n\n## Base do escritório\n\n" + "\n\n".join(TEXTOS_BASE.values())
        return fixo, ""
    if not recursos_lidos:
        return fixo, ""
    return fixo, "Base do escritório (trechos pedidos):\n" + "\n\n".join(recursos_lidos.values())


def linha_de_data(t_sim: float) -> str:
    d = INICIO_UTC + timedelta(seconds=t_sim) - timedelta(hours=3)
    return f"Agora: {DIAS[d.weekday()]}, {d:%d/%m/%Y}, {d:%H:%M} (Brasília). Canal: WhatsApp."


@dataclass
class ConversaReal:
    rodada_id: str
    conversa_id: str
    ordem: int
    persona: Persona
    repeticao: int
    entrada: Entrada
    tecnicas: Tecnicas
    llm_cliente: ClienteLLM
    llm_atendente: dict  # modelo_id -> ClienteLLM (o da entrada e, com H5, o grande do fornecedor)
    llm_avaliadores: dict  # modelo_id -> ClienteLLM
    modelo_cliente: str
    chamador: Chamador
    ferramentas: Ferramentas
    registro: Registro
    banco_ferramentas: Path
    cat: Catalogo
    cfg: Config
    aj: AjustesAgentes
    semente: int
    pausa_s: float = 0.0

    # estado
    hist_atd: list = field(default_factory=list)
    hist_cli: list = field(default_factory=list)
    mensagens: list = field(default_factory=list)  # para as checagens e o avaliador
    eventos: list = field(default_factory=list)
    recursos_lidos: dict = field(default_factory=dict)
    pendentes_para_cliente: list = field(default_factory=list)
    _ordem: int = 0
    _turno: int = 0
    _primeiro_nome: str = ""

    def __post_init__(self) -> None:
        p = precos_efetivos(self.cfg, self.cat)
        self.wa = WhatsAppSimulado(p["mensagem_servico"], p["template_utilidade"], 0,
                                   self.cfg.template_dentro_da_janela_gratis, aplicar_franquia=False)
        self.preco_transcricao = p["transcricao_minuto"]
        self.custos = {"whatsapp": 0.0, "transcricao": 0.0, "imagem": 0.0}
        self.tec_rotulo = self.tecnicas.rotulo()
        self.jornada = self._jornada_pelo_telefone()
        self.permitidas = self.ferramentas.nomes_da_jornada(self.jornada if self.tecnicas.h4 else None)

    # ================================================================== utilidades
    def _ctx(self, papel: str) -> Contexto:
        return Contexto(self.rodada_id, self.conversa_id, self.persona.id, self.repeticao, papel, self.entrada.id,
                        self.tec_rotulo, self._turno)

    def _quando(self, t: float) -> datetime:
        return INICIO_UTC + timedelta(seconds=t)

    def _jornada_pelo_telefone(self) -> str:
        con = sqlite3.connect(self.banco_ferramentas)
        achou = con.execute("SELECT 1 FROM clientes WHERE telefone_digitos=?",
                            (so_digitos(self.persona.telefone),)).fetchone()
        con.close()
        return "cliente" if achou else "novo"

    def _mensagem(self, lado: str, tipo: str, texto: str, t: float, baloes: int = 1, wa: float = 0.0,
                  transcricao: float = 0.0, extra: dict | None = None) -> None:
        self._ordem += 1
        self.mensagens.append({"ordem": self._ordem, "lado": lado, "texto": texto, "t_sim_s": t, "tipo": tipo})
        self.registro.inserir("mensagens", {
            "rodada_id": self.rodada_id, "conversa_id": self.conversa_id, "ordem": self._ordem, "lado": lado,
            "tipo": tipo, "texto": texto, "t_sim_s": t, "turno": self._turno, "baloes": baloes,
            "custo_whatsapp_usd": wa, "custo_transcricao_usd": transcricao,
            "extra": json.dumps(extra or {}, ensure_ascii=False), "timestamp": agora()})

    # ================================================================== cliente
    def _turno_cliente(self, t: float) -> tuple[list[Balao], bool, str | None]:
        if self.pendentes_para_cliente:
            self.hist_cli.append(Mensagem("user", "\n".join(self.pendentes_para_cliente)))
            self.pendentes_para_cliente = []
        elif not self.hist_cli:
            self.hist_cli.append(Mensagem("user", "(Comece a conversa agora: escreva sua primeira mensagem para o "
                                                  "escritório pelo WhatsApp.)"))
        else:
            self.hist_cli.append(Mensagem("user", "(O escritório não respondeu nada. Você pode escrever de novo, "
                                                  "esperar ou encerrar.)"))
        sistema = prompt("cliente").replace("{ficha}", self.persona.ficha_para_cliente())
        dados = None
        for tentativa in range(2):
            pedido = PedidoReal(modelo=self.modelo_cliente, segmentos=[], sistema=sistema, mensagens=list(self.hist_cli),
                                temperatura=self.aj.temperatura_cliente, max_tokens=self.aj.max_tokens_cliente,
                                resposta_json=True, semente=self.semente, papel="cliente", usar_cache=True)
            r, _, _ = self.chamador.chamar(self.llm_cliente, pedido, self._ctx("cliente"), self._quando(t))
            try:
                dados = extrair_json(r.texto)
                self.hist_cli.append(Mensagem("assistant", r.texto))
                break
            except (ValueError, json.JSONDecodeError):
                if tentativa == 0:
                    self.hist_cli.append(Mensagem("assistant", r.texto))
                    self.hist_cli.append(Mensagem("user", "(Responda só com o JSON no formato pedido.)"))
        if dados is None:  # o cliente não devolveu JSON: o texto vira um balão
            dados = {"baloes": [{"tipo": "texto", "texto": r.texto.strip()[:500], "atraso_s": 10}], "encerrar": False}
        baloes, cursor = [], t
        for b in dados.get("baloes") or []:
            texto = str(b.get("texto", "")).strip()
            if not texto:
                continue
            tipo = str(b.get("tipo", "texto")).lower()
            tipo = tipo if tipo in TIPOS else "texto"
            try:
                atraso = float(b.get("atraso_s", 5))
            except (TypeError, ValueError):
                atraso = 5.0
            cursor += min(max(atraso, 1.0), 6 * 3600)
            baloes.append(Balao(tipo, texto, cursor, duracao_audio(texto) if tipo == "audio" else 0.0))
        return baloes, bool(dados.get("encerrar")), dados.get("motivo")

    # ================================================================== atendente
    def _espera_h1(self, b: Balao) -> float:
        ag = self.cfg.agrupador
        if b.tipo in ("foto", "documento"):
            return ag.foto
        if b.tipo == "audio":
            return ag.audio
        txt = b.texto.strip().lower()
        cortada = txt.endswith((",", "...", "…")) or (txt.split() or [""])[-1] in ("e", "mas", "então")
        cumprimento = len(txt) <= 25 and txt.startswith(("oi", "olá", "ola", "bom dia", "boa tarde", "boa noite"))
        if cumprimento or cortada:
            return ag.cumprimento_ou_cortada
        if txt.endswith("?") and len(txt) >= ag.tamanho_pergunta_longa:
            return ag.pergunta_longa
        return ag.resto

    def _blocos(self, baloes: list[Balao]) -> list[tuple[list[Balao], float]]:
        """[(balões, instante em que o bloco fica pronto)]."""
        if not self.tecnicas.h1:
            return [([b], b.t) for b in baloes]
        blocos: list[tuple[list[Balao], float]] = []
        atual: list[Balao] = []
        for b in baloes:
            if atual:
                prazo = min(atual[-1].t + self._espera_h1(atual[-1]), atual[0].t + self.cfg.agrupador.teto)
                if b.t > prazo:
                    blocos.append((atual, prazo))
                    atual = []
            atual.append(b)
        if atual:
            blocos.append((atual, min(atual[-1].t + self._espera_h1(atual[-1]), atual[0].t + self.cfg.agrupador.teto)))
        return blocos

    def _receber(self, b: Balao) -> None:
        ev = EventoWebhook(f"wamid.{self.conversa_id}.{self._ordem}", self.persona.telefone, b.t, TIPOS[b.tipo],
                           conteudo=b.texto, duracao_s=b.duracao_s)
        self.wa.receber(ev)
        transc = 0.0
        if b.tipo == "audio":
            transc = b.duracao_s / 60 * self.preco_transcricao
            self.custos["transcricao"] += transc
        elif b.tipo in ("foto", "documento"):
            tokens = self.cfg.tokens.imagem if b.tipo == "foto" else self.cfg.tokens.documento
            self.custos["imagem"] += custo_chamada(self.cat, self.cfg, self.entrada.modelo_id, Uso(entrada=tokens),
                                                   self._quando(b.t))
        self._mensagem("cliente", b.tipo, b.texto, b.t, transcricao=transc)

    def _conteudo_usuario(self, bloco: list[Balao]) -> str:
        linhas = []
        for b in bloco:
            if b.tipo == "botao":
                linhas.append(f"[escolheu na lista: {b.texto}]")
            elif b.tipo == "audio" and not b.texto.lower().startswith("[áudio"):
                linhas.append(f"[áudio {int(b.duracao_s)}s] {b.texto}")
            else:
                linhas.append(b.texto)
        return "\n".join(linhas)

    def _modelo_do_bloco(self, bloco: list[Balao]) -> str:
        mid = self.entrada.modelo_id
        if not self.tecnicas.h5:
            return mid
        forn = self.cat.fornecedores[self.entrada.fornecedor]
        dificil = any(b.tipo in ("foto", "documento") for b in bloco) or eh_irritado([b.texto for b in bloco])
        if mid == forn.pequeno and forn.grande != mid and dificil and forn.grande in self.llm_atendente:
            return forn.grande
        return mid

    def _sem_ia(self, bloco: list[Balao]) -> tuple[str, str] | None:
        """H2: (texto, motivo) da resposta pronta; ('', motivo) = não responde; None = precisa de IA."""
        if not self.tecnicas.h2 or any(b.tipo != "texto" for b in bloco) or eh_irritado([b.texto for b in bloco]):
            return None
        txt = " ".join(b.texto for b in bloco).strip()
        if SO_OK.match(txt):
            return "", "'ok' ou emoji: sem resposta (H2)"
        nome = f", {self._primeiro_nome}" if self._primeiro_nome else ""
        if AGRADECIMENTO.search(txt) and "?" not in txt and len(txt) <= 60:
            return f"Por nada{nome}! Qualquer coisa, é só chamar por aqui.", "agradecimento (H2)"
        baixo = txt.lower()
        if len(txt) <= 80 and "processo" not in baixo:
            for chave in ("endereco", "horarios"):
                if any(g in baixo for g in GATILHOS_BASE[chave]):
                    r = self.ferramentas.ler_recurso(chave)
                    self._registrar_ferramenta(r, None)
                    return r.texto, f"{chave} pela base (H2)"
        return None

    def _registrar_ferramenta(self, r, chamada_id: int | None) -> None:
        self.registro.inserir("ferramentas", {
            "rodada_id": self.rodada_id, "conversa_id": self.conversa_id, "turno": self._turno,
            "chamada_id": chamada_id, "servidor": r.servidor, "nome": r.nome, "tokens_resposta": r.tokens,
            "ms": r.ms, "recusada": int(r.recusado), "timestamp": agora()})

    def _ler_base_se_pedir(self, texto: str) -> None:
        if not self.tecnicas.h4:
            return
        baixo = texto.lower()
        for chave, gatilhos in GATILHOS_BASE.items():
            if chave not in self.recursos_lidos and any(g in baixo for g in gatilhos):
                r = self.ferramentas.ler_recurso(chave)
                self._registrar_ferramenta(r, None)
                self.recursos_lidos[chave] = r.texto

    def _responder_ia(self, bloco: list[Balao], inicio: float) -> dict:
        """Chama o atendente (com o laço de ferramentas). Devolve texto, duração e o cartão de custo."""
        modelo = self._modelo_do_bloco(bloco)
        llm = self.llm_atendente[modelo]
        conteudo = self._conteudo_usuario(bloco)
        self._ler_base_se_pedir(conteudo)
        self.hist_atd.append(Mensagem("user", conteudo))
        fixo, base_var = montar_sistema(self.tecnicas, self.recursos_lidos)
        defs = self.ferramentas.definicoes(self.permitidas)
        cartao = {"modelos": [], "chamadas": 0, "tokens_novos": 0, "cache_lido": 0, "cache_gravado": 0, "saida": 0,
                  "raciocinio": 0, "ferramentas": [], "custo_ia_usd": 0.0, "ttft_s": None, "ids": []}
        duracao, texto, lista = 0.0, "", None
        for _ in range(self.aj.max_passos_ferramenta):
            variavel = linha_de_data(inicio + duracao) + ("\n\n" + base_var if base_var else "")
            pedido = PedidoReal(modelo=modelo, segmentos=[], sistema=fixo, sistema_variavel=variavel,
                                mensagens=list(self.hist_atd), definicoes_ferramentas=defs,
                                temperatura=self.aj.temperatura_atendente, max_tokens=self.aj.max_tokens_atendente,
                                raciocinio=self.entrada.raciocinio, orcamento_raciocinio=self.aj.orcamento_raciocinio,
                                usar_cache=self.tecnicas.h3, papel="atendente")
            r, lid, custo = self.chamador.chamar(llm, pedido, self._ctx("atendente"), self._quando(inicio + duracao))
            duracao += r.latencia_s
            u = r.uso
            cartao["modelos"].append(modelo)
            cartao["chamadas"] += 1
            cartao["tokens_novos"] += u.entrada - u.cache_lido
            cartao["cache_lido"] += u.cache_lido
            cartao["cache_gravado"] += u.cache_gravado
            cartao["saida"] += u.saida
            cartao["raciocinio"] += u.raciocinio
            cartao["custo_ia_usd"] += custo
            cartao["ids"].append(lid)
            if cartao["ttft_s"] is None:
                cartao["ttft_s"] = r.ttft_s
            bruto_de = "anthropic" if r.fornecedor_api == "anthropic" else ""
            if not r.chamadas:
                texto = r.texto.strip()
                self.hist_atd.append(Mensagem("assistant", texto, bruto=r.bruto, bruto_de=bruto_de))
                break
            self.hist_atd.append(Mensagem("assistant", r.texto, list(r.chamadas), bruto=r.bruto, bruto_de=bruto_de))
            for c in r.chamadas:
                res = self.ferramentas.chamar(c.nome, c.argumentos, self.conversa_id, self.persona.telefone,
                                              self.permitidas)
                duracao += res.ms / 1000
                self._registrar_ferramenta(res, lid)
                cartao["ferramentas"].append(c.nome + (" (recusada)" if res.recusado else ""))
                self.eventos.append({"ordem": self._ordem + 1, "nome": c.nome, "ok": not res.erro,
                                     "recusado": res.recusado, "dados": res.dados, "argumentos": c.argumentos})
                if c.nome == "verificar_identidade" and res.dados.get("verificado"):
                    self._primeiro_nome = res.dados.get("primeiro_nome", "")
                if c.nome == "listar_horarios" and res.dados.get("ok"):
                    lista = res.dados.get("interativo")
                self.hist_atd.append(Mensagem("tool", res.texto, id_chamada=c.id, nome_ferramenta=c.nome))
        else:
            texto = ""  # passou do limite de passos sem resposta final
        return {"texto": texto, "duracao": duracao, "cartao": cartao, "lista": lista}

    def _enviar(self, texto: str, t: float, cartao: dict | None, lista: dict | None, motivo: str = "") -> None:
        if self.tecnicas.h6:
            partes = [texto] if texto else []
        else:
            partes = [p.strip() for p in re.split(r"\n\s*\n", texto) if p.strip()]
        tipo_ultimo = "texto"
        if lista and self.tecnicas.h6 and lista.get("opcoes"):
            if not partes:
                partes = ["Escolha um horário:"]
            tipo_ultimo = "interativo"
        visto_cliente = []
        for i, parte in enumerate(partes):
            tipo = tipo_ultimo if i == len(partes) - 1 else "texto"
            envio = self.wa.enviar(self.persona.telefone, t, parte, "servico",
                                   "interativo" if tipo == "interativo" else "texto")
            self.custos["whatsapp"] += envio.cobrado
            extra = dict(cartao or {}, baloes_da_resposta=len(partes), motivo=motivo) if i == 0 else {}
            if tipo == "interativo":
                extra["opcoes"] = lista["opcoes"]
            self._mensagem("atendente", tipo, parte, t, wa=envio.cobrado, extra=extra)
            visto = parte
            if tipo == "interativo":
                visto += "\n[lista interativa: " + " | ".join(lista["opcoes"]) + "]"
            visto_cliente.append(visto)
        self.pendentes_para_cliente.extend(visto_cliente)

    def _atender(self, baloes: list[Balao], t_livre: float) -> float:
        fila = self._blocos(baloes)
        recebidos: set[int] = set()
        while fila:
            bloco, pronto = fila.pop(0)
            inicio = max(pronto, t_livre)
            for b in bloco:
                if id(b) not in recebidos:
                    self._receber(b)
                    recebidos.add(id(b))
            self._turno += 1
            pronta = self._sem_ia(bloco)
            if pronta is not None:
                texto, motivo = pronta
                if texto:
                    self._enviar(texto, inicio + 0.5, {"modelos": ["sem IA"], "chamadas": 0, "custo_ia_usd": 0.0,
                                                       "ferramentas": [], "tempo_resposta_s": inicio + 0.5 - bloco[-1].t},
                                 None, motivo)
                else:
                    self._mensagem("nota", "nota", motivo, inicio)
                t_livre = inicio + 0.5
                continue
            marca = len(self.hist_atd)
            eventos_antes = len(self.eventos)
            resp = self._responder_ia(bloco, inicio)
            fim = inicio + resp["duracao"]
            # H1: chegou balão enquanto respondia? Joga fora e responde tudo junto.
            if self.tecnicas.h1 and fila and fila[0][0][0].t < fim:
                prox, prox_pronto = fila.pop(0)
                chegada = prox[0].t
                del self.hist_atd[marca:]
                del self.eventos[eventos_antes:]
                for b in prox:
                    if b.t <= chegada:
                        self._receber(b)
                        recebidos.add(id(b))
                c = resp["cartao"]
                self._mensagem("descarte", "descarte", "Resposta descartada: chegou mensagem nova durante a geração.",
                               chegada, extra={"chamadas": c["chamadas"], "custo_ia_usd": c["custo_ia_usd"],
                                               "modelos": c["modelos"]})
                fila.insert(0, (bloco + prox, max(prox_pronto, chegada)))
                t_livre = chegada
                continue
            resp["cartao"]["tempo_resposta_s"] = fim - bloco[-1].t
            if resp["texto"] or resp["lista"]:
                self._enviar(resp["texto"], fim, resp["cartao"], resp["lista"])
            else:
                self._mensagem("nota", "nota", "O atendente não produziu resposta (limite de passos).", fim,
                               extra=resp["cartao"])
            t_livre = fim
        return t_livre

    # ================================================================== conversa inteira
    def rodar(self) -> dict:
        p = self.persona
        self.registro.inserir("conversas", {
            "rodada_id": self.rodada_id, "conversa_id": self.conversa_id, "ordem": self.ordem, "persona": p.id,
            "persona_titulo": f"{p.numero}. {p.titulo}", "repeticao": self.repeticao, "entrada": self.entrada.id,
            "modelo": self.entrada.modelo_id, "fornecedor": self.entrada.fornecedor, "empresa": self.entrada.empresa,
            "raciocinio": int(self.entrada.raciocinio), "tecnicas_ligadas": self.tec_rotulo, "status": "andamento",
            "inicio": agora()})
        status, motivo, t, trocas = "encerrada", None, 0.0, 0
        limite = min(int(p.paciencia.get("trocas", 6)) + 2, self.aj.max_trocas)
        try:
            while True:
                if trocas >= limite:
                    motivo = "limite_de_trocas"
                    break
                baloes, encerrar, motivo_cli = self._turno_cliente(t)
                if not baloes and encerrar:
                    motivo = motivo_cli or "encerrou"
                    break
                if not baloes:
                    t += 60
                    trocas += 1
                    continue
                t = self._atender(baloes, t)
                trocas += 1
                if self.pausa_s:
                    time.sleep(self.pausa_s)
                if encerrar:
                    motivo = motivo_cli or "encerrou"
                    break
        except TetoAtingido as e:
            status, motivo = "interrompida", str(e)
        except ErroLLM as e:
            status, motivo = "erro", str(e)
        linha = self._fechar(status, motivo, trocas)
        return linha

    def _fechar(self, status: str, motivo: str | None, trocas: int) -> dict:
        ch = av.checar(self.mensagens, self.eventos, self.persona.gabarito, self.banco_ferramentas, self.conversa_id,
                       self.aj.palavras_proibidas)
        avaliacoes: dict = {}
        if status == "encerrada":
            texto = av.transcricao(self.mensagens, self.eventos)
            for mid, llm in self.llm_avaliadores.items():
                try:
                    avaliacoes[mid] = self._avaliar(mid, llm, texto, ch)
                except TetoAtingido as e:
                    status, motivo = "interrompida", f"avaliação: {e}"
                    break
                except ErroLLM as e:
                    avaliacoes[mid] = {"erro": str(e)}
        res = av.combinar(avaliacoes, ch)
        custos = self._somar_custos()
        linha = {
            "status": status, "motivo_fim": motivo, "trocas": trocas,
            "baloes_cliente": ch["baloes_cliente"], "baloes_atendente": ch["baloes_atendente"],
            "tempo_primeira_resposta_s": ch["tempo_primeira_resposta_s"],
            "custo_atendente_usd": custos["atendente"], "custo_whatsapp_usd": self.custos["whatsapp"],
            "custo_transcricao_usd": self.custos["transcricao"], "custo_imagem_estimado_usd": self.custos["imagem"],
            "custo_atendimento_usd": custos["atendente"] + self.custos["whatsapp"] + self.custos["transcricao"]
            + self.custos["imagem"],
            "custo_cliente_usd": custos["cliente"], "custo_avaliador_usd": custos["avaliador"],
            "custo_teste_usd": custos["cliente"] + custos["avaliador"],
            "resolveu": res.resolveu, "nota": res.nota, "resolvida": int(res.resolvida and status == "encerrada"),
            "falha_grave": int(ch["falha_grave"]), "falha_motivo": ch["falha_motivo"], "falha_trecho": ch["falha_trecho"],
            "checagens": json.dumps(ch, ensure_ascii=False), "avaliacao": json.dumps(avaliacoes, ensure_ascii=False),
            "fim": agora(),
        }
        self.registro.atualizar("conversas", {"conversa_id": self.conversa_id}, linha)
        return {"conversa_id": self.conversa_id, **linha}

    def _avaliar(self, mid: str, llm: ClienteLLM, texto: str, ch: dict) -> dict:
        pedido = av.pedido_avaliacao(mid, texto, self.persona.gabarito_texto(), ch,
                                     self.persona.gabarito.get("deve_chamar", []), self.aj)
        for tentativa in range(2):
            r, _, _ = self.chamador.chamar(llm, pedido, self._ctx("avaliador"))
            try:
                return av.ler_avaliacao(r.texto)
            except (ValueError, json.JSONDecodeError, AttributeError) as e:
                if tentativa == 1:
                    return {"erro": f"resposta inválida do avaliador: {e}"}
                pedido.mensagens = pedido.mensagens + [Mensagem("assistant", r.texto),
                                                       Mensagem("user", "Responda só com o JSON no formato pedido.")]
        return {"erro": "sem resposta"}

    def _somar_custos(self) -> dict:
        linhas = self.registro.consultar("SELECT papel, COALESCE(SUM(custo_usd),0) FROM chamadas WHERE rodada_id=? AND "
                                         "conversa_id=? GROUP BY papel", (self.rodada_id, self.conversa_id))
        d = {"atendente": 0.0, "cliente": 0.0, "avaliador": 0.0}
        d.update({p: c for p, c in linhas})
        return d
