# Anúncios ML

Sistema que transforma o catálogo do seu fornecedor (planilha) em anúncios prontos para o Mercado Livre. Ele roda no seu computador e você o usa por um painel no navegador.

## O que o sistema faz

- Lê a planilha do fornecedor (`.xlsx` ou `.csv`) e mostra o que mudou: produtos novos, removidos e com custo alterado.
- Usa IA (Claude) para montar o rascunho de cada anúncio: categoria, título, descrição, ficha técnica e escolha das fotos.
- Calcula o preço pela sua margem, com comissão, frete e imposto, e nunca vai abaixo do piso em R$.
- Faz uma revisão automática das regras do Mercado Livre.
- Você aprova, edita ou rejeita cada rascunho. Nada é publicado sem a sua aprovação.
- Publica o anúncio **pausado** no Mercado Livre, com o SKU do fornecedor.
- Depois que você mapeia o anúncio na plataforma, ativa o anúncio.

## O que o sistema não faz

- Não cuida de pedidos, etiquetas, envio nem estoque depois do mapeamento. Isso é feito pela plataforma do fornecedor.
- Não baixa a planilha nem as fotos sozinho: você baixa e coloca nas pastas.
- Não faz o mapeamento na plataforma: você faz lá e depois avisa o painel.
- Não gera imagens por IA. As fotos vêm do fornecedor.

## 1. Instalar

