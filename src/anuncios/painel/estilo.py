"""Identidade visual do painel: CSS global, a esteira do topo e a barra de composição do preço."""
from decimal import Decimal, InvalidOperation
from html import escape

import streamlit as st

from anuncios.db import Status

NOMES_STATUS = {
    Status.em_analise: "Em análise",
    Status.rascunho: "Para revisar",
    Status.aprovado: "Aprovado",
    Status.rejeitado: "Rejeitado",
    Status.publicado_pausado: "Publicando",
    Status.aguardando_mapeamento: "Aguardando mapeamento",
    Status.mapeado: "Mapeado",
    Status.ativo: "Ativo",
    Status.erro_publicacao: "Erro ao publicar",
}


NOMES_ALERTA = {
    "peso_em_gramas": "peso convertido de gramas",
    "peso_invalido": "peso inválido",
    "dimensao_invalida": "medida inválida",
    "sem_imagem": "sem imagem",
    "sem_ean": "sem EAN",
    "sku_duplicado": "SKU repetido",
    "ean_duplicado": "EAN repetido",
    "custo_invalido": "custo inválido",
}


# corrigidos automaticamente na importação: não pedem atenção do operador
_SO_INFORMATIVOS = {"peso_em_gramas"}


def alertas_relevantes(alertas: list[str]) -> list[str]:
    return [a for a in alertas if a not in _SO_INFORMATIVOS]


def nomes_alertas(alertas: list[str]) -> str:
    return ", ".join(NOMES_ALERTA.get(a, a) for a in alertas_relevantes(alertas))


def nome_status(s: Status | str) -> str:
    return NOMES_STATUS.get(Status(s), str(s))


_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,300..900&display=swap');

:root {
  --papel: #F6F7F4;
  --papel-2: #ECEFEA;
  --tinta: #1D2321;
  --tinta-2: #55605B;
  --linha: #D9DED8;
  --verde: #1F6B4F;
  --verde-claro: #DCEBE3;
  --ambar: #C98A0B;
  --ambar-claro: #F6EBD2;
  --vermelho: #B3261E;
  --largo: "wdth" 118;
}

html, body, .stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea,
.stApp button, .stApp [data-testid="stMarkdownContainer"],
.stApp [data-baseweb="tab"], .stApp [data-testid="stMetricValue"] {
  font-family: "Archivo", system-ui, sans-serif;
}
.stApp { background: var(--papel); color: var(--tinta); }
.block-container { max-width: 1240px; padding-top: 1.75rem; padding-bottom: 4rem; }
header[data-testid="stHeader"] { background: transparent; }

/* títulos: Archivo largo e pesado */
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5 {
  font-family: "Archivo", system-ui, sans-serif;
  font-variation-settings: var(--largo);
  letter-spacing: -0.01em;
  color: var(--tinta);
}
.stApp h3 { font-size: 1.15rem; font-weight: 750; margin-top: 1.6rem; }

/* números de dinheiro e contagens alinhados */
[data-testid="stMetricValue"], .num { font-variant-numeric: tabular-nums; }
[data-testid="stMetricValue"] { font-weight: 650; font-size: 1.6rem; }

/* abas */
.stTabs [data-baseweb="tab-list"] { gap: 1.75rem; border-bottom: 1px solid var(--linha); }
.stTabs [data-baseweb="tab"] { font-weight: 600; padding: 0 0 .6rem 0; color: var(--tinta-2); }
.stTabs [aria-selected="true"] { color: var(--tinta); }
.stTabs [data-baseweb="tab-highlight"] { background: var(--verde); height: 3px; }

