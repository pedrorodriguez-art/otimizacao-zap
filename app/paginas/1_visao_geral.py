import plotly.graph_objects as go
import streamlit as st

import comum
from comum import CINZA, NOMES_CASOS, brl, pct

aj = comum.ajustes()
st.title("Visão geral")
st.write(
    "Quanto custa atender pelo WhatsApp com IA, na versão **ingênua** (sem nenhuma técnica de economia) e na "
    "versão **otimizada** (com as técnicas ligadas na barra lateral). Os custos estão em reais."
)

df = comum.comparativo(aj)
caso = aj.caso
d = df[(df["fornecedor"] == aj.destaque)].set_index("versao")
ing, oti = d.loc["ingênua"], d.loc["otimizada"]

c1, c2, c3 = st.columns(3)
c1.metric(f"{NOMES_CASOS[caso]} · {comum.nome(aj.destaque)}", brl(oti[f"{caso}_custo_total_brl"]),
          delta=comum.delta(oti[f"{caso}_custo_total_brl"] - ing[f"{caso}_custo_total_brl"]),
          delta_color="inverse", help="Custo de uma conversa desse tipo, somando IA, transcrição e WhatsApp.")
c2.metric(f"Custo do mês · {comum.nome(aj.destaque)}", brl(oti["mes_custo_total_brl"], 0),
          delta=comum.delta(oti["mes_custo_total_brl"] - ing["mes_custo_total_brl"], 0),
          delta_color="inverse",
          help=f"{aj.cenario.conversas_mes} conversas e {aj.cenario.avisos_mes} avisos de andamento no mês.")
economia = 1 - oti["mes_custo_total_brl"] / ing["mes_custo_total_brl"]
c3.metric("Economia em relação à versão ingênua", pct(economia),
          delta=f"{brl(ing['mes_custo_total_brl'] - oti['mes_custo_total_brl'], 0)} a menos por mês",
          help="Quanto o mês fica mais barato com as técnicas ligadas.")

if not aj.tecnicas.ligadas():
    st.info("Todas as técnicas estão desligadas na barra lateral: a versão otimizada é igual à ingênua.")

# ------------------------------------------------------------------ gráfico de halteres
ot = df[df["versao"] == "otimizada"].sort_values("mes_custo_total_brl")
ordem = list(ot["nome"])
piso = float((ot["mes_custo_whatsapp_brl"] + ot["mes_custo_transcricao_brl"]).mean())
mais_barato, mais_caro = ot.iloc[0], ot.iloc[-1]
if len(ot) > 1:
    titulo = (f"Otimizados, os fornecedores ficam entre {brl(mais_barato['mes_custo_total_brl'], 0)} e "
              f"{brl(mais_caro['mes_custo_total_brl'], 0)} por mês; o WhatsApp sozinho já custa {brl(piso, 0)}")
else:
    titulo = f"{mais_barato['nome']}: {brl(mais_barato['mes_custo_total_brl'], 0)} por mês com as técnicas"

fig = go.Figure()
for _, r in ot.iterrows():
    a = df[(df["fornecedor"] == r["fornecedor"]) & (df["versao"] == "ingênua")].iloc[0]
    fig.add_trace(go.Scatter(x=[r["mes_custo_total_brl"], a["mes_custo_total_brl"]], y=[r["nome"], r["nome"]],
                             mode="lines", line=dict(color="rgba(128,128,128,0.55)", width=3),
                             showlegend=False, hoverinfo="skip"))
ing_df = df[df["versao"] == "ingênua"].set_index("nome").loc[ordem].reset_index()
fig.add_trace(go.Scatter(
    x=ing_df["mes_custo_total_brl"], y=ing_df["nome"], mode="markers", name="Versão ingênua",
    marker=dict(color=CINZA, size=14, line=dict(color="white", width=1)),
    hovertemplate="<b>%{y}</b><br>Ingênua: R$ %{x:,.2f} por mês<extra></extra>"))
fig.add_trace(go.Scatter(
    x=ot["mes_custo_total_brl"], y=ot["nome"], mode="markers", name="Otimizada",
    marker=dict(color=[comum.cor(f) for f in ot["fornecedor"]], size=16, line=dict(color="white", width=1)),
    hovertemplate="<b>%{y}</b><br>Otimizada: R$ %{x:,.2f} por mês<extra></extra>"))
fig.add_vline(x=piso, line_dash="dash", line_color=comum.COR_WHATSAPP,
              annotation_text=f"Piso do WhatsApp + transcrição ({brl(piso, 0)})", annotation_position="bottom right")
fig.update_layout(
    title=titulo, height=140 + 48 * len(ot), xaxis_title="Custo do mês (R$)",
    xaxis=dict(range=[0, df["mes_custo_total_brl"].max() * 1.08], tickprefix="R$ "), yaxis=dict(categoryorder="array", categoryarray=ordem[::-1]),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
)
comum.grafico(fig, "custo_mensal_por_fornecedor")
st.caption("Cada linha liga o custo da versão ingênua (ponto cinza) ao da otimizada (ponto colorido). "
           "A linha tracejada é o piso: o que se paga de WhatsApp e transcrição mesmo com a IA quase de graça.")

# ------------------------------------------------------------------ tabela
tab = df.pivot_table(index="nome", columns="versao", values="mes_custo_total_brl").reindex(ordem).reset_index()
tab["economia"] = 1 - tab["otimizada"] / tab["ingênua"]
tab.columns = ["Fornecedor", "Ingênua (R$/mês)", "Otimizada (R$/mês)", "Economia"]
st.dataframe(comum.tabela_formatada(tab, {"Ingênua (R$/mês)": lambda v: brl(v, 0),
                                          "Otimizada (R$/mês)": lambda v: brl(v, 0), "Economia": pct}),
             hide_index=True, width="stretch")
comum.baixar_csv(tab, "custo_mensal_por_fornecedor")
