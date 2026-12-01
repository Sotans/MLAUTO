import zipfile

import pytest

from anuncios.wedrop.coletor import ColetorWeDrop, LoginRecusado, ProdutoNaoEncontrado
from tests.wedrop.site_falso import EMAIL, SENHA


def coletor(site, navegador, tmp_path, senha=SENHA, pausas=None):
    return ColetorWeDrop(EMAIL, senha, pasta_imagens=tmp_path / "imgs", sessao=tmp_path / "sessao.json",
                         base_url=site.url, pausa_s=2.5, executable_path=navegador,
                         dormir=(pausas.append if pausas is not None else (lambda s: None)))


def test_coleta_completa(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        r = c.coletar("CO9115676")
    assert r.sku == "CO9115676"
    assert "Corpo em vidro" in r.descricao
    assert "Meus Anúncios" not in r.descricao and "Fale com o suporte" not in r.descricao
    assert r.especificacoes["MARCA"] == "FRATELLI" and r.especificacoes["PESO"] == "255g"
    assert r.zip_path == tmp_path / "imgs" / "CO9115676.zip"
    with zipfile.ZipFile(r.zip_path) as z:
        assert sorted(z.namelist()) == ["foto1.jpg", "foto2.jpg"]


def test_senha_errada_levanta_login_recusado(site, navegador, tmp_path):
    with pytest.raises(LoginRecusado):
        with coletor(site, navegador, tmp_path, senha="errada") as c:
            c.coletar("CO9115676")
    assert site.logins == 0


def test_busca_com_parecido_primeiro_abre_o_exato(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        r = c.coletar("CO9115676")  # CO9115676-B aparece antes na lista
    assert r.especificacoes.get("NCM") == "7013.42.10"


def test_sku_com_pontos_encontrado(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        r = c.coletar("1.26052.01.1000", baixar_fotos=False)
    assert r.especificacoes["MARCA"] == "BRINOX" and r.zip_path is None
    assert not (tmp_path / "imgs").exists() or not any((tmp_path / "imgs").iterdir())


def test_sku_inexistente(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        with pytest.raises(ProdutoNaoEncontrado):
            c.coletar("NAOEXISTE")


def test_sessao_salva_reaproveitada(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        c.coletar("CO9115676", baixar_fotos=False)
    with coletor(site, navegador, tmp_path) as c:
        c.coletar("1.26052.01.1000", baixar_fotos=False)
    assert site.logins == 1


def test_sessao_expirada_refaz_login(site, navegador, tmp_path):
    with coletor(site, navegador, tmp_path) as c:
        c.coletar("CO9115676", baixar_fotos=False)
        site.expirar_sessoes()
        c.coletar("1.26052.01.1000", baixar_fotos=False)
    assert site.logins == 2


def test_pausa_entre_produtos(site, navegador, tmp_path):
    pausas = []
    with coletor(site, navegador, tmp_path, pausas=pausas) as c:
        c.coletar("CO9115676", baixar_fotos=False)
        c.coletar("1.26052.01.1000", baixar_fotos=False)
    assert pausas == [2.5]


TEXTO_REAL = """Cafeteira Francesa 300ml
SKU: CO9115676 | EAN: 7899110635676
R$ 14,39
DISPONÍVEL
Especificações Técnicas
MARCA
FRATELLI
NCM
7013.42.10
PESO
255g
LARGURA
12cm
Fornecedor
VENDIDO POR
Fratelli
Descrição
Meus Anúncios (0)
Histórico de Estoque
Perfeita para quem quer preparar café, chá e infusões de forma prática.
Seu corpo em vidro facilita visualizar o preparo.
Fale com o suporte"""


def test_extrair_especificacoes_texto_real():
    from anuncios.wedrop.coletor import extrair_especificacoes
    assert extrair_especificacoes(TEXTO_REAL) == {
        "MARCA": "FRATELLI", "NCM": "7013.42.10", "PESO": "255g", "LARGURA": "12cm"}


def test_extrair_descricao_texto_real():
    from anuncios.wedrop.coletor import extrair_descricao
    assert extrair_descricao(TEXTO_REAL) == (
        "Perfeita para quem quer preparar café, chá e infusões de forma prática.\n"
        "Seu corpo em vidro facilita visualizar o preparo.")
