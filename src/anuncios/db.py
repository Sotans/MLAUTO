"""Banco SQLite: produtos do catálogo, anúncios, eventos e importações."""
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from anuncios.catalogo.modelos import ProdutoCatalogo


MARCA_CRIACAO = "criação solicitada ao ML"


class Status(StrEnum):
    em_analise = "em_analise"
    rascunho = "rascunho"
    aprovado = "aprovado"
    rejeitado = "rejeitado"
    publicado_pausado = "publicado_pausado"
    aguardando_mapeamento = "aguardando_mapeamento"
    mapeado = "mapeado"
    ativo = "ativo"
    erro_publicacao = "erro_publicacao"


@dataclass
class Anuncio:
    id: int
    sku: str
    status: Status
    rascunho: dict | None
    ml_item_id: str | None
    erro: str | None


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS produtos (
    sku TEXT PRIMARY KEY, dados_json TEXT NOT NULL, disponivel INTEGER NOT NULL,
    custo TEXT NOT NULL, removido_em TEXT, atualizado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS anuncios (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL UNIQUE, status TEXT NOT NULL,
    rascunho_json TEXT, ml_item_id TEXT, erro TEXT, criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, anuncio_id INTEGER NOT NULL, de_status TEXT,
    para_status TEXT NOT NULL, detalhe TEXT NOT NULL DEFAULT '', em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS importacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, arquivo TEXT NOT NULL, em TEXT NOT NULL, resumo_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conteudo_fornecedor (
    sku TEXT PRIMARY KEY, descricao TEXT NOT NULL, especificacoes_json TEXT NOT NULL, coletado_em TEXT NOT NULL);
"""

_CAMPOS_MUTAVEIS = {"rascunho_json", "ml_item_id", "erro"}


def agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _para_json(p: ProdutoCatalogo) -> str:
    d = asdict(p)
    d["custo"] = str(p.custo)
    return json.dumps(d, ensure_ascii=False)


def _de_json(texto: str) -> ProdutoCatalogo:
    d = json.loads(texto)
    d["custo"] = Decimal(d["custo"])
    return ProdutoCatalogo(**d)


class Banco:
    def __init__(self, caminho: Path):
        self._con = sqlite3.connect(caminho, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._em_transacao = False
        self._con.executescript(_ESQUEMA)

    def fechar(self) -> None:
        self._con.close()

    @contextmanager
    def transacao(self):
        """Agrupa escritas numa única transação; rollback se levantar exceção."""
        if self._em_transacao:
            yield
            return
        self._em_transacao = True
        try:
            yield
            self._con.commit()
        except BaseException:
            self._con.rollback()
            raise
        finally:
            self._em_transacao = False

    def _commit(self) -> None:
        if not self._em_transacao:
            self._con.commit()

    # --- produtos ---
    def upsert_produto(self, p: ProdutoCatalogo) -> None:
        self._con.execute(
            "INSERT INTO produtos (sku, dados_json, disponivel, custo, removido_em, atualizado_em) "
            "VALUES (?, ?, ?, ?, NULL, ?) ON CONFLICT(sku) DO UPDATE SET dados_json=excluded.dados_json, "
            "disponivel=excluded.disponivel, custo=excluded.custo, removido_em=NULL, "
            "atualizado_em=excluded.atualizado_em",
            (p.sku, _para_json(p), int(p.disponivel), str(p.custo), agora()),
        )
        self._commit()

    def produto(self, sku: str) -> ProdutoCatalogo | None:
        r = self._con.execute("SELECT dados_json FROM produtos WHERE sku=?", (sku,)).fetchone()
        return _de_json(r["dados_json"]) if r else None

    def produtos(self, somente_disponiveis: bool = False) -> list[ProdutoCatalogo]:
        sql = "SELECT dados_json FROM produtos WHERE removido_em IS NULL"
        if somente_disponiveis:
            sql += " AND disponivel=1"
        return [_de_json(r["dados_json"]) for r in self._con.execute(sql + " ORDER BY rowid")]

    def marcar_removido(self, sku: str) -> None:
        self._con.execute(
            "UPDATE produtos SET removido_em=?, atualizado_em=? WHERE sku=?", (agora(), agora(), sku))
        self._commit()

    def produto_removido(self, sku: str) -> bool:
        """True se o produto saiu da planilha (ou nunca existiu)."""
        r = self._con.execute("SELECT removido_em FROM produtos WHERE sku=?", (sku,)).fetchone()
        return r is None or r["removido_em"] is not None

    def skus_ativos(self) -> set[str]:
        return {r["sku"] for r in self._con.execute("SELECT sku FROM produtos WHERE removido_em IS NULL")}

    def eans_duplicados(self) -> set[str]:
        """EANs de produtos não removidos com alerta `ean_duplicado`."""
        return {p.ean for p in self.produtos() if p.ean and "ean_duplicado" in p.alertas}

    # --- anúncios ---
    def criar_anuncio(self, sku: str) -> int:
        t = agora()
        cur = self._con.execute(
            "INSERT INTO anuncios (sku, status, criado_em, atualizado_em) VALUES (?, ?, ?, ?)",
            (sku, Status.em_analise.value, t, t))
        self._commit()
        return cur.lastrowid

    @staticmethod
    def _anuncio(r: sqlite3.Row) -> Anuncio:
        return Anuncio(r["id"], r["sku"], Status(r["status"]),
                       json.loads(r["rascunho_json"]) if r["rascunho_json"] else None,
                       r["ml_item_id"], r["erro"])

    def anuncio(self, id: int) -> Anuncio:
        r = self._con.execute("SELECT * FROM anuncios WHERE id=?", (id,)).fetchone()
        if r is None:
            raise KeyError(id)
        return self._anuncio(r)

    def anuncios(self, status: Status | None = None) -> list[Anuncio]:
        if status is None:
            rs = self._con.execute("SELECT * FROM anuncios ORDER BY id")
        else:
            rs = self._con.execute("SELECT * FROM anuncios WHERE status=? ORDER BY id", (status.value,))
        return [self._anuncio(r) for r in rs]

    def mudar_status(self, id: int, para: Status, detalhe: str = "", **campos) -> None:
        invalidos = set(campos) - _CAMPOS_MUTAVEIS
        if invalidos:
            raise ValueError(f"campos inválidos: {sorted(invalidos)}")
        atual = self.anuncio(id).status
        sets = ", ".join(["status=?", "atualizado_em=?"] + [f"{c}=?" for c in campos])
        t = agora()
        self._con.execute(f"UPDATE anuncios SET {sets} WHERE id=?",
                          (Status(para).value, t, *campos.values(), id))
        self._con.execute(
            "INSERT INTO eventos (anuncio_id, de_status, para_status, detalhe, em) VALUES (?, ?, ?, ?, ?)",
            (id, atual.value, Status(para).value, detalhe, t))
        self._commit()

    def tentou_criar(self, anuncio_id: int) -> bool:
        """True se este sistema já pediu ao ML a criação de um item para o anúncio."""
        r = self._con.execute("SELECT 1 FROM eventos WHERE anuncio_id=? AND detalhe=? LIMIT 1",
                              (anuncio_id, MARCA_CRIACAO)).fetchone()
        return r is not None

    def salvar_conteudo(self, c) -> None:
        """Guarda descrição e especificações coletadas do fornecedor (ConteudoFornecedor)."""
        self._con.execute(
            "INSERT INTO conteudo_fornecedor (sku, descricao, especificacoes_json, coletado_em) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(sku) DO UPDATE SET descricao=excluded.descricao, "
            "especificacoes_json=excluded.especificacoes_json, coletado_em=excluded.coletado_em",
            (c.sku, c.descricao, json.dumps(c.especificacoes, ensure_ascii=False), agora()))
        self._commit()

    def conteudo(self, sku: str) -> dict | None:
        r = self._con.execute("SELECT descricao, especificacoes_json FROM conteudo_fornecedor WHERE sku=?",
                              (sku,)).fetchone()
        if r is None:
            return None
        return {"descricao": r["descricao"], "especificacoes": json.loads(r["especificacoes_json"])}

    def eventos_recentes(self, limite: int = 50) -> list[dict]:
        rs = self._con.execute(
            "SELECT e.id, e.anuncio_id, a.sku, e.de_status, e.para_status, e.detalhe, e.em "
            "FROM eventos e LEFT JOIN anuncios a ON a.id = e.anuncio_id ORDER BY e.id DESC LIMIT ?",
            (limite,))
        return [dict(r) for r in rs]
