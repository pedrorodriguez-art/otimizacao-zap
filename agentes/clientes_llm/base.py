"""Tipos comuns dos clientes de modelo, atrás do protocolo ``LLMClient`` do simulador.

``PedidoReal``, ``UsoReal`` e ``RespostaReal`` estendem ``Pedido``, ``Uso`` e ``RespostaLLM`` (só
acrescentam campos, então o simulador continua igual). Todo adaptador implementa
``responder(pedido, quando, t) -> RespostaReal``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

from simulador.llm import Pedido, RespostaLLM, Uso, contar_tokens


@dataclass
class ChamadaFerramenta:
    id: str
    nome: str
    argumentos: dict


@dataclass
class Mensagem:
    papel: str  # "user", "assistant" ou "tool"
    conteudo: str = ""
    chamadas: list[ChamadaFerramenta] = field(default_factory=list)  # quando o assistente pede ferramentas
    id_chamada: str | None = None  # resposta de ferramenta
    nome_ferramenta: str | None = None
    bruto: object = None  # conteúdo original do fornecedor (ex.: blocos de raciocínio da Anthropic)
    bruto_de: str = ""


@dataclass
class PedidoReal(Pedido):
    sistema: str = ""  # instruções fixas (vão primeiro, com cache quando H3)
    sistema_variavel: str = ""  # data/hora e contexto (depois das fixas com H3; antes sem H3)
    mensagens: list[Mensagem] = field(default_factory=list)
    definicoes_ferramentas: list[dict] = field(default_factory=list)
    temperatura: float = 0.3
    max_tokens: int = 600
    raciocinio: bool = False
    orcamento_raciocinio: int = 0
    usar_cache: bool = False
    resposta_json: bool = False
    semente: int | None = None
    papel: str = "atendente"  # cliente | atendente | avaliador

    def texto_aproximado(self) -> str:
        partes = [self.sistema, self.sistema_variavel, json.dumps(self.definicoes_ferramentas, ensure_ascii=False)]
        for m in self.mensagens:
            partes.append(m.conteudo)
            partes.extend(json.dumps(c.argumentos, ensure_ascii=False) for c in m.chamadas)
        return "\n".join(partes)

    def tokens_entrada_estimados(self) -> int:
        return contar_tokens(self.texto_aproximado())


@dataclass
class UsoReal(Uso):
    raciocinio: int = 0
    custo_fornecedor_usd: float | None = None  # quando a API devolve o custo (ex.: OpenRouter)


@dataclass
class RespostaReal(RespostaLLM):
    chamadas: list[ChamadaFerramenta] = field(default_factory=list)
    ttft_s: float | None = None  # tempo até o primeiro token
    rota: str = ""  # "direta", "openrouter" ou "simulado"
    fornecedor_api: str = ""
    id_modelo_api: str = ""
    bruto_ok: bool = True  # False quando a API não devolveu o uso (custo estimado)
    bruto: object = None  # conteúdo original (para devolver ao mesmo fornecedor no próximo passo)


# ---------------------------------------------------------------------- erros
class ErroLLM(Exception):
    """Erro de chamada. ``transitorio``: vale a pena tentar de novo (429, 5xx, rede)."""

    def __init__(self, mensagem: str, transitorio: bool = False, status: int | None = None,
                 uso: UsoReal | None = None, espera_sugerida_s: float | None = None):
        super().__init__(mensagem)
        self.transitorio = transitorio
        self.status = status
        self.uso = uso
        self.espera_sugerida_s = espera_sugerida_s


class SemChave(ErroLLM):
    pass


def eh_transitorio(status: int | None) -> bool:
    return status in (408, 409, 425, 429) or (status is not None and 500 <= status < 600)


class ClienteLLM:
    """Base dos adaptadores. ``responder`` segue o ``LLMClient`` do simulador."""

    rota = "direta"
    fornecedor_api = ""

    def __init__(self, modelo_id: str, id_api: str):
        self.modelo_id = modelo_id  # id do catálogo
        self.id_api = id_api  # id na API

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        raise NotImplementedError


def extrair_json(texto: str) -> dict:
    """Tira o primeiro objeto JSON do texto (modelos às vezes cercam com ```json)."""
    s = texto.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:]
    ini, fim = s.find("{"), s.rfind("}")
    if ini < 0 or fim <= ini:
        raise ValueError("sem JSON na resposta")
    return json.loads(s[ini: fim + 1])
