"""Painel de operação: streamlit run src/anuncios/painel/app.py"""
import streamlit as st

from anuncios.db import Status
from anuncios.painel import abas, estilo
from anuncios.painel.servicos import ConfiguracaoAusente, montar_dependencias

st.set_page_config(page_title="Esteira de anúncios", layout="wide")
estilo.aplicar()

if "deps" not in st.session_state:
    try:
        st.session_state["deps"] = montar_dependencias()
    except ConfiguracaoAusente as e:
        st.error(str(e))
        st.stop()
deps = st.session_state["deps"]

contagem = {s: 0 for s in Status}
for a in deps.banco.anuncios():
    contagem[a.status] += 1
st.markdown('<div class="marca"><b>Esteira de anúncios</b>'
            '<span>do catálogo do fornecedor ao Mercado Livre</span></div>'
            + estilo.esteira_html(len(deps.banco.produtos(somente_disponiveis=True)), contagem),
            unsafe_allow_html=True)

abas.mostrar_avisos()
tabs = st.tabs(["Catálogo", "Fotos pendentes", "Aprovação", "Mapeamento", "Status"])
for tab, aba in zip(tabs, [abas.aba_catalogo, abas.aba_fotos, abas.aba_aprovacao,
                           abas.aba_mapeamento, abas.aba_status]):
    with tab:
        aba(deps)
