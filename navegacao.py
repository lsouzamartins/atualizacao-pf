"""
==============================================================================
NAVEGAÇÃO — PORTAL E PÁGINAS
Monta a lista de páginas do st.navigation. O portal (Início) entra quando o
usuário tem QUALQUER acesso próprio e vira a página padrão. As páginas do PF
(Processamento, Resumo do dia, Histórico) só entram com a permissão acesso_pf
(ou admin); quem não tem nenhuma permissão vê a página "Sem acesso".
==============================================================================
"""


def montar_paginas(acesso_cr, acesso_glosa=False, admin=False, acesso_ponto=False,
                   acesso_contratos=False, acesso_auditoria=False, acesso_pf=False,
                   acesso_dacm=False, acesso_conciliador=False, acesso_painel=False):
    """Lista de páginas [{path, titulo, icone, default}] para o st.navigation.

    09/12/2026: acesso_pf passou a ser uma permissão como as outras — sem a
    marca, o usuário não vê o cartão do PF nem as páginas de Processamento,
    Resumo e Histórico. DACM e Conciliador contam para o portal porque têm
    cartão (o login é próprio).
    """
    tem_portal = (acesso_pf or acesso_cr or acesso_glosa or acesso_ponto
                  or acesso_contratos or acesso_auditoria or acesso_dacm
                  or acesso_conciliador or acesso_painel or admin)

    # 09/12/2026: a página de privacidade fica disponível para todo usuário
    # autenticado, inclusive quem ainda não tem nenhuma plataforma liberada.
    privacidade = {"path": "app_pages/privacidade.py", "titulo": "Privacidade",
                   "icone": ":material/shield:", "default": False}
    como_funciona = {"path": "app_pages/como_funciona.py",
                     "titulo": "Como funciona", "icone": ":material/help:",
                     "default": False}

    if not tem_portal:
        return [{"path": "app_pages/sem_acesso.py", "titulo": "Sem acesso",
                 "icone": ":material/lock:", "default": True},
                privacidade, como_funciona]

    base_pf = []
    if acesso_pf or admin:
        base_pf = [
            {"path": "app_pages/processamento.py", "titulo": "Processamento",
             "icone": ":material/play_circle:", "default": False},
            {"path": "app_pages/resumo_dia.py", "titulo": "Resumo do dia",
             "icone": ":material/calendar_today:", "default": False},
            {"path": "app_pages/historico.py", "titulo": "Histórico",
             "icone": ":material/history:", "default": False},
        ]
    if admin:
        base_pf.append(
            {"path": "app_pages/administracao.py", "titulo": "Administração",
             "icone": ":material/settings:", "default": False})

    # 06/12/2026: o prefixo "PF ·" fica só no Processamento; os demais
    # aparecem com o nome puro.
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
    return paginas + pf + [privacidade, como_funciona]
