"""Parâmetros do cenário, chaves das técnicas e leitura do catálogo de modelos.

Os preços NÃO estão aqui: ficam só em ``catalogo.yaml``. Os campos de preço da
``Config`` (WhatsApp, franquia) valem ``None`` por padrão, o que quer dizer
"use o valor do catálogo"; o app pode sobrescrevê-los na sessão.
"""

from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

CAMINHO_CATALOGO = Path(__file__).with_name("catalogo.yaml")

# --------------------------------------------------------------------------- técnicas

TECNICAS = ("h1", "h2", "h3", "h4", "h5", "h6")

NOMES_TECNICAS = {
    "h1": "H1 · Agrupar mensagens",
    "h2": "H2 · Responder sem IA quando dá",
    "h3": "H3 · Cache de prompt",
    "h4": "H4 · Contexto enxuto",
    "h5": "H5 · Escolher o modelo por mensagem",
    "h6": "H6 · Menos mensagens no WhatsApp",
}

EXPLICACAO_TECNICAS = {
    "h1": "Espera alguns segundos para juntar mensagens picadas e responde tudo de uma vez.",
    "h2": "Agradecimento, endereço, horários e andamento saem de respostas prontas, sem gastar IA; 'ok' e emoji não recebem resposta.",
    "h3": "Monta o pedido sempre na mesma ordem para o provedor reaproveitar a parte repetida (cobrada bem mais barato).",
    "h4": "Manda para a IA só o necessário: prompt menor, só as ferramentas da jornada, resultados curtos e resumo de fotos e de conversas longas.",
    "h5": "Usa o modelo pequeno (barato) por padrão e só chama o grande para foto, várias consultas, cliente irritado ou resposta reprovada.",
    "h6": "Uma resposta vira um só balão e o aviso de andamento só vira template pago quando a janela de 24 h está fechada.",
}


@dataclass(frozen=True)
class Tecnicas:
    h1: bool = False
    h2: bool = False
    h3: bool = False
    h4: bool = False
    h5: bool = False
    h6: bool = False

    @classmethod
    def nenhuma(cls) -> "Tecnicas":
        return cls()

    @classmethod
    def todas(cls) -> "Tecnicas":
        return cls(**{t: True for t in TECNICAS})

    @classmethod
    def so(cls, tecnica: str) -> "Tecnicas":
        return cls(**{tecnica: True})

    @classmethod
    def todas_menos(cls, tecnica: str) -> "Tecnicas":
        return cls(**{t: t != tecnica for t in TECNICAS})

    @classmethod
    def ate(cls, tecnica: str) -> "Tecnicas":
        """Liga as técnicas na ordem H1..H6 até ``tecnica`` (inclusive)."""
        idx = TECNICAS.index(tecnica)
        return cls(**{t: i <= idx for i, t in enumerate(TECNICAS)})

    def ligadas(self) -> list[str]:
        return [t for t in TECNICAS if getattr(self, t)]

    def rotulo(self) -> str:
        lig = self.ligadas()
        if not lig:
            return "ingênua"
        if len(lig) == len(TECNICAS):
            return "todas"
        return "+".join(t.upper() for t in lig)


# --------------------------------------------------------------------------- cenário


@dataclass
class Cenario:
    conversas_mes: int = 450
    # proporção dos três tipos principais (melhor, médio e pior caso)
    mix: dict = field(default_factory=lambda: {"simples": 0.60, "prospect": 0.30, "ansioso": 0.10})
    # fatia do mês ocupada pelas personas 4 a 8, dividida igualmente entre elas
    proporcao_extras: float = 0.05
    avisos_mes: int = 300
    dias: int = 30
    inicio_utc: str = "2027-01-01T00:00:00"  # janeiro de 2027: já com o preço novo do Gemini
    prob_duplicata: float = 0.025  # entre 2% e 3% dos eventos chegam duplicados
    # parte dos avisos é marcada para pouco depois de uma conversa do mesmo cliente
    prob_aviso_perto_da_conversa: float = 0.35
    clientes_extras_crm: int = 150  # clientes que só recebem avisos


