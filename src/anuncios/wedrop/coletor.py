"""Robô que coleta fotos (.zip), descrição e especificações dos produtos na WeDrop.

Usa o navegador (Playwright) com os mesmos campos e botões que o usuário usa:
login -> Catálogo -> "Buscar por nome ou SKU" -> página do produto -> "Baixar Todas".
"""
import re
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

URL_PADRAO = "https://dash.wedrop.com.br"
MAX_CANDIDATOS = 5
_RE_SKU = re.compile(r"SKU:\s*(\S+)")
# rótulos que encerram o texto da aba Descrição na página do produto
_FIM_DESCRICAO = ("Fale com o suporte",)


class WeDropErro(Exception):
    """Falha ao coletar um produto na WeDrop."""


class LoginRecusado(WeDropErro):
    """E-mail ou senha recusados: interrompe a coleta inteira."""


class ProdutoNaoEncontrado(WeDropErro):
    """Nenhum resultado da busca tem exatamente o SKU pedido."""


@dataclass
class ConteudoFornecedor:
    sku: str
    descricao: str
    especificacoes: dict[str, str] = field(default_factory=dict)
    zip_path: Path | None = None


def _mesmo_sku(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _bloco(linhas: list[str], inicio: str, fins: tuple[str, ...]) -> list[str]:
    """Linhas depois de `inicio` até a primeira que começa com algum de `fins`."""
    try:
        i = next(n for n, l in enumerate(linhas) if inicio in l)
    except StopIteration:
        return []
    saida = []
    for l in linhas[i + 1:]:
        if any(l.startswith(f) for f in fins):
            break
        saida.append(l)
    return saida


# rótulos que a WeDrop usa nas Especificações Técnicas (servem para detectar valor faltando)
ROTULOS_CONHECIDOS = {
    "MARCA", "MODELO", "NCM", "EAN", "GTIN", "PESO", "ALTURA", "LARGURA", "COMPRIMENTO", "COR",
    "MATERIAL", "VOLTAGEM", "TENSÃO", "CAPACIDADE", "POTÊNCIA", "DIMENSÕES", "GARANTIA", "CONTEÚDO",
}


def extrair_especificacoes(texto: str) -> dict[str, str]:
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    pares = _bloco(linhas, "Especificações Técnicas", ("Fornecedor", "Descrição"))
    por_posicao = {pares[i]: pares[i + 1] for i in range(0, len(pares) - 1, 2)}
    if len(pares) % 2 == 0 and not any(v.upper() in ROTULOS_CONHECIDOS for v in por_posicao.values()):
        return por_posicao
    # algum valor faltou e os pares desalinharam: fica só com rótulos conhecidos seguidos de um valor
    saida = {}
    for i, l in enumerate(pares[:-1]):
        prox = pares[i + 1]
        if l.upper() in ROTULOS_CONHECIDOS and prox.upper() not in ROTULOS_CONHECIDOS:
            saida[l] = prox
    return saida


def extrair_descricao(texto: str) -> str:
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    return "\n".join(_bloco(linhas, "Histórico de Estoque", _FIM_DESCRICAO)).strip()


class ColetorWeDrop:
    def __init__(self, email: str, senha: str, pasta_imagens: Path, sessao: Path,
                 base_url: str = URL_PADRAO, pausa_s: float = 3.0, executable_path: str | None = None,
                 dormir: Callable[[float], None] = time.sleep, timeout_ms: int = 30000):
        self.email, self._senha = email, senha
        self.pasta_imagens, self.sessao = Path(pasta_imagens), Path(sessao)
        self.base_url = base_url.rstrip("/")
        self.pausa_s, self.executable_path, self.dormir = pausa_s, executable_path, dormir
        self.timeout_ms = timeout_ms
        self._coletados = 0

    # ---------------------------------------------------------------- ciclo de vida
    def __enter__(self) -> "ColetorWeDrop":
        self._pw = sync_playwright().start()
        try:
            try:
                self._browser = self._pw.chromium.launch(
                    headless=True, **({"executable_path": self.executable_path} if self.executable_path else {}))
            except PlaywrightError:
                raise WeDropErro("O navegador do robô não está instalado. No terminal, com o ambiente ativado, "
                                 "rode: playwright install chromium") from None
            estado = str(self.sessao) if self.sessao.is_file() else None
            self._ctx = self._browser.new_context(storage_state=estado, accept_downloads=True)
            self._ctx.set_default_timeout(self.timeout_ms)
            self._page = self._ctx.new_page()
        except Exception:
            self._pw.stop()
            raise
        return self

    def __exit__(self, *exc) -> None:
        try:
            self._browser.close()
        finally:
            self._pw.stop()

    # ---------------------------------------------------------------- passos
    def _busca(self, page: Page):
        return page.get_by_role("textbox", name="Buscar por nome ou SKU")

    def _garantir_login(self, page: Page) -> None:
        """Abre o catálogo; se a WeDrop pedir login (por redirecionamento do servidor ou do app), entra."""
        page.goto(f"{self.base_url}/catalog")
        busca, email = self._busca(page), page.get_by_role("textbox", name="E-mail:")
        try:
            busca.or_(email).first.wait_for(state="visible")
        except PlaywrightError:
            raise WeDropErro("A página do catálogo da WeDrop não carregou.") from None
        if busca.is_visible():
            return
        try:
            email.fill(self.email)
            page.get_by_role("textbox", name="Senha").fill(self._senha)
            page.get_by_role("button", name="Entrar").click()
        except PlaywrightError:
            # a mensagem do Playwright repete o texto digitado (a senha): nunca propagar
            raise WeDropErro("Não foi possível preencher o login da WeDrop (a tela de login mudou?).") from None
        try:
            page.wait_for_url(lambda u: "/login" not in u, timeout=15000)
        except PlaywrightError:
            raise LoginRecusado("A WeDrop recusou o login. Confira WEDROP_EMAIL e WEDROP_SENHA no .env.") from None
        self.sessao.parent.mkdir(parents=True, exist_ok=True)
        self._ctx.storage_state(path=str(self.sessao))
        if "/catalog" not in page.url:
            page.goto(f"{self.base_url}/catalog")
        try:
            self._busca(page).wait_for(state="visible")
        except PlaywrightError:
            raise WeDropErro("Depois do login, o catálogo da WeDrop não abriu.") from None

    def _abrir_produto(self, page: Page, sku: str) -> str:
        """Busca o SKU e abre o resultado cuja página mostra exatamente esse SKU; devolve o texto da página."""
        antes = self._resultados(page)
        self._busca(page).fill(sku)
        # a lista filtra depois de digitar (às vezes consultando o servidor): espera ela mudar
        try:
            page.wait_for_function(
                """(antes) => {
                    const v = [...document.querySelectorAll('a[href*="/catalog/"]')]
                      .filter(a => a.offsetParent !== null && /\\/catalog\\/\\d+/.test(a.getAttribute('href')))
                      .map(a => a.getAttribute('href'));
                    return JSON.stringify(v) !== JSON.stringify(antes);
                }""", arg=antes, timeout=10000)
        except PlaywrightError:
            pass  # a lista pode já estar filtrada ou não mudar; segue com o que houver
        page.wait_for_timeout(400)
        for h in self._resultados(page)[:MAX_CANDIDATOS]:
            page.goto(h if h.startswith("http") else f"{self.base_url}{h}")
            try:
                page.get_by_text("SKU:", exact=False).first.wait_for(timeout=8000)
            except PlaywrightError:
                continue
            texto = page.inner_text("body")
            m = _RE_SKU.search(texto)
            if m and _mesmo_sku(m.group(1), sku):
                return texto
        raise ProdutoNaoEncontrado(f"SKU {sku} não encontrado no catálogo da WeDrop")

    @staticmethod
    def _resultados(page: Page) -> list[str]:
        """Links visíveis para páginas de produto (/catalog/<id numérico>), sem repetição, em ordem."""
        links = page.locator('a[href*="/catalog/"]:visible')
        hrefs: list[str] = []
        for i in range(min(links.count(), 60)):
            h = links.nth(i).get_attribute("href") or ""
            if re.search(r"/catalog/\d+(?:[/?#]|$)", h) and h not in hrefs:
                hrefs.append(h)
        return hrefs

    def _descricao(self, page: Page, texto: str) -> str:
        try:
            page.get_by_text("Descrição", exact=True).first.click(timeout=3000)
            texto = page.inner_text("body")
        except PlaywrightError:
            pass
        return extrair_descricao(texto)

    def _baixar_zip(self, page: Page, sku: str) -> Path:
        self.pasta_imagens.mkdir(parents=True, exist_ok=True)
        destino = self.pasta_imagens / f"{sku}.zip"
        temporario = destino.with_suffix(".zip.parcial")
        with page.expect_download(timeout=60000) as info:
            page.get_by_role("button", name="Baixar Todas").click()
        info.value.save_as(str(temporario))
        if not zipfile.is_zipfile(temporario):
            temporario.unlink(missing_ok=True)
            raise WeDropErro(f"O download de fotos do SKU {sku} não é um arquivo .zip")
        temporario.replace(destino)
        return destino

    def coletar(self, sku: str, baixar_fotos: bool = True) -> ConteudoFornecedor:
        if not sku or "/" in sku or "\\" in sku or sku.startswith("."):
            raise WeDropErro(f"SKU inválido para nome de arquivo: {sku!r}")
        if self._coletados:
            self.dormir(self.pausa_s)
        self._coletados += 1
        page = self._page
        self._garantir_login(page)
        texto = self._abrir_produto(page, sku)
        especificacoes = extrair_especificacoes(texto)
        descricao = self._descricao(page, texto)
        if not descricao and not especificacoes:
            raise WeDropErro(f"Não achei descrição nem especificações na página do SKU {sku} "
                             "(conteúdo vazio ou a página mudou)")
        zip_path = self._baixar_zip(page, sku) if baixar_fotos else None
        return ConteudoFornecedor(sku=sku, descricao=descricao, especificacoes=especificacoes,
                                  zip_path=zip_path)
