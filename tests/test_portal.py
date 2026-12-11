"""Testes da página portal (Início) — verificação de fonte, porque o AppTest
não executa o portal isolado (st.page_link falha fora do app completo)."""
from pathlib import Path

FONTE = (Path(__file__).resolve().parents[1] / "app_pages" / "portal.py") \
    .read_text(encoding="utf-8")


def test_portal_titulo_sistemas_integrados():
    assert "SISTEMAS INTEGRADOS" in FONTE
    assert "Sua rotina de tarefa" not in FONTE


def test_portal_card_pf_mantem_titulo_e_caption():
    assert "Atualização da Posição Financeira" in FONTE
    assert "Integração automática WPD-26 + Não Identificado." in FONTE


def test_portal_botao_pf_tertiary_igual_aos_outros_cards():
    """Pedido do Leonardo (03/10): o card do PF usava st.page_link (link de
    texto) e ficava com layout diferente dos outros cards, que usam botão
    tertiary — o 'Abrir Atualização PF' vira um st.button tertiary com
    st.switch_page para a página interna."""
    assert 'st.button("Abrir Atualização PF", type="tertiary")' in FONTE
    assert 'st.switch_page("app_pages/processamento.py")' in FONTE
    assert "st.page_link(" not in FONTE


def test_portal_link_dacm_externo_sem_borda():
    assert "https://nexflow.ia.br/dacm/login" in FONTE
    assert 'url="https://nexflow.ia.br/dacm/"' not in FONTE
    assert 'type="tertiary"' in FONTE


def test_portal_cards_sensiveis_vao_pela_confirmacao_de_senha():
    """10/12 (a pedido do Leonardo): todos os cartões de plataforma apontam
    para a tela de login do app (/login; Contratos e Auditoria usam /entrar),
    que sempre pede a senha do portal. O link direto para a raiz abria sem
    confirmação quando já havia sessão de 8 horas."""
    for caminho in ("contratos/entrar", "auditoria/entrar",
                    "dacm/login", "conciliador/login",
                    "glosa/login", "cobranca/login"):
        assert f"https://nexflow.ia.br/{caminho}" in FONTE
    for raiz in ("dacm", "conciliador", "glosa", "cobranca"):
        assert f'url="https://nexflow.ia.br/{raiz}/"' not in FONTE


def test_portal_css_sem_esticamento_das_caixas():
    """Pedido do Leonardo (03/10): cards no tamanho natural, sem esticar —
    o CSS de equalização (height: 100%) esticava os cards sozinhos das
    colunas 2 e 3, que ficavam maiores que os do PF e Glosa."""
    assert "height: 100%" not in FONTE


def test_portal_card_recursos_glosa_condicionado_abaixo_do_pf():
    """Pedido do Leonardo (02/10): card do Recursos de Glosa visível só para
    quem tem o acesso marcado (ou admin), na coluna do card do PF (abaixo)."""
    assert "Recursos de Glosa" in FONTE
    assert "https://nexflow.ia.br/glosa/login" in FONTE
    assert 'usuario.get("admin")' in FONTE
    assert 'usuario.get("acesso_glosa")' in FONTE
    assert FONTE.index("Abrir Atualização PF") < FONTE.index("Abrir Recursos de Glosa")


def test_portal_admin_ve_todas_as_plataformas():
    """Pedido do Leonardo (02/10): o usuário admin vê TODAS as plataformas do
    portal — PF, DACM × FATURAMENTO, Conciliador e Recursos de Glosa.
    Pedido do Leonardo (03/10): o Pediu Chegou NÃO fica no portal (não estava
    lá antes) — nem card, nem link, nem flag de acesso."""
    assert "Pediu Chegou" not in FONTE
    assert "https://pediuchegou.ia.br" not in FONTE
    assert 'usuario.get("admin")' in FONTE
    assert 'usuario.get("acesso_pediu_chegou")' not in FONTE
    assert "Atualização da Posição Financeira" in FONTE
    assert "DACM × FATURAMENTO" in FONTE
    assert "Conciliador de Convênios" in FONTE
    assert "Recursos de Glosa" in FONTE


def test_portal_card_ponto_condicionado():
    """06/11: card do Controle de Ponto na terceira coluna da segunda linha,
    visível só com a permissão (ou para admin)."""
    assert "Controle de Ponto" in FONTE
    assert 'usuario.get("acesso_ponto")' in FONTE
    assert 'st.switch_page("app_pages/ponto.py")' in FONTE
