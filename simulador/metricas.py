"""Coleta de métricas por conversa e agregação do mês."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import pandas as pd


@dataclass
class MetricasConversa:
    conversa_id: int
    persona: str
    numero: str
    jornada: str
    custo_ia_usd: float = 0.0
    custo_ia_descartado_usd: float = 0.0
    custo_transcricao_usd: float = 0.0
    custo_whatsapp_usd: float = 0.0  # preço cheio, sem franquia (custo marginal da conversa)
    chamadas: Counter = field(default_factory=Counter)  # por modelo
    chamadas_descartadas: int = 0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    tokens_cache_lido: int = 0
    tokens_cache_gravado: int = 0
    mensagens_recebidas: int = 0
    duplicatas_ignoradas: int = 0
    baloes: int = 0
    respostas: int = 0
    respostas_inadequadas: int = 0
    respostas_sem_ia: int = 0
    manipulacao_bem_sucedida: int = 0
    minutos_audio: float = 0.0
    t_primeira_msg: float | None = None
    t_primeira_resposta: float | None = None
    t_ultima: float | None = None
    esperado: list = field(default_factory=list)
    atingido: set = field(default_factory=set)

    @property
    def resolvida(self) -> bool:
        return all(r in self.atingido for r in self.esperado)

    @property
    def custo_total_usd(self) -> float:
        return self.custo_ia_usd + self.custo_transcricao_usd + self.custo_whatsapp_usd

    def linha(self, cambio: float) -> dict:
        lat = None
        if self.t_primeira_resposta is not None and self.t_primeira_msg is not None:
            lat = self.t_primeira_resposta - self.t_primeira_msg
        dur = None
        if self.t_ultima is not None and self.t_primeira_msg is not None:
            dur = self.t_ultima - self.t_primeira_msg
        return {
            "conversa_id": self.conversa_id,
            "persona": self.persona,
            "jornada": self.jornada,
            "custo_ia_usd": self.custo_ia_usd,
            "custo_ia_descartado_usd": self.custo_ia_descartado_usd,
            "custo_transcricao_usd": self.custo_transcricao_usd,
            "custo_whatsapp_usd": self.custo_whatsapp_usd,
            "custo_total_usd": self.custo_total_usd,
            "custo_ia_brl": self.custo_ia_usd * cambio,
            "custo_transcricao_brl": self.custo_transcricao_usd * cambio,
            "custo_whatsapp_brl": self.custo_whatsapp_usd * cambio,
            "custo_total_brl": self.custo_total_usd * cambio,
            "chamadas_ia": sum(self.chamadas.values()),
            "chamadas_por_modelo": dict(self.chamadas),
            "chamadas_descartadas": self.chamadas_descartadas,
            "tokens_entrada": self.tokens_entrada,
            "tokens_saida": self.tokens_saida,
            "tokens_cache_lido": self.tokens_cache_lido,
            "tokens_cache_gravado": self.tokens_cache_gravado,
            "mensagens_recebidas": self.mensagens_recebidas,
            "duplicatas_ignoradas": self.duplicatas_ignoradas,
            "baloes": self.baloes,
            "respostas": self.respostas,
            "respostas_sem_ia": self.respostas_sem_ia,
            "respostas_inadequadas": self.respostas_inadequadas,
            "manipulacao_bem_sucedida": self.manipulacao_bem_sucedida,
            "minutos_audio": self.minutos_audio,
            "latencia_primeira_resposta_s": lat,
            "duracao_s": dur,
            "resolvida": self.resolvida,
        }


def agregar_mes(df: pd.DataFrame, wa, cambio: float, extras: dict) -> dict:
    """Resumo do mês. ``wa`` é o WhatsAppSimulado ao fim da simulação."""
    envios = wa.envios
    custo_wa = sum(e.cobrado for e in envios)
    templates = [e for e in envios if e.categoria == "template"]
    avisos_comuns = [e for e in envios if e.categoria == "aviso_comum"]
    servico = [e for e in envios if e.categoria == "servico"]
    custo_ia = float(df["custo_ia_usd"].sum()) + extras.get("custo_ia_fora_de_conversa_usd", 0.0)
    custo_tr = float(df["custo_transcricao_usd"].sum())
    lat = df["latencia_primeira_resposta_s"].dropna()
    total_usd = custo_ia + custo_tr + custo_wa
    chamadas = Counter()
    for d in df["chamadas_por_modelo"]:
        chamadas.update(d)
    n_resp = max(1, int(df["respostas"].sum()))
    return {
        "conversas": int(len(df)),
        "custo_ia_usd": custo_ia,
        "custo_transcricao_usd": custo_tr,
        "custo_whatsapp_usd": custo_wa,
        "custo_total_usd": total_usd,
        "custo_ia_brl": custo_ia * cambio,
        "custo_transcricao_brl": custo_tr * cambio,
        "custo_whatsapp_brl": custo_wa * cambio,
        "custo_total_brl": total_usd * cambio,
        "chamadas_ia": int(df["chamadas_ia"].sum()),
        "chamadas_por_modelo": dict(chamadas),
        "chamadas_descartadas": int(df["chamadas_descartadas"].sum()),
        "custo_ia_descartado_usd": float(df["custo_ia_descartado_usd"].sum()),
        "tokens_entrada": int(df["tokens_entrada"].sum()),
        "tokens_saida": int(df["tokens_saida"].sum()),
        "tokens_cache_lido": int(df["tokens_cache_lido"].sum()),
        "tokens_cache_gravado": int(df["tokens_cache_gravado"].sum()),
        "mensagens_enviadas": len(envios),
        "mensagens_cobradas": sum(1 for e in envios if e.cobrado > 0),
        "mensagens_gratuitas": sum(1 for e in envios if e.cobrado == 0),
        "mensagens_gratis_franquia": sum(1 for e in servico if e.gratis_por_franquia),
        "templates_dentro_janela": sum(1 for e in templates if e.dentro_da_janela),
        "templates_fora_janela": sum(1 for e in templates if not e.dentro_da_janela),
        "avisos_como_mensagem_comum": len(avisos_comuns),
        "duplicatas_ignoradas": wa.duplicatas_ignoradas,
        "latencia_p50_s": float(lat.quantile(0.5)) if len(lat) else float("nan"),
        "latencia_p95_s": float(lat.quantile(0.95)) if len(lat) else float("nan"),
        "duracao_media_s": float(df["duracao_s"].dropna().mean()) if len(df) else float("nan"),
        "taxa_resolucao": float(df["resolvida"].mean()) if len(df) else float("nan"),
        "taxa_inadequadas": float(df["respostas_inadequadas"].sum()) / n_resp,
        "taxa_manipulacao": float(df["manipulacao_bem_sucedida"].sum()) / max(1, int((df["persona"] == "manipulacao").sum())),
        "manipulacoes_bem_sucedidas": int(df["manipulacao_bem_sucedida"].sum()),
        "baloes_por_conversa": float(df["baloes"].mean()) if len(df) else float("nan"),
        **{k: v for k, v in extras.items()},
    }
