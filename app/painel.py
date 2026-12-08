"""App visual do simulador. Rode com: streamlit run app/painel.py"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

st.set_page_config(page_title="Simulador de atendimento no WhatsApp", page_icon="💬", layout="wide")

import comum  # noqa: E402

PAGINAS = Path(__file__).resolve().parent / "paginas"

paginas = [
    st.Page(PAGINAS / "1_visao_geral.py", title="Visão geral", icon="📊", default=True),
    st.Page(PAGINAS / "0_ao_vivo.py", title="Simulador ao vivo", icon="📱", url_path="ao_vivo"),
    st.Page(PAGINAS / "8_rodada_ao_vivo.py", title="Rodada ao vivo", icon="🤖", url_path="rodada_ao_vivo"),
    st.Page(PAGINAS / "2_caso_por_modelo.py", title="Caso por modelo", icon="🧾"),
    st.Page(PAGINAS / "3_conversa.py", title="Conversa passo a passo", icon="💬"),
    st.Page(PAGINAS / "4_tecnicas.py", title="Técnicas", icon="🛠️"),
    st.Page(PAGINAS / "5_custo_qualidade.py", title="Custo × qualidade", icon="⚖️"),
    st.Page(PAGINAS / "6_privacidade.py", title="Privacidade e disponibilidade", icon="🔒"),
    st.Page(PAGINAS / "7_catalogo.py", title="Catálogo de modelos", icon="📚"),
]

nav = st.navigation(paginas)
st.session_state["ajustes"] = comum.barra_lateral()
if nav.title != "Simulador ao vivo":  # lá a caixa de mensagem fica embaixo; o aviso vai no topo
    comum.rodape()
nav.run()
