import plotly.graph_objects as go
import streamlit as st

import comum
from comum import COR_TRANSCRICAO, COR_WHATSAPP, NOMES_CASOS, brl, num_br, pct

aj = comum.ajustes()
st.title("Custo de cada caso por fornecedor")
st.write("Uma conversa sozinha, do primeiro 'oi' ao fim, com as técnicas ligadas na barra lateral. "
         "O custo se divide em **IA** (o modelo de linguagem), **transcrição** dos áudios e **WhatsApp** "
         "(cada balão enviado é cobrado).")

caso = st.segmented_control("Caso", list(NOMES_CASOS), format_func=NOMES_CASOS.get, default=aj.caso,
                            key="caso_pagina2") or aj.caso
descr = {"melhor": "Cliente simples: 'bom dia', 'como está meu processo?', 'obrigado'.",
         "medio": "Prospect: cumprimenta, manda áudio de 1 min, pergunta o valor, passa os dados, escolhe horário e "
                  "confirma.",
         "pior": "Cliente ansioso: 25 mensagens picadas, 3 áudios de 2 min, 3 fotos, 3 processos e perguntas "
                 "repetidas."}
st.caption(descr[caso])

df = comum.comparativo(aj)
ot = df[df["versao"] == "otimizada"].copy().sort_values(f"{caso}_custo_total_brl")
ordem = list(ot["nome"])
c = caso

barato, caro = ot.iloc[0], ot.iloc[-1]
teto = caro[f"{c}_custo_total_brl"]
titulo = (f"No {NOMES_CASOS[c].lower()}, todos os fornecedores ficam abaixo de {brl(teto + 0.005)}"
          if len(ot) > 1 else f"{NOMES_CASOS[c]}: {brl(teto)} por conversa")

col_g, col_t = st.columns([1, 1])
with col_g:
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=ot["nome"], x=ot[f"{c}_custo_ia_brl"], name="IA (cor do fornecedor)", orientation="h",
        marker_color=[comum.cor(f) for f in ot["fornecedor"]],
        hovertemplate="<b>%{y}</b><br>IA: R$ %{x:,.4f}<extra></extra>"))
    fig.add_trace(go.Bar(
        y=ot["nome"], x=ot[f"{c}_custo_transcricao_brl"], name="Transcrição", orientation="h",
        marker_color=COR_TRANSCRICAO, hovertemplate="<b>%{y}</b><br>Transcrição: R$ %{x:,.4f}<extra></extra>"))
    fig.add_trace(go.Bar(
        y=ot["nome"], x=ot[f"{c}_custo_whatsapp_brl"], name="WhatsApp", orientation="h",
        marker_color=COR_WHATSAPP, hovertemplate="<b>%{y}</b><br>WhatsApp: R$ %{x:,.4f}<extra></extra>",
        text=[brl(v) for v in ot[f"{c}_custo_total_brl"]], textposition="outside", cliponaxis=False))
    fig.update_layout(
        barmode="stack", title=titulo, height=140 + 46 * len(ot),
        xaxis_title="Custo por conversa (R$)", yaxis=dict(categoryorder="array", categoryarray=ordem[::-1]),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1),
        xaxis=dict(range=[0, teto * 1.25], tickprefix="R$ "),
    )
    comum.grafico(fig, f"custo_{c}_por_fornecedor")
    st.caption("A cor da barra de IA é a cor do fornecedor; transcrição e WhatsApp aparecem em cinza claro e "
               "escuro. O valor no fim da barra é o total.")

with col_t:
    tab = ot[["nome", f"{c}_custo_total_brl", f"{c}_chamadas_ia", f"{c}_tokens_entrada", f"{c}_tokens_cache_lido",
              f"{c}_baloes", f"{c}_latencia_primeira_resposta_s", f"{c}_resolvida"]].copy()
    tab.columns = ["Fornecedor", "Custo", "Chamadas IA", "Tokens entrada", "Do cache", "Msgs cobradas",
                   "1ª resp. (s)", "Resolução"]
    st.dataframe(
        comum.tabela_formatada(tab, {
            "Custo": brl, "Chamadas IA": lambda v: num_br(v, 1), "Tokens entrada": lambda v: num_br(v, 0),
            "Do cache": lambda v: num_br(v, 0), "Msgs cobradas": lambda v: num_br(v, 1),
            "1ª resp. (s)": lambda v: num_br(v, 1), "Resolução": pct}),
        hide_index=True, width="stretch")
    comum.baixar_csv(tab, f"caso_{c}_por_fornecedor")
    st.caption(
        "**Chamadas IA**: pedidos feitos ao modelo. **Tokens** são pedaços de texto (cerca de 4 letras) — é por eles que a IA cobra. **Do cache**: tokens lidos do cache, a "
        "parte do pedido que repete a anterior e sai bem mais barata. **Msgs cobradas**: balões enviados. **1ª resp.**: segundos até o cliente "
        "receber o primeiro balão (inclui a espera do agrupamento). **Resolução**: em quantas das repetições o "
        "resultado esperado foi atingido. Valores são a média das repetições.")
