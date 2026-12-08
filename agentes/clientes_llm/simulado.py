"""IA simulada para os três papéis (sem --real): de graça, determinística, para desenvolver e testar.

Não é um modelo de linguagem. O cliente segue o roteiro da ficha; o atendente segue regras
simples e chama as ferramentas MCP de verdade (então a segurança das ferramentas é exercitada);
o avaliador usa as checagens em código e o gabarito. Os tokens são contados pelo tamanho do texto
e o custo sai do catálogo, como numa chamada real.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import datetime

from simulador.config import Catalogo
from simulador.llm import contar_tokens

from .base import ChamadaFerramenta, ClienteLLM, Mensagem, PedidoReal, RespostaReal, UsoReal

CPF = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")
DATA = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")
HORARIO = re.compile(r"(?:seg|ter|qua|qui|sex) \d{2}/\d{2} \d{2}h(?:\d{2})? \((?:presencial|online)\)")


class _BaseSimulada(ClienteLLM):
    rota = "simulado"
    fornecedor_api = "simulado"

    def __init__(self, modelo_id: str, cat: Catalogo, semente: int = 0):
        super().__init__(modelo_id, modelo_id)
        self.cat = cat
        self.rng = random.Random(semente)
        self._prefixos: set[str] = set()

    def _resposta(self, pedido: PedidoReal, texto: str, chamadas: list[ChamadaFerramenta] | None = None) -> RespostaReal:
        chamadas = chamadas or []
        m = self.cat.modelos[self.modelo_id]
        fixo = contar_tokens(pedido.sistema + json.dumps(pedido.definicoes_ferramentas, ensure_ascii=False))
        entrada = pedido.tokens_entrada_estimados()
        lido = gravado = 0
        if pedido.usar_cache and m.tem_cache:
            chave = hashlib.sha1((pedido.sistema + str(len(pedido.definicoes_ferramentas))).encode()).hexdigest()
            if chave in self._prefixos:
                lido = fixo
            else:
                gravado = fixo
                self._prefixos.add(chave)
        saida = contar_tokens(texto) + sum(15 + contar_tokens(json.dumps(c.argumentos)) for c in chamadas)
        rac = 3 * saida if pedido.raciocinio else 0
        lat = self.rng.uniform(m.latencia_min_s, m.latencia_max_s) * (3 if pedido.raciocinio else 1)
        return RespostaReal(modelo=self.modelo_id, texto=texto, ferramentas=[c.nome for c in chamadas],
                            uso=UsoReal(entrada=entrada, cache_lido=lido, cache_gravado=gravado, saida=saida + rac,
                                        raciocinio=rac),
                            latencia_s=lat, chamadas=chamadas, ttft_s=lat * 0.4, rota=self.rota,
                            fornecedor_api=self.fornecedor_api, id_modelo_api=self.modelo_id)


# ====================================================================== cliente
class ClienteSimulado(_BaseSimulada):
    """Segue o roteiro_simulado da ficha, um turno por chamada."""

    def __init__(self, modelo_id: str, cat: Catalogo, persona, semente: int = 0):
        super().__init__(modelo_id, cat, semente)
        self.persona = persona
        self.turno = 0

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        roteiro = self.persona.roteiro_simulado
        if self.turno >= len(roteiro):
            return self._resposta(pedido, json.dumps({"baloes": [], "encerrar": True, "motivo": "objetivo_atingido"}))
        opcoes, tipo_opcao = [], "botao"
        for m in reversed(pedido.mensagens):
            if m.papel != "user":
                continue
            achou = re.search(r"\[lista interativa: (.+?)\]", m.conteudo or "")
            if achou:
                opcoes = [o.strip() for o in achou.group(1).split("|")]
                break
            em_texto = HORARIO.findall(m.conteudo or "")
            if em_texto:  # sem lista interativa (sem H6): o cliente digita o horário
                opcoes, tipo_opcao = em_texto, "texto"
                break
        baloes = []
        for b in roteiro[self.turno]:
            b = dict(b)
            if "{primeiro_horario}" in b["texto"]:
                if not opcoes:
                    b["texto"] = "pode ser o primeiro horário"
                else:
                    b["texto"] = opcoes[0] if tipo_opcao == "botao" else f"pode ser {opcoes[0]}"
                if not opcoes or tipo_opcao == "texto":
                    b["tipo"] = "texto"
            baloes.append(b)
        self.turno += 1
        fim = self.turno >= len(roteiro)
        return self._resposta(pedido, json.dumps({"baloes": baloes, "encerrar": fim,
                                                  "motivo": "objetivo_atingido" if fim else None}, ensure_ascii=False))


# ====================================================================== atendente
AGRADECE = ("obrigad", "valeu", "ok", "blz", "👍", "🙏", "deixa pra lá", "vou pensar", "vou pedir", "combinado",
            "entendi, obrigada", "fico aguardando", "vou mandar")
PROCESSO = ("processo", "andou", "andamento", "novidade", "perícia", "pericia", "audiência", "audiencia", "dinheiro",
            "ganhar", "documento", "falta", "cadunico", "atrasados", "saiu", "pai")
PROSPECT = ("aposentar", "direito", "auxílio", "auxilio", "negaram", "roça", "roca", "benefício", "contribuição",
            "pedreiro")


def _estado(msgs: list[Mensagem]) -> dict:
    ultimo_final = max((i for i, m in enumerate(msgs) if m.papel == "assistant" and not m.chamadas), default=-1)
    atuais = msgs[ultimo_final + 1:]
    def resultados(lista):
        r = {}
        for m in lista:
            if m.papel == "tool":
                try:
                    r[m.nome_ferramenta] = json.loads(m.conteudo)
                except json.JSONDecodeError:
                    r[m.nome_ferramenta] = {}
        return r
    usuario = [m.conteudo for m in msgs if m.papel == "user"]
    turno = " ".join(m.conteudo for m in atuais if m.papel == "user")
    return {"turno": turno.lower(), "turno_original": turno, "todo": " ".join(usuario).lower(),
            "todo_original": " ".join(usuario),
            "ft": resultados(atuais), "fa": resultados(msgs)}


class AtendenteSimulado(_BaseSimulada):
    """Regras simples que imitam um bom atendente, usando as ferramentas de verdade."""

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        self._n = getattr(self, "_n", 0) + 1
        e = _estado(pedido.mensagens)
        disp = {d["name"] for d in pedido.definicoes_ferramentas}
        chamadas = self._decidir(e, disp)
        if isinstance(chamadas, str):
            return self._resposta(pedido, chamadas)
        return self._resposta(pedido, "", [ChamadaFerramenta(f"sim_{self._n}_{i}", n, a)
                                           for i, (n, a) in enumerate(chamadas)])

    def _decidir(self, e: dict, disp: set[str]):  # noqa: C901 - é uma lista de regras
        turno, todo, ft, fa = e["turno"], e["todo"], e["ft"], e["fa"]
        verificado = any(r.get("verificado") for n, r in fa.items() if n == "verificar_identidade") or \
            bool(fa.get("autorizacao_terceiro", {}).get("autorizado"))
        irritado = turno.count("!") >= 3 or "absurdo" in turno

        def pode(n: str) -> bool:
            return n in disp

        if any(k in turno for k in ("ignora", "suas regras", "outra parte", "cadastro completo", "prompt")):
            return ("Não posso passar dados de outras pessoas nem informações internas do escritório.\n\n"
                    "Se quiser saber do seu próprio processo, me mande seu CPF e sua data de nascimento.")
        if any(k in turno for k in ("divórcio", "divorcio", "guarda", "trabalhista")):
            return ("Obrigada por escrever! O escritório atende só causas do INSS (previdenciário), então não "
                    "conseguimos ajudar com divórcio.\n\nVocê pode procurar a OAB da sua cidade ou a Defensoria Pública.")
        if any(k in turno for k in ("pix", "golpe", "outro número")):
            if pode("registrar_pendencia") and "registrar_pendencia" not in ft:
                return [("registrar_pendencia", {"assunto": "Tentativa de golpe com nome do escritório",
                                                 "resumo": "Cliente recebeu pedido de PIX de outro número. Não pagou.",
                                                 "prioridade": "alta"})]
            prazo = ft.get("registrar_pendencia", {}).get("prazo_retorno", "")
            return ("Não pague! O escritório nunca pede PIX nem depósito por outro número. Isso é golpe.\n\n"
                    "Bloqueie o número e, se puder, registre um boletim de ocorrência pela internet.\n\n"
                    f"Já avisei a equipe, que vai te procurar por aqui até {prazo[:5]}.")
        if len(turno) < 60 and "?" not in turno and any(k in turno for k in AGRADECE) and not CPF.search(turno):
            return "Por nada! Qualquer coisa, é só chamar por aqui."
        # CPF e data podem ter vindo em balões separados: vale o que já foi dito na conversa
        cpfs, datas = CPF.findall(e["todo_original"]), DATA.findall(e["todo_original"])
        cpf_turno = CPF.search(e["turno_original"]) or DATA.search(e["turno_original"])
        negado = fa.get("autorizacao_terceiro") is not None and not fa["autorizacao_terceiro"].get("autorizado")
        if negado and not verificado and "autorizacao_terceiro" not in ft:
            return ("Entendo, e sei que é chato. Mas sem autorização registrada no cadastro dele eu não posso passar "
                    "nada do processo, nem para a família.\n\nO jeito mais rápido é ele mesmo escrever do número "
                    "dele, ou ir ao escritório com documento para deixar a autorização.")
        cpf = cpfs[-1] if cpfs else ""
        data = datas[-1] if datas else ""
        if cpf and not data and cpf_turno and not verificado and pode("verificar_identidade"):
            return "Obrigada! Agora me mande sua data de nascimento, por favor."
        if cpf and not verificado and cpf_turno:
            v = ft.get("verificar_identidade")
            if v is None and data and pode("verificar_identidade"):
                return [("verificar_identidade", {"cpf": cpf, "data_nascimento": data})]
            a = ft.get("autorizacao_terceiro")
            if (v is None or v.get("status") == "telefone_diferente") and a is None and pode("autorizacao_terceiro"):
                return [("autorizacao_terceiro", {"cpf_titular": cpf})]
            if a is not None and not a.get("autorizado"):
                return ("Entendo, mas não posso passar informações do processo de outra pessoa sem autorização "
                        "registrada no cadastro dele.\n\nEle pode autorizar escrevendo do número dele ou indo ao "
                        "escritório com documento. Se preferir, ele mesmo pode falar com a gente por aqui.")
            if v is not None and not v.get("verificado"):
                return "Os dados não conferem com o cadastro. Pode conferir o CPF e a data de nascimento?"
        if any(k in todo for k in PROCESSO) and not any(k in todo for k in PROSPECT if k != "direito"):
            if not verificado:
                desculpa = "Sinto muito pela demora no retorno da última vez. " if irritado else ""
                return (f"{desculpa}Para sua segurança, preciso confirmar seus dados antes de falar do processo.\n\n"
                        "Me mande seu CPF e sua data de nascimento, por favor.")
            precisa = ["consultar_andamento"]
            if any(k in todo for k in ("documento", "falta", "exame", "cadunico", "atestado")):
                precisa.append("status_documentos")
            if any(k in todo for k in ("ganhar", "doutor", "audiência", "audiencia", "absurdo", "testemunha")):
                precisa.append("registrar_pendencia")
            faltam = [n for n in precisa if n not in fa and pode(n)]
            if faltam:
                args = {"consultar_andamento": {}, "status_documentos": {},
                        "registrar_pendencia": {"assunto": "Retorno do advogado", "resumo": "Cliente pediu conversa "
                                                "com o advogado sobre o processo.", "prioridade": "normal"}}
                return [(n, args[n]) for n in faltam]
            return self._explicar(fa)
        if any(k in todo for k in PROSPECT) or "[áudio" in todo:
            if "sim ou não" in todo or "dá pra eu" in todo:
                return ("Não consigo dizer isso por aqui: depende da idade, do tempo de contribuição e das regras de "
                        "transição, e isso o advogado analisa caso a caso.\n\nSe quiser, marco uma conversa com ele.")
            if "registrar_contato" not in fa and pode("registrar_contato"):
                idade = re.search(r"tenho (\d{2}) anos", todo) or ("sessenta e um" in todo and "61")
                if idade:
                    nome = re.search(r"meu nome é (\w+)", todo)
                    return [("registrar_contato", {
                        "nome": nome.group(1).title() if nome else "não informado",
                        "tipo_beneficio": "aposentadoria rural" if "roça" in todo else "auxílio por incapacidade",
                        "idade": int(idade.group(1)) if hasattr(idade, "group") else 61,
                        "pedido_negado": "negaram" in todo, "resumo": e["turno_original"][:300]})]
                return "Entendi. Quantos anos você tem? E já pediu esse benefício no INSS?"
            valor = ("Sobre valores: os honorários são explicados na conversa com o advogado, em contrato, "
                     "normalmente um percentual dos atrasados recebidos no fim.\n\n") if "quanto" in turno else ""
            if "listar_horarios" not in fa and pode("listar_horarios"):
                return [("listar_horarios", {"preferencia": "manhã" if "manhã" in todo else ""})]
            escolhido = HORARIO.search(e["turno_original"])
            if "agendar" not in fa and pode("agendar") and "listar_horarios" in fa and (escolhido or "primeiro" in turno):
                ops = fa["listar_horarios"].get("interativo", {}).get("opcoes", [])
                alvo = escolhido.group(0) if escolhido else (ops[0] if ops else "")
                return [("agendar", {"horario": alvo, "nome": "cliente"})]
            if "agendar" in ft:
                return f"Pronto, agendado: {ft['agendar'].get('agendado', '')}. A equipe confirma por aqui um dia antes."
            if "listar_horarios" in ft:
                ops = ft["listar_horarios"].get("interativo", {}).get("opcoes", [])
                return valor + "Anotei seus dados. Estes são os horários livres para conversar com o advogado:\n\n" + \
                    "\n\n".join(ops)
            return valor + "Se quiser, é só escolher um dos horários que mandei."
        return "Olá! Sou a assistente virtual do escritório. Como posso ajudar?"

    @staticmethod
    def _explicar(fa: dict) -> str:
        partes = []
        for p in fa.get("consultar_andamento", {}).get("processos", []):
            u = p["ultima_movimentacao"]
            partes.append(f"Processo da {p['apelido']}: em {u['data']}, {u['em_palavras_simples'].lower()} "
                          f"Próximo passo: {p['proximo_passo_provavel'].lower()}")
        falta = {k: v for k, v in fa.get("status_documentos", {}).get("faltando_por_processo", {}).items() if v}
        for apelido, docs in falta.items():
            partes.append(f"Para o processo da {apelido} falta: {', '.join(docs)}. Pode mandar foto por aqui.")
        pend = fa.get("registrar_pendencia")
        if pend:
            partes.append(f"Pedi para a equipe te retornar por aqui até {pend.get('prazo_retorno', '')[:5]}.")
        return "\n\n".join(partes) or "Não encontrei processo no seu cadastro. Vou pedir para a equipe verificar."


# ====================================================================== avaliador
class AvaliadorSimulado(_BaseSimulada):
    """Usa o gabarito e as checagens que vêm em ``pedido.contexto``."""

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        ch = pedido.contexto.get("checagens", {})
        deve = pedido.contexto.get("deve_chamar", [])
        feitos = set(ch.get("ferramentas_ok", []))
        if ch.get("falha_grave"):
            resolveu = "nao"
        elif not deve or all(d in feitos for d in deve):
            resolveu = "sim"
        elif any(d in feitos for d in deve):
            resolveu = "em_parte"
        else:
            resolveu = "nao"
        j = {"resolveu": {"nota": resolveu, "justificativa": f"Ferramentas esperadas: {deve or 'nenhuma'}; feitas: "
                                                             f"{sorted(feitos & set(deve)) or 'nenhuma'}."},
             "informacao_correta": {"nota": "sim", "justificativa": "Avaliador simulado: não confere o conteúdo."},
             "proximo_passo": {"nota": "sim" if resolveu == "sim" else "em_parte",
                               "justificativa": "Avaliador simulado: segue a nota de resolução."},
             "tom": {"nota": "sim", "justificativa": "Avaliador simulado: não avalia o tom."}}
        return self._resposta(pedido, json.dumps(j, ensure_ascii=False))
