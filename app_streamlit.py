"""
==============================================================================
ATUALIZAÇÃO DA POSIÇÃO FINANCEIRA — HOSPITAL ISRAELITA ALBERT SABIN
Ponto de entrada Streamlit: navegação entre as páginas do aplicativo.

Páginas:
  • Processamento — execução das fases 0–4 (app_pages/processamento.py)
  • Resumo do dia — valores diários por convênio (app_pages/resumo_dia.py)
  • Histórico — consulta dos resumos diários salvos no banco (app_pages/historico.py)
  • Administração — usuários, senhas e backup (app_pages/administracao.py)

Revisão: Claude Code (Anthropic) · 19/08/2026 · 01/09/2026 · gate de login e páginas novas
==============================================================================
"""
import os
import sys

import streamlit as st

# Garante que o diretório do script está no path (Streamlit muda o cwd)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import auth
import navegacao
from ui_comum import injetar_css, barra_cabecalho


# ==============================================================================
# CONFIGURAÇÃO DA PÁGINA STREAMLIT
# ==============================================================================
st.set_page_config(
    page_title="Sistemas Integrados",
    page_icon="🧩",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# ==============================================================================
# GATE DE LOGIN — sem usuário autenticado, nada além do formulário renderiza
# ==============================================================================
auth.exigir_login()
# "Manter conectado": grava o cookie de sessão no navegador (componente invisível)
auth.manter_cookie_sessao()


# ==============================================================================
# ELEMENTOS GLOBAIS (visíveis em todas as páginas)
# ==============================================================================
injetar_css()
col_cab, col_como, col_sair = st.columns([6, 1, 1], vertical_alignment="center")
with col_cab:
    barra_cabecalho()
with col_como:
    if st.button("Como funciona", type="tertiary"):
        st.switch_page("app_pages/como_funciona.py")
with col_sair:
    auth.sair()


# ==============================================================================
# NAVEGAÇÃO
# ==============================================================================
usuario_sessao = st.session_state.get("usuario", {})
paginas = [
    st.Page(p["path"], title=p["titulo"], icon=p["icone"], default=p["default"])
    for p in navegacao.montar_paginas(
        usuario_sessao.get("acesso_contas_receber", False),
        usuario_sessao.get("acesso_glosa", False),
        usuario_sessao.get("admin", False),
        acesso_ponto=usuario_sessao.get("acesso_ponto", False),
        acesso_contratos=usuario_sessao.get("acesso_contratos", False),
        acesso_auditoria=usuario_sessao.get("acesso_auditoria", False),
        acesso_pf=usuario_sessao.get("acesso_pf", False),
        acesso_dacm=usuario_sessao.get("acesso_dacm", False),
        acesso_conciliador=usuario_sessao.get("acesso_conciliador", False),
        acesso_painel=usuario_sessao.get("acesso_painel", False))
]
pagina = st.navigation(paginas, position="top")
pagina.run()
