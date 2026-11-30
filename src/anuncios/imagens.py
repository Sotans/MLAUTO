"""Fotos do fornecedor: extração de `{SKU}.zip`, filtragem e detecção de fundo branco."""
import zipfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

EXTENSOES = {".jpg", ".jpeg", ".png", ".webp"}
LADO_MINIMO = 500


@dataclass
class Foto:
    caminho: Path
    largura: int
    altura: int
    fundo_branco: bool


def _achar_zip(pasta: Path, sku: str) -> Path | None:
    if not pasta.is_dir():
        return None
    alvo = f"{sku}.zip".lower()
    for p in sorted(pasta.iterdir()):
        if p.is_file() and p.name.lower() == alvo:
            return p
    return None


def _imagens_na_pasta(destino: Path) -> list[Path]:
    if not destino.is_dir():
        return []
    return sorted(
        (p for p in destino.iterdir()
         if p.is_file() and p.suffix.lower() in EXTENSOES and not p.name.startswith(".")),
        key=lambda p: p.name,
    )


def _sku_seguro(sku: str) -> bool:
    return bool(sku) and "/" not in sku and "\\" not in sku and not sku.startswith(".")


def _validar_sku(sku: str) -> None:
    """O SKU vira nome de pasta: nada de separadores, '.', '..' ou nome oculto."""
    if not _sku_seguro(sku):
        raise ValueError(f"SKU inválido para pasta de imagens: {sku!r}")


def skus_sem_fotos(pasta: Path, skus: list[str]) -> list[str]:
    """SKUs sem .zip nem pasta de fotos; SKU inválido para pasta conta como sem fotos."""
    return [s for s in skus if not _sku_seguro(s)
            or (_achar_zip(pasta, s) is None and not _imagens_na_pasta(pasta / s))]


def _extrair(zip_path: Path, destino: Path, sku: str) -> None:
    try:
        with zipfile.ZipFile(zip_path) as z:
            destino.mkdir(parents=True, exist_ok=True)
            for info in z.infolist():
                if info.is_dir():
                    continue
                partes = info.filename.replace("\\", "/").split("/")
                nome = partes[-1]
                if "__MACOSX" in partes or nome.startswith(".") or not nome:
                    continue
                if Path(nome).suffix.lower() not in EXTENSOES:
                    continue
                alvo = destino / nome
                n = 1
                while alvo.exists():
                    alvo = destino / f"{n}_{nome}"
                    n += 1
                alvo.write_bytes(z.read(info))
    except zipfile.BadZipFile:
        raise ValueError(f"Arquivo .zip inválido para o SKU {sku}") from None


def _rgb(caminho: Path) -> Image.Image:
    with Image.open(caminho) as im:
        im.load()
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            fundo = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            return Image.alpha_composite(fundo, rgba).convert("RGB")
        return im.convert("RGB")


def _fundo_branco(img: Image.Image) -> bool:
    w, h = img.size
    b = max(1, round(min(w, h) * 0.02))
    px = img.load()
    total = brancos = 0
    for y in range(h):
        faixa_y = y < b or y >= h - b
        xs = range(w) if faixa_y else list(range(b)) + list(range(w - b, w))
        for x in xs:
            r, g, bl = px[x, y]
            total += 1
            if r >= 240 and g >= 240 and bl >= 240:
                brancos += 1
    return total > 0 and brancos / total >= 0.9


def tem_fundo_branco(caminho: Path) -> bool:
    return _fundo_branco(_rgb(caminho))


def fotos_do_sku(pasta: Path, sku: str) -> list[Foto]:
    _validar_sku(sku)
    destino = pasta / sku
    if not _imagens_na_pasta(destino):
        zip_path = _achar_zip(pasta, sku)
        if zip_path is None:
            return []
        _extrair(zip_path, destino, sku)
    fotos = []
    for caminho in _imagens_na_pasta(destino):
        try:
            img = _rgb(caminho)
        except (UnidentifiedImageError, OSError):
            continue
        if min(img.size) < LADO_MINIMO:
            continue
        fotos.append(Foto(caminho, img.width, img.height, _fundo_branco(img)))
    return fotos
