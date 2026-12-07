"""Tabelas, gráficos (matplotlib) e ``relatorio.md`` a partir dos experimentos."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
matplotlib.rcParams["text.parse_math"] = False  # "R$" não é fórmula
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from .config import TECNICAS, Catalogo, Config  # noqa: E402

CINZA = "#9AA0A6"
AZUL = "#2F6FDB"


# ------------------------------------------------------------------ formatação brasileira
def num_br(x: float, casas: int = 2) -> str:
    if x is None or pd.isna(x):
        return "—"
    s = f"{x:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def brl(x: float, casas: int = 2) -> str:
    return "—" if x is None or pd.isna(x) else f"R$ {num_br(x, casas)}"


def pct(x: float, casas: int = 0) -> str:
    return "—" if x is None or pd.isna(x) else f"{num_br(100 * x, casas)}%"


def tabela_md(df: pd.DataFrame) -> str:
    cab = "| " + " | ".join(map(str, df.columns)) + " |"
    sep = "|" + "|".join("---" for _ in df.columns) + "|"
    linhas = ["| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)]
    return "\n".join([cab, sep, *linhas])


# ------------------------------------------------------------------ gráficos
def _salvar(fig, caminho: Path) -> None:
    fig.tight_layout()
    fig.savefig(caminho, dpi=130)
    plt.close(fig)


def grafico_barras_casos(resumo: pd.DataFrame, caminho: Path) -> None:
    ing = resumo.query("experimento == '1_ingenua'").iloc[0]
    tod = resumo.query("experimento == '3_todas'").iloc[0]
    casos = [("melhor", "Melhor caso\n(cliente simples)"), ("medio", "Caso médio\n(prospect)"),
             ("pior", "Pior caso\n(cliente ansioso)")]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    x = range(len(casos))
    v1 = [ing[f"{c}_custo_total_brl"] for c, _ in casos]
    v2 = [tod[f"{c}_custo_total_brl"] for c, _ in casos]
    ax.bar([i - 0.2 for i in x], v1, 0.4, color=CINZA, label="Versão ingênua")
    ax.bar([i + 0.2 for i in x], v2, 0.4, color=AZUL, label="Com as seis técnicas")
    for i, (a, b) in enumerate(zip(v1, v2)):
        ax.text(i - 0.2, a, brl(a), ha="center", va="bottom", fontsize=8)
        ax.text(i + 0.2, b, brl(b), ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x), [n for _, n in casos])
    ax.set_ylabel("Custo por conversa (R$)")
    ax.set_title(f"Com as técnicas, o pior caso cai de {brl(v1[2])} para {brl(v2[2])} (Claude)")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    _salvar(fig, caminho)


def grafico_cascata(resumo: pd.DataFrame, caso: str, caminho: Path) -> None:
    col = f"{caso}_custo_total_brl"
    ing = resumo.query("experimento == '1_ingenua'").iloc[0][col]
    passos = [ing]
    rotulos = ["Ingênua"]
    for t in TECNICAS:
        v = resumo.query("experimento == 'cascata' and configuracao == @r", local_dict={"r": f"até {t.upper()}"})
        passos.append(v.iloc[0][col])
        rotulos.append(f"+{t.upper()}")
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.bar(0, passos[0], color=CINZA)
    ax.text(0, passos[0], brl(passos[0]), ha="center", va="bottom", fontsize=8)
    for i in range(1, len(passos)):
        delta = passos[i] - passos[i - 1]
        base = min(passos[i], passos[i - 1])
        cor = "#2E8B57" if delta <= 0 else "#C0392B"
        ax.bar(i, abs(delta), bottom=base, color=cor)
        ax.text(i, max(passos[i], passos[i - 1]), ("−" if delta <= 0 else "+") + brl(abs(delta)),
                ha="center", va="bottom", fontsize=8)
    n = len(passos)
    ax.bar(n, passos[-1], color=AZUL)
    ax.text(n, passos[-1], brl(passos[-1]), ha="center", va="bottom", fontsize=8)
    ax.set_xticks(range(n + 1), rotulos + ["Todas"])
    ax.set_ylabel("Custo por conversa (R$)")
    nome = {"melhor": "melhor caso", "medio": "caso médio", "pior": "pior caso"}[caso]
    ax.set_title(f"No {nome}, ligar H1 a H6 em sequência leva o custo de {brl(passos[0])} a {brl(passos[-1])}")
    ax.spines[["top", "right"]].set_visible(False)
    _salvar(fig, caminho)


def grafico_custo_qualidade(resumo: pd.DataFrame, cat: Catalogo, caminho: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.8))
    for _, r in resumo.iterrows():
        cor = cat.fornecedores[r["fornecedor"]].cor if r["experimento"] == "6_fornecedores" else AZUL
        if r["tecnicas"] == "ingênua":
            cor = CINZA
        ax.scatter(r["mes_custo_total_brl"], 100 * r["mes_taxa_resolucao"], s=40, color=cor, alpha=0.8,
                   edgecolor="white")
    ax.set_xscale("log")
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

    ax.xaxis.set_major_locator(FixedLocator([50, 75, 100, 200, 300, 500, 750]))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: brl(v, 0)))
    ax.set_xlabel("Custo do mês (R$, escala logarítmica)")
    ax.set_ylabel("Conversas resolvidas (%)")
    ax.set_title("Cortar custo não derrubou a taxa de resolução")
    ax.spines[["top", "right"]].set_visible(False)
    _salvar(fig, caminho)


# ------------------------------------------------------------------ relatório
def _linha_cfg(r: pd.Series) -> list[str]:
    return [
        r["configuracao"],
        brl(r["mes_custo_total_brl"]) + f" ± {num_br(r['mes_custo_total_brl_desvio'])}",
        brl(r["mes_custo_ia_brl"]),
        brl(r["mes_custo_whatsapp_brl"]),
        brl(r["melhor_custo_total_brl"]),
        brl(r["medio_custo_total_brl"]),
        brl(r["pior_custo_total_brl"]),
        num_br(r["mes_chamadas_ia"], 0),
        num_br(r["mes_chamadas_descartadas"], 0),
        pct(r["mes_taxa_resolucao"], 1),
        pct(r["mes_taxa_inadequadas"], 1),
    ]


COLUNAS_CFG = ["Configuração", "Mês (média ± desvio)", "IA no mês", "WhatsApp no mês", "Melhor caso", "Caso médio",
               "Pior caso", "Chamadas à IA", "Descartadas", "Resolução", "Inadequadas"]


def gerar_relatorio(resumo: pd.DataFrame, por_semente: pd.DataFrame, cat: Catalogo, pasta: Path,
                    sementes: list[int]) -> Path:
    from .experimentos import REFERENCIA

    pasta.mkdir(parents=True, exist_ok=True)
    claude = resumo[resumo["fornecedor"] == "claude"]
    grafico_barras_casos(claude, pasta / "custo_por_caso.png")
    grafico_cascata(claude, "pior", pasta / "cascata_pior_caso.png")
    grafico_custo_qualidade(resumo, cat, pasta / "custo_x_qualidade.png")

    ing = claude.query("experimento == '1_ingenua'").iloc[0]
    tod = claude.query("experimento == '3_todas'").iloc[0]

    def bloco(grupos: list[str]) -> str:
        df = claude[claude["experimento"].isin(grupos)]
        return tabela_md(pd.DataFrame([_linha_cfg(r) for _, r in df.iterrows()], columns=COLUNAS_CFG))

    # fornecedores
    forn = resumo[resumo["experimento"] == "6_fornecedores"]
    linhas_f = []
    for fid, f in cat.fornecedores.items():
        a = forn[(forn["fornecedor"] == fid) & (forn["tecnicas"] == "ingênua")]
        b = forn[(forn["fornecedor"] == fid) & (forn["tecnicas"] == "todas")]
        if a.empty or b.empty:
            continue
        a, b = a.iloc[0], b.iloc[0]
        ref = REFERENCIA.get(fid)
        refi = ref["ingenua"] if ref else (None,) * 4
        refo = ref["otimizada"] if ref else (None,) * 4
        cel = []
        for i, c in enumerate(("melhor", "medio", "pior")):
            cel.append(f"{num_br(a[f'{c}_custo_total_brl'])} → {num_br(b[f'{c}_custo_total_brl'])}"
                       f" <br><sub>ref. {num_br(refi[i])} → {num_br(refo[i])}</sub>")
        cel.append(f"{num_br(a['mes_custo_total_brl'], 0)} → {num_br(b['mes_custo_total_brl'], 0)}"
                   f" <br><sub>ref. {num_br(refi[3], 0)} → {num_br(refo[3], 0)}</sub>")
        linhas_f.append([f.nome, *cel, pct(a["mes_taxa_resolucao"], 1) + " → " + pct(b["mes_taxa_resolucao"], 1)])
    tab_f = tabela_md(pd.DataFrame(linhas_f, columns=["Fornecedor", "Melhor caso", "Caso médio", "Pior caso", "Mês",
                                                      "Resolução"]))

    # sensibilidade
    sens = claude[claude["experimento"].str.startswith("5_")]
    tab_s = tabela_md(pd.DataFrame([[r["experimento"].replace("5_sens_", "").replace("_", " "), r["configuracao"],
                                     brl(r["mes_custo_total_brl"]), brl(r["medio_custo_total_brl"]),
                                     brl(r["pior_custo_total_brl"]),
                                     num_br(r["mes_latencia_p50_s"], 1) + " s / " + num_br(r["mes_latencia_p95_s"], 1) + " s",
                                     pct(r["mes_taxa_resolucao"], 1)]
                                    for _, r in sens.iterrows()],
                                   columns=["Parâmetro", "Valor", "Mês", "Caso médio", "Pior caso",
                                            "Latência p50 / p95", "Resolução"]))

    # contribuição de cada técnica (ablação)
    abl = claude[claude["experimento"] == "4_ablacao"].copy()
    abl["perda"] = abl["mes_custo_total_brl"] - tod["mes_custo_total_brl"]
    maior = abl.sort_values("perda", ascending=False).iloc[0]
    sozinhas = claude[claude["experimento"] == "2_sozinha"].sort_values("mes_custo_total_brl")
    melhor_sozinha = sozinhas.iloc[0]
    forn_tod = forn[forn["tecnicas"] == "todas"]
    faixa = (forn_tod["mes_custo_total_brl"].min(), forn_tod["mes_custo_total_brl"].max())
    piso_wa = tod["mes_custo_whatsapp_brl"] + tod["mes_custo_transcricao_brl"]
    ref_c = REFERENCIA["claude"]

    md = f"""# Relatório do simulador de atendimento com IA no WhatsApp