/* botões */
.stButton button, .stDownloadButton button {
  border-radius: 6px; font-weight: 600; border: 1px solid var(--linha); background: white;
}
.stButton button[kind="primary"] { background: var(--verde); border-color: var(--verde); color: white; }
.stButton button[kind="primary"]:hover { background: #18573F; border-color: #18573F; }
.stButton button:focus-visible { outline: 3px solid var(--ambar); outline-offset: 2px; }

/* campos */
.stTextInput input, .stTextArea textarea, .stNumberInput input {
  background: white; border-radius: 6px;
}

/* cartões de revisão (expanders) */
[data-testid="stExpander"] details {
  background: white; border: 1px solid var(--linha); border-radius: 10px;
}
[data-testid="stExpander"] summary { font-weight: 650; }

/* ---------- esteira ---------- */
.marca { display: flex; flex-wrap: wrap; align-items: baseline; column-gap: .75rem; row-gap: .1rem;
  margin-bottom: 1.1rem; }
.marca b {
  font-variation-settings: var(--largo); font-weight: 850; font-size: 1.35rem; letter-spacing: -0.02em;
}
.marca span { color: var(--tinta-2); font-size: .95rem; }

.esteira {
  display: grid; grid-template-columns: repeat(5, minmax(0, 1fr));
  border-top: 2px solid var(--tinta); border-bottom: 1px solid var(--linha);
  margin-bottom: .9rem;
}
.etapa { position: relative; padding: .9rem 1.1rem 1rem 0; }
.etapa + .etapa { padding-left: 1.1rem; border-left: 1px solid var(--linha); }
.etapa .n {
  display: block; font-variation-settings: "wdth" 125; font-weight: 850; font-size: 2.6rem;
  line-height: 1; font-variant-numeric: tabular-nums; color: var(--tinta);
}
.etapa.vazia .n { color: #B7BFB9; }
.etapa .nome { display: block; font-weight: 650; margin-top: .35rem; }
.etapa .dica { display: block; color: var(--tinta-2); font-size: .85rem; margin-top: .1rem; }
.etapa.pede::before {
  content: ""; position: absolute; left: 0; right: 0; top: -2px; height: 4px; background: var(--ambar);
}
.etapa.pede .dica { color: #8A5E00; font-weight: 600; }
.esteira-erro {
  color: var(--vermelho); font-weight: 600; font-size: .9rem; margin: -.3rem 0 1rem 0;
}
@media (max-width: 760px) {
  .esteira { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .etapa, .etapa + .etapa { padding: .8rem .8rem .9rem .8rem; border-left: none;
    border-bottom: 1px solid var(--linha); }
  .etapa .n { font-size: 2rem; }
}

/* ---------- composição do preço ---------- */
.preco-total { display: flex; align-items: baseline; gap: .6rem; margin: .2rem 0 .5rem; }
.preco-total b {
  font-variation-settings: var(--largo); font-weight: 800; font-size: 1.9rem;
  font-variant-numeric: tabular-nums;
}
.preco-total span { color: var(--tinta-2); }
.barra { display: flex; height: 14px; border-radius: 4px; overflow: hidden; background: var(--papel-2); }
.barra i { display: block; height: 100%; }
.legenda {
  display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: .5rem;
  margin-top: .55rem; font-size: .85rem;
}
.legenda div { color: var(--tinta-2); }
.legenda div b { display: block; color: var(--tinta); font-size: 1rem; font-variant-numeric: tabular-nums; }
.legenda .sw { display: inline-block; width: .6rem; height: .6rem; border-radius: 2px; margin-right: .3rem; }
.legenda .lucro b { color: var(--verde); }
.legenda .lucro.ruim b { color: var(--vermelho); }
@media (max-width: 760px) { .legenda { grid-template-columns: repeat(3, minmax(0, 1fr)); } }

@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
</style>
"""


def aplicar() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def _fmt(v: Decimal) -> str:
    """R$ no formato brasileiro: 1.234,56."""
    s = f"{v:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def reais(v) -> str:
    try:
        return "R$ " + _fmt(Decimal(str(v)))
    except (InvalidOperation, ValueError):
        return "R$ —"


def esteira_html(disponiveis: int, contagem: dict[Status, int]) -> str:
    aguardando = contagem.get(Status.aguardando_mapeamento, 0) + contagem.get(Status.mapeado, 0)
    etapas = [
        (disponiveis, "Catálogo", "produtos disponíveis", False),
        (contagem.get(Status.rascunho, 0), "Para revisar", "aprove ou rejeite", True),
        (contagem.get(Status.aprovado, 0), "Aprovados", "publique no ML", True),
        (aguardando, "Mapeamento", "mapeie na plataforma", True),
        (contagem.get(Status.ativo, 0), "Ativos", "vendendo no ML", False),
    ]
    partes = []
    for n, nome, dica, acao in etapas:
        classes = ["etapa"]
        if n == 0:
            classes.append("vazia")
            texto_dica = "nada aqui" if acao else dica
        else:
            texto_dica = dica
            if acao:
                classes.append("pede")
        n_fmt = f"{n:,}".replace(",", ".")
        partes.append(
            f'<div class="{" ".join(classes)}" role="listitem"><span class="n">{n_fmt}</span>'
            f'<span class="nome">{escape(nome)}</span><span class="dica">{escape(texto_dica)}</span></div>')
    html = '<div class="esteira" role="list" aria-label="Esteira de anúncios">' + "".join(partes) + "</div>"
    erros = contagem.get(Status.erro_publicacao, 0)
    if erros:
        html += (f'<p class="esteira-erro">{erros} anúncio(s) com erro ao publicar. '
                 "Veja a aba Mapeamento.</p>")
    return html


_PARTES_PRECO = [("custo", "Custo", "#55605B"), ("comissao", "Comissão ML", "#8C9690"),
                 ("frete", "Frete", "#AEB6B0"), ("imposto", "Imposto", "#CBD1CC")]


def barra_preco_html(preco: dict) -> str:
    def d(chave: str) -> Decimal:
        try:
            return Decimal(str(preco.get(chave, "0")))
        except (InvalidOperation, ValueError):
            return Decimal("0")

    total = d("preco")
    lucro = d("lucro")
    ruim = bool(preco.get("abaixo_do_piso")) or lucro < 0
    segmentos, legenda = [], []
    for chave, rotulo, cor in _PARTES_PRECO + [("lucro", "Lucro", "#B3261E" if ruim else "#1F6B4F")]:
        v = d(chave)
        if total > 0 and v > 0:
            segmentos.append(f'<i style="width:{float(v / total * 100):.2f}%;background:{cor}"></i>')
        classe = "lucro ruim" if chave == "lucro" and ruim else ("lucro" if chave == "lucro" else "")
        legenda.append(f'<div class="{classe}"><span class="sw" style="background:{cor}"></span>'
                       f'{rotulo}<b>{reais(v)}</b></div>')
    return (f'<div class="preco-total"><b>{reais(total)}</b><span>preço de venda, dividido assim:</span></div>'
            f'<div class="barra" role="img" aria-label="Composição do preço">{"".join(segmentos)}</div>'
            f'<div class="legenda">{"".join(legenda)}</div>')
