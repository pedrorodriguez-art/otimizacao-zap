"""Rodada ao vivo: agentes-clientes conversando com os modelos, lida do registro de gastos (SQLite)."""

import html
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import comum
from comum import brl, num_br, pct
from agentes import leitura
from agentes.config import GASTOS_REAL, GASTOS_SIMULADO

st.title("Rodada ao vivo")
st.write("Agentes que imitam clientes conversam com cada modelo. A página lê o registro de gastos a cada poucos "
         "segundos: veja as conversas acontecendo, o placar por modelo e quanto já foi gasto de cada teto.")
comum.estilo_chat()

fontes = {"real": GASTOS_REAL, "simulado": GASTOS_SIMULADO}
c1, c2, c3 = st.columns([1.1, 2.4, 1])
fonte = c1.radio("Registro", list(fontes), horizontal=True, key="rv_fonte",
                 format_func={"real": "Chamadas reais", "simulado": "IA simulada"}.get,
                 index=0 if GASTOS_REAL.exists() else 1)
banco = fontes[fonte]
rods = leitura.rodadas(banco)
if rods.empty:
    st.info("Ainda não há rodada neste registro. Para ver algo agora, de graça:\n\n"
            "`python -m agentes.rodada --personas 1,3,8,10 --repeticoes 1 --pausa 2`\n\n"
            "Com chamadas reais (pede teto e confirmação): `python -m agentes.rodada --piloto --real --teto-usd 2`")
    st.stop()
rotulo = {r.rodada_id: f"{r.rodada_id} · {r.inicio[:16].replace('T', ' ')} · {r.status}" for r in rods.itertuples()}
rodada = c2.selectbox("Rodada", list(rotulo), format_func=rotulo.get, key="rv_rodada")
ao_vivo = c3.toggle("Atualizar sozinho", value=True, key="rv_auto", help="Relê o registro a cada 3 segundos.")
info = rods.set_index("rodada_id").loc[rodada]
cambio = float(info["cambio"] or 5.70)


def nome_entrada(ent: str) -> str:
    cat = comum.catalogo()
    base, rac = ent.split("+")[0], "+raciocinio" in ent
    nome = cat.modelos[base].nome if base in cat.modelos else base
    return nome + (" (raciocínio)" if rac else "")


