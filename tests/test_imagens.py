import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from anuncios.imagens import Foto, fotos_do_sku, skus_sem_fotos, tem_fundo_branco


def _img_bytes(tam=(600, 600), cor=(200, 30, 30), modo="RGB", fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new(modo, tam, cor).save(buf, fmt)
    return buf.getvalue()


def _zip(pasta: Path, nome: str, arquivos: dict[str, bytes]) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    with zipfile.ZipFile(caminho, "w") as z:
        for n, dados in arquivos.items():
            z.writestr(n, dados)
    return caminho


def test_extrai_e_filtra_nao_imagens(tmp_path):
    _zip(tmp_path, "A1.zip", {"b.jpg": _img_bytes(), "a.png": _img_bytes(fmt="PNG"), "notas.txt": b"x"})
    fotos = fotos_do_sku(tmp_path, "A1")
    assert [f.caminho.name for f in fotos] == ["a.png", "b.jpg"]
    assert all(isinstance(f, Foto) and f.caminho.parent == tmp_path / "A1" for f in fotos)
    assert (fotos[0].largura, fotos[0].altura) == (600, 600)
    assert not (tmp_path / "A1" / "notas.txt").exists()


def test_ignora_macosx_e_subpastas(tmp_path):
    _zip(tmp_path, "A1.zip", {
        "fotos/dentro.jpg": _img_bytes(),
        "__MACOSX/fotos/._dentro.jpg": _img_bytes(),
        "._oculta.jpg": _img_bytes(),
        ".DS_Store": b"x",
    })
    fotos = fotos_do_sku(tmp_path, "A1")
    assert [f.caminho.name for f in fotos] == ["dentro.jpg"]


def test_zip_slip_ignorado(tmp_path):
    _zip(tmp_path / "imgs", "A1.zip", {"../x.jpg": _img_bytes()})
    fotos = fotos_do_sku(tmp_path / "imgs", "A1")
    assert not (tmp_path / "x.jpg").exists()
    assert all((tmp_path / "imgs" / "A1") in f.caminho.parents for f in fotos)


def test_colisao_de_nomes(tmp_path):
    _zip(tmp_path, "A1.zip", {"p1/f.jpg": _img_bytes(), "p2/f.jpg": _img_bytes()})
    assert len(fotos_do_sku(tmp_path, "A1")) == 2


def test_descarta_menor_que_500px(tmp_path):
    _zip(tmp_path, "A1.zip", {"ok.jpg": _img_bytes((500, 800)), "pequena.jpg": _img_bytes((499, 900))})
    assert [f.caminho.name for f in fotos_do_sku(tmp_path, "A1")] == ["ok.jpg"]


def test_imagem_corrompida_ignorada(tmp_path):
    _zip(tmp_path, "A1.zip", {"ok.jpg": _img_bytes(), "ruim.jpg": b"nao sou imagem"})
    assert [f.caminho.name for f in fotos_do_sku(tmp_path, "A1")] == ["ok.jpg"]


def test_zip_corrompido(tmp_path):
    (tmp_path / "A1.zip").write_bytes(b"isto nao e um zip")
    with pytest.raises(ValueError, match="Arquivo .zip inválido para o SKU A1"):
        fotos_do_sku(tmp_path, "A1")


def test_idempotente(tmp_path):
    zp = _zip(tmp_path, "A1.zip", {"a.jpg": _img_bytes()})
    primeira = fotos_do_sku(tmp_path, "A1")
    zp.unlink()  # prova que não relê o zip
    segunda = fotos_do_sku(tmp_path, "A1")
    assert [f.caminho for f in primeira] == [f.caminho for f in segunda] and len(segunda) == 1


def test_sem_zip_nem_pasta(tmp_path):
    assert fotos_do_sku(tmp_path, "Z9") == []


def test_fundo_branco_detectado(tmp_path):
    img = Image.new("RGB", (600, 600), (255, 255, 255))
    img.paste(Image.new("RGB", (300, 300), (200, 0, 0)), (150, 150))
    img.save(tmp_path / "branco.jpg", quality=100)
    Image.new("RGB", (600, 600), (128, 128, 128)).save(tmp_path / "cinza.jpg")
    assert tem_fundo_branco(tmp_path / "branco.jpg") is True
    assert tem_fundo_branco(tmp_path / "cinza.jpg") is False


def test_png_transparente_conta_como_branco(tmp_path):
    img = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
    img.paste(Image.new("RGBA", (300, 300), (200, 0, 0, 255)), (150, 150))
    img.save(tmp_path / "t.png")
    assert tem_fundo_branco(tmp_path / "t.png") is True


def test_fotos_trazem_fundo_branco(tmp_path):
    _zip(tmp_path, "A1.zip", {"cinza.jpg": _img_bytes(cor=(128, 128, 128))})
    assert fotos_do_sku(tmp_path, "A1")[0].fundo_branco is False


def test_skus_sem_fotos(tmp_path):
    _zip(tmp_path, "A1.zip", {"a.jpg": _img_bytes()})
    (tmp_path / "B2").mkdir()
    (tmp_path / "B2" / "f.jpg").write_bytes(_img_bytes())
    assert skus_sem_fotos(tmp_path, ["A1", "B2", "C3"]) == ["C3"]


def test_nome_zip_maiusculas_minusculas(tmp_path):
    _zip(tmp_path, "abc-1.ZIP", {"a.jpg": _img_bytes()})
    assert skus_sem_fotos(tmp_path, ["ABC-1"]) == []
    assert len(fotos_do_sku(tmp_path, "ABC-1")) == 1


@pytest.mark.parametrize("sku", ["../fora", "a/b", "a\\b", ".", "..", ".oculto"])
def test_sku_invalido_para_pasta(tmp_path, sku):
    with pytest.raises(ValueError, match="SKU inválido para pasta de imagens"):
        fotos_do_sku(tmp_path / "imgs", sku)
    assert not (tmp_path / "fora").exists()


def test_skus_sem_fotos_lista_sku_invalido_como_faltando(tmp_path):
    (tmp_path / "imgs").mkdir()
    (tmp_path / "imgs" / "f.jpg").write_bytes(_img_bytes())  # "." apontaria para a própria pasta
    assert skus_sem_fotos(tmp_path / "imgs", [".", "../imgs", "OK"]) == [".", "../imgs", "OK"]
