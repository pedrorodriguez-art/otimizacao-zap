import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import comum
from comum import CINZA, NOMES_CASOS, NOMES_TECNICAS, TECNICAS, Tecnicas, brl, pct
from simulador.config import EXPLICACAO_TECNICAS

aj = comum.ajustes()
forn = aj.destaque
caso = aj.caso
st.title("O que cada técnica economiza")
st.write(f"Fornecedor: **{comum.nome(forn)}** · {NOMES_CASOS[caso].lower()} (mude na barra lateral). "
         "Aqui as técnicas são ligadas uma a uma, na ordem H1 a H6, a partir da versão ingênua — "
         "independentemente das chaves da barra lateral.")

with st.expander("O que é cada técnica"):
    for t in TECNICAS:
        st.markdown(f"**{NOMES_TECNICAS[t]}** — {EXPLICACAO_TECNICAS[t]}")

col = f"{caso}_custo_total_brl"
tecs = [Tecnicas.nenhuma()] + [Tecnicas.ate(t) for t in TECNICAS] + [Tecnicas.todas_menos(t) for t in TECNICAS]
res = comum.medir_lote([aj.config(forn, t) for t in tecs], aj.sementes, texto="Simulando as combinações de técnicas…")
passos = [("Ingênua", res[0])] + [(f"+{t.upper()}", res[1 + i]) for i, t in enumerate(TECNICAS)]
todas = passos[-1][1]
ablacao = [(t, res[1 + len(TECNICAS) + i]) for i, t in enumerate(TECNICAS)]

valores = [p[1][col] for p in passos]
rotulos = [p[0] for p in passos] + ["Todas"]
maior = min(range(1, len(valores)), key=lambda i: valores[i] - valores[i - 1])
bases, alturas, cores, textos, dicas = [0.0], [valores[0]], [CINZA], [brl(valores[0], 3)], ["Versão ingênua"]
for i in range(1, len(valores)):
    d = valores[i] - valores[i - 1]
    bases.append(min(valores[i], valores[i - 1]))
    alturas.append(max(abs(d), max(valores) * 0.002))
    cores.append("#2E8B57" if d <= 0 else "#C0392B")
    textos.append("sem mudança" if abs(d) < 0.0005 else ("−" if d < 0 else "+") + brl(abs(d), 3))
    dicas.append(f"{NOMES_TECNICAS[TECNICAS[i - 1]]}<br>De {brl(valores[i - 1], 4)} para {brl(valores[i], 4)}")
bases.append(0.0)
alturas.append(valores[-1])
cores.append(comum.cor(forn))
textos.append(brl(valores[-1], 3))
dicas.append("Com todas as técnicas")

fig = go.Figure(go.Bar(
    x=rotulos, y=alturas, base=bases, marker_color=cores, text=textos, textposition="outside",
    cliponaxis=False, customdata=dicas, hovertemplate="%{customdata}<extra></extra>",
))
fig.update_layout(
    title=(f"No {NOMES_CASOS[caso].lower()}, o custo cai de {brl(valores[0])} para {brl(valores[-1])}; "
           f"o maior corte vem do {rotulos[maior][1:]}"),
    yaxis_title="Custo por conversa (R$)", xaxis_title="Técnicas ligadas em sequência", height=440,
    showlegend=False, yaxis=dict(range=[0, max(valores) * 1.18]),
)
comum.grafico(fig, f"cascata_{caso}_{forn}")
st.caption("A barra cinza é a versão ingênua; cada barra verde mostra quanto a técnica seguinte tira do custo "
           "(vermelha, se aumentasse); a última, na cor do fornecedor, é o custo com todas ligadas.")

# ------------------------------------------------------------------ ablação
st.subheader("Ablação: todas as técnicas menos uma")
st.write("Mostra quanto cada técnica contribui **dentro do conjunto**: se o custo sobe muito quando ela sai, "
         "ela é importante mesmo com as outras ligadas.")
linhas = [{"Configuração": "Todas ligadas", "Mês (R$)": todas["mes_custo_total_brl"], "Sobe (R$/mês)": 0.0,
           "Melhor caso (R$)": todas["melhor_custo_total_brl"], "Caso médio (R$)": todas["medio_custo_total_brl"],
           "Pior caso (R$)": todas["pior_custo_total_brl"], "Resolução": todas["mes_taxa_resolucao"],
           "Latência p95 (s)": todas["mes_latencia_p95_s"]}]
for t, m in ablacao:
    linhas.append({"Configuração": f"Sem {NOMES_TECNICAS[t]}", "Mês (R$)": m["mes_custo_total_brl"],
                   "Sobe (R$/mês)": m["mes_custo_total_brl"] - todas["mes_custo_total_brl"],
                   "Melhor caso (R$)": m["melhor_custo_total_brl"], "Caso médio (R$)": m["medio_custo_total_brl"],
                   "Pior caso (R$)": m["pior_custo_total_brl"], "Resolução": m["mes_taxa_resolucao"],
                   "Latência p95 (s)": m["mes_latencia_p95_s"]})
tab = pd.DataFrame(linhas)
fmt = {c: brl for c in tab.columns if "R$" in c}
fmt["Resolução"] = lambda v: pct(v, 1)
fmt["Latência p95 (s)"] = lambda v: comum.num_br(v, 1)
st.dataframe(comum.tabela_formatada(tab, fmt), hide_index=True, width="stretch")
comum.baixar_csv(tab, f"ablacao_{forn}")
st.caption("**Latência p95**: 95% das conversas recebem a primeira resposta em até esse tempo. Agrupar "
           "mensagens (H1) economiza, mas faz o cliente esperar alguns segundos a mais.")