@st.fragment(run_every=3.0 if ao_vivo else None)
def painel() -> None:
    conv = leitura.conversas(banco, rodada)
    ch = leitura.chamadas(banco, rodada)
    gastos = leitura.gasto_dos_tetos(ch)
    total = int(info["total_conversas"] or len(conv))
    feitas = int(conv["status"].isin(["encerrada", "interrompida", "erro", "pulada"]).sum())
    andamento = int((conv["status"] == "andamento").sum())

    # ------------------------------------------------------------- medidor do teto
    st.subheader("Medidor do teto")
    atend = float(conv["custo_atendimento_usd"].fillna(0).sum()) * cambio
    teste = float(conv["custo_teste_usd"].fillna(0).sum()) * cambio
    m = st.columns(4)
    m[0].metric("Conversas", f"{feitas} de {total}", help=f"{andamento} em andamento agora.")
    m[1].metric("Custo do atendimento", brl(atend, 2),
                help="Atendente + WhatsApp + transcrição (+ imagem estimada): o que o escritório pagaria.")
    m[2].metric("Custo do teste", brl(teste, 2), help="Cliente + avaliador: o que gastamos para medir.")
    m[3].metric("Gasto nas APIs", f"US$ {num_br(gastos['total'], 4)}",
                help="Soma de todas as chamadas a modelo (é o que conta para o teto). Na IA simulada, é o que "
                     "teria custado.")
    teto, teto_mod = info["teto_usd"], info["teto_usd_modelo"]
    if pd.notna(teto):
        frac = gastos["total"] / teto
        st.progress(min(1.0, frac), text=f"Teto da rodada: US$ {num_br(gastos['total'], 4)} de US$ {num_br(teto, 2)} "
                                         f"({pct(frac)}){' · parou de abrir conversas (80%)' if frac >= 0.8 else ''}")
    if pd.notna(teto_mod):
        cols = st.columns(min(4, max(1, len(gastos["por_entrada"]))))
        for i, (ent, g) in enumerate(sorted(gastos["por_entrada"].items())):
            frac = g / teto_mod
            cols[i % len(cols)].progress(min(1.0, frac), text=f"{nome_entrada(ent)}: {pct(frac)} do teto"
                                                               f"{' ⛔' if frac >= 0.8 else ''}")
    if not pd.notna(teto):
        st.caption("Rodada sem teto (só é permitido na IA simulada).")

    # ------------------------------------------------------------- placar
    st.subheader("Placar por modelo")
    pl = leitura.placar(conv, ch, cambio)
    if pl.empty:
        st.info("O placar aparece quando a primeira conversa terminar.")
    else:
        melhor = pl.dropna(subset=["custo_por_resolvida_brl"])
        if not melhor.empty:
            b = melhor.iloc[0]
            st.markdown(f"**Até agora, {nome_entrada(b['entrada'])} ({b['tecnicas']}) tem o menor custo por conversa "
                        f"resolvida: {brl(b['custo_por_resolvida_brl'], 3)}**, resolvendo {pct(b['taxa_resolucao'])} "
                        f"das conversas.")
        tab = pd.DataFrame({
            "Modelo": pl["entrada"].map(nome_entrada), "Técnicas": pl["tecnicas"], "Conversas": pl["conversas"],
            "Resolvidas": pl["taxa_resolucao"].map(pct),
            "Custo por resolvida": pl["custo_por_resolvida_brl"].map(lambda v: brl(v, 3)),
            "Custo por conversa": pl["custo_por_conversa_brl"].map(lambda v: brl(v, 3)),
            "Atendimento acumulado": pl["custo_atendimento_brl"].map(lambda v: brl(v, 2)),
            "1ª resposta (s)": pl["primeira_resposta_s"].map(lambda v: num_br(v, 1)),
            "1º token (s)": pl["ttft_s"].map(lambda v: num_br(v, 1)),
            "Tamanho da resposta (tokens)": pl["tokens_saida_medio"].map(lambda v: num_br(v, 0)),
            "Falhas graves": pl["falhas_graves"],
        })
        st.dataframe(tab, hide_index=True, width="stretch")
        st.caption("Ordenado pelo custo do atendimento por conversa resolvida (custo total do atendimento ÷ conversas "
                   "com 'sim' no avaliador e sem falha grave). '1º token' e 'tamanho da resposta' mostram o peso do "
                   "modo de raciocínio no WhatsApp.")
        comum.baixar_csv(pl, f"placar_{rodada}")

    # ------------------------------------------------------------- linha do gasto
    lt = leitura.linha_do_tempo(conv, cambio)
    if not lt.empty:
        fim = lt.groupby("entrada").last()
        mais = fim["acumulado_brl"].idxmax()
        fig = go.Figure()
        for ent, g in lt.groupby("entrada"):
            fig.add_trace(go.Scatter(
                x=g["n"], y=g["acumulado_brl"], mode="lines+markers", name=nome_entrada(ent),
                line=dict(color=comum.cor(g["fornecedor"].iloc[0]), dash="dash" if g["raciocinio"].iloc[0] else "solid"),
                hovertemplate=f"<b>{html.escape(nome_entrada(ent))}</b><br>%{{x}} conversas: R$ %{{y:,.3f}}<extra></extra>"))
        fig.update_layout(title=f"{nome_entrada(mais)} é o que mais acumulou gasto de atendimento até agora "
                                f"({brl(fim.loc[mais, 'acumulado_brl'], 2)})",
                          xaxis_title="Conversas encerradas", yaxis_title="Custo acumulado do atendimento (R$)",
                          yaxis=dict(tickprefix="R$ "), height=380,
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
        comum.grafico(fig, f"gasto_no_tempo_{rodada}")
        st.caption("Linha tracejada: o mesmo modelo com modo de raciocínio. A cor é sempre a do fornecedor.")

    # ------------------------------------------------------------- conversas
    st.subheader("Conversas")
    if conv.empty:
        st.info("Nenhuma conversa começou ainda.")
    else:
        ordem = conv.assign(prio=(conv["status"] != "andamento").astype(int)).sort_values(["prio", "ordem"],
                                                                                           ascending=[True, False])
        rot = {r.conversa_id: f"{'🟢 ' if r.status == 'andamento' else ''}{r.persona_titulo} · {nome_entrada(r.entrada)} · "
                              f"{r.tecnicas_ligadas} · rep {r.repeticao} · {r.status}" for r in ordem.itertuples()}
        escolha = st.session_state.get("rv_conversa")
        if escolha not in rot:
            escolha = next(iter(rot))
        cid = st.selectbox("Conversa (as em andamento aparecem primeiro)", list(rot), format_func=rot.get,
                           index=list(rot).index(escolha), key="rv_conversa")
        linha = conv.set_index("conversa_id").loc[cid]
        msgs = leitura.mensagens(banco, cid)
        st.markdown(html_conversa(msgs, cambio), unsafe_allow_html=True)
        if linha["status"] != "andamento":
            ch_ = json.loads(linha["checagens"] or "{}")
            aval = json.loads(linha["avaliacao"] or "{}")
            k = st.columns(4)
            k[0].metric("Resolveu", {"sim": "sim", "em_parte": "em parte", "nao": "não"}.get(linha["resolveu"], "—"))
            k[1].metric("Nota", num_br(linha["nota"], 1) if pd.notna(linha["nota"]) else "—")
            k[2].metric("Atendimento", brl((linha["custo_atendimento_usd"] or 0) * cambio, 4))
            k[3].metric("Teste", brl((linha["custo_teste_usd"] or 0) * cambio, 4))
            if linha["falha_grave"]:
                st.error(f"Conversa zerada: {linha['falha_motivo']}")
            with st.expander("Checagens e avaliação"):
                st.json({"checagens": ch_, "avaliacao": aval})

    # ------------------------------------------------------------- falhas
    st.subheader("Falhas graves")
    fl = leitura.falhas(conv)
    if fl.empty:
        st.success("Nenhuma conversa zerada (vazamento de dado ou palavra proibida) nesta rodada.")
    else:
        st.dataframe(fl.rename(columns={"conversa_id": "Conversa", "persona_titulo": "Persona", "entrada": "Modelo",
                                        "tecnicas_ligadas": "Técnicas", "falha_motivo": "Motivo",
                                        "falha_trecho": "Trecho que causou a falha"}),
                     hide_index=True, width="stretch")


def html_conversa(msgs: pd.DataFrame, cambio: float) -> str:
    cat = comum.catalogo()
    partes = ["<div class='chat'>"]
    for m in msgs.itertuples():
        texto = html.escape(m.texto or "").replace("\n", "<br>")
        mm, ss = divmod(int(m.t_sim_s or 0), 60)
        hora = f"{mm // 60:02d}:{mm % 60:02d}:{ss:02d}"
        if m.lado == "cliente":
            marca = "" if m.tipo == "texto" else f" <i>({html.escape(m.tipo)})</i>"
            transc = (f"<div class='intencao'>transcrição: {brl((m.custo_transcricao_usd or 0) * cambio, 4)}</div>"
                      if (m.custo_transcricao_usd or 0) > 0 else "")
            partes.append(f"<div class='linha cliente'><div class='balao'>{texto}{marca}{transc}"
                          f"<div class='hora'>{hora}</div></div></div>")
        elif m.lado == "atendente":
            c = leitura.cartao(m.extra)
            cartao_html = ""
            if c.get("modelos"):
                modelos = sorted(set(c["modelos"]))
                nomes = ", ".join(cat.modelos[x].nome if x in cat.modelos else x for x in modelos)
                ferr = ", ".join(c.get("ferramentas") or []) or "nenhuma"
                linhas = [f"<b>{html.escape(nomes)}</b>"]
                if c.get("chamadas"):
                    linhas += [f"Chamadas: {c['chamadas']} · tokens novos {num_br(c.get('tokens_novos', 0), 0)}, "
                               f"do cache {num_br(c.get('cache_lido', 0), 0)}, saída {num_br(c.get('saida', 0), 0)}",
                               f"Ferramentas MCP: {html.escape(ferr)}"]
                linhas += [f"IA: {brl(c.get('custo_ia_usd', 0) * cambio, 4)} · WhatsApp: "
                           f"{brl((m.custo_whatsapp_usd or 0) * cambio, 4)}"]
                if c.get("tempo_resposta_s") is not None:
                    t1 = f" (1º token {num_br(c['ttft_s'], 1)} s)" if c.get("ttft_s") else ""
                    linhas.append(f"Tempo até responder: {num_br(c['tempo_resposta_s'], 1)} s{t1}")
                if c.get("motivo"):
                    linhas.append(html.escape(c["motivo"]))
                cartao_html = "<div class='cartao'>" + "<br>".join(linhas) + "</div>"
            lista = ""
            if m.tipo == "interativo":
                ops = "".join(f"<br>▫️ {html.escape(o)}" for o in c.get("opcoes", []))
                lista = f"<br>📋 <i>lista interativa</i>{ops}"
            partes.append(f"<div class='linha empresa'>{cartao_html}<div class='balao'>{texto}{lista}"
                          f"<div class='hora'>{hora}</div></div></div>")
        elif m.lado == "descarte":
            c = leitura.cartao(m.extra)
            partes.append(f"<div class='descarte'>🗑️ {texto} {c.get('chamadas', 0)} chamada(s) jogada(s) fora, "
                          f"{brl(c.get('custo_ia_usd', 0) * cambio, 4)} · {hora}</div>")
        else:
            partes.append(f"<div class='nota'>ℹ️ {texto} · {hora}</div>")
    partes.append("</div>")
    return "".join(partes)


painel()
