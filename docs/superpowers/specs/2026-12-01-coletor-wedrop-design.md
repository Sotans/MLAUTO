# Coletor WeDrop — Design (aprovado em 2026-12-01)

## Intenção
Eliminar o download manual dos .zip de fotos e dar aos agentes fatos reais do produto
(descrição e especificações), que hoje faltam e deixam título, descrição e ficha rasos.

## Fatos da plataforma (prints e gravação do usuário)
- Login: `https://dash.wedrop.com.br/login`, campos "E-mail:" e "Senha", botão "Entrar". Sem captcha visível.
- Catálogo: link "Catálogo"; campo "Buscar por nome ou SKU" filtra os produtos; resultado é link para `/catalog/{id}`
  (id interno ≠ SKU).
- Página do produto: texto "SKU: <sku> | EAN: <ean>", bloco "Especificações Técnicas" (pares rótulo/valor),
  abas "Descrição" / "Meus Anúncios" / "Histórico de Estoque", botão "Baixar Todas" (gera download).

## Comportamento
1. Para cada SKU: busca no catálogo, abre resultados até achar a página cujo "SKU:" é **igual** ao pedido.
2. Baixa o "Baixar Todas" para `entrada/imagens/{SKU}.zip`; guarda descrição e especificações no banco.
3. Roda automaticamente no "Analisar" (antes do rascunho, só o que faltar) e por um botão
   "Baixar da WeDrop" na aba Fotos pendentes.
4. Descrição e especificações vão aos agentes como fatos do fornecedor.

## Restrições
- Roda no PC do usuário; credenciais em `.env` (`WEDROP_EMAIL`, `WEDROP_SENHA`), opcionais.
- Sessão salva (sem login a cada produto); um produto por vez com pausa (padrão 3 s); navegador sem janela.
- SKU não achado / botão ausente: registra e segue. Login recusado: interrompe o lote com mensagem clara.
- Modo demo: coletor simulado. Nenhuma credencial em logs.

## Abordagens
Única sensata: automação do navegador (Playwright) sobre a interface, com os seletores gravados pelo usuário.
API interna da plataforma foi descartada (não documentada, exigiria engenharia reversa da conta do usuário).

## Fora do escopo
Melhorias de título/fotos/preço da revisão de agentes (próxima etapa); vídeos.
