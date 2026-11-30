"""Monta as dependências do painel (reais ou, com ANUNCIOS_DEMO=1, falsas e offline)."""
import json
import os
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

from anuncios.agentes.esquemas import (
    AtributoValor, Copy, EscolhaCategoria, FichaTecnica, Revisao, SelecaoImagens)
from anuncios.agentes.gerador import Dependencias
from anuncios.agentes.llm import LLMFalso
from anuncios.config import Config, ConfigCaminhos, carregar_config
from anuncios.db import Banco
from anuncios.ml.cliente import MLErro


VARIAVEIS_OBRIGATORIAS = ("ANTHROPIC_API_KEY", "ML_CLIENT_ID", "ML_CLIENT_SECRET", "ML_REDIRECT_URI")


class ConfiguracaoAusente(RuntimeError):
    """Faltam variáveis de ambiente (normalmente no arquivo .env)."""


def _checar_variaveis() -> None:
    faltando = [v for v in VARIAVEIS_OBRIGATORIAS if not os.environ.get(v)]
    if faltando:
        raise ConfiguracaoAusente(
            "Faltam variáveis no arquivo .env: " + ", ".join(faltando)
            + ". Copie .env.example para .env, preencha os valores e reinicie o painel "
              "(ou use ANUNCIOS_DEMO=1 para o modo demonstração).")


class MLFalso:
    """Mercado Livre determinístico, sem rede, para o modo demo."""

    def __init__(self):
        self.chamadas: list = []
        self.itens: dict[str, str] = {}
        self.skus: dict[str, str] = {}
        self.falhar_categoria_para: set[str] = set()  # textos que fazem a categoria falhar

    def prever_categoria(self, texto):
        if texto in self.falhar_categoria_para:
            raise MLErro(500, "preditor de categoria indisponível (falso)")
        return [{"category_id": "MLB-DEMO-1", "category_name": "Categoria demo"},
                {"category_id": "MLB-DEMO-2", "category_name": "Outra categoria demo"}]

    def atributos_categoria(self, cat):
        return [{"id": "SELLER_SKU", "name": "SKU", "values": [], "tags": {"required": True}},
                {"id": "MODEL", "name": "Modelo", "values": [], "tags": {}}]

    def atributos_obrigatorios(self, cat):
        return ["SELLER_SKU"]

    def buscar_concorrentes(self, texto, limite=20):
        return [{"title": f"{texto} - concorrente {i}", "price": 80 + i * 5, "sold_quantity": 10 * i,
                 "shipping": {"free_shipping": True}} for i in range(1, 4)]

    def tendencias(self, cat):
        return ["kit", "reforçado", "premium"]

    def comissao(self, preco, cat, lt):
        return (preco * Decimal("0.12")).quantize(Decimal("0.01"))

    def custo_frete(self, preco, peso_g, dims, lt):
        return Decimal("12") + Decimal(peso_g) / Decimal(1000) * Decimal("3")

    def subir_imagem(self, caminho):
        self.chamadas.append(("subir_imagem", str(caminho)))
        return f"PIC-{Path(caminho).name}"

    def criar_item(self, payload):
        self.chamadas.append("criar_item")
        item_id = f"MLB-DEMO-{len(self.itens) + 1:04d}"
        self.itens[item_id] = "paused"
        sku = next((a["value_name"] for a in payload["attributes"] if a["id"] == "SELLER_SKU"), "")
        self.skus[sku] = item_id
        return {"id": item_id, "status": "paused"}

    def definir_descricao(self, item_id, texto):
        self.chamadas.append(("descricao", item_id))

    def mudar_status_item(self, item_id, status):
        self.chamadas.append(("mudar_status_item", item_id, status))
        self.itens[item_id] = status

    def status_item(self, item_id):
        return self.itens.get(item_id, "paused")

    def buscar_item_por_sku(self, sku):
        item = self.skus.get(sku)
        return item if item and self.itens.get(item) != "closed" else None


class LLMDemo(LLMFalso):
    """LLM de mentira: respostas plausíveis por papel, derivadas do produto, e custo fictício."""

    def __init__(self):
        super().__init__({})
        self.custo_usd = 0.0

    def estruturado(self, papel, sistema, conteudo, esquema):
        self.chamadas.append({"papel": papel, "sistema": sistema, "conteudo": conteudo, "esquema": esquema})
        self.custo_usd += 0.012
        try:
            produto = json.loads(conteudo[0]["text"]).get("produto", {})
        except (KeyError, ValueError, TypeError):
            produto = {}
        nome = str(produto.get("nome") or "Produto")
        if papel == "categoria":
            cands = json.loads(conteudo[0]["text"]).get("categorias_candidatas", [])
            return EscolhaCategoria(category_id=cands[0]["category_id"], justificativa="Melhor aderência ao nome")
        if papel == "copy":
            return Copy(titulo=nome[:60].strip(),
                        descricao=f"{nome}. Produto novo, com garantia de qualidade e envio rápido. "
                                  "Confira as especificações e fotos do anúncio.")
        if papel == "ficha":
            return FichaTecnica(atributos=[AtributoValor(id="MODEL", value_name=nome[:30])])
        if papel == "imagens":
            nomes = [b["text"].removeprefix("Arquivo: ") for b in conteudo
                     if b.get("type") == "text" and b["text"].startswith("Arquivo: ")]
            return SelecaoImagens(ordem=nomes, principal_conforme=True, observacoes="ok")
        return Revisao(problemas=[])


def _config_demo(cfg: Config) -> Config:
    base = Path("data/demo")
    return cfg.model_copy(update={"caminhos": ConfigCaminhos(
        banco=base / "demo.db", tokens_ml=base / "ml_tokens.json",
        entrada=base / "entrada", imagens=base / "entrada" / "imagens")})


def montar_dependencias() -> Dependencias:
    load_dotenv()
    cfg = carregar_config()
    demo = os.environ.get("ANUNCIOS_DEMO") == "1"
    if demo:
        cfg = _config_demo(cfg)
    else:
        _checar_variaveis()
    c = cfg.caminhos
    c.banco.parent.mkdir(parents=True, exist_ok=True)
    c.entrada.mkdir(parents=True, exist_ok=True)
    c.imagens.mkdir(parents=True, exist_ok=True)
    banco = Banco(c.banco)
    if demo:
        return Dependencias(banco, MLFalso(), LLMDemo(), cfg)  # type: ignore[arg-type]
    import anthropic
    import httpx

    from anuncios.agentes.llm import ClaudeLLM
    from anuncios.ml.auth import TokenStore
    from anuncios.ml.cliente import MLClient

    http = httpx.Client(timeout=30)
    tokens = TokenStore(c.tokens_ml, os.environ["ML_CLIENT_ID"], os.environ["ML_CLIENT_SECRET"],
                        os.environ["ML_REDIRECT_URI"], http)
    return Dependencias(banco, MLClient(tokens, http), ClaudeLLM(anthropic.Anthropic(), cfg.modelos), cfg)
