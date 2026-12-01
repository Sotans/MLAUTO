"""Uma função por aba do painel; cada uma recebe as `Dependencias`."""
from decimal import Decimal
from pathlib import Path

import streamlit as st

from anuncios import fluxo
from anuncios.agentes.esquemas import Rascunho
from anuncios.agentes.gerador import Dependencias, gerar_rascunho
from anuncios.catalogo.importador import PlanilhaInvalida
from anuncios.catalogo.sincronizar import sincronizar
from anuncios.db import Status
from anuncios.imagens import skus_sem_fotos
from anuncios.wedrop.coletor import LoginRecusado
from anuncios.wedrop.servico import coletar_lote
from anuncios.painel.estilo import (
    alertas_relevantes, barra_preco_html, nome_status, nomes_alertas, reais)

_EXTENSOES = {".xlsx", ".csv"}


def avisar(tipo: str, texto: str) -> None:
    """Guarda uma mensagem para aparecer depois do próximo rerun."""
    st.session_state.setdefault("flash", []).append((tipo, texto))


def mostrar_avisos() -> None:
    for tipo, texto in st.session_state.pop("flash", []):
        getattr(st, tipo)(texto)


def executar(acao, *args, **kw) -> bool:
    """Roda uma ação do fluxo traduzindo falhas em avisos; True se deu certo."""
    try:
        acao(*args, **kw)
        return True
    except fluxo.TransicaoInvalida as e:
        avisar("warning", str(e))
    except Exception as e:  # noqa: BLE001 - qualquer falha deve aparecer ao operador
        avisar("error", f"{type(e).__name__}: {e}")
    return False


# ---------------------------------------------------------------- Catálogo

