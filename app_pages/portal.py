"""PÁGINA: INÍCIO — portal com os sistemas disponíveis ao usuário."""
import streamlit as st

from ui_comum import icone, RODAPE_HTML, VERSAO

st.markdown(f"### {icone('home', 20, '#1C5A8A')} SISTEMAS INTEGRADOS", unsafe_allow_html=True)
st.caption("Você tem acesso a mais de um sistema. Selecione onde quer trabalhar.")

usuario = st.session_state.get("usuario", {})
admin = bool(usuario.get("admin"))

# Cada cartão só aparece com a permissão marcada (admin vê tudo).
# O PF agora também é uma permissão: quem não tem a marca não vê o cartão
# nem as páginas do PF.
tem_pf = admin or usuario.get("acesso_pf")
tem_dacm = admin or usuario.get("acesso_dacm")
tem_conciliador = admin or usuario.get("acesso_conciliador")
tem_glosa = admin or usuario.get("acesso_glosa")
tem_cobranca = admin or usuario.get("acesso_contas_receber")
tem_ponto = admin or usuario.get("acesso_ponto")
tem_contratos = admin or usuario.get("acesso_contratos")
tem_auditoria = admin or usuario.get("acesso_auditoria")
tem_painel = admin or usuario.get("acesso_painel")

linhas = [
    [("pf", tem_pf), ("dacm", tem_dacm), ("conciliador", tem_conciliador)],
    [("glosa", tem_glosa), ("cobranca", tem_cobranca), ("ponto", tem_ponto)],
    [("contratos", tem_contratos), ("auditoria", tem_auditoria), ("painel", tem_painel)],
    [("quitacao", admin)],
]


def desenhar_cartao(chave: str) -> None:
    with st.container(border=True, height=190):
        if chave == "pf":
            st.markdown(f"{icone('play-circle', 22, '#1C5A8A')} "
                        f"**Atualização da Posição Financeira**", unsafe_allow_html=True)
            st.caption("Integração automática WPD-26 + Não Identificado.")
            if st.button("Abrir Atualização PF", type="tertiary"):
                st.switch_page("app_pages/processamento.py")
        elif chave == "dacm":
            st.markdown(f"{icone('file-spreadsheet', 22, '#1C5A8A')} "
                        f"**DACM × FATURAMENTO**", unsafe_allow_html=True)
            st.caption("Conferência de guias entre os DACMs e o faturamento.")
            st.link_button(label="Abrir DACM × FATURAMENTO",
                           url="https://nexflow.ia.br/dacm/login", type="tertiary")
        elif chave == "conciliador":
            st.markdown(f"{icone('arrow-left-right', 22, '#1C5A8A')} "
                        f"**Conciliador de Convênios**", unsafe_allow_html=True)
            st.caption("Conciliação entre os arquivos DACM e BAIXAS dos convênios.")
            st.link_button(label="Abrir Conciliador",
                           url="https://nexflow.ia.br/conciliador/login", type="tertiary")
        elif chave == "glosa":
            st.markdown(f"{icone('list', 22, '#1C5A8A')} **Recursos de Glosa**",
                        unsafe_allow_html=True)
            st.caption("Fila de glosas e demonstrativos (DACM) da Amil.")
            st.link_button(label="Abrir Recursos de Glosa",
                           url="https://nexflow.ia.br/glosa/login", type="tertiary")
        elif chave == "cobranca":
            st.markdown(f"{icone('hand-coins', 22, '#1C5A8A')} **Cobrança**",
                        unsafe_allow_html=True)
            st.caption("Do registro ao recebimento, convênio a convênio.")
            st.link_button(label="Abrir Cobrança",
                           url="https://nexflow.ia.br/cobranca/login", type="tertiary")
        elif chave == "ponto":
            st.markdown(f"{icone('clock', 22, '#1C5A8A')} **Controle de Ponto**",
                        unsafe_allow_html=True)
            st.caption("Seu banco de horas, atrasos, férias e pendências.")
            if st.button("Abrir Controle de Ponto", type="tertiary"):
                st.switch_page("app_pages/ponto.py")
        elif chave == "contratos":
            st.markdown(f"{icone('scroll-text', 22, '#1C5A8A')} **Contratos**",
                        unsafe_allow_html=True)
            st.caption("Busca nos contratos dos convênios do Hospital Israelita.")
            st.link_button(label="Abrir Contratos",
                           url="https://nexflow.ia.br/contratos/entrar", type="tertiary")
        elif chave == "auditoria":
            st.markdown(f"{icone('list', 22, '#1C5A8A')} "
                        f"**Auditoria pré-envio**", unsafe_allow_html=True)
            st.caption("Confira o XML da Amil antes do envio: códigos, "
                       "unidades e preços.")
            st.link_button(label="Abrir Auditoria pré-envio",
                           url="https://nexflow.ia.br/auditoria/entrar", type="tertiary")
        elif chave == "painel":
            st.markdown(f"{icone('layout-dashboard', 22, '#1C5A8A')} "
                        f"**Painel de Gestão**", unsafe_allow_html=True)
            st.caption("Atendimentos do hospital: visão executiva, fluxo e diretoria.")
            st.link_button(label="Abrir Painel de Gestão",
                           url="https://nexflow.ia.br/painel/", type="tertiary")
        elif chave == "quitacao":
            st.markdown(f"{icone('scroll-text', 22, '#1C5A8A')} "
                        f"**Quitação no Fathos**", unsafe_allow_html=True)
            st.caption("Acompanhe os lotes do robô e baixe o DACM atualizado.")
            if st.button("Abrir Quitação no Fathos", type="tertiary"):
                st.switch_page("app_pages/quitacao.py")


algum = False
for indice, linha in enumerate(linhas):
    cartoes = [chave for chave, liberado in linha if liberado]
    if not cartoes:
        continue
    algum = True
    if indice == 2:
        st.markdown(
            "<style>.st-key-linha_cartoes3 { margin-top: -1rem; }</style>",
            unsafe_allow_html=True,
        )
        with st.container(key="linha_cartoes3"):
            colunas = st.columns(3)
            for coluna, chave in zip(colunas, cartoes):
                with coluna:
                    desenhar_cartao(chave)
    else:
        colunas = st.columns(3)
        for coluna, chave in zip(colunas, cartoes):
            with coluna:
                desenhar_cartao(chave)

if not algum:
    st.info("Seu usuário ainda não tem nenhuma plataforma liberada. "
            "Fale com o administrador do NexFlow.")

st.markdown(
    f'<div class="app-footer">{RODAPE_HTML}</div>',
    unsafe_allow_html=True,
)
