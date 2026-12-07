import copy
import shutil

import pandas as pd
import streamlit as st

import comum
from simulador.config import CAMINHO_CATALOGO, Catalogo

BACKUP = CAMINHO_CATALOGO.with_name("catalogo.original.yaml")
H = " ⚠️"  # marca de hipótese

st.title("Catálogo de modelos")
st.write("Preços, cache, latência e qualidade de cada modelo. **As edições valem para esta sessão** e mudam "
         "todas as páginas na hora. Para guardar no arquivo `simulador/catalogo.yaml`, use o botão salvar.")
st.warning("Colunas marcadas com ⚠️ são **hipóteses**: latência e taxa de acerto ainda não foram medidas. "
           "Usamos os mesmos valores para todos os modelos pequenos e para todos os grandes até o teste com "
           "conversas reais.")

dados = st.session_state.setdefault("catalogo_dados", Catalogo.carregar().dados)
cat = Catalogo(dados)

linhas = []
for mid, m in cat.modelos.items():
    linhas.append({
        "id": mid, "Modelo": m.nome, "Papel": m.papel, "Moeda": m.moeda,
        "Entrada (por milhão)": m.entrada, "Leitura de cache": m.cache_leitura,
        "Gravação de cache (× entrada)": m.fator_gravacao_cache, "Saída (por milhão)": m.saida,
        "Duração do cache (s)": m.cache_ttl_s,
        "Latência mín. (s)" + H: m.latencia_min_s, "Latência máx. (s)" + H: m.latencia_max_s,
        "Acerto fácil" + H: m.acerto["facil"], "Acerto médio" + H: m.acerto["media"],
        "Acerto difícil" + H: m.acerto["dificil"],
        "Treina com dados": m.treina_com_dados, "Processa no Brasil": m.processa_no_brasil,
        "Acesso do Brasil": m.acesso_do_brasil, "Observações": m.observacoes,
        "Medição pública": m.medicao_publica,
    })
df = pd.DataFrame(linhas)

num = st.column_config.NumberColumn
prob = dict(min_value=0.0, max_value=1.0, step=0.01, format="%.2f")
config_colunas = {
    "id": None,
    "Entrada (por milhão)": num(min_value=0.0, format="%.3f", help="Preço por milhão de tokens de entrada."),
    "Leitura de cache": num(min_value=0.0, format="%.3f", help="Vazio = modelo sem cache."),
    "Gravação de cache (× entrada)": num(min_value=0.0, format="%.2f"),
    "Saída (por milhão)": num(min_value=0.0, format="%.3f"),
    "Duração do cache (s)": num(min_value=0, step=60, format="%d"),
    "Latência mín. (s)" + H: num(min_value=0.0, step=0.1, format="%.1f"),
    "Latência máx. (s)" + H: num(min_value=0.0, step=0.1, format="%.1f"),
    "Acerto fácil" + H: num(**prob), "Acerto médio" + H: num(**prob), "Acerto difícil" + H: num(**prob),
    "Treina com dados": st.column_config.SelectboxColumn(options=["sim", "não", "depende do plano"]),
    "Processa no Brasil": st.column_config.SelectboxColumn(options=["sim", "não"]),
    "Acesso do Brasil": st.column_config.SelectboxColumn(options=["sim", "não", "incerto"]),
}
grupos = {
    "💲 Preços e cache": ["Modelo", "Papel", "Moeda", "Entrada (por milhão)", "Leitura de cache",
                         "Gravação de cache (× entrada)", "Saída (por milhão)", "Duração do cache (s)"],
    "⏱️ Latência e qualidade (hipóteses)": ["Modelo", "Papel", "Latência mín. (s)" + H, "Latência máx. (s)" + H,
                                            "Acerto fácil" + H, "Acerto médio" + H, "Acerto difícil" + H,
                                            "Medição pública"],
    "🔒 Privacidade": ["Modelo", "Treina com dados", "Processa no Brasil", "Acesso do Brasil", "Observações"],
}
editado = df.copy()
for aba, (titulo, colunas) in zip(st.tabs(list(grupos)), grupos.items()):
    with aba:
        if "Latência" in titulo:
            st.caption("Acerto = chance de o modelo responder certo, por dificuldade da mensagem (0 a 1). "
                       "Latência = segundos que o modelo leva para responder.")
        ed = st.data_editor(
            df, key=f"editor_catalogo_{list(grupos).index(titulo)}", hide_index=True, width="stretch",
            num_rows="fixed", height=36 * (len(df) + 1) + 3, column_order=colunas,
            disabled=["id", "Modelo", "Papel", "Moeda"], column_config=config_colunas,
        )
        for c in colunas:
            editado[c] = ed[c]

