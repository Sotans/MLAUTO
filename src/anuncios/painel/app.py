"""Painel de operação: streamlit run src/anuncios/painel/app.py"""
import streamlit as st

from anuncios.painel import abas
from anuncios.painel.servicos import ConfiguracaoAusente, montar_dependencias

st.set_page_config(page_title="Anúncios ML", layout="wide")
st.title("Anúncios Mercado Livre")

if "deps" not in st.session_state:
    try:
        st.session_state["deps"] = montar_dependencias()
    except ConfiguracaoAusente as e:
        st.error(str(e))
        st.stop()
deps = st.session_state["deps"]

abas.mostrar_avisos()
tabs = st.tabs(["Catálogo", "Fotos pendentes", "Aprovação", "Mapeamento", "Status"])
for tab, aba in zip(tabs, [abas.aba_catalogo, abas.aba_fotos, abas.aba_aprovacao,
                           abas.aba_mapeamento, abas.aba_status]):
    with tab:
        aba(deps)
