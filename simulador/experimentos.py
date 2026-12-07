"""Roda todos os experimentos e salva os resultados em ``resultados/``.

Uso: ``python -m simulador.experimentos --seed 42``
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd

from .casos import CASOS
from .config import TECNICAS, Catalogo, Config, Tecnicas
from .orquestrador import simular_conversa, simular_mes

PASTA_RESULTADOS = Path(__file__).resolve().parent.parent / "resultados"

# Estimativa feita à mão (R$ por conversa e R$ no mês): (melhor, médio, pior, mês).
# Não é preço: é o número que a calibração da versão ingênua deve aproximar.
REFERENCIA = {
    "claude": {"ingenua": (0.52, 1.42, 9.94, 750), "otimizada": (0.08, 0.22, 0.62, 52)},
    "gpt": {"ingenua": (0.52, 1.42, 9.94, 750), "otimizada": (0.08, 0.22, 0.63, 53)},
    "gemini": {"ingenua": (0.42, 1.15, 7.73, 588), "otimizada": (0.08, 0.24, 0.62, 54)},
    "grok": {"ingenua": (0.50, 1.39, 9.82, 737), "otimizada": (0.08, 0.27, 0.86, 69)},
    "muse": {"ingenua": (0.36, 1.00, 6.57, 500), "otimizada": (0.08, 0.27, 0.72, 63)},
    "deepseek": {"ingenua": (0.24, 0.68, 3.99, 310), "otimizada": (0.08, 0.22, 0.50, 46)},
    "maritaca_s5": {"ingenua": (0.13, 0.38, 1.51, 129), "otimizada": (0.08, 0.23, 0.48, 47)},
    "maritaca_brsp": {"ingenua": (0.14, 0.40, 1.63, 137), "otimizada": (0.08, 0.23, 0.50, 48)},
}

METRICAS_CASO = [
    "custo_total_brl", "custo_ia_brl", "custo_transcricao_brl", "custo_whatsapp_brl", "chamadas_ia",
    "chamadas_descartadas", "tokens_entrada", "tokens_saida", "tokens_cache_lido", "tokens_cache_gravado", "baloes",
    "respostas", "respostas_inadequadas", "latencia_primeira_resposta_s", "duracao_s", "resolvida",
]

METRICAS_MES = [
    "custo_total_brl", "custo_ia_brl", "custo_transcricao_brl", "custo_whatsapp_brl", "custo_total_usd",
    "chamadas_ia", "chamadas_descartadas", "tokens_entrada", "tokens_saida", "tokens_cache_lido",
    "tokens_cache_gravado", "mensagens_enviadas", "mensagens_cobradas", "mensagens_gratuitas",
    "templates_dentro_janela", "templates_fora_janela", "avisos_como_mensagem_comum", "duplicatas_ignoradas",
    "latencia_p50_s", "latencia_p95_s", "duracao_media_s", "taxa_resolucao", "taxa_inadequadas",
    "manipulacoes_bem_sucedidas", "baloes_por_conversa",
]


def medir(cfg: Config, cat: Catalogo, sementes: list[int], mes: bool = True,
          casos: tuple[str, ...] = ("melhor", "medio", "pior")) -> pd.DataFrame:
    """Uma linha por semente: métricas do mês (prefixo ``mes_``) e de cada caso (``melhor_``...)."""
    linhas = []
    for s in sementes:
        c = cfg.com(seed=s)
        linha: dict = {"seed": s, "fornecedor": cfg.fornecedor, "tecnicas": cfg.tecnicas.rotulo()}
        if mes:
            r = simular_mes(c, cat).resumo
            for k in METRICAS_MES:
                linha[f"mes_{k}"] = r[k]
        for caso in casos:
            row = simular_conversa(c, cat, CASOS[caso], detalhes=False).conversas.iloc[0]
            for k in METRICAS_CASO:
                linha[f"{caso}_{k}"] = row[k]
        linhas.append(linha)
    return pd.DataFrame(linhas)


def media_e_desvio(df: pd.DataFrame, chaves: list[str]) -> pd.DataFrame:
    num = df.select_dtypes("number").columns.drop("seed", errors="ignore")
    g = df.groupby(chaves, sort=False)[list(num)]
    media = g.mean()
    desvio = g.std(ddof=0).add_suffix("_desvio")
    return pd.concat([media, desvio], axis=1).reset_index()


def lista_de_experimentos(fornecedor: str = "claude") -> list[tuple[str, str, Config]]:
    base = Config(fornecedor=fornecedor)
    exps: list[tuple[str, str, Config]] = [("1_ingenua", "ingênua", base)]
    for t in TECNICAS:
        exps.append(("2_sozinha", f"só {t.upper()}", base.com(tecnicas=Tecnicas.so(t))))
    todas = base.com(tecnicas=Tecnicas.todas())
    exps.append(("3_todas", "todas", todas))
    for t in TECNICAS:
        exps.append(("4_ablacao", f"todas menos {t.upper()}", base.com(tecnicas=Tecnicas.todas_menos(t))))
    for t in TECNICAS:
        exps.append(("cascata", f"até {t.upper()}", base.com(tecnicas=Tecnicas.ate(t))))
    for mult in (0.5, 1.0, 2.0):
        ag = todas.agrupador.__class__(multiplicador=mult)
        exps.append(("5_sens_espera_h1", f"espera H1 × {mult:g}".replace(".", ","), todas.com(agrupador=ag)))
    for prop in (0.05, 0.10, 0.20):
        resto = 1 - prop
        cen = todas.cenario.__class__(mix={"simples": resto * 2 / 3, "prospect": resto / 3, "ansioso": prop})
        exps.append(("5_sens_ansiosos", f"ansiosos {prop:.0%}", todas.com(cenario=cen)))
    exps.append(("5_sens_cache", "cache 5 min", todas))
    exps.append(("5_sens_cache", "cache 1 h (gravação 2×)", todas.com(cache_ttl_s=3600, cache_fator_gravacao=2.0)))
    for cambio in (5.00, 5.50, 6.00, 6.50):
        exps.append(("5_sens_cambio", f"câmbio R$ {cambio:.2f}".replace(".", ","), todas.com(cambio=cambio)))
    return exps


def experimentos_fornecedores(cat: Catalogo) -> list[tuple[str, str, Config]]:
    exps = []
    for f in cat.fornecedores:
        exps.append(("6_fornecedores", "ingênua", Config(fornecedor=f)))
        exps.append(("6_fornecedores", "todas", Config(fornecedor=f, tecnicas=Tecnicas.todas())))
    return exps


def rodar_tudo(seed: int = 42, n_sementes: int = 5, pasta: Path = PASTA_RESULTADOS, verbose: bool = True) -> dict:
    cat = Catalogo.carregar()
    sementes = [seed + i for i in range(n_sementes)]
    pasta.mkdir(parents=True, exist_ok=True)
    tudo = []
    exps = lista_de_experimentos() + experimentos_fornecedores(cat)
    t0 = time.time()
    for k, (grupo, rotulo, cfg) in enumerate(exps, 1):
        df = medir(cfg, cat, sementes)
        df.insert(0, "experimento", grupo)
        df.insert(1, "configuracao", rotulo)
        tudo.append(df)
        if verbose:
            print(f"[{k:2d}/{len(exps)}] {grupo:18s} {rotulo:28s} {cfg.fornecedor:14s} "
                  f"mês R$ {df['mes_custo_total_brl'].mean():8.2f}   ({time.time() - t0:5.1f}s)")
    por_semente = pd.concat(tudo, ignore_index=True)
    resumo = media_e_desvio(por_semente, ["experimento", "configuracao", "fornecedor", "tecnicas"])
    por_semente.to_csv(pasta / "experimentos_por_semente.csv", index=False, encoding="utf-8")
    resumo.to_csv(pasta / "experimentos_resumo.csv", index=False, encoding="utf-8")
    from .relatorio import gerar_relatorio

    gerar_relatorio(resumo, por_semente, cat, pasta, sementes)
    return {"resumo": resumo, "por_semente": por_semente}


def main() -> None:
    ap = argparse.ArgumentParser(description="Roda todos os experimentos do simulador.")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--sementes", type=int, default=5, help="quantas sementes por configuração")
    args = ap.parse_args()
    rodar_tudo(args.seed, args.sementes)
    print(f"Resultados em {PASTA_RESULTADOS}")


if __name__ == "__main__":
    main()
