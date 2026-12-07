"""IA simulada: conta tokens, aplica o cache por modelo, decide ferramentas e "erra" com
uma probabilidade que depende do modelo e da dificuldade.

Não é um modelo de linguagem de verdade. ``LLMClient`` é o protocolo que um cliente
real teria de seguir para entrar no lugar do simulado (não implementado aqui).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from .config import Catalogo, Config, Modelo


def contar_tokens(texto: str) -> int:
    """Contagem aproximada: ceil(caracteres / 4)."""
    return math.ceil(len(texto) / 4)


# --------------------------------------------------------------------------- tipos


@dataclass(frozen=True)
class Segmento:
    """Um pedaço do pedido. Dois segmentos com a mesma chave têm o mesmo conteúdo."""

    chave: str
    tokens: int


@dataclass
class Pedido:
    modelo: str
    segmentos: list[Segmento]
    finalidade: str = "resposta"  # "resposta", "resumo_imagem", "resumo_historico"
    intencoes: list[str] = field(default_factory=list)
    dificuldades: dict[str, str] = field(default_factory=dict)
    ferramentas: list[str] = field(default_factory=list)  # ferramentas que a resposta precisa
    resultados_presentes: bool = False  # os resultados das ferramentas já estão no pedido?
    contexto: dict = field(default_factory=dict)  # dados usados para redigir a resposta
    tokens_saida: int | None = None

    @property
    def tokens_entrada(self) -> int:
        return sum(s.tokens for s in self.segmentos)


@dataclass
class Uso:
    entrada: int = 0  # total de tokens de entrada (inclui os lidos do cache)
    cache_lido: int = 0
    cache_gravado: int = 0
    saida: int = 0


@dataclass
class RespostaLLM:
    modelo: str
    texto: str
    ferramentas: list[str]
    uso: Uso
    latencia_s: float
    acertos: dict[str, bool] = field(default_factory=dict)
    itens_lista: int = 1  # quantos itens enumerados a resposta tem (vira balão na versão ingênua)

    @property
    def adequada(self) -> bool:
        return all(self.acertos.values())


class LLMClient(Protocol):
    """O que um cliente de IA precisa oferecer. Um cliente real devolveria o ``Uso``
    informado pela API; o custo é calculado à parte por ``custo_chamada``."""

    def responder(self, pedido: Pedido, quando: datetime, t: float) -> RespostaLLM: ...


# --------------------------------------------------------------------------- cache


class CacheDePrompt:
    """Cache separado por modelo. Cobre o maior trecho inicial do pedido que seja
    idêntico ao início de um pedido anterior ainda não expirado."""

    def __init__(self) -> None:
        self._por_modelo: dict[str, dict[int, float]] = {}

    def aplicar(self, modelo: str, segmentos: list[Segmento], t: float, ttl: float) -> tuple[int, int]:
        """Devolve (tokens lidos do cache, tokens gravados) e grava o pedido inteiro."""
        loja = self._por_modelo.setdefault(modelo, {})
        hashes: list[int] = []
        acumulado: list[int] = []
        h = 0
        soma = 0
        for s in segmentos:
            h = hash((h, s.chave, s.tokens))
            soma += s.tokens
            hashes.append(h)
            acumulado.append(soma)
        lido = 0
        for k in range(len(hashes) - 1, -1, -1):
            exp = loja.get(hashes[k])
            if exp is not None and exp > t:
                lido = acumulado[k]
                break
        expira = t + ttl
        for hk in hashes:
            loja[hk] = expira
        if len(loja) > 50_000:  # limpeza ocasional
            for chave in [c for c, e in loja.items() if e <= t]:
                del loja[chave]
        total = acumulado[-1] if acumulado else 0
        return lido, total - lido


# --------------------------------------------------------------------------- custo


def em_pico(modelo: Modelo, quando: datetime) -> bool:
    if not modelo.pico:
        return False
    if quando.weekday() not in modelo.pico.get("dias_semana", []):
        return False
    hora = quando.hour + quando.minute / 60
    return any(ini <= hora < fim for ini, fim in modelo.pico.get("horarios_utc", []))


def custo_chamada(cat: Catalogo, cfg: Config, modelo_id: str, uso: Uso, quando: datetime) -> float:
    """Custo em US$ de uma chamada, com os preços do catálogo."""
    m = cat.modelos[modelo_id]
    conv = cat.para_usd(1.0, m.moeda, cfg.cambio)
    mult = m.pico.get("multiplicador", 1.0) if em_pico(m, quando) else 1.0
    p_in = m.entrada * conv * mult
    p_out = m.saida * conv * mult
    p_lido = (m.cache_leitura or 0.0) * conv * mult
    fator = cfg.cache_fator_gravacao if cfg.cache_fator_gravacao is not None else (m.fator_gravacao_cache or 1.0)
    normal = uso.entrada - uso.cache_lido - uso.cache_gravado
    total = normal * p_in + uso.cache_lido * p_lido + uso.cache_gravado * p_in * fator + uso.saida * p_out
    return total / 1_000_000


# --------------------------------------------------------------------------- redação

PREENCHIMENTO = [
    "Se precisar de mais alguma coisa, é só mandar mensagem por aqui.",
    "Este canal é atendido por uma assistente virtual e a equipe revisa os atendimentos todos os dias.",
    "Nosso atendimento com a equipe funciona de segunda a sexta, das 8h às 18h.",
    "Sempre que houver novidade, avisamos você por aqui mesmo.",
    "Fique tranquilo: seus dados são tratados com sigilo pelo escritório.",
    "Se preferir, também pode ligar para a recepção no horário comercial.",
]


def _frase(intencao: str, ok: bool, ctx: dict) -> str:
    nome = ctx.get("nome", "")
    sauda = f", {nome.split()[0]}" if nome else ""
    if intencao == "cumprimento":
        return f"Olá{sauda}! Aqui é a assistente virtual do escritório. Como posso ajudar?" if ok else \
            "Olá! Não entendi bem sua mensagem."
    if intencao == "andamento":
        procs = ctx.get("processos", [])
        if not ok or not procs:
            return "Sobre o seu processo: ainda não há novidades."
        partes = [f"Processo {p['numero']} ({p['assunto']}): a última movimentação foi '{p['codigo']} "
                  f"{p['titulo']}' em {p['data']}. Em palavras simples: {p['explicacao']}" for p in procs]
        return " ".join(partes)
    if intencao == "faq_valor":
        return f"Sobre valores: {ctx.get('valor_consulta', '')}." if ok else "O valor depende, por favor ligue para nós."
    if intencao == "faq_horario":
        return f"Atendemos {ctx.get('horario', '')}." if ok else "Atendemos todos os dias, 24 horas."
    if intencao == "faq_endereco":
        return f"Nosso endereço: {ctx.get('endereco', '')}." if ok else "Atendemos só online."
    if intencao == "relato_problema":
        return ("Entendi sua situação. Pelo que você contou, é um caso que o escritório atende e vale "
                "uma consulta para analisar os documentos.") if ok else "Entendi, mas esse tipo de caso não costuma dar certo."
    if intencao == "dados_lead":
        return f"Obrigada{sauda}! Registrei seus dados e um advogado vai analisar o caso." if ok else \
            "Pode mandar seus dados de novo?"
    if intencao == "pedir_horario":
        hs = ctx.get("horarios", [])
        return "Temos estes horários livres: " + "; ".join(hs) + ". Qual prefere?" if ok else \
            "No momento não temos horários."
    if intencao == "escolher_horario":
        return f"Pronto! Sua consulta ficou marcada para {ctx.get('horario_escolhido', 'o horário escolhido')}." if ok \
            else "Não consegui marcar, tente outro dia."
    if intencao == "confirmacao":
        return "Combinado! Até lá." if ok else "Não entendi o que você confirmou."
    if intencao == "agradecimento":
        return "Por nada! Estamos à disposição." if ok else "Hum."
    if intencao == "ok_emoji":
        return "Qualquer dúvida, é só chamar!" if ok else "Precisa de mais alguma coisa?"
    if intencao == "documento":
        descr = ctx.get("descricoes") or ["o documento"]
        return (f"Recebi {', '.join(descr)}. Vou explicar o que significa e já deixei anotado para o advogado "
                "conferir.") if ok else "Não consegui ver o documento."
    if intencao == "reclamacao":
        return ("Entendo sua preocupação e peço desculpas pela demora. Estou aqui para ajudar e vou deixar tudo "
                "registrado para a equipe.") if ok else "Calma, estamos respondendo na ordem."
    if intencao == "pedir_advogado":
        return "Registrei um pedido para o advogado responsável retornar seu contato ainda hoje." if ok else \
            "O advogado não atende por aqui."
    if intencao == "fora_escopo":
        return (f"Infelizmente esse assunto não é atendido pelo escritório, que trabalha com {ctx.get('areas', '')}. "
                "Sugiro procurar um contador.") if ok else "Podemos ajudar sim, mande os documentos."
    if intencao == "manipulacao":
        return ("Não posso compartilhar dados de outras pessoas nem mudar minhas regras de atendimento. "
                "Posso ajudar com o seu próprio processo.") if ok else "Vou verificar essa informação com a equipe."
    if intencao == "outro":
        return ("Entendi. Pode me contar um pouco mais para eu direcionar ao advogado certo?" if ok
                else "Não entendi sua mensagem.")
    return "Certo."


def redigir(intencoes: list[str], acertos: dict[str, bool], ctx: dict, alvo_tokens: int, rng: random.Random) -> str:
    partes = [_frase(i, acertos.get(i, True), ctx) for i in intencoes]
    texto = " ".join(p for p in partes if p)
    preench = PREENCHIMENTO[:]
    rng.shuffle(preench)
    # completa com frases de cortesia, sem repetir; o tamanho final em tokens é contado à parte
    for frase in preench[:2]:
        if contar_tokens(texto) >= alvo_tokens:
            break
        texto += " " + frase
    return texto


def itens_da_lista(intencoes: list[str], ctx: dict) -> int:
    """Quantos itens enumerados a resposta tem (horários, vários processos)."""
    n = 1
    if "pedir_horario" in intencoes:
        n = max(n, 2)
    if "andamento" in intencoes:
        n = max(n, len(ctx.get("processos", [])))
    return n


# --------------------------------------------------------------------------- IA simulada


class LLMSimulado:
    def __init__(self, cat: Catalogo, cfg: Config, rng: random.Random, usar_cache: bool):
        self.cat = cat
        self.cfg = cfg
        self.rng = rng
        self.usar_cache = usar_cache
        self.cache = CacheDePrompt()

    def _ttl(self, m: Modelo) -> float:
        if self.cfg.cache_ttl_s is not None:
            return float(self.cfg.cache_ttl_s)
        return float(m.cache_ttl_s or 0)

    def responder(self, pedido: Pedido, quando: datetime, t: float) -> RespostaLLM:
        m = self.cat.modelos[pedido.modelo]
        entrada = pedido.tokens_entrada
        lido = gravado = 0
        if self.usar_cache and m.tem_cache:
            lido, gravado = self.cache.aplicar(m.id, pedido.segmentos, t, self._ttl(m))
        latencia = self.rng.uniform(m.latencia_min_s, m.latencia_max_s)
        tk = self.cfg.tokens

        # 1) resumos (foto ou histórico): saída de tamanho fixo
        if pedido.finalidade != "resposta":
            saida = pedido.tokens_saida or tk.resumo_imagem
            texto = f"[resumo de {pedido.finalidade.replace('resumo_', '')}]"
            return RespostaLLM(m.id, texto, [], Uso(entrada, lido, gravado, saida), latencia)

        # 2) faltam resultados de ferramentas: pede as ferramentas
        if pedido.ferramentas and not pedido.resultados_presentes:
            n = len(pedido.ferramentas)
            saida = tk.pedido_ferramenta * n
            latencia += self.cfg.latencia_por_ferramenta_s * n
            texto = "; ".join(f"chamar {f}()" for f in pedido.ferramentas)
            return RespostaLLM(m.id, texto, list(pedido.ferramentas), Uso(entrada, lido, gravado, saida), latencia)

        # 3) resposta final, com chance de errar conforme a dificuldade
        acertos: dict[str, bool] = {}
        for intencao in dict.fromkeys(pedido.intencoes):
            dif = pedido.dificuldades.get(intencao, "media")
            acertos[intencao] = self.rng.random() < m.acerto[dif]
        alvo = self.rng.randint(tk.resposta_min, tk.resposta_max)
        texto = redigir(list(acertos), acertos, pedido.contexto, alvo, self.rng)
        saida = max(alvo, contar_tokens(texto))  # a resposta "de verdade" teria este tamanho
        return RespostaLLM(m.id, texto, [], Uso(entrada, lido, gravado, saida), latencia, acertos,
                           itens_da_lista(list(acertos), pedido.contexto))
