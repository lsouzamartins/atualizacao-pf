"""
==============================================================================
NAVEGAÇÃO — PORTAL E PÁGINAS
Monta a lista de páginas do st.navigation. O portal (Início) entra quando o
usuário tem QUALQUER acesso próprio (Contas a Receber/Cobrança, Recursos
de Glosa ou Controle de Ponto) ou é admin — admin sempre tem acesso a tudo
(06/11) — e vira a página padrão; só o Processamento do PF ganha o prefixo
'PF ·' (06/12). A aba Administração só existe para admin (12/10).
==============================================================================
"""


def montar_paginas(acesso_cr, acesso_glosa=False, admin=False, acesso_ponto=False):
    """Lista de páginas [{path, titulo, icone, default}] para o st.navigation.

    06/11/2026: o parâmetro acesso_ponto inclui a página Ponto no nav; quem
    tem só essa permissão também vê o Início (portal). Admin sempre vê o
    Início e o Ponto (o card do portal já aparecia para admin; sem a página
    no nav, o "Abrir Controle de Ponto" quebrava com Could not find page).
    """
    tem_portal = acesso_cr or acesso_glosa or acesso_ponto or admin
    base_pf = [
        {"path": "app_pages/processamento.py", "titulo": "Processamento",
         "icone": ":material/play_circle:", "default": not tem_portal},
        {"path": "app_pages/resumo_dia.py", "titulo": "Resumo do dia",
         "icone": ":material/calendar_today:", "default": False},
        {"path": "app_pages/historico.py", "titulo": "Histórico",
         "icone": ":material/history:", "default": False},
    ]
    if admin:
        base_pf.append(
            {"path": "app_pages/administracao.py", "titulo": "Administração",
             "icone": ":material/settings:", "default": False})
    if not tem_portal:
        return base_pf
    # 06/12/2026: o prefixo "PF ·" fica só no Processamento; Resumo do dia,
    # Histórico e Administração aparecem com o nome puro (pedido do Leonardo).
    pf = [
        {**p,
         "titulo": f"PF · {p['titulo']}"
         if p["path"].endswith("processamento.py") else p["titulo"],
         "default": False}
        for p in base_pf
    ]
    portal = {"path": "app_pages/portal.py", "titulo": "Início",
              "icone": ":material/home:", "default": True}
    paginas = [portal]
    if acesso_ponto or admin:
        paginas.append({"path": "app_pages/ponto.py", "titulo": "Ponto",
                        "icone": ":material/access_time:", "default": False})
    return paginas + pf
