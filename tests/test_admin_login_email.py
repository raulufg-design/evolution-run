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
    # Pacote Painel (L-A/S5): sair é POST com CSRF — o formulário
    # do menu carrega o token; sem ele, o POST é recusado (403).
    import re
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", r.text).group(1)
    r = c.post("/admin/sair", data={"csrf": csrf})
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
    assert "object-position:50% 32%}" in r.text

def test_login_fundo_azul_logo_clara_e_foto_porto_alegre(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste")
    c = TestClient(main.app)
    r = c.get("/admin")
    assert "linear-gradient(160deg,#06283f" in r.text
    assert "/admin/logo-clara.png" in r.text
    assert "Maratona Internacional de Porto Alegre" in r.text
    assert c.get("/admin/logo-clara.png").status_code == 200
    assert c.get("/admin/foto-corrida.jpg").status_code == 200
