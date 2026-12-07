import pandas as pd
import streamlit as st

import comum

cat = comum.catalogo()
st.title("Privacidade e disponibilidade")
st.write("O que cada modelo faz com os dados das conversas e se dá para usá-lo a partir do Brasil. Para um "
         "escritório de advocacia, isso pesa tanto quanto o preço.")


def icone(valor: str) -> str:
    v = str(valor).strip().lower()
    if v == "sim":
        return "✅ Sim"
    if v in ("não", "nao"):
        return "❌ Não"
    if v == "incerto":
        return "⚠️ Incerto"
    return f"⚠️ {str(valor).capitalize()}"


def icone_treino(valor: str) -> str:
    # aqui "sim" é ruim: o fornecedor treina modelos com as conversas
    v = str(valor).strip().lower()
    if v == "sim":
        return "❌ Sim, treina"
    if v in ("não", "nao"):
        return "✅ Não treina"
    return f"⚠️ {str(valor).capitalize()}"


so_brasil = st.toggle("Só fornecedores que processam no Brasil", value=False)

linhas = []
for mid, m in cat.modelos.items():
    if so_brasil and str(m.processa_no_brasil).lower() != "sim":
        continue
    linhas.append({
        "Modelo": m.nome,
        "Empresa": cat.fornecedores[m.fornecedor].empresa,
        "Papel": m.papel,
        "Treina com os dados?": icone_treino(m.treina_com_dados),
        "Processa no Brasil?": icone(m.processa_no_brasil),
        "Acesso a partir do Brasil?": icone(m.acesso_do_brasil),
        "Observações": m.observacoes or "—",
    })

if not linhas:
    st.warning("Nenhum modelo do catálogo processa os dados no Brasil.")
else:
    df = pd.DataFrame(linhas)
    st.dataframe(df, hide_index=True, width="stretch", height=36 * (len(df) + 1) + 3)
    comum.baixar_csv(df, "privacidade")

st.markdown(
    """
**Como ler**

- ✅ é bom para a privacidade, ❌ é ruim e ⚠️ quer dizer "depende" ou "não sabemos": confira no contrato.
- **Treina com os dados?** Se o fornecedor pode usar as conversas para treinar os modelos dele.
  "Depende do plano" costuma querer dizer que o plano pago com contrato empresarial não treina.
- **Processa no Brasil?** Se o texto da conversa é processado em servidores no Brasil.
- **Acesso a partir do Brasil?** Se dá para contratar e usar oficialmente daqui.

Estes campos ficam no catálogo e podem ser corrigidos na página **Catálogo de modelos**. São referências
para estudo: antes de contratar, confira os termos atuais de cada fornecedor.
"""
)
