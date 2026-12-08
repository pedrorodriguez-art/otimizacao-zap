"""Chaves de API: lidas do .env (fora do git) e nunca escritas em lugar nenhum.

Todo texto que vai para log, banco ou tela passa por ``limpar``, que troca qualquer chave
conhecida (e qualquer coisa com cara de chave) por ``***``.
"""

from __future__ import annotations

import os
import re

from .config import RAIZ

NOMES_CHAVES = (
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "DEEPSEEK_API_KEY",
    "MARITACA_API_KEY", "OPENROUTER_API_KEY",
)

# Formatos comuns de chave (sk-..., sk-ant-..., sk-or-..., xai-..., AIza..., Bearer ...).
_PADRAO = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|xai-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}"
    r"|Bearer\s+[A-Za-z0-9_\-\.]{8,})"
)

_carregado = False


def carregar_env() -> None:
    global _carregado
    if _carregado:
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(RAIZ / ".env", override=False)
    except ImportError:  # pragma: no cover
        pass
    _carregado = True


def chave(nome: str) -> str | None:
    carregar_env()
    valor = os.environ.get(nome, "").strip()
    return valor or None


def tem_chave(nome: str) -> bool:
    return chave(nome) is not None


def limpar(texto: object) -> str:
    """Remove chaves de qualquer texto antes de gravar ou mostrar."""
    s = str(texto)
    carregar_env()
    for nome in NOMES_CHAVES:
        valor = os.environ.get(nome, "").strip()
        if len(valor) >= 6:
            s = s.replace(valor, "***")
    return _PADRAO.sub("***", s)