def para_float(v):
    return None if v is None or pd.isna(v) else float(v)


novos = copy.deepcopy(dados)
for _, r in editado.iterrows():
    reg = novos["modelos"][r["id"]]
    reg["entrada"] = para_float(r["Entrada (por milhão)"]) or 0.0
    reg["cache_leitura"] = para_float(r["Leitura de cache"])
    reg["fator_gravacao_cache"] = para_float(r["Gravação de cache (× entrada)"])
    reg["saida"] = para_float(r["Saída (por milhão)"]) or 0.0
    reg["cache_ttl_s"] = para_float(r["Duração do cache (s)"])
    lmin, lmax = para_float(r["Latência mín. (s)" + H]) or 0.0, para_float(r["Latência máx. (s)" + H]) or 0.0
    reg["latencia_min_s"], reg["latencia_max_s"] = min(lmin, lmax), max(lmin, lmax)
    reg["acerto"] = {"facil": para_float(r["Acerto fácil" + H]), "media": para_float(r["Acerto médio" + H]),
                     "dificil": para_float(r["Acerto difícil" + H])}
    for campo, col in (("treina_com_dados", "Treina com dados"), ("processa_no_brasil", "Processa no Brasil"),
                       ("acesso_do_brasil", "Acesso do Brasil"), ("observacoes", "Observações"),
                       ("medicao_publica", "Medição pública")):
        reg[campo] = "" if r[col] is None or (isinstance(r[col], float) and pd.isna(r[col])) else r[col]

st.subheader("WhatsApp e transcrição")
wa = dados["outros_precos"]["whatsapp"]
tr = dados["outros_precos"]["transcricao"]
c1, c2, c3, c4 = st.columns(4)
novos["outros_precos"]["whatsapp"]["mensagem_servico"] = c1.number_input(
    "Mensagem de serviço (US$)", 0.0, 1.0, float(wa["mensagem_servico"]), 0.0001, format="%.4f")
novos["outros_precos"]["whatsapp"]["template_utilidade"] = c2.number_input(
    "Template de utilidade (US$)", 0.0, 1.0, float(wa["template_utilidade"]), 0.0001, format="%.4f")
novos["outros_precos"]["whatsapp"]["franquia_gratuita_mes"] = int(c3.number_input(
    "Franquia grátis por mês", 0, 1_000_000, int(wa["franquia_gratuita_mes"]), 100))
novos["outros_precos"]["transcricao"]["por_minuto"] = c4.number_input(
    "Transcrição por minuto (US$)", 0.0, 1.0, float(tr["por_minuto"]), 0.0005, format="%.4f")
st.caption("O preço da mensagem e a franquia da barra lateral, quando mexidos, têm prioridade sobre estes.")

if novos != dados:
    st.session_state["catalogo_dados"] = novos
    st.rerun()

st.divider()
b1, b2, _ = st.columns([1, 1, 2])
if b1.button("💾 Salvar no arquivo do catálogo", width="stretch"):
    if not BACKUP.exists():
        shutil.copyfile(CAMINHO_CATALOGO, BACKUP)
    Catalogo(st.session_state["catalogo_dados"]).salvar()
    st.success("Catálogo salvo em simulador/catalogo.yaml. Uma cópia do original ficou em catalogo.original.yaml.")
if b2.button("↩️ Restaurar valores originais", width="stretch"):
    if BACKUP.exists():
        shutil.copyfile(BACKUP, CAMINHO_CATALOGO)
    st.session_state["catalogo_dados"] = Catalogo.carregar().dados
    for i in range(3):
        st.session_state.pop(f"editor_catalogo_{i}", None)
    st.rerun()

st.caption("Valores de referência de dezembro de 2026, em US$ por milhão de tokens (a Maritaca cobra em reais; "
           "o app converte pelo câmbio da barra lateral). DeepSeek: preço fora do pico; no pico tudo dobra.")
