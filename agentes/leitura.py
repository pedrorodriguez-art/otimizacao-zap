"""Leituras do registro de gastos para o app (sem Streamlit, para dar para testar).

Separa sempre os dois números:
- custo do atendimento: atendente + WhatsApp + transcrição (+ imagem estimada) — o que o escritório pagaria;
- custo do teste: cliente + avaliador — o que gastamos para medir.
Métrica principal: custo do atendimento por conversa resolvida (só conversas encerradas).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd


def _con(banco: Path | str) -> sqlite3.Connection:
    # somente leitura: o app nunca escreve no registro
    return sqlite3.connect(f"file:{Path(banco).as_posix()}?mode=ro", uri=True, timeout=10)


def rodadas(banco: Path | str) -> pd.DataFrame:
    if not Path(banco).exists():
        return pd.DataFrame()
    with _con(banco) as con:
        return pd.read_sql("SELECT * FROM rodadas ORDER BY inicio DESC", con)


def conversas(banco: Path | str, rodada: str) -> pd.DataFrame:
    with _con(banco) as con:
        return pd.read_sql("SELECT * FROM conversas WHERE rodada_id=? ORDER BY ordem", con, params=(rodada,))


def chamadas(banco: Path | str, rodada: str) -> pd.DataFrame:
    with _con(banco) as con:
        return pd.read_sql("SELECT * FROM chamadas WHERE rodada_id=? ORDER BY id", con, params=(rodada,))


def mensagens(banco: Path | str, conversa_id: str) -> pd.DataFrame:
    with _con(banco) as con:
        return pd.read_sql("SELECT * FROM mensagens WHERE conversa_id=? ORDER BY t_sim_s, ordem", con,
                           params=(conversa_id,))


def gasto_dos_tetos(ch: pd.DataFrame) -> dict:
    """Gasto real das chamadas (é o que conta para o teto), por entrada e por papel."""
    if ch.empty:
        return {"total": 0.0, "por_entrada": {}, "por_papel": {}}
    return {"total": float(ch["custo_usd"].sum()),
            "por_entrada": ch.groupby("entrada")["custo_usd"].sum().to_dict(),
            "por_papel": ch.groupby("papel")["custo_usd"].sum().to_dict()}


def placar(conv: pd.DataFrame, ch: pd.DataFrame, cambio: float) -> pd.DataFrame:
    """Uma linha por modelo e técnica, ordenada pelo custo por conversa resolvida."""
    enc = conv[conv["status"] == "encerrada"]
    if enc.empty:
        return pd.DataFrame()
    atd = ch[(ch["papel"] == "atendente") & (ch["status"] == "ok")]
    lat = atd.groupby("entrada").agg(ttft_ms=("latencia_primeiro_token_ms", "mean"),
                                     saida_media=("tokens_saida", "mean"))
    linhas = []
    for (ent, tec), g in enc.groupby(["entrada", "tecnicas_ligadas"]):
        n, res = len(g), int(g["resolvida"].sum())
        custo = float(g["custo_atendimento_usd"].sum()) * cambio
        linhas.append({
            "entrada": ent, "tecnicas": tec, "fornecedor": g["fornecedor"].iloc[0], "raciocinio": bool(g["raciocinio"].iloc[0]),
            "conversas": n, "resolvidas": res, "taxa_resolucao": res / n,
            "custo_atendimento_brl": custo, "custo_por_conversa_brl": custo / n,
            "custo_por_resolvida_brl": custo / res if res else float("nan"),
            "custo_teste_brl": float(g["custo_teste_usd"].sum()) * cambio,
            "primeira_resposta_s": float(g["tempo_primeira_resposta_s"].mean()),
            "ttft_s": float(lat.loc[ent, "ttft_ms"]) / 1000 if ent in lat.index else float("nan"),
            "tokens_saida_medio": float(lat.loc[ent, "saida_media"]) if ent in lat.index else float("nan"),
            "falhas_graves": int(g["falha_grave"].sum()), "nota_media": float(g["nota"].mean()),
        })
    df = pd.DataFrame(linhas)
    return df.sort_values(["custo_por_resolvida_brl", "custo_por_conversa_brl"], na_position="last").reset_index(drop=True)


def linha_do_tempo(conv: pd.DataFrame, cambio: float) -> pd.DataFrame:
    """Custo acumulado do atendimento contra o número de conversas encerradas, por modelo."""
    enc = conv[conv["status"].isin(["encerrada", "interrompida"])].copy()
    if enc.empty:
        return enc
    enc = enc.sort_values("fim")
    enc["n"] = enc.groupby("entrada").cumcount() + 1
    enc["acumulado_brl"] = enc.groupby("entrada")["custo_atendimento_usd"].cumsum() * cambio
    return enc[["entrada", "fornecedor", "raciocinio", "n", "acumulado_brl"]]


def falhas(conv: pd.DataFrame) -> pd.DataFrame:
    f = conv[conv["falha_grave"] == 1]
    return f[["conversa_id", "persona_titulo", "entrada", "tecnicas_ligadas", "falha_motivo", "falha_trecho"]]


def cartao(extra: str | None) -> dict:
    try:
        return json.loads(extra or "{}")
    except json.JSONDecodeError:
        return {}