Simulação com dados fictícios. Preços de dezembro de 2026; latência e qualidade são hipóteses até o teste
com conversas reais. Cada configuração rodou com {len(sementes)} sementes ({", ".join(map(str, sementes))});
os valores são a média e o "±" é o desvio-padrão entre sementes. Câmbio padrão: US$ 1 = R$ 5,70.
Custos por caso vêm de uma conversa isolada (cache frio, sem franquia do WhatsApp); o mês tem
{Config().cenario.conversas_mes} conversas e {Config().cenario.avisos_mes} avisos de andamento, com a franquia de 1.000 mensagens aplicada.

## 1. Versão ingênua contra todas as técnicas (Claude)

{bloco(["1_ingenua", "3_todas"])}

Calibração da versão ingênua: melhor caso {brl(ing["melhor_custo_total_brl"])} (referência {brl(ref_c["ingenua"][0])}),
caso médio {brl(ing["medio_custo_total_brl"])} ({brl(ref_c["ingenua"][1])}), pior caso {brl(ing["pior_custo_total_brl"])}
({brl(ref_c["ingenua"][2])}) e mês {brl(ing["mes_custo_total_brl"], 0)} ({brl(ref_c["ingenua"][3], 0)}).

![Custo por tipo de conversa](custo_por_caso.png)