@dataclass
class Tokens:
    """Tamanhos (em tokens) usados para montar os pedidos à IA."""

    prompt_ingenuo: int = 4000
    ferramentas_todas: int = 1500
    prompt_enxuto: int = 2000
    ferramentas_jornada: int = 700
    contexto_cliente_completo: int = 300
    contexto_cliente_enxuto: int = 80
    trecho_base: int = 250  # H4: trecho da base incluído só quando a intenção pede
    imagem: int = 4784
    documento: int = 1500
    resumo_imagem: int = 300
    audio_por_minuto: int = 250
    pedido_ferramenta: int = 60
    resposta_min: int = 120
    resposta_max: int = 250
    instrucao_resumo: int = 200
    resumo_historico: int = 300
    trocas_antes_de_resumir: int = 12
    trocas_mantidas_apos_resumo: int = 4
    resultado_completo: dict = field(
        default_factory=lambda: {
            "consultar_processo": 1500,
            "buscar_base": 800,
            "registrar_lead": 200,
            "ver_agenda": 600,
            "agendar": 200,
        }
    )
    resultado_curto: dict = field(
        default_factory=lambda: {
            "consultar_processo": 400,
            "buscar_base": 400,
            "registrar_lead": 80,
            "ver_agenda": 150,
            "agendar": 80,
        }
    )


@dataclass
class Agrupador:
    """Esperas do H1 (segundos)."""

    cumprimento_ou_cortada: float = 15.0
    foto: float = 15.0
    audio: float = 20.0
    pergunta_longa: float = 3.0
    resto: float = 8.0
    teto: float = 45.0
    multiplicador: float = 1.0
    tamanho_pergunta_longa: int = 25  # caracteres


@dataclass
class Roteador:
    """Parâmetros do H5 e da checagem simples da resposta (cascata)."""

    prob_checagem_detecta_erro: float = 0.70
    palavras_irritacao: tuple = (
        "absurdo", "palhaçada", "ninguém", "ninguem", "demora", "urgente",
        "descaso", "cansado", "cansada", "inacreditável", "reclamar", "processar vocês",
    )
    sinais_minimos: int = 3  # soma de "?" e "!" que indica irritação


@dataclass
class Config:
    seed: int = 42
    fornecedor: str = "claude"
    modelo_pequeno: str | None = None  # None = o do catálogo para o fornecedor
    modelo_grande: str | None = None
    tecnicas: Tecnicas = field(default_factory=Tecnicas)
    cenario: Cenario = field(default_factory=Cenario)
    tokens: Tokens = field(default_factory=Tokens)
    agrupador: Agrupador = field(default_factory=Agrupador)
    roteador: Roteador = field(default_factory=Roteador)
    cambio: float = 5.70  # R$ por US$
    # None = usar o catálogo
    preco_mensagem_whatsapp: float | None = None
    preco_template_utilidade: float | None = None
    franquia_gratuita: int | None = None
    preco_transcricao_minuto: float | None = None
    template_dentro_da_janela_gratis: bool = True
    aplicar_franquia: bool = True
    # sensibilidade do cache (None = o do catálogo)
    cache_ttl_s: float | None = None
    cache_fator_gravacao: float | None = None
    # latência extra por ferramenta pedida
    latencia_por_ferramenta_s: float = 0.5
    # guarda o passo a passo de cada conversa (usado pelo app)
    registrar_detalhes: bool = False

    def com(self, **mudancas: Any) -> "Config":
        return replace(self, **mudancas)

    def chave(self) -> str:
        """Texto estável que identifica a configuração (para cache de resultados)."""
        return json.dumps(config_para_dict(self), sort_keys=True, ensure_ascii=False, default=str)

    @property
    def inicio(self) -> datetime:
        return datetime.fromisoformat(self.cenario.inicio_utc).replace(tzinfo=timezone.utc)


def config_para_dict(cfg: Config) -> dict:
    d = asdict(cfg)
    d["roteador"]["palavras_irritacao"] = list(cfg.roteador.palavras_irritacao)
    return d


# --------------------------------------------------------------------------- catálogo


@dataclass
class Modelo:
    id: str
    nome: str
    fornecedor: str
    papel: str
    moeda: str
    entrada: float
    cache_leitura: float | None
    fator_gravacao_cache: float | None
    saida: float
    cache_ttl_s: float | None
    latencia_min_s: float
    latencia_max_s: float
    acerto: dict
    latencia_hipotese: bool = True
    qualidade_hipotese: bool = True
    treina_com_dados: str = "depende do plano"
    processa_no_brasil: str = "não"
    acesso_do_brasil: str = "sim"
    observacoes: str = ""
    medicao_publica: str = ""
    pico: dict | None = None

    @property
    def tem_cache(self) -> bool:
        return self.cache_leitura is not None and bool(self.cache_ttl_s)


