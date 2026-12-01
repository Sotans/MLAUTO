import os

import pytest

from tests.wedrop.site_falso import SiteFalso


@pytest.fixture
def site():
    s = SiteFalso()
    yield s
    s.fechar()


@pytest.fixture
def navegador():
    """Caminho do Chromium quando o ambiente não usa o padrão do Playwright."""
    caminho = os.environ.get("ANUNCIOS_CHROMIUM")
    if caminho is None and os.path.exists("/opt/pw-browsers/chromium"):
        caminho = "/opt/pw-browsers/chromium"
    return caminho