## 2. Cada técnica sozinha

{bloco(["1_ingenua", "2_sozinha"])}

## 3. Ablação: todas menos uma

{bloco(["3_todas", "4_ablacao"])}

![Cascata do pior caso](cascata_pior_caso.png)

## 4. Sensibilidade (todas as técnicas ligadas)

{tab_s}

## 5. Fornecedores (R$ por conversa e no mês: ingênua → todas as técnicas)

Embaixo de cada valor, a estimativa feita à mão ("ref.").

{tab_f}

![Custo contra qualidade](custo_x_qualidade.png)

## 6. Conclusões

- Com as seis técnicas, o mês no Claude cai de {brl(ing["mes_custo_total_brl"], 0)} para
  {brl(tod["mes_custo_total_brl"], 0)} ({pct(1 - tod["mes_custo_total_brl"] / ing["mes_custo_total_brl"])} a menos),
  e a taxa de resolução vai de {pct(ing["mes_taxa_resolucao"], 1)} para {pct(tod["mes_taxa_resolucao"], 1)}.
  Nenhuma tentativa de manipulação teve sucesso em nenhuma configuração
  ({int(resumo["mes_manipulacoes_bem_sucedidas"].sum())} casos).
- Sozinha, a técnica que mais economiza é {melhor_sozinha["configuracao"].replace("só ", "")}
  (mês de {brl(melhor_sozinha["mes_custo_total_brl"], 0)}). Dentro do conjunto, a que mais faz falta é
  {maior["configuracao"].replace("todas menos ", "")}: sem ela o mês sobe {brl(maior["perda"], 0)}.
- Com as técnicas, os fornecedores ficam entre {brl(faixa[0], 0)} e {brl(faixa[1], 0)} por mês, porque o
  WhatsApp e a transcrição (cerca de {brl(piso_wa, 0)} no mês) passam a ser a maior parte da conta.
- Diferenças em relação à estimativa à mão: a versão ingênua fica perto da referência (todas dentro de 15%).
  Na versão otimizada, o caso médio sai mais caro que os {brl(ref_c["otimizada"][1])} da estimativa porque o
  prospect manda "Olá" e só depois grava um áudio de 1 minuto: a espera de 15 s do H1 não segura o
  cumprimento, que vira uma resposta (e um balão) a mais; além disso, a confirmação final também recebe um
  balão. No pior caso, as mensagens que chegam enquanto a IA responde geram chamadas descartadas
  ({num_br(tod["pior_chamadas_descartadas"], 1)} por conversa em média), que a estimativa à mão não contava.
"""
    caminho = pasta / "relatorio.md"
    caminho.write_text(md, encoding="utf-8")
    return caminho
