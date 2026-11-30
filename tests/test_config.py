from decimal import Decimal
from pathlib import Path

import pytest

from anuncios.config import carregar_config

RAIZ = Path(__file__).resolve().parent.parent


def test_config_padrao(tmp_path):
    cfg = carregar_config(RAIZ / "config.toml")
    assert cfg.preco.margem_minima_rs == Decimal("10.00")
    assert cfg.modelos["revisor"] == "claude-opus-5-5"
    assert "promoção" in cfg.termos_proibidos_titulo


def test_config_invalida(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("[preco]\nmargem_minima_rs = -1\n")
    with pytest.raises(ValueError):
        carregar_config(p)