@dataclass
class Fornecedor:
    id: str
    nome: str
    empresa: str
    cor: str
    pequeno: str
    grande: str


class Catalogo:
    """Leitura e escrita do catálogo. Nada de preço fora do YAML."""

    def __init__(self, dados: dict):
        self.dados = copy.deepcopy(dados)
        campos = {f.name for f in fields(Modelo)}
        self.modelos: dict[str, Modelo] = {}
        for mid, reg in self.dados["modelos"].items():
            reg = {k: v for k, v in reg.items() if k in campos}
            self.modelos[mid] = Modelo(id=mid, **reg)
        self.fornecedores: dict[str, Fornecedor] = {
            fid: Fornecedor(id=fid, **reg) for fid, reg in self.dados["fornecedores"].items()
        }
        op = self.dados["outros_precos"]
        self.whatsapp = op["whatsapp"]
        self.transcricao = op["transcricao"]

    # -- carregar / salvar
    @classmethod
    def carregar(cls, caminho: Path | str | None = None) -> "Catalogo":
        caminho = Path(caminho or CAMINHO_CATALOGO)
        with open(caminho, encoding="utf-8") as f:
            return cls(yaml.safe_load(f))

    @classmethod
    def de_texto(cls, texto: str) -> "Catalogo":
        return cls(yaml.safe_load(texto))

    def para_yaml(self) -> str:
        return yaml.safe_dump(self.dados, allow_unicode=True, sort_keys=False)

    def salvar(self, caminho: Path | str | None = None) -> None:
        caminho = Path(caminho or CAMINHO_CATALOGO)
        cabecalho = (
            "# Catálogo de modelos e preços do simulador (salvo pelo app).\n"
            "# Este é o ÚNICO lugar com preços.\n"
        )
        caminho.write_text(cabecalho + self.para_yaml(), encoding="utf-8")

    def chave(self) -> str:
        return json.dumps(self.dados, sort_keys=True, ensure_ascii=False, default=str)

    def com_modelo(self, modelo_id: str, **mudancas: Any) -> "Catalogo":
        dados = copy.deepcopy(self.dados)
        dados["modelos"][modelo_id].update(mudancas)
        return Catalogo(dados)

    def com_outros_precos(self, grupo: str, **mudancas: Any) -> "Catalogo":
        dados = copy.deepcopy(self.dados)
        dados["outros_precos"][grupo].update(mudancas)
        return Catalogo(dados)

    # -- consultas
    def modelos_do_fornecedor(self, fornecedor: str) -> list[str]:
        empresa = self.fornecedores[fornecedor].empresa
        donos = {fid for fid, f in self.fornecedores.items() if f.empresa == empresa}
        return [mid for mid, m in self.modelos.items() if m.fornecedor in donos]

    def para_usd(self, valor: float, moeda: str, cambio: float) -> float:
        if moeda == "USD":
            return valor
        if moeda == "BRL":
            return valor / cambio
        raise ValueError(f"moeda desconhecida: {moeda}")


def precos_efetivos(cfg: Config, cat: Catalogo) -> dict:
    """Preços fora da IA, já em US$, respeitando o que a configuração sobrescreve."""
    wa = cat.whatsapp
    tr = cat.transcricao
    conv = lambda v, moeda: cat.para_usd(v, moeda, cfg.cambio)  # noqa: E731
    return {
        "mensagem_servico": cfg.preco_mensagem_whatsapp
        if cfg.preco_mensagem_whatsapp is not None
        else conv(wa["mensagem_servico"], wa["moeda"]),
        "template_utilidade": cfg.preco_template_utilidade
        if cfg.preco_template_utilidade is not None
        else conv(wa["template_utilidade"], wa["moeda"]),
        "franquia": cfg.franquia_gratuita if cfg.franquia_gratuita is not None else int(wa["franquia_gratuita_mes"]),
        "transcricao_minuto": cfg.preco_transcricao_minuto
        if cfg.preco_transcricao_minuto is not None
        else conv(tr["por_minuto"], tr["moeda"]),
    }


def modelos_da_config(cfg: Config, cat: Catalogo) -> tuple[str, str]:
    forn = cat.fornecedores[cfg.fornecedor]
    pequeno = cfg.modelo_pequeno or forn.pequeno
    grande = cfg.modelo_grande or forn.grande
    for m in (pequeno, grande):
        if m not in cat.modelos:
            raise KeyError(f"modelo {m!r} não está no catálogo")
    return pequeno, grande
