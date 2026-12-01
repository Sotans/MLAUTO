from decimal import Decimal
from types import SimpleNamespace

import pytest

from anuncios.catalogo.modelos import ProdutoCatalogo
from anuncios.config import Config
from anuncios.wedrop.coletor import ConteudoFornecedor, LoginRecusado, ProdutoNaoEncontrado
from anuncios.wedrop.servico import coletar_lote


def produto(sku):
    return ProdutoCatalogo(sku=sku, sku_base=sku, nome="X", marca="M", categoria_fornecedor="c",
                           fornecedor="f", uf="SP", disponivel=True, custo=Decimal("10"), ean=None,
                           ncm=None, peso_kg=1.0, largura_cm=1.0, altura_cm=1.0, comprimento_cm=1.0,
                           imagem_url=None, alertas=[])


class ColetorFalso:
    def __init__(self, pasta, erros=None):
        self.pasta, self.erros, self.chamadas = pasta, erros or {}, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def coletar(self, sku, baixar_fotos=True):
        self.chamadas.append((sku, baixar_fotos))
        if sku in self.erros:
            raise self.erros[sku]
        z = None
        if baixar_fotos:
            self.pasta.mkdir(parents=True, exist_ok=True)
            z = self.pasta / f"{sku}.zip"
            z.write_bytes(b"PK")
        return ConteudoFornecedor(sku, f"descrição de {sku}", {"MARCA": "M"}, z)


def montar(banco, tmp_path, erros=None):
    cfg = Config()
    cfg.caminhos.imagens = tmp_path / "imgs"
    col = ColetorFalso(cfg.caminhos.imagens, erros)
    deps = SimpleNamespace(banco=banco, cfg=cfg, coletor=lambda: col)
    for s in ("A", "B", "C"):
        banco.upsert_produto(produto(s))
    return deps, col


def test_salva_conteudo_e_baixa(banco, tmp_path):
    deps, col = montar(banco, tmp_path)
    r = coletar_lote(["A"], deps)
    assert r == [("A", None)]
    assert banco.conteudo("A") == {"descricao": "descrição de A", "especificacoes": {"MARCA": "M"}}
    assert (tmp_path / "imgs" / "A.zip").exists()


def test_pula_sku_completo(banco, tmp_path):
    deps, col = montar(banco, tmp_path)
    coletar_lote(["A"], deps)
    col.chamadas.clear()
    coletar_lote(["A", "B"], deps)
    assert col.chamadas == [("B", True)]


def test_zip_existente_baixa_so_o_texto(banco, tmp_path):
    deps, col = montar(banco, tmp_path)
    (tmp_path / "imgs").mkdir()
    (tmp_path / "imgs" / "A.zip").write_bytes(b"PK")
    coletar_lote(["A"], deps)
    assert col.chamadas == [("A", False)]


def test_pasta_de_fotos_ja_extraida_conta_como_tendo_fotos(banco, tmp_path):
    deps, col = montar(banco, tmp_path)
    (tmp_path / "imgs" / "A").mkdir(parents=True)
    from PIL import Image
    Image.new("RGB", (600, 600), "white").save(tmp_path / "imgs" / "A" / "f.jpg")
    coletar_lote(["A"], deps)
    assert col.chamadas == [("A", False)]


def test_erro_em_um_sku_segue_o_lote(banco, tmp_path):
    deps, col = montar(banco, tmp_path, erros={"A": ProdutoNaoEncontrado("SKU A não encontrado")})
    r = coletar_lote(["A", "B"], deps)
    assert r == [("A", "SKU A não encontrado"), ("B", None)]
    assert banco.conteudo("A") is None and banco.conteudo("B") is not None


def test_login_recusado_interrompe(banco, tmp_path):
    deps, col = montar(banco, tmp_path, erros={"A": LoginRecusado("recusado")})
    with pytest.raises(LoginRecusado):
        coletar_lote(["A", "B"], deps)
    assert [c[0] for c in col.chamadas] == ["A"]


def test_progresso_informado(banco, tmp_path):
    deps, col = montar(banco, tmp_path)
    vistos = []
    coletar_lote(["A", "B"], deps, progresso=lambda i, total, sku: vistos.append((i, total, sku)))
    assert vistos == [(1, 2, "A"), (2, 2, "B")]


def test_conteudo_sobrescreve(banco, tmp_path):
    banco.salvar_conteudo(ConteudoFornecedor("A", "v1", {"X": "1"}))
    banco.salvar_conteudo(ConteudoFornecedor("A", "v2", {"X": "2"}))
    assert banco.conteudo("A") == {"descricao": "v2", "especificacoes": {"X": "2"}}