def _arquivos_entrada(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    return sorted(p for p in pasta.iterdir() if p.is_file() and p.suffix.lower() in _EXTENSOES)


def _mostrar_relatorio(rel) -> None:
    st.success(f"Importação concluída: {len(rel.novos)} novos, {len(rel.removidos)} removidos, "
               f"{len(rel.custo_alterado)} com custo alterado, "
               f"{len(rel.disponibilidade_alterada)} com disponibilidade alterada, "
               f"{rel.total_alertas} alertas.")
    if rel.ativos_afetados:
        st.error("Anúncios no Mercado Livre (ativos ou pausados) afetados pela importação "
                 "(revise preço/estoque): "
                 + ", ".join(rel.ativos_afetados))
    if rel.custo_alterado:
        st.dataframe([{"SKU": s, "custo anterior": str(a), "custo novo": str(n)}
                      for s, a, n in rel.custo_alterado], hide_index=True)


def _importar(deps: Dependencias) -> None:
    arquivos = _arquivos_entrada(deps.cfg.caminhos.entrada)
    if not arquivos:
        st.info(f"Nenhuma planilha .xlsx ou .csv em {deps.cfg.caminhos.entrada}/. "
                "Salve o arquivo do fornecedor nessa pasta.")
        return
    escolhido = st.selectbox("Planilha do fornecedor", arquivos, format_func=lambda p: p.name, key="planilha")
    if st.button("Importar planilha"):
        try:
            st.session_state["relatorio"] = sincronizar(deps.banco, escolhido)
        except PlanilhaInvalida as e:
            st.session_state.pop("relatorio", None)
            avisar("error", f"Planilha inválida: {e}")
        except Exception as e:  # noqa: BLE001
            avisar("error", f"Falha ao importar: {type(e).__name__}: {e}")
        st.rerun()
    if "relatorio" in st.session_state:
        _mostrar_relatorio(st.session_state["relatorio"])


def _coletar_wedrop(deps: Dependencias, skus: list[str]) -> None:
    """Baixa da WeDrop o que faltar (fotos, descrição); falhas viram avisos e não param o fluxo."""
    if not deps.coletor or not skus:
        return
    barra = st.progress(0.0, text="Buscando fotos e descrição na WeDrop...")

    def progresso(i: int, total: int, sku: str) -> None:
        barra.progress((i - 1) / total, text=f"WeDrop: {sku} ({i}/{total})")

    try:
        resultado = coletar_lote(skus, deps, progresso=progresso)
    except LoginRecusado as e:
        avisar("error", str(e))
        return
    except Exception as e:  # noqa: BLE001 - o navegador pode faltar ou a WeDrop pode estar fora do ar
        avisar("error", f"Coleta na WeDrop falhou: {type(e).__name__}: {e}")
        return
    finally:
        barra.empty()
    for sku, erro in resultado:
        if erro:
            avisar("warning", f"WeDrop, {sku}: {erro}")
    ok = sum(1 for _, erro in resultado if not erro)
    if ok:
        avisar("success", f"WeDrop: {ok} produto(s) com fotos e descrição baixadas.")


def _analisar(deps: Dependencias, skus: list[str], existentes: dict) -> None:
    lote = skus[:deps.cfg.tamanho_lote]
    if len(skus) > len(lote):
        avisar("warning", f"Lote limitado a {len(lote)} produtos; {len(skus) - len(lote)} ficaram de fora.")
    _coletar_wedrop(deps, lote)
    barra = st.progress(0.0, text="Analisando...")
    erros = []
    for i, sku in enumerate(lote, 1):
        barra.progress((i - 1) / len(lote), text=f"Analisando {sku} ({i}/{len(lote)})")
        try:
            aid = existentes[sku] if sku in existentes else deps.banco.criar_anuncio(sku)
            gerar_rascunho(aid, deps)
        except Exception as e:  # noqa: BLE001 - um produto com erro não para o lote
            erros.append((sku, f"{type(e).__name__}: {e}"))
    barra.progress(1.0, text="Análise concluída")
    st.session_state["erros_analise"] = erros
    avisar("success", f"{len(lote) - len(erros)} de {len(lote)} rascunhos gerados.")
    st.session_state.pop("selecao", None)
    st.rerun()


def aba_catalogo(deps: Dependencias) -> None:
    _importar(deps)
    for sku, msg in st.session_state.pop("erros_analise", []):
        st.error(f"{sku}: {msg}")
    produtos = deps.banco.produtos(somente_disponiveis=True)
    if not produtos:
        st.info("Nenhum produto disponível. Importe a planilha do fornecedor.")
        return
    anuncios = {a.sku: a for a in deps.banco.anuncios()}
    c1, c2, c3 = st.columns(3)
    cats = c1.multiselect("Categoria do fornecedor", sorted({p.categoria_fornecedor for p in produtos}),
                          placeholder="Todas")
    forns = c2.multiselect("Fornecedor", sorted({p.fornecedor for p in produtos}), placeholder="Todos")
    so_alertas = c3.checkbox("Somente com alertas")
    filtrados = [p for p in produtos
                 if (not cats or p.categoria_fornecedor in cats) and (not forns or p.fornecedor in forns)
                 and (not so_alertas or alertas_relevantes(p.alertas))]
    st.dataframe([{
        "SKU": p.sku, "Produto": p.nome, "Categoria": p.categoria_fornecedor, "Fornecedor": p.fornecedor,
        "Custo": float(p.custo), "Alertas": nomes_alertas(p.alertas),
        "Anúncio": nome_status(anuncios[p.sku].status) if p.sku in anuncios else "",
    } for p in filtrados], hide_index=True, width="stretch",
        column_config={"Custo": st.column_config.NumberColumn("Custo", format="R$ %.2f")})
    st.caption(f"{len(filtrados)} de {len(produtos)} produtos disponíveis")
    # só quem ainda não tem anúncio, ou ficou parado em análise por falha, pode ser analisado
    nomes = {p.sku: p.nome for p in produtos}
    candidatos = [p.sku for p in filtrados
                  if p.sku not in anuncios or anuncios[p.sku].status == Status.em_analise]
    selecao = st.multiselect(f"Produtos para analisar (até {deps.cfg.tamanho_lote} por vez)",
                             candidatos, key="selecao", placeholder="Escolha os produtos",
                             format_func=lambda s: f"{s} - {nomes.get(s, '')}"[:90])
    if st.button("Analisar", disabled=not selecao):
        _analisar(deps, selecao, {s: a.id for s, a in anuncios.items() if a.status == Status.em_analise})


# ---------------------------------------------------------------- Fotos pendentes

def aba_fotos(deps: Dependencias) -> None:
    skus = [a.sku for a in deps.banco.anuncios(Status.em_analise) + deps.banco.anuncios(Status.rascunho)]
    faltando = skus_sem_fotos(deps.cfg.caminhos.imagens, skus)
    sem_texto = [s for s in skus if deps.banco.conteudo(s) is None]
    if deps.coletor:
        if faltando or sem_texto:
            st.write(f"{len(faltando)} produto(s) sem fotos e {len(sem_texto)} sem a descrição do fornecedor.")
            if st.button("Baixar da WeDrop", type="primary",
                         help="Entra na WeDrop, busca cada SKU e baixa o .zip de fotos e a descrição."):
                _coletar_wedrop(deps, skus)
                st.rerun()
    else:
        st.caption("Para baixar automaticamente, coloque WEDROP_EMAIL e WEDROP_SENHA no arquivo .env "
                   "e reinicie o painel.")
    if not faltando:
        st.success("Nenhum anúncio em análise ou rascunho está sem fotos.")
        return
    st.info(f"Ou baixe o .zip na plataforma e salve em {deps.cfg.caminhos.imagens}/ com o nome {{SKU}}.zip")
    nomes = {p.sku: p.nome for p in deps.banco.produtos()}
    st.dataframe([{"SKU": s, "Produto": nomes.get(s, ""), "Arquivo esperado": f"{s}.zip"}
                  for s in faltando], hide_index=True, width="stretch")


# ---------------------------------------------------------------- Aprovação

def _fotos(imagens: list[str]) -> None:
    ok = [i for i in imagens[:7] if i.startswith(("http://", "https://")) or Path(i).is_file()]
    if not ok:
        st.caption("Sem fotos para mostrar. Baixe o .zip na aba Fotos pendentes.")
        return
    st.image(ok[0], width="stretch", caption="Foto principal")
    if len(ok) > 1:
        st.image(ok[1:], width=72)


_ORIGEM = {"revisor": " [revisor IA]", "gerador": " [IA]"}


def _problemas(r: Rascunho) -> None:
    bloqueios = [p for p in r.problemas if p.severidade == "bloqueia"]
    destaques = [p for p in r.problemas if p.severidade != "bloqueia" and p.destaque]
    avisos = [p for p in r.problemas if p.severidade != "bloqueia" and not p.destaque]
    if not r.problemas:
        st.success("Nenhum problema encontrado pelas regras e pelo revisor.")
    for p in bloqueios:
        st.error(f"{p.campo}: {p.mensagem}{_ORIGEM.get(p.origem, '')}")
    for p in destaques:  # calculados pelo sistema: sem a etiqueta de IA
        st.warning(f"**Atenção:** {p.campo}: {p.mensagem}")
    for p in avisos:
        st.warning(f"{p.campo}: {p.mensagem}{_ORIGEM.get(p.origem, '')}")


def _origem_legivel(a) -> str:
    if a.origem == "mesmo_ean":
        return f"por {a.vendedores} anúncios com o mesmo EAN" if a.vendedores else "anúncios com o mesmo EAN"
    return {"planilha": "planilha", "fornecedor": "fornecedor", "foto": "pela foto"}.get(a.origem or "", "—")


def _ficha(r: Rascunho) -> None:
    if not r.atributos:
        return
    st.markdown("##### Ficha técnica")
    st.dataframe([{"Atributo": a.nome or a.id, "Valor": a.value_name, "Origem": _origem_legivel(a)}
                  for a in r.atributos], hide_index=True, width="stretch")
    if any(a.origem in ("foto", "mesmo_ean") for a in r.atributos):
        st.caption("Confira os valores que vieram da foto ou de outros anúncios antes de aprovar.")


def _cartao(deps: Dependencias, a) -> None:
    r = Rascunho.model_validate(a.rascunho)
    produto = deps.banco.produto(a.sku)
    with st.expander(f"{r.titulo}  ({a.sku})", expanded=True):
        if a.erro:
            st.error(a.erro)
        col_foto, col_dados = st.columns([1, 2], gap="large")
        with col_foto:
            _fotos(r.imagens)
        with col_dados:
            titulo = st.text_input("Título (até 60 caracteres)", r.titulo,
                                   key=f"titulo_{a.id}")
            if r.palavras_chave:
                st.caption("Palavras-chave usadas: " + ", ".join(r.palavras_chave))
            if r.palavras_descartadas:
                st.caption("Termos dos concorrentes descartados: " + "; ".join(
                    f"{d.get('termo')} ({d.get('motivo')})" for d in r.palavras_descartadas))
            descricao = st.text_area("Descrição", r.descricao, key=f"descricao_{a.id}", height=140)
            try:
                atual = float(Decimal(str(r.preco["preco"])))
            except Exception:  # noqa: BLE001
                atual = 0.0
            preco = st.number_input("Preço de venda (R$)", min_value=0.0, value=atual, step=0.10,
                                    format="%.2f", key=f"preco_{a.id}",
                                    help="Ao aprovar, a margem é recalculada com o custo atual do fornecedor.")
            st.markdown(barra_preco_html(r.preco), unsafe_allow_html=True)
            if r.preco.get("abaixo_do_piso"):
                st.error("Preço abaixo do piso de margem")
            if produto is not None:
                st.caption(f"Custo atual do fornecedor: {reais(produto.custo)}")
        _ficha(r)
        st.markdown("##### Conferência")
        _problemas(r)
        motivo = st.text_input("Motivo da rejeição (opcional)", key=f"motivo_{a.id}")
        b1, b2, b3 = st.columns(3)
        liberar = b1.checkbox("Ignorar bloqueios do revisor (IA)", key=f"liberar_{a.id}",
                              help="Só os apontados pela IA; as regras fixas continuam bloqueando.")
        if b1.button("Aprovar", key=f"aprovar_{a.id}", type="primary"):
            novo = {**r.preco, "preco": f"{Decimal(str(preco)):.2f}"}
            editado = r.model_copy(update={"titulo": titulo, "descricao": descricao, "preco": novo})
            if executar(fluxo.aprovar, a.id, deps, rascunho_editado=editado, liberar_revisor=liberar):
                avisar("success", f"{a.sku} aprovado.")
            st.rerun()
        if b2.button("Rejeitar", key=f"rejeitar_{a.id}"):
            if executar(fluxo.rejeitar, a.id, deps, motivo.strip() or "Rejeitado pelo operador"):
                avisar("success", f"{a.sku} rejeitado.")
            st.rerun()
        if b3.button("Gerar de novo", key=f"regerar_{a.id}"):
            try:
                gerar_rascunho(a.id, deps)
                avisar("success", f"Novo rascunho gerado para {a.sku}.")
            except Exception as e:  # noqa: BLE001
                avisar("error", f"{a.sku}: {type(e).__name__}: {e}")
            st.rerun()


def aba_aprovacao(deps: Dependencias) -> None:
    rascunhos = deps.banco.anuncios(Status.rascunho)
    if not rascunhos:
        st.info("Nenhum rascunho aguardando aprovação.")
    for a in rascunhos:
        _cartao(deps, a)
    rejeitados = deps.banco.anuncios(Status.rejeitado)
    if rejeitados:
        with st.expander(f"Rejeitados ({len(rejeitados)})"):
            for a in rejeitados:
                c1, c2 = st.columns([5, 1])
                c1.markdown(f"**{_titulo(a)}** (`{a.sku}`): {a.erro or ''}")
                if c2.button("Reabrir", key=f"reabrir_{a.id}",
                             help="Volta para em_analise; analise de novo na aba Catálogo."):
                    if executar(fluxo.reabrir, a.id, deps):
                        avisar("success", f"{a.sku} reaberto; analise de novo na aba Catálogo.")
                    st.rerun()
    aprovados = deps.banco.anuncios(Status.aprovado)
    st.divider()
    st.write(f"{len(aprovados)} anúncio(s) aprovado(s) prontos para publicar (ficam pausados no ML).")
    if st.button("Publicar aprovados", disabled=not aprovados):
        for a in aprovados:
            executar(fluxo.publicar, a.id, deps)
        avisar("info", "Publicação concluída; confira falhas na aba Mapeamento.")
        st.rerun()


# ---------------------------------------------------------------- Mapeamento

_PASSOS = """1. Na plataforma, rode a captação de anúncios.
2. Aceite a sugestão pelo SKU.
3. Volte aqui e clique em Mapeado."""


def _titulo(a) -> str:
    return (a.rascunho or {}).get("titulo", "(sem título)")


def aba_mapeamento(deps: Dependencias) -> None:
    aguardando = deps.banco.anuncios(Status.aguardando_mapeamento)
    st.subheader("Aguardando mapeamento")
    if not aguardando:
        st.info("Nenhum anúncio aguardando mapeamento.")
    else:
        st.markdown(_PASSOS)
    for a in aguardando:
        c1, c2, c3 = st.columns([4, 2, 1])
        c1.markdown(f"**{_titulo(a)}**  \nItem ML: `{a.ml_item_id}`")
        c2.code(a.sku, language=None)
        if c3.button("Mapeado", key=f"mapeado_{a.id}"):
            if executar(fluxo.marcar_mapeado, a.id, deps):
                novo = deps.banco.anuncio(a.id)
                if novo.status == Status.ativo:
                    avisar("success", f"{a.sku} ativado.")
                else:
                    avisar("warning", f"{a.sku} mapeado, mas não ativado: {novo.erro}")
            st.rerun()
    st.subheader("Mapeados, ainda não ativos")
    mapeados = deps.banco.anuncios(Status.mapeado)
    if not mapeados:
        st.caption("Nenhum anúncio mapeado esperando ativação.")
    for a in mapeados:
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"**{_titulo(a)}** (`{a.sku}`, `{a.ml_item_id}`)")
        if a.erro:
            c1.error(a.erro)
        if c2.button("Ativar", key=f"ativar_{a.id}"):
            if executar(fluxo.ativar, a.id, deps):
                avisar("success", f"{a.sku} ativado.")
            st.rerun()
    st.subheader("Erros de publicação")
    com_erro = deps.banco.anuncios(Status.erro_publicacao)
    if not com_erro:
        st.caption("Nenhum erro de publicação.")
    for a in com_erro:
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"**{_titulo(a)}** (`{a.sku}`" + (f", `{a.ml_item_id}`" if a.ml_item_id else "") + ")")
        c1.error(a.erro or "Erro desconhecido")
        if a.ml_item_id:
            c1.warning("O item pode estar ativo no ML — confira no painel do Mercado Livre")
        if c2.button("Tentar de novo", key=f"retentar_{a.id}"):
            executar(fluxo.publicar, a.id, deps)
            st.rerun()
        if a.ml_item_id:
            if c2.button("Descartar item no ML", key=f"descartar_{a.id}",
                         help="Fecha o item no Mercado Livre (definitivo) e volta para rascunho."):
                if executar(fluxo.descartar_item, a.id, deps):
                    avisar("success", f"{a.sku}: item fechado no ML; anúncio voltou para rascunho.")
                st.rerun()
        elif c2.button("Voltar para rascunho", key=f"voltar_{a.id}"):
            if executar(fluxo.voltar_para_rascunho, a.id, deps):
                avisar("success", f"{a.sku} voltou para rascunho.")
            st.rerun()


