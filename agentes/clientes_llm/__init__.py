"""Adaptadores de modelo (um por fornecedor + OpenRouter), todos atrás do ``LLMClient`` do simulador."""

from .base import (  # noqa: F401
    ChamadaFerramenta,
    ClienteLLM,
    ErroLLM,
    Mensagem,
    PedidoReal,
    RespostaReal,
    SemChave,
    UsoReal,
)
