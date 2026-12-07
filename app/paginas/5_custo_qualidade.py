import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import comum
from comum import TECNICAS, Tecnicas, brl, pct

aj = comum.ajustes()
st.title("Custo × qualidade")
st.write("Cada bolha é uma combinação de fornecedor e técnicas, simulada no mês inteiro. Quanto mais à "
         "**esquerda**, mais barato; quanto mais **alto**, mais conversas resolvidas. As bolhas com contorno "
         "preto são as que **ninguém supera nos dois eixos ao mesmo tempo** (não existe outra mais barata e "
         "que resolva mais).")

incluir_sozinhas = st.toggle("Incluir cada técnica sozinha (mais bolhas, mais lento)", value=False)
combos = {"ingênua": Tecnicas.nenhuma(), "todas": Tecnicas.todas()}
if aj.tecnicas not in combos.values():
    combos["barra lateral (" + aj.tecnicas.rotulo() + ")"] = aj.tecnicas
if incluir_sozinhas:
    for t in TECNICAS:
        combos[f"só {t.upper()}"] = Tecnicas.so(t)

pares = [(f, rot, tec) for f in aj.fornecedores for rot, tec in combos.items()]
res = comum.medir_lote([aj.config(f, tec) for f, _, tec in pares], aj.sementes, casos=(),
                       texto="Simulando as combinações…")
linhas = []
for (f, rot, _), m in zip(pares, res):
    linhas.append({"fornecedor": f, "Fornecedor": comum.nome(f), "Técnicas": rot,
                   "Custo do mês (R$)": m["mes_custo_total_brl"], "Resolução": m["mes_taxa_resolucao"],
                   "Respostas inadequadas": m["mes_taxa_inadequadas"],
                   "Latência p95 (s)": m["mes_latencia_p95_s"]})
df = pd.DataFrame(linhas)

# fronteira: ninguém é mais barato E resolve mais (ou igual nos dois, com pelo menos um estritamente melhor)
def dominada(i: int) -> bool:
    a = df.loc[i]
    outros = df.drop(index=i)
    return bool(((outros["Custo do mês (R$)"] <= a["Custo do mês (R$)"]) & (outros["Resolução"] >= a["Resolução"])
                 & ((outros["Custo do mês (R$)"] < a["Custo do mês (R$)"]) | (outros["Resolução"] > a["Resolução"])))
                .any())


df["Fronteira"] = [not dominada(i) for i in df.index]
fronteira = df[df["Fronteira"]].sort_values("Custo do mês (R$)")

fig = go.Figure()
simbolos = {"ingênua": "circle-open", "todas": "circle"}
for f in aj.fornecedores:
    sub = df[df["fornecedor"] == f]
    fig.add_trace(go.Scatter(
        x=sub["Custo do mês (R$)"], y=100 * sub["Resolução"], mode="markers", name=comum.nome(f),
        marker=dict(size=[22 if fr else 15 for fr in sub["Fronteira"]],
                    color=[comum.CINZA if t == "ingênua" else comum.cor(f) for t in sub["Técnicas"]],
                    line=dict(color=["black" if fr else "white" for fr in sub["Fronteira"]],
                              width=[2.5 if fr else 1 for fr in sub["Fronteira"]]),
                    opacity=0.9),
        customdata=sub[["Técnicas", "Respostas inadequadas"]].assign(
            ri=lambda d: (100 * d["Respostas inadequadas"]).round(1)).values[:, [0, 2]],
        hovertemplate=("<b>" + comum.nome(f) + "</b> · %{customdata[0]}<br>Custo do mês: R$ %{x:,.2f}"
                       "<br>Resolução: %{y:.1f}%<br>Respostas inadequadas: %{customdata[1]}%<extra></extra>"),
    ))
fig.add_trace(go.Scatter(x=fronteira["Custo do mês (R$)"], y=100 * fronteira["Resolução"], mode="lines",
                         line=dict(color="rgba(128,128,128,0.6)", dash="dot"), name="Fronteira", hoverinfo="skip"))
barata = fronteira.iloc[0]
fig.update_layout(
    title=(f"A opção mais barata que ninguém supera é {barata['Fornecedor']} ({barata['Técnicas']}): "
           f"{brl(barata['Custo do mês (R$)'], 0)} por mês e {pct(barata['Resolução'], 1)} resolvidas"),
    xaxis_title="Custo do mês (R$, escala logarítmica)", yaxis_title="Conversas resolvidas (%)", xaxis=dict(type="log", tickvals=[20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000], tickprefix="R$ "),
    height=520, legend=dict(orientation="h", yanchor="top", y=-0.18),
)
comum.grafico(fig, "custo_x_qualidade")
st.caption("Bolha cinza = versão ingênua; colorida = com técnicas. Com a qualidade dos modelos ainda como "
           "hipótese (todos os pequenos iguais e todos os grandes iguais), as diferenças de resolução vêm "
           "principalmente das técnicas, não do fornecedor.")

mostrar = df.sort_values(["Fronteira", "Custo do mês (R$)"], ascending=[False, True]).drop(columns="fornecedor")
mostrar["Fronteira"] = mostrar["Fronteira"].map({True: "✅ sim", False: "—"})
st.dataframe(comum.tabela_formatada(mostrar, {"Custo do mês (R$)": lambda v: brl(v, 2),
                                              "Resolução": lambda v: pct(v, 1),
                                              "Respostas inadequadas": lambda v: pct(v, 1),
                                              "Latência p95 (s)": lambda v: comum.num_br(v, 1)}),
             hide_index=True, width="stretch")
comum.baixar_csv(mostrar, "custo_x_qualidade")
