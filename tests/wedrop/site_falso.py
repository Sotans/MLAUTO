"""Imitação mínima da WeDrop (login, catálogo, produto, download) para testar o coletor."""
import io
import json
import threading
import zipfile
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image

EMAIL, SENHA = "loja@exemplo.com", "segredo"

PRODUTOS = {
    "32090": {"sku": "CO9115676", "nome": "Cafeteira Francesa 300ml", "ean": "7899110635676",
              "specs": [("MARCA", "FRATELLI"), ("NCM", "7013.42.10"), ("PESO", "255g"), ("ALTURA", "8cm")],
              "descricao": "Perfeita para preparar café e chá. Corpo em vidro e estrutura em plástico."},
    "32091": {"sku": "CO9115676-B", "nome": "Cafeteira Francesa 300ml Branca", "ean": "7899110635677",
              "specs": [("MARCA", "FRATELLI")], "descricao": "Versão branca."},
    "41000": {"sku": "1.26052.01.1000", "nome": "Lixeira Inox 3L com Pedal", "ean": "7890000000001",
              "specs": [("MARCA", "BRINOX")], "descricao": "Lixeira com pedal e balde removível."},
    "50000": {"sku": "VAZIO1", "nome": "Produto sem conteúdo", "ean": "7890000000002",
              "specs": [], "descricao": ""},
}
# ordem do catálogo: o parecido (32091) aparece antes do exato (32090)
ORDEM = ["32091", "32090", "41000", "50000"]


def _zip_fotos() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, cor in enumerate(["white", "gray"], 1):
            img = io.BytesIO()
            Image.new("RGB", (600, 600), cor).save(img, "JPEG")
            z.writestr(f"foto{i}.jpg", img.getvalue())
    return buf.getvalue()


_LOGIN = """<!doctype html><html><body>
<h2>Faça login para continuar</h2>
<label for="email">E-mail:</label><input id="email" type="text">
<label for="senha">Senha</label><input id="senha" type="password" SENHA_ATTR>
<button id="entrar">Entrar</button><p id="msg"></p>
<script>
document.getElementById('entrar').onclick = async () => {
  const r = await fetch('/api/login', {method: 'POST', body: JSON.stringify({
    email: document.getElementById('email').value, senha: document.getElementById('senha').value})});
  if (r.ok) { const p = new URLSearchParams(location.search); location.href = p.get('redirect') || '/catalog'; }
  else { document.getElementById('msg').textContent = 'E-mail ou senha inválidos'; }
};
</script></body></html>"""


def _catalogo(atraso_ms: int = 0, link_categorias: bool = False) -> str:
    # com atraso, a lista inicial não mostra o produto exato: só aparece quando a busca responde
    itens = "".join(
        f'<a class="card" href="/catalog/{i}" data-sku="{escape(PRODUTOS[i]["sku"])}"'
        f'{" style=\"display:none\"" if atraso_ms and i == "32090" else ""}>'
        f'{escape(PRODUTOS[i]["nome"])}</a>' for i in ORDEM)
    extra = '<a href="/catalog/categorias">Categorias</a>' if link_categorias else ""
    return f"""<!doctype html><html><body>
<nav><a href="/catalog">Catálogo</a>{extra}</nav>
<input aria-label="Buscar por nome ou SKU" placeholder="Buscar por nome ou SKU" id="busca">
<div id="lista">{itens}</div>
<script>
document.getElementById('busca').oninput = (e) => {{
  const q = e.target.value.toLowerCase();
  setTimeout(() => document.querySelectorAll('.card').forEach(a => {{
    const ok = a.textContent.toLowerCase().includes(q) || a.dataset.sku.toLowerCase().includes(q);
    a.style.display = ok ? '' : 'none';
  }}), {atraso_ms});
}};
</script></body></html>"""


def _produto(pid: str) -> str:
    p = PRODUTOS[pid]
    specs = "".join(f"<div><small>{escape(k)}</small><div>{escape(v)}</div></div>" for k, v in p["specs"])
    return f"""<!doctype html><html><body>
<nav><a href="/catalog">Catálogo</a></nav>
<p>4 imagens disponíveis</p><button id="baixar">Baixar Todas</button>
<h1>{escape(p["nome"])}</h1>
<p>SKU: {escape(p["sku"])} | EAN: {escape(p["ean"])}</p>
<section><h3>Especificações Técnicas</h3>{specs}</section>
<section><h3>Fornecedor</h3><small>VENDIDO POR</small><div>Fratelli</div></section>
<div><button>Descrição</button><button>Meus Anúncios (0)</button><button>Histórico de Estoque</button></div>
<div id="aba">{escape(p["descricao"])}</div>
<button>Fale com o suporte</button>
<script>
document.getElementById('baixar').onclick = () => {{
  const a = document.createElement('a'); a.href = '/download/{pid}.zip'; a.download = 'fotos.zip';
  document.body.appendChild(a); a.click();
}};
</script></body></html>"""


class SiteFalso:
    def __init__(self, redirect_js=False, atraso_busca_ms=0, senha_desabilitada=False, link_categorias=False):
        self.redirect_js, self.atraso_busca_ms = redirect_js, atraso_busca_ms
        self.senha_desabilitada, self.link_categorias = senha_desabilitada, link_categorias
        self.logins = 0
        self.sessoes: set[str] = set()
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _sessao_ok(self) -> bool:
                c = self.headers.get("Cookie", "")
                return any(part.strip().removeprefix("sid=") in site.sessoes
                           for part in c.split(";") if part.strip().startswith("sid="))

            def _html(self, corpo: str, status=200):
                b = corpo.encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path == "/login":
                    return self._html(_LOGIN.replace("SENHA_ATTR", "disabled" if site.senha_desabilitada else ""))
                if not self._sessao_ok():
                    if site.redirect_js:  # app de página única: carrega e só então manda para o login
                        return self._html("<!doctype html><html><body><p>Carregando...</p><script>"
                                          "setTimeout(() => location.href='/login?redirect=' + location.pathname, 300)"
                                          "</script></body></html>")
                    self.send_response(302)
                    self.send_header("Location", "/login?redirect=" + u.path)
                    self.end_headers()
                    return
                if u.path in ("/", "/catalog"):
                    return self._html(_catalogo(site.atraso_busca_ms, site.link_categorias))
                if u.path.startswith("/catalog/") and u.path.split("/")[-1] in PRODUTOS:
                    return self._html(_produto(u.path.split("/")[-1]))
                if u.path.startswith("/download/"):
                    b = _zip_fotos()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", 'attachment; filename="fotos.zip"')
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers()
                    self.wfile.write(b)
                    return
                self._html("não encontrado", 404)

            def do_POST(self):
                dados = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if dados.get("email") == EMAIL and dados.get("senha") == SENHA:
                    site.logins += 1
                    sid = f"s{site.logins}"
                    site.sessoes.add(sid)
                    self.send_response(200)
                    self.send_header("Set-Cookie", f"sid={sid}; Path=/")
                    self.end_headers()
                else:
                    self.send_response(401)
                    self.end_headers()

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.servidor.server_address[1]}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def expirar_sessoes(self):
        self.sessoes.clear()

    def fechar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
