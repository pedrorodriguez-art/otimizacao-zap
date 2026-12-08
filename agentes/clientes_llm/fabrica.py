"""Escolhe o adaptador de cada modelo e monta as entradas da rodada ("haiku", "flash+raciocinio"...)."""

from __future__ import annotations

from dataclasses import dataclass

from simulador.config import Catalogo

from ..segredos import tem_chave
from .anthropic_cli import ClienteAnthropic
from .base import ClienteLLM, SemChave
from .openai_compat import (
    ClienteDeepSeek,
    ClienteGemini,
    ClienteMaritaca,
    ClienteOpenAI,
    ClienteOpenRouter,
    ClienteXAI,
)

ADAPTADORES = {"anthropic": ClienteAnthropic, "openai": ClienteOpenAI, "gemini": ClienteGemini, "xai": ClienteXAI,
               "deepseek": ClienteDeepSeek, "maritaca": ClienteMaritaca}
SUFIXO_RACIOCINIO = "+raciocinio"


@dataclass(frozen=True)
class Entrada:
    """Um "modelo" da comparação: o modelo do catálogo, com ou sem raciocínio."""

    id: str
    modelo_id: str
    raciocinio: bool
    fornecedor: str
    empresa: str
    nome: str


def _api(cat: Catalogo, modelo_id: str) -> dict:
    api = cat.dados.get("api", {})
    if modelo_id not in api:
        raise KeyError(f"modelo {modelo_id!r} sem seção 'api' no catálogo")
    return api[modelo_id]


def resolver_modelo(cat: Catalogo, nome: str) -> str:
    nome = nome.strip().lower()
    if nome in cat.modelos:
        return nome
    for mid, api in cat.dados.get("api", {}).items():
        if nome in [a.lower() for a in api.get("apelidos", [])]:
            return mid
    raise SystemExit(f"modelo desconhecido: {nome!r}. Use o id do catálogo ou um apelido (haiku, sonnet, flash...).")


def entrada(cat: Catalogo, modelo_id: str, raciocinio: bool) -> Entrada:
    m = cat.modelos[modelo_id]
    f = cat.fornecedores[m.fornecedor]
    return Entrada(modelo_id + (SUFIXO_RACIOCINIO if raciocinio else ""), modelo_id, raciocinio, m.fornecedor,
                   f.empresa, m.nome + (" (raciocínio)" if raciocinio else ""))


def resolver_entradas(cat: Catalogo, texto: str | None, variantes_raciocinio: bool = True) -> list[Entrada]:
    """``texto``: 'haiku,sonnet,flash' ou 'todos'. Modelos com raciocínio viram duas entradas (com e sem),
    a não ser que o nome já diga '+raciocinio' ou que ``variantes_raciocinio`` seja False."""
    nomes = list(cat.dados.get("api", {})) if not texto or texto.strip() == "todos" else texto.split(",")
    saida: list[Entrada] = []
    for n in nomes:
        n = n.strip()
        if not n:
            continue
        so_rac = n.endswith(SUFIXO_RACIOCINIO)
        mid = resolver_modelo(cat, n.removesuffix(SUFIXO_RACIOCINIO))
        tem_rac = bool(_api(cat, mid).get("raciocinio"))
        if so_rac:
            if not tem_rac:
                raise SystemExit(f"{mid} não tem modo de raciocínio no catálogo")
            saida.append(entrada(cat, mid, True))
            continue
        saida.append(entrada(cat, mid, False))
        if tem_rac and variantes_raciocinio:
            saida.append(entrada(cat, mid, True))
    vistos, unicos = set(), []
    for e in saida:
        if e.id not in vistos:
            vistos.add(e.id)
            unicos.append(e)
    return unicos


def rotas_possiveis(cat: Catalogo, modelo_id: str) -> list[str]:
    api = _api(cat, modelo_id)
    rotas = []
    if tem_chave(ADAPTADORES[api["adaptador"]].var_chave):
        rotas.append("direta")
    if api.get("id_openrouter") and tem_chave(ClienteOpenRouter.var_chave):
        rotas.append("openrouter")
    if disp:
        rotas = [r for r in rotas if disp.get(r, {}).get("ok", True)]
    return rotas


def criar_cliente_real(cat: Catalogo, modelo_id: str, rota: str | None = None) -> ClienteLLM:
    api = _api(cat, modelo_id)
    if rota is None:
        rotas = rotas_possiveis(cat, modelo_id)
        if not rotas:
            raise SemChave(f"{modelo_id}: nenhuma rota disponível (falta chave no .env)")
        rota = rotas[0]
    if rota == "openrouter":
        if not api.get("id_openrouter"):
            raise SemChave(f"{modelo_id} não está no OpenRouter")
        return ClienteOpenRouter(modelo_id, api["id_openrouter"])
    return ADAPTADORES[api["adaptador"]](modelo_id, api["id_direto"])
