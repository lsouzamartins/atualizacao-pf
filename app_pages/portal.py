"""PÁGINA: INÍCIO — portal com os sistemas disponíveis ao usuário."""
import streamlit as st

from ui_comum import icone, VERSAO

st.markdown(f"### {icone('home', 20, '#1C5A8A')} SISTEMAS INTEGRADOS", unsafe_allow_html=True)
st.caption("Você tem acesso a mais de um sistema. Selecione onde quer trabalhar.")

usuario = st.session_state.get("usuario", {})

c1, c2, c3 = st.columns(3)
with c1:
    with st.container(border=True):
        st.markdown(f"{icone('play-circle', 22, '#1C5A8A')} **Atualização da Posição Financeira**",
                    unsafe_allow_html=True)
        st.caption("Integração automática WPD-26 + Não Identificado.")
        if st.button("Abrir Atualização PF", type="tertiary"):
            st.switch_page("app_pages/processamento.py")
with c2:
    with st.container(border=True):
        st.markdown(f"{icone('file-spreadsheet', 22, '#1C5A8A')} **DACM × FATURAMENTO**",
                    unsafe_allow_html=True)
        st.caption("Conferência de guias entre os DACMs e o faturamento.")
        st.link_button(label="Abrir DACM × FATURAMENTO",
                       url="https://nexflow.ia.br/dacm/", type="tertiary")
with c3:
    with st.container(border=True):
        st.markdown(f"{icone('arrow-left-right', 22, '#1C5A8A')} **Conciliador de Convênios**",
                    unsafe_allow_html=True)
        st.caption("Conciliação entre os arquivos DACM e BAIXAS dos convênios.")
        st.link_button(label="Abrir Conciliador",
                       url="https://nexflow.ia.br/conciliador/", type="tertiary")

# Segunda linha: os sistemas com permissão própria, lado a lado
# (pedido do Leonardo em 09/10: Cobrança ao lado de Recursos de Glosa).
tem_glosa = usuario.get("admin") or usuario.get("acesso_glosa")
tem_cobranca = usuario.get("admin") or usuario.get("acesso_contas_receber")
tem_ponto = usuario.get("admin") or usuario.get("acesso_ponto")
if tem_glosa or tem_cobranca or tem_ponto:
    d1, d2, d3 = st.columns(3)
    with d1:
        if tem_glosa:
            with st.container(border=True):
                st.markdown(f"{icone('list', 22, '#1C5A8A')} **Recursos de Glosa**",
                            unsafe_allow_html=True)
                st.caption("Fila de glosas e demonstrativos (DACM) da Amil.")
                st.link_button(label="Abrir Recursos de Glosa",
                               url="https://nexflow.ia.br/glosa/", type="tertiary")
    with d2:
        if tem_cobranca:
            with st.container(border=True):
                st.markdown(f"{icone('hand-coins', 22, '#1C5A8A')} **Cobrança**",
                            unsafe_allow_html=True)
                st.caption("Do registro ao recebimento, convênio a convênio.")
                st.link_button(label="Abrir Cobrança",
                               url="https://nexflow.ia.br/cobranca/", type="tertiary")
    with d3:
        if tem_ponto:
            with st.container(border=True):
                st.markdown(f"{icone('clock', 22, '#1C5A8A')} **Controle de Ponto**",
                            unsafe_allow_html=True)
                st.caption("Seu banco de horas, atrasos, férias e pendências.")
                if st.button("Abrir Controle de Ponto", type="tertiary"):
                    st.switch_page("app_pages/ponto.py")

st.markdown(f'<div class="app-footer">{VERSAO}</div>', unsafe_allow_html=True)
