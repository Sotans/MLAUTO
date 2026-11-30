from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from anuncios.agentes.esquemas import Copy
from anuncios.agentes.llm import (
    ClaudeLLM,
    LLMFalso,
    LLMRecusou,
    LLMRespostaInvalida,
    imagem_para_conteudo,
)

MODELOS = {"copy": "claude-opus-5-5", "revisor": "claude-haiku-5-5"}


class ClienteFalso:
    def __init__(self, resp):
        self.chamadas = []
        self.messages = SimpleNamespace(parse=self._parse)
        self._resp = resp

    def _parse(self, **kw):
        self.chamadas.append(kw)
        return self._resp


def resp(parsed=None, stop="end_turn", usage=None):
    usage = usage or SimpleNamespace(input_tokens=0, output_tokens=0)
    return SimpleNamespace(stop_reason=stop, parsed_output=parsed, usage=usage)


def test_claude_llm_usa_modelo_do_papel():
    c = ClienteFalso(resp(Copy(titulo="t", descricao="d")))
    out = ClaudeLLM(c, MODELOS).estruturado("revisor", "sis", [{"type": "text", "text": "x"}], Copy)
    assert out == Copy(titulo="t", descricao="d")
    kw = c.chamadas[0]
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["output_format"] is Copy
    assert kw["max_tokens"] == 16000
    assert kw["system"] == "sis"
    assert kw["messages"] == [{"role": "user", "content": [{"type": "text", "text": "x"}]}]
    for proibido in ("temperature", "top_p", "thinking", "tool_choice"):
        assert proibido not in kw


def test_recusa_levanta_llmrecusou():
    c = ClienteFalso(resp(None, stop="refusal"))
    with pytest.raises(LLMRecusou):
        ClaudeLLM(c, MODELOS).estruturado("copy", "s", [], Copy)


def test_parsed_none_levanta_resposta_invalida():
    c = ClienteFalso(resp(None))
    with pytest.raises(LLMRespostaInvalida):
        ClaudeLLM(c, MODELOS).estruturado("copy", "s", [], Copy)


def test_custo_acumulado():
    u = SimpleNamespace(input_tokens=1_000_000, output_tokens=500_000, cache_read_input_tokens=None)
    c = ClienteFalso(resp(Copy(titulo="t", descricao="d"), usage=u))
    llm = ClaudeLLM(c, MODELOS)
    llm.estruturado("copy", "s", [], Copy)
    assert llm.custo_usd == pytest.approx(4 + 10)
    llm.estruturado("copy", "s", [], Copy)
    assert llm.custo_usd == pytest.approx(28)


def test_custo_com_cache_e_modelo_desconhecido():
    u = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=1_000_000)
    c = ClienteFalso(resp(Copy(titulo="t", descricao="d"), usage=u))
    llm = ClaudeLLM(c, MODELOS)
    llm.estruturado("copy", "s", [], Copy)
    assert llm.custo_usd == pytest.approx(0.2)
    llm2 = ClaudeLLM(c, {"copy": "modelo-x"})
    llm2.estruturado("copy", "s", [], Copy)
    assert llm2.custo_usd == 0


def test_llm_falso_registra_e_levanta():
    f = LLMFalso({"copy": Copy(titulo="a", descricao="b"), "revisor": LLMRecusou("revisor")})
    assert f.estruturado("copy", "s", [{"k": 1}], Copy).titulo == "a"
    assert f.chamadas[0]["papel"] == "copy"
    with pytest.raises(LLMRecusou):
        f.estruturado("revisor", "s", [], Copy)
    assert len(f.chamadas) == 2


def test_imagem_local_base64(tmp_path):
    p = tmp_path / "a.PNG"
    p.write_bytes(b"\x89PNG")
    b = imagem_para_conteudo(str(p))
    assert b["type"] == "image"
    assert b["source"]["type"] == "base64"
    assert b["source"]["media_type"] == "image/png"
    assert b["source"]["data"] == "iVBORw=="
    j = tmp_path / "b.jpg"
    j.write_bytes(b"x")
    assert imagem_para_conteudo(str(j))["source"]["media_type"] == "image/jpeg"
    w = tmp_path / "c.webp"
    w.write_bytes(b"x")
    assert imagem_para_conteudo(str(w))["source"]["media_type"] == "image/webp"


def test_imagem_url():
    assert imagem_para_conteudo("https://x.com/a.jpg") == {
        "type": "image", "source": {"type": "url", "url": "https://x.com/a.jpg"}}


def test_preco_para_dict():
    from decimal import Decimal

    from anuncios.agentes.esquemas import preco_para_dict
    from anuncios.preco import ResultadoPreco
    d = preco_para_dict(ResultadoPreco(Decimal("10.90"), Decimal("5"), Decimal("1"), Decimal("2"),
                                       Decimal("0.5"), Decimal("1.4"), True))
    assert d == {"preco": "10.90", "custo": "5", "comissao": "1", "frete": "2",
                 "imposto": "0.5", "lucro": "1.4", "abaixo_do_piso": True}
    assert BaseModel  # keep import used
