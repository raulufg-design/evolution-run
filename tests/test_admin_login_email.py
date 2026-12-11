"""Login /admin com e-mail+senha, papéis futuros e logout."""
from fastapi.testclient import TestClient
import main

def _client(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-email")
    return TestClient(main.app, base_url="https://testserver")

def test_email_errado_recusado(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/admin/entrar", data={"email": "outro@exemplo.com", "senha": "senha-teste-email"}, follow_redirects=False)
    assert r.status_code == 401
    assert "E-mail ou senha incorretos" in r.text

def test_login_email_senha_e_logout(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/admin/entrar", data={"email": " RAUL.UFG@gmail.com ", "senha": "senha-teste-email"})
    assert r.status_code == 200
    assert "Visão geral" in r.text and ">Sair<" in r.text
    r = c.post("/admin/sair")
    assert "E-mail" in r.text and "Visão geral" not in r.text

def test_papeis_desenhados():
    assert main._PAPEIS["administrador"]["acesso_total"] is True
    assert main._PAPEIS["gerente"]["acesso_total"] is False
    assert main._PAPEIS["professor"]["acesso_total"] is False


def test_login_formulario_antes_da_foto_proporcional(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste")
    r = TestClient(main.app).get("/admin")
    assert r.status_code == 200
    assert r.text.index("<div class='login-form'>") < r.text.index("<div class='login-foto'>")
    assert "object-fit:cover" in r.text
    assert "object-position:center 38%" in r.text