# ---------------------------------------------------------------- Status

def aba_status(deps: Dependencias) -> None:
    anuncios = deps.banco.anuncios()
    contagem = {s: 0 for s in Status}
    custo_total = 0.0
    for a in anuncios:
        contagem[a.status] += 1
        custo_total += float((a.rascunho or {}).get("custo_llm_usd") or 0.0)
    cols = st.columns(3)
    for i, (s, n) in enumerate(contagem.items()):
        cols[i % 3].metric(nome_status(s), str(n))
    c1, c2 = st.columns(2)
    c1.metric("Gasto com IA nesta sessão (US$)", f"{getattr(deps.llm, 'custo_usd', 0.0):.4f}")
    c2.metric("Gasto com IA nos rascunhos atuais (US$)", f"{custo_total:.4f}")
    st.subheader("Últimos eventos")
    eventos = deps.banco.eventos_recentes(50)
    if eventos:
        st.dataframe([{"Quando": e["em"][:19].replace("T", " "), "SKU": e["sku"],
                       "De": nome_status(e["de_status"]) if e["de_status"] else "", "Para": nome_status(e["para_status"]), "Detalhe": e["detalhe"]}
                      for e in eventos], hide_index=True, width="stretch")
    else:
        st.info("Nenhum evento ainda.")