Você precisa do Python 3.11 ou mais novo (https://www.python.org/downloads/).

1. Abra o terminal na pasta do projeto e crie o ambiente:

```bash
python -m venv .venv
```

2. Ative o ambiente (Linux/Mac):

```bash
source .venv/bin/activate
```

No Windows, use:

```bash
.venv\Scripts\activate
```

3. Instale o sistema:

```bash
pip install -e .
```

4. Instale o navegador usado pelo robô da WeDrop (uma vez só):

```bash
playwright install chromium
```

Sempre que abrir um terminal novo, ative o ambiente de novo (passo 2).

## 2. Criar o aplicativo no Mercado Livre

1. Entre em https://developers.mercadolivre.com.br com a sua conta de vendedor.
2. Crie um novo aplicativo.
3. No campo **URI de redirecionamento**, coloque um endereço, por exemplo `https://localhost/callback`. Ele não precisa abrir nada, mas **precisa ser exatamente igual** ao valor de `ML_REDIRECT_URI` no arquivo `.env`.
4. Anote o **Client ID** e o **Client Secret** do aplicativo.

## 3. Chave da Anthropic (Claude)

1. Crie uma conta em https://console.anthropic.com.
2. Adicione crédito e crie uma chave de API (menu de chaves de API).
3. Copie a chave. Ela começa com `sk-ant-`.

## 4. Preencher o `.env`

1. Copie o modelo:

```bash
cp .env.example .env
```

2. Abra o `.env` e preencha, sem espaços nem aspas:

```
ANTHROPIC_API_KEY=sua chave da Anthropic
ML_CLIENT_ID=Client ID do aplicativo
ML_CLIENT_SECRET=Client Secret do aplicativo
ML_REDIRECT_URI=o mesmo endereço cadastrado no aplicativo
WEDROP_EMAIL=seu e-mail de login na WeDrop
WEDROP_SENHA=sua senha da WeDrop
```

As duas linhas da WeDrop são opcionais: sem elas, o painel funciona, mas você baixa as fotos à mão.

Não compartilhe esse arquivo com ninguém.

## 5. Primeiro login no Mercado Livre

Você faz isso uma vez (e de novo se o acesso expirar).

1. Rode:

```bash
python -m anuncios.ml.login
```

2. O sistema mostra um endereço. Abra no navegador e autorize o aplicativo.
3. O navegador vai para o endereço de redirecionamento (a página pode dar erro, isso é normal). Copie o endereço **completo** da barra do navegador, ele contém `?code=...`.
4. Cole no terminal e aperte Enter. Aparece "Login concluído; tokens salvos."

## 6. Testar sem chaves (modo demonstração)

Para conhecer o painel sem gastar nada e sem tocar na sua conta, use o modo demo. Ele usa dados de mentira, não acessa a internet e guarda tudo em `data/demo/`.

Linux/Mac:

```bash
ANUNCIOS_DEMO=1 streamlit run src/anuncios/painel/app.py
```

Windows (PowerShell):

```bash
$env:ANUNCIOS_DEMO="1"; streamlit run src/anuncios/painel/app.py
```

Para usar o sistema de verdade, abra o painel sem essa variável:

```bash
streamlit run src/anuncios/painel/app.py
```

O painel abre no navegador, com cinco abas: Catálogo, Fotos pendentes, Aprovação, Mapeamento e Status.

## Rotina diária

1. Baixe a planilha do catálogo no site do fornecedor.
2. Salve a planilha na pasta `entrada/`.
3. No painel, aba **Catálogo**, escolha a planilha e clique em **Importar planilha**. Veja o relatório de mudanças.
4. Ainda no **Catálogo**, filtre, marque os produtos (até o tamanho do lote) e clique em **Analisar**.
5. Fotos e descrição: se a WeDrop estiver configurada no `.env`, o **Analisar** já busca, para cada produto, o `.zip` de fotos e a descrição/especificações na WeDrop antes de gerar o rascunho. A aba **Fotos pendentes** tem o botão **Baixar da WeDrop** para fazer isso sem analisar. Sem a WeDrop configurada, baixe o `.zip` de cada um na plataforma e salve em `entrada/imagens/` com o nome do SKU (veja a regra abaixo).
6. Aba **Aprovação**: confira cada rascunho (título, descrição, fotos, preço e lucro). Edite se quiser, depois clique em **Aprovar** ou **Rejeitar** (com o motivo). **Gerar de novo** refaz o rascunho. Problemas em vermelho bloqueiam a aprovação. Os marcados com [revisor IA] ou [IA] podem ser liberados por você marcando **Ignorar bloqueios do revisor (IA)** antes de aprovar; as regras fixas (título, descrição, preço abaixo do piso, EAN/SKU repetido etc.) nunca são liberadas.
7. Ainda em **Aprovação**, clique em **Publicar aprovados**. Os anúncios ficam pausados no Mercado Livre.
8. Na plataforma do fornecedor: rode a captação de anúncios e aceite a sugestão pelo SKU (mapeamento).
9. Volte ao painel, aba **Mapeamento**, e clique em **Mapeado** em cada anúncio. O sistema ativa o anúncio no Mercado Livre.

Importante: nunca deixe um anúncio ativo sem estar mapeado, senão a venda não será captada pela plataforma. O sistema só ativa depois do seu clique em Mapeado.

## Regra do nome das fotos

Para cada produto, salve o `.zip` de fotos assim:

```
entrada/imagens/{SKU}.zip
```

Exemplo: o produto de SKU `ABC123` usa o arquivo `entrada/imagens/ABC123.zip`. O nome tem que ser igual ao SKU, com `.zip`. A aba **Fotos pendentes** mostra o nome esperado de cada um.

## Ajustes em `config.toml`

Abra o arquivo `config.toml` em qualquer editor de texto. Salve e reinicie o painel para valer.

| Ajuste | O que significa |
|---|---|
| `tamanho_lote` | Quantos produtos você analisa por vez. Comece com 10 a 20. |
| `margem_alvo_pct` | Margem de lucro desejada sobre o preço de venda. `0.30` é 30%. |
| `margem_minima_rs` | Piso: lucro mínimo em reais por venda. O sistema avisa se o preço ficar abaixo disso. |
| `imposto_pct` | Imposto sobre a venda. `0.06` é 6%. |
| `listing_type_id` | Tipo de anúncio. `gold_special` é Clássico. `gold_pro` é Premium (comissão maior). |
| `[modelos]` | Qual modelo de IA faz cada tarefa (categoria, copy, ficha, imagens, revisor). Modelos mais fortes são melhores e mais caros. |
| `termos_proibidos_titulo` | Palavras que não podem aparecer no título (por exemplo, "frete grátis"). |
| `termos_licenciados` | Marcas e personagens que o revisor sinaliza para você decidir na aprovação. |
| `[caminhos]` | Onde ficam o banco de dados, o login e as pastas de planilhas e fotos. Normalmente não precisa mexer. |

## O que cada status significa

| Status | Significado |
|---|---|
| `em_analise` | O produto foi escolhido e a IA está montando o rascunho (ou travou e dá para marcar de novo). |
| `rascunho` | Rascunho pronto, esperando a sua aprovação. Se a publicação foi recusada porque o custo mudou e o lucro ficou abaixo do piso (ou surgiu um alerta no catálogo), o anúncio volta para cá com o motivo. |
| `aprovado` | Você aprovou. Está pronto para publicar. |
| `rejeitado` | Você rejeitou, **ou** o SKU já tem um anúncio seu no ML feito fora do sistema (veja "Anúncios antigos" abaixo). Não será publicado. Para mudar de ideia, use **Reabrir** em "Rejeitados" na aba Aprovação (volta para `em_analise`). |
| `publicado_pausado` | Criado no Mercado Livre, ainda pausado. |
| `aguardando_mapeamento` | Esperando você mapear na plataforma e clicar em Mapeado. |
| `mapeado` | Você marcou como mapeado. Se a ativação falhou (inclusive por lucro abaixo do piso com o custo atual), aparece o motivo e o botão **Ativar**. |
| `ativo` | Anúncio no ar e mapeado. |
| `erro_publicacao` | Falha ao publicar. Veja o erro na aba Mapeamento: **Tentar de novo**, **Voltar para rascunho** (se ainda não há item no ML) ou **Descartar item no ML** (se já há item). |

### Anúncios antigos com o mesmo SKU

Se você já tem um anúncio no Mercado Livre (ativo ou pausado) com o SKU do fornecedor, feito à mão ou por outra ferramenta, o sistema **não cria outro anúncio desse produto e não mexe no antigo**. O ML proíbe anúncios duplicados do mesmo produto pelo mesmo vendedor. A checagem acontece logo no "Analisar", antes de gastar IA: o produto vai para `rejeitado` com o número do anúncio antigo no motivo. Anúncios antigos **finalizados** no ML não contam. Se quiser que o sistema crie um anúncio novo, finalize o antigo no ML e use **Reabrir**.

## Robô da WeDrop

Com `WEDROP_EMAIL` e `WEDROP_SENHA` no `.env`, o sistema usa um navegador invisível para:

1. Entrar na WeDrop (a sessão fica salva em `data/wedrop_sessao.json`; não faz login a cada produto).
2. Buscar cada SKU no Catálogo e abrir a página cujo **SKU é exatamente o mesmo** (a busca pode trazer produtos parecidos).
3. Clicar em **Baixar Todas** e salvar como `entrada/imagens/{SKU}.zip`.
4. Guardar a **Descrição** e as **Especificações Técnicas**, que os agentes usam como fatos do fornecedor.

Ele vai um produto por vez, com pausa de alguns segundos, e só busca o que falta. Se um SKU não for achado, aparece um aviso e o resto segue. Se a WeDrop recusar o login, aparece um erro pedindo para conferir o `.env`.

Se a WeDrop mudar o site, o robô pode parar de achar os botões; nesse caso, volte a baixar à mão e avise quem mantém o sistema.

Confira os termos de uso da WeDrop sobre acesso automatizado.

## Problemas comuns

- **Erro de login ou token expirado**: rode o login de novo (passo 5).

```bash
python -m anuncios.ml.login
```

- **`erro_publicacao`**: leia a mensagem na aba **Mapeamento**, em "Erros de publicação". Se for falha passageira, clique em **Tentar de novo**. Se o rascunho precisa de correção e ainda não existe item no Mercado Livre, clique em **Voltar para rascunho**, corrija e aprove de novo. Se já existe item (o painel avisa "O item pode estar ativo no ML"), confira no painel do Mercado Livre e, para recomeçar, clique em **Descartar item no ML**: o item é fechado no Mercado Livre (definitivo) e o anúncio volta para rascunho.
- **"Faltam variáveis no arquivo .env"** ao abrir o painel: preencha no `.env` as variáveis listadas na mensagem (passo 4) e reinicie o painel.
- **Planilha inválida**: confira se é o arquivo baixado do fornecedor, sem alterações nas colunas.
- **Anúncio sem fotos**: salve o `.zip` na pasta certa, com o nome certo, e ele sai da lista de Fotos pendentes.
- **Custo de IA**: a aba **Status** mostra o custo estimado em dólares.

## Como o painel é (capturas de tela)

Catálogo:

![Catálogo](docs/screenshots/painel-catalogo.png)

Fotos pendentes:

![Fotos pendentes](docs/screenshots/painel-fotos-pendentes.png)

Aprovação:

![Aprovação](docs/screenshots/painel-aprovacao.png)

Mapeamento:

![Mapeamento](docs/screenshots/painel-mapeamento.png)

Status:

![Status](docs/screenshots/painel-status.png)
