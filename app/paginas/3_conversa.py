import plotly.graph_objects as go
import streamlit as st

import comum
from comum import brl
from simulador.casos import PERSONAS

aj = comum.ajustes()
cat = comum.catalogo()
st.title("Conversa passo a passo")
st.write("Veja a conversa como no WhatsApp: cliente à esquerda, escritório à direita, com o horário simulado. "
         "Ao lado de cada resposta, um cartão mostra quem respondeu e quanto custou.")

c1, c2, c3 = st.columns([1.3, 1, 1])
persona = c1.selectbox("Persona", list(PERSONAS), format_func=PERSONAS.get, index=1)
forn_a = c2.selectbox("Fornecedor", aj.fornecedores, format_func=comum.nome,
                      index=aj.fornecedores.index(aj.destaque))
comparar = c3.toggle("Comparar com outro fornecedor", value=False)
forn_b = None
if comparar:
    outros = [f for f in aj.fornecedores if f != forn_a] or aj.fornecedores
    forn_b = c3.selectbox("Segundo fornecedor", outros, format_func=comum.nome)

comum.estilo_chat()


def desenhar(fornecedor: str) -> None:
    cfg = aj.config(fornecedor)
    log, resumo, _ = comum.conversa(cfg, persona)
    total = resumo["custo_total_brl"]
    st.subheader(comum.nome(fornecedor))
    m1, m2, m3 = st.columns(3)
    m1.metric("Custo acumulado da conversa", brl(total, 3),
              help="IA + transcrição dos áudios + WhatsApp (sem franquia).")
    m2.metric("Chamadas à IA (descartadas)", f"{resumo['chamadas_ia']} ({resumo['chamadas_descartadas']})")
    m3.metric("Balões enviados", resumo["baloes"])

    # medidor: custo acumulado ao longo da conversa
    xs, ys, acum = [], [], 0.0
    for e in log:
        if e["lado"] in ("empresa", "descarte"):
            acum += (e.get("custo_usd", 0) + e.get("custo_whatsapp_usd", 0)) * aj.cambio
            xs.append(e["horario"])
            ys.append(acum)
    if xs:
        fig = go.Figure(go.Scatter(x=xs, y=ys, mode="lines+markers", line_shape="hv",
                                   line=dict(color=comum.cor(fornecedor), width=3),
                                   hovertemplate="%{x}<br>Acumulado: R$ %{y:,.4f}<extra></extra>"))
        fig.update_layout(height=250, title=f"Custo acumulado: {brl(ys[-1], 3)} sem a transcrição",
                          xaxis_title="Horário simulado", yaxis_title="R$", showlegend=False)
        comum.grafico(fig, f"custo_acumulado_{persona}_{fornecedor}")

    st.markdown(comum.html_chat(log, aj.cambio), unsafe_allow_html=True)


if forn_b:
    a, b = st.columns(2)
    with a:
        desenhar(forn_a)
    with b:
        desenhar(forn_b)
else:
    desenhar(forn_a)

st.caption("Horários no fuso de Brasília. As técnicas usadas são as da barra lateral. "
           "Uma resposta 'descartada' acontece quando o cliente manda outra mensagem enquanto a IA ainda está "
           "escrevendo (técnica H1): a resposta é jogada fora e refeita com tudo junto.")
