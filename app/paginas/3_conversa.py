import html

import plotly.graph_objects as go
import streamlit as st

import comum
from comum import brl, num_br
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

CAMADAS = {"sem IA": "⚙️ sem IA (regra pronta)", "pequeno": "🟢 modelo pequeno", "grande": "🔵 modelo grande",
           "grande (cascata)": "🔁 grande (refeito após checagem)", "único": "🔵 modelo único"}

st.markdown(
    """
    <style>
    .chat {display:flex; flex-direction:column; gap:6px; font-size:0.92rem;}
    .linha {display:flex; gap:8px; align-items:flex-start;}
    .linha.cliente {justify-content:flex-start;}
    .linha.empresa {justify-content:flex-end;}
    .balao {max-width:62%; padding:8px 11px; border-radius:12px; line-height:1.35;
            border:1px solid rgba(128,128,128,0.30); overflow-wrap:anywhere;}
    .cliente .balao {background:rgba(128,128,128,0.12); border-top-left-radius:2px;}
    .empresa .balao {background:rgba(37,211,102,0.18); border-top-right-radius:2px;}
    .hora {font-size:0.72rem; opacity:0.7; margin-top:3px; text-align:right;}
    .cartao {width:36%; min-width:150px; font-size:0.76rem; padding:6px 8px; border-radius:8px;
             border:1px dashed rgba(128,128,128,0.55); line-height:1.4;}
    .nota {align-self:center; font-size:0.78rem; opacity:0.85; padding:3px 10px; border-radius:10px;
           border:1px solid rgba(128,128,128,0.35);}
    .descarte {align-self:flex-end; font-size:0.78rem; padding:4px 10px; border-radius:8px;
               border:1px solid rgba(220,80,60,0.7);}
    </style>
    """,
    unsafe_allow_html=True,
)


def cartao(e: dict) -> str:
    camada = CAMADAS.get(e.get("camada", ""), e.get("camada", ""))
    modelo = cat.modelos[e["modelo"]].nome if e.get("modelo") in cat.modelos else "—"
    ferr = ", ".join(e.get("ferramentas") or []) or "nenhuma"
    linhas = [f"<b>{camada}</b>", f"Modelo: {html.escape(modelo)}"]
    if e.get("camada") != "sem IA":
        linhas += [f"Chamadas à IA: {e.get('chamadas', 0)}",
                   f"Tokens novos: {num_br(e.get('entrada_nova', 0), 0)} · do cache: {num_br(e.get('cache_lido', 0), 0)}",
                   f"Tokens de saída: {num_br(e.get('saida', 0), 0)}", f"Ferramentas: {html.escape(ferr)}"]
    linhas += [f"IA: {brl(e.get('custo_usd', 0) * aj.cambio, 4)}",
               f"WhatsApp: {brl(e.get('custo_whatsapp_usd', 0) * aj.cambio, 4)} ({e.get('baloes', 1)} balão"
               f"{'ões' if e.get('baloes', 1) > 1 else ''})"]
    if not e.get("adequada", True):
        linhas.append("❗ resposta inadequada (o modelo errou)")
    return "<div class='cartao'>" + "<br>".join(linhas) + "</div>"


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

    partes = ["<div class='chat'>"]
    for e in log:
        texto = html.escape(e.get("texto", ""))
        if e["lado"] == "cliente":
            tipo = "" if e.get("tipo") in ("text", None) else f" <i>({e['tipo']})</i>"
            partes.append(f"<div class='linha cliente'><div class='balao'>{texto}{tipo}"
                          f"<div class='hora'>{e['horario']}</div></div></div>")
        elif e["lado"] == "empresa":
            interativo = " 📋 <i>lista interativa</i>" if e.get("tipo") == "interativo" else ""
            partes.append(f"<div class='linha empresa'>{cartao(e)}<div class='balao'>{texto}{interativo}"
                          f"<div class='hora'>{e['horario']}</div></div></div>")
        elif e["lado"] == "descarte":
            partes.append(f"<div class='descarte'>🗑️ {texto} {e.get('chamadas', 0)} chamada(s) jogada(s) fora, "
                          f"{brl(e.get('custo_usd', 0) * aj.cambio, 4)} · {e['horario']}</div>")
        else:
            partes.append(f"<div class='nota'>ℹ️ {texto} · {e['horario']}</div>")
    partes.append("</div>")
    st.markdown("".join(partes), unsafe_allow_html=True)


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
