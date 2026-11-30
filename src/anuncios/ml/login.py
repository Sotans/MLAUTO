"""Login interativo: python -m anuncios.ml.login"""
import os
from urllib.parse import parse_qs, urlparse

import httpx
from dotenv import load_dotenv

from anuncios.config import carregar_config
from anuncios.ml.auth import TokenStore


def extrair_code(url_retorno: str) -> str:
    codes = parse_qs(urlparse(url_retorno.strip()).query).get("code")
    if not codes:
        raise ValueError("A URL colada não contém o parâmetro 'code'.")
    return codes[0]


def main() -> None:
    load_dotenv()
    caminho = carregar_config().caminhos.tokens_ml
    with httpx.Client(timeout=30) as http:
        store = TokenStore(
            caminho,
            os.environ["ML_CLIENT_ID"],
            os.environ["ML_CLIENT_SECRET"],
            os.environ["ML_REDIRECT_URI"],
            http,
        )
        print("Abra esta URL no navegador e autorize o aplicativo:\n")
        print(store.url_autorizacao())
        code = extrair_code(input("\nCole aqui a URL de retorno: "))
        store.trocar_codigo(code)
    print("Login concluído; tokens salvos.")


if __name__ == "__main__":
    main()
