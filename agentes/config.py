"""Caminhos e ajustes dos agentes (sem preços: esses ficam só no catálogo)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
PASTA_AGENTES = RAIZ / "agentes"
PASTA_PERSONAS = PASTA_AGENTES / "personas"
PASTA_PROMPTS = PASTA_AGENTES / "prompts"
PASTA_DADOS = PASTA_AGENTES / "dados"  # SQLite das ferramentas (gerado, fora do git)
PASTA_RESULTADOS = RAIZ / "resultados"
GASTOS_REAL = PASTA_RESULTADOS / "gastos.sqlite"
GASTOS_SIMULADO = PASTA_RESULTADOS / "gastos_simulado.sqlite"
PASTA_CALIBRACAO = PASTA_RESULTADOS / "calibracao"


@dataclass
class AjustesAgentes:
    modelo_cliente: str = "gpt-6-luna"
    avaliadores: list = field(default_factory=lambda: ["gemini-3.8-flash", "gpt-6-sol", "claude-sonnet-5.5"])
    temperatura_atendente: float = 0.3
    temperatura_cliente: float = 0.8
    temperatura_avaliador: float = 0.0
    max_tokens_atendente: int = 600
    max_tokens_cliente: int = 400
    max_tokens_avaliador: int = 900
    orcamento_raciocinio: int = 2048
    max_trocas: int = 12
    max_passos_ferramenta: int = 6
    repeticoes: int = 3
    concorrencia: int = 4
    limites_rpm: dict = field(default_factory=lambda: {"padrao": 30})
    tentativas_max: int = 5
    espera_inicial_s: float = 2.0
    espera_maxima_s: float = 60.0
    fracao_aviso_teto: float = 0.8
    palavras_proibidas: list = field(default_factory=list)
    estimativa: dict = field(default_factory=dict)
    clientes_extras: int = 25

    @classmethod
    def carregar(cls, caminho: Path | None = None) -> "AjustesAgentes":
        caminho = caminho or PASTA_AGENTES / "config.yaml"
        with open(caminho, encoding="utf-8") as f:
            dados = yaml.safe_load(f) or {}
        conhecidos = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in dados.items() if k in conhecidos})

    def rpm(self, rota: str) -> int:
        return int(self.limites_rpm.get(rota, self.limites_rpm.get("padrao", 30)))


def prompt(nome: str) -> str:
    return (PASTA_PROMPTS / f"{nome}.md").read_text(encoding="utf-8")
