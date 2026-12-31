"""Lote F3 — endurecimento da concentração no ADMIN_TOKEN.

Desenho: prévia-endurecimento-admin-token.md §2/§3 (31/12/2026).
Cobre: sessão/CSRF com ADMIN_SESSION_SECRET + ponte legada contada
(admin_sessao), pontes do re-download separadas por origem
(legada_admin × legada_gmail) com corte por origem, corte da ponte
do e-book, rotação via <NOME>_PREVIOUS (só verifica, nunca assina)
e regressão zero sem nenhuma variável nova. Só segredos de teste
inventados; nenhum valor real.
"""
import hashlib
import hmac
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

import entrega_email as ee
import fundacao_store as fs
import main

ADMIN = "senha-admin-f3"
GMAIL = "senha-gmail-f3"
PROPRIO_RD = "segredo-redownload-f3"
PROPRIO_EB = "segredo-ebook-f3"
SESSAO = "segredo-sessao-f3"
EMAIL = main._ADMIN_EMAIL

_TODAS = (
    "ADMIN_TOKEN", "GMAIL_APP_PASSWORD", "REDOWNLOAD_SECRET",
    "REDOWNLOAD_SECRET_PREVIOUS", "REDOWNLOAD_ACEITA_LEGADO_ADMIN",
    "REDOWNLOAD_ACEITA_LEGADO_GMAIL", "EBOOK_LINK_SECRET",
    "EBOOK_LINK_SECRET_PREVIOUS", "EBOOK_ACEITA_LEGADO_ADMIN",
    "ADMIN_SESSION_SECRET", "ADMIN_SESSION_SECRET_PREVIOUS",
)


def _limpar(monkeypatch):
    for nome in _TODAS:
        monkeypatch.delenv(nome, raising=False)


def _req(cookie=""):
    return SimpleNamespace(cookies={main._ADMIN_COOKIE: cookie})


def _cookie(expira, chave, email=EMAIL, papel="administrador"):
    sig = hmac.new(chave.encode(), f"admin:{email}:{papel}:{expira}".encode(),
                   hashlib.sha256).hexdigest()
    return f"{email}|{papel}|{expira}|{sig}"


