"""Testes da lógica de autenticação (parte pura; o gate Streamlit é validado manualmente)."""
from types import SimpleNamespace

import banco
import auth

def _conn(tmp_path):
    conn = banco.conectar(str(tmp_path / "pf.db"))
    banco.inicializar_banco(conn)
    return conn

def test_verificar_credenciais_e_troca_senha(tmp_path):
    conn = _conn(tmp_path)
    banco.criar_usuario(conn, "leo", "Leo", "senha12345")
    assert auth.verificar_credenciais(conn, "leo", "senha12345") is True
    assert auth.verificar_credenciais(conn, "leo", "errada") is False
    assert auth.trocar_senha(conn, "leo", "senha12345", "novaSenha99") is True
    assert auth.verificar_credenciais(conn, "leo", "novaSenha99") is True
    assert auth.trocar_senha(conn, "leo", "errada", "outra12345") is False
    conn.close()

def test_senha_fraca_rejeitada(tmp_path):
    conn = _conn(tmp_path)
    banco.criar_usuario(conn, "leo", "Leo", "senha12345")
    assert auth.trocar_senha(conn, "leo", "senha12345", "curta") is False
    conn.close()


def test_usuario_sessao_carrega_as_permissoes():
    """12/10: o dict da sessão inclui acesso_glosa; 06/11: acesso_ponto;
    09/12: PF, DACM, Conciliador, Contratos e Auditoria também são permissões
    próprias e precisam ir para a sessão."""
    d = auth._usuario_sessao({
        "login": "leo", "admin": 1,
        "acesso_pf": 1, "acesso_contas_receber": 0, "acesso_glosa": 1,
        "acesso_dacm": 0, "acesso_conciliador": 0, "acesso_ponto": 0,
        "acesso_contratos": 1, "acesso_auditoria": 0, "acesso_painel": 1,
    })
    assert d == {"login": "leo", "admin": True,
                 "acesso_pf": True, "acesso_contas_receber": False,
                 "acesso_glosa": True, "acesso_dacm": False,
                 "acesso_conciliador": False, "acesso_ponto": False,
                 "acesso_contratos": True, "acesso_auditoria": False,
                 "acesso_painel": True}


def _fake_st(monkeypatch, session_state):
    """st fake: session_state como dict e html() que grava o script recebido."""
    chamadas = []
    html = lambda script, **kw: chamadas.append(script)
    fake = SimpleNamespace(
        session_state=session_state,
        components=SimpleNamespace(v1=SimpleNamespace(html=html)),
    )
    monkeypatch.setattr(auth, "st", fake)
    return chamadas


def test_script_cookie_sessao_grava_token():
    script = auth.script_cookie_sessao("abc123")
    assert "pf_sessao=abc123" in script
    assert "max-age=604800" in script


def test_script_cookie_sessao_sem_token_apaga():
    script = auth.script_cookie_sessao(None)
    assert "pf_sessao=;" in script
    assert "max-age=0" in script


def test_manter_cookie_com_lembrar_grava_token(monkeypatch):
    chamadas = _fake_st(monkeypatch,
                        {"token_sessao": "abc123", "lembrar_sessao": True})
    auth.manter_cookie_sessao()
    assert len(chamadas) == 1
    assert "pf_sessao=abc123" in chamadas[0]
    assert "max-age=604800" in chamadas[0]


def test_manter_cookie_sem_lembrar_apaga(monkeypatch):
    chamadas = _fake_st(monkeypatch,
                        {"token_sessao": "abc123", "lembrar_sessao": False})
    auth.manter_cookie_sessao()
    assert len(chamadas) == 1
    assert "max-age=0" in chamadas[0]
    assert "pf_sessao=abc123" not in chamadas[0]


def test_manter_cookie_sem_token_nao_emite(monkeypatch):
    chamadas = _fake_st(monkeypatch, {"lembrar_sessao": True})
    auth.manter_cookie_sessao()
    assert chamadas == []


def test_restaurar_sessao_marca_lembrar(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    banco.criar_usuario(conn, "leo", "Leo", "senha12345")
    token = banco.criar_sessao(conn, "leo")
    conn.close()
    monkeypatch.setattr(auth, "_conexao",
                        lambda: banco.conectar(str(tmp_path / "pf.db")))
    ss = {}
    _fake_st(monkeypatch, ss)
    assert auth._restaurar_sessao(token) is True
    assert ss["autenticado"] is True
    assert ss["lembrar_sessao"] is True


def test_restaurar_sessao_traz_o_acesso_glosa(tmp_path, monkeypatch):
    """Regressão de 12/10: mesmo restaurando pelo cookie ('Lembrar de mim'),
    o dict da sessão leva acesso_glosa — o card do portal depende dele."""
    conn = _conn(tmp_path)
    banco.criar_usuario(conn, "leo", "Leo", "senha12345")
    banco.definir_acesso_glosa(conn, "leo", True)
    token = banco.criar_sessao(conn, "leo")
    conn.close()
    monkeypatch.setattr(auth, "_conexao",
                        lambda: banco.conectar(str(tmp_path / "pf.db")))
    ss = {}
    _fake_st(monkeypatch, ss)
    assert auth._restaurar_sessao(token) is True
    assert ss["usuario"]["acesso_glosa"] is True
    assert ss["usuario"]["acesso_contas_receber"] is False


def test_restaurar_sessao_traz_o_acesso_ponto(tmp_path, monkeypatch):
    """O cookie de 7 dias também precisa carregar a permissão do Ponto."""
    conn = _conn(tmp_path)
    banco.criar_usuario(conn, "leo", "Leo", "senha12345")
    banco.definir_acesso_ponto(conn, "leo", True)
    token = banco.criar_sessao(conn, "leo")
    conn.close()
    monkeypatch.setattr(auth, "_conexao",
                        lambda: banco.conectar(str(tmp_path / "pf.db")))
    ss = {}
    _fake_st(monkeypatch, ss)
    assert auth._restaurar_sessao(token) is True
    assert ss["usuario"]["acesso_ponto"] is True