def _token_rd(plano_id, segredo, dias=30):
    chave = hashlib.sha256(("redownload:" + segredo).encode()).digest()
    expira = int(time.time()) + dias * 86400
    base = f"{plano_id}.{expira}"
    sig = hmac.new(chave, base.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{base}.{sig}"


def _token_eb(segredo, dias=30):
    chave = hashlib.sha256(("ebook:" + segredo).encode()).digest()
    expira = int(time.time()) + dias * 86400
    sig = hmac.new(chave, str(expira).encode(), hashlib.sha256).hexdigest()[:32]
    return f"{expira}.{sig}"


def _total(resumo, superficie, tipo):
    return resumo.get((superficie, tipo), {}).get("total", 0)


def _base_env(monkeypatch):
    _limpar(monkeypatch)
    monkeypatch.setenv("ADMIN_TOKEN", ADMIN)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", GMAIL)
    monkeypatch.setenv("REDOWNLOAD_SECRET", PROPRIO_RD)
    monkeypatch.setenv("EBOOK_LINK_SECRET", PROPRIO_EB)


# --- Re-download: pontes legadas separadas por origem ----------------

def test_rd_legado_admin_valido_e_contado_separado(monkeypatch):
    _base_env(monkeypatch)
    antes = fs.resumo_uso_pontes()
    assert main._plano_id_do_token(_token_rd(11, ADMIN)) == 11
    depois = fs.resumo_uso_pontes()
    assert _total(depois, "redownload", "legada_admin") == \
        _total(antes, "redownload", "legada_admin") + 1
    # Agregado histórico I-5 preservado (divergência documentada).
    assert _total(depois, "redownload", "legada") == \
        _total(antes, "redownload", "legada") + 1
    assert _total(depois, "redownload", "legada_gmail") == \
        _total(antes, "redownload", "legada_gmail")


def test_rd_legado_gmail_valido_e_contado_separado(monkeypatch):
    _base_env(monkeypatch)
    antes = fs.resumo_uso_pontes()
    assert main._plano_id_do_token(_token_rd(12, GMAIL)) == 12
    depois = fs.resumo_uso_pontes()
    assert _total(depois, "redownload", "legada_gmail") == \
        _total(antes, "redownload", "legada_gmail") + 1
    assert _total(depois, "redownload", "legada_admin") == \
        _total(antes, "redownload", "legada_admin")


def test_rd_corte_gmail_isola_so_o_gmail(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("REDOWNLOAD_ACEITA_LEGADO_GMAIL", "0")
    assert main._plano_id_do_token(_token_rd(13, GMAIL)) is None
    assert main._plano_id_do_token(_token_rd(13, ADMIN)) == 13
    assert main._plano_id_do_token(main._token_redownload(13)) == 13


def test_rd_corte_admin_isola_so_o_admin(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("REDOWNLOAD_ACEITA_LEGADO_ADMIN", "0")
    assert main._plano_id_do_token(_token_rd(14, ADMIN)) is None
    assert main._plano_id_do_token(_token_rd(14, GMAIL)) == 14
    assert main._plano_id_do_token(main._token_redownload(14)) == 14


def test_rd_assina_so_com_o_proprio_e_segredo_errado_falha(monkeypatch):
    _base_env(monkeypatch)
    tok = main._token_redownload(15)
    assert main._plano_id_do_token(tok) == 15
    assert main._plano_id_do_token(_token_rd(15, "segredo-errado")) is None
    origens = [o for _c, o in main._chaves_redownload_verificacao()]
    assert origens[0] == "propria"


def test_rd_pos_venda_legado_gmail_respeita_o_corte(monkeypatch):
    _base_env(monkeypatch)
    expira = int(time.time()) + 10 * 86400
    base = f"pv|EVO-F3|comprador@teste.com|{expira}"
    chave = hashlib.sha256(("redownload:" + GMAIL).encode()).digest()
    sig = hmac.new(chave, base.encode(), hashlib.sha256).hexdigest()[:32]
    tok = f"{base}.{sig}"
    assert main._conferir_pos_venda(tok, "pv") is not None
    monkeypatch.setenv("REDOWNLOAD_ACEITA_LEGADO_GMAIL", "0")
    assert main._conferir_pos_venda(tok, "pv") is None


# --- E-book: corte da ponte ------------------------------------------

def test_ebook_corte_admin(monkeypatch):
    _base_env(monkeypatch)
    legado = _token_eb(ADMIN)
    assert ee.token_ebook_origem(legado) == "legada"
    monkeypatch.setenv("EBOOK_ACEITA_LEGADO_ADMIN", "0")
    assert ee.token_ebook_origem(legado) is None
    assert not ee.token_ebook_valido(legado)
    assert ee.token_ebook_origem(ee.token_ebook()) == "propria"


def test_ebook_segredo_errado_falha(monkeypatch):
    _base_env(monkeypatch)
    assert ee.token_ebook_origem(_token_eb("segredo-errado")) is None


def test_token_de_uma_superficie_nao_serve_na_outra(monkeypatch):
    _base_env(monkeypatch)
    assert main._plano_id_do_token(ee.token_ebook()) is None
    assert ee.token_ebook_origem(main._token_redownload(21)) is None


# --- Sessão / CSRF -----------------------------------------------------

def test_sessao_com_segredo_proprio_valida(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    expira = int(time.time()) + 3600
    assert main._admin_autenticado(_req(_cookie(expira, SESSAO)))
    # _admin_assinatura assina com o segredo de sessão, não a senha.
    esperado = hmac.new(SESSAO.encode(),
                        f"admin:{EMAIL}:administrador:{expira}".encode(),
                        hashlib.sha256).hexdigest()
    assert main._admin_assinatura(expira) == esperado


def test_sessao_legada_valida_e_conta_na_superficie_admin_sessao(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    expira = int(time.time()) + 3600
    antes = fs.resumo_uso_pontes()
    assert main._admin_autenticado(_req(_cookie(expira, ADMIN)))
    depois = fs.resumo_uso_pontes()
    assert _total(depois, "admin_sessao", "legada") == \
        _total(antes, "admin_sessao", "legada") + 1


def test_sessao_segredo_errado_falha(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    expira = int(time.time()) + 3600
    assert not main._admin_autenticado(_req(_cookie(expira, "errado")))
    cliente = TestClient(main.app, base_url="https://testserver")
    cliente.cookies.set(main._ADMIN_COOKIE, _cookie(expira, "errado"))
    assert "Visão geral" not in cliente.get("/admin").text


def test_csrf_acompanha_a_chave_da_sessao(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    expira = int(time.time()) + 3600
    cookie = _cookie(expira, SESSAO)
    req = _req(cookie)
    esperado = hmac.new(SESSAO.encode(), f"csrf:{cookie}".encode(),
                        hashlib.sha256).hexdigest()
    assert main._admin_csrf_token(req) == esperado
    assert main._admin_csrf_valido(req, {"csrf": [esperado]})
    legado = hmac.new(ADMIN.encode(), f"csrf:{cookie}".encode(),
                      hashlib.sha256).hexdigest()
    assert main._admin_csrf_valido(req, {"csrf": [legado]})
    assert not main._admin_csrf_valido(req, {"csrf": ["0" * 64]})


def test_login_real_emite_cookie_do_segredo_de_sessao(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    cliente = TestClient(main.app, base_url="https://testserver")
    resp = cliente.post("/admin/entrar", data={
        "email": EMAIL, "senha": ADMIN})
    assert resp.status_code == 200
    assert "Visão geral" in cliente.get("/admin").text


# --- Regressão zero sem variável nova ---------------------------------

def test_sem_variaveis_novas_comportamento_igual_ao_atual(monkeypatch):
    _limpar(monkeypatch)
    monkeypatch.setenv("ADMIN_TOKEN", ADMIN)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", GMAIL)
    monkeypatch.setenv("REDOWNLOAD_SECRET", PROPRIO_RD)
    monkeypatch.setenv("EBOOK_LINK_SECRET", PROPRIO_EB)
    assert main._chave_sessao_admin() == ADMIN
    expira = int(time.time()) + 3600
    # Fórmula pré-F3, bit a bit.
    esperado = hmac.new(ADMIN.encode(),
                        f"admin:{EMAIL}:administrador:{expira}".encode(),
                        hashlib.sha256).hexdigest()
    assert main._admin_assinatura(expira) == esperado
    antes = fs.resumo_uso_pontes()
    assert main._admin_autenticado(_req(_cookie(expira, ADMIN)))
    depois = fs.resumo_uso_pontes()
    # Sem segredo de sessão, nenhuma contagem nova nasce.
    assert _total(depois, "admin_sessao", "legada") == \
        _total(antes, "admin_sessao", "legada")
    assert main._plano_id_do_token(_token_rd(31, ADMIN)) == 31
    assert main._plano_id_do_token(_token_rd(31, GMAIL)) == 31
    assert ee.token_ebook_origem(_token_eb(ADMIN)) == "legada"


# --- Rotação: <NOME>_PREVIOUS só verifica, nunca assina ----------------

def test_rotacao_redownload_previous(monkeypatch):
    _base_env(monkeypatch)
    antigo = _token_rd(41, "segredo-rd-anterior")
    assert main._plano_id_do_token(antigo) is None
    monkeypatch.setenv("REDOWNLOAD_SECRET_PREVIOUS", "segredo-rd-anterior")
    assert main._plano_id_do_token(antigo) == 41
    # Assinar continua só com o atual: sem o atual, nada nasce.
    monkeypatch.delenv("REDOWNLOAD_SECRET")
    assert main._token_redownload(41) is None


def test_rotacao_ebook_previous(monkeypatch):
    _base_env(monkeypatch)
    antigo = _token_eb("segredo-eb-anterior")
    assert ee.token_ebook_origem(antigo) is None
    monkeypatch.setenv("EBOOK_LINK_SECRET_PREVIOUS", "segredo-eb-anterior")
    assert ee.token_ebook_origem(antigo) == "propria"
    monkeypatch.delenv("EBOOK_LINK_SECRET")
    assert ee.token_ebook() is None


def test_rotacao_sessao_previous(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PREVIOUS", "sessao-anterior")
    expira = int(time.time()) + 3600
    assert main._admin_autenticado(_req(_cookie(expira, "sessao-anterior")))
    # Assinatura nova é do segredo atual, nunca do anterior.
    assert main._admin_assinatura(expira) != _cookie(
        expira, "sessao-anterior").rsplit("|", 1)[1]


# --- Painel: origens separadas na seção de Links -----------------------

def test_painel_mostra_origens_legadas_separadas(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("ADMIN_SESSION_SECRET", SESSAO)
    cliente = TestClient(main.app, base_url="https://testserver")
    resp = cliente.post("/admin/entrar", data={
        "email": EMAIL, "senha": ADMIN})
    assert resp.status_code == 200
    texto = cliente.get("/admin").text
    assert "legada ADMIN_TOKEN" in texto
    assert "legada Gmail" in texto
    assert "sessão do painel — chave legada" in texto
    assert "chave legada" in texto  # frase histórica I-5 preservada
