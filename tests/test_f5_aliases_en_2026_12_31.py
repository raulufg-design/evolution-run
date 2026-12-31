"""Trava do lote F5 (Auditoria Técnica 31/12/2026): as URLs EN
montadas por analogia com os slugs PT — /en/venda e /en/calculadora
— caíam em 404. Agora seguem o padrão dos aliases existentes
(/quiz -> /venda#quiz-embutido, /en/quiz -> /en#quiz): redirect
307 com a query preservada para os destinos reais (/en e
/en/calculator), revertendo a 404 com EN_ENABLED=0.

Paridade PT: as formas canônicas PT (/venda, /calculadora) seguem
servindo 200 — o PT é o idioma sem prefixo, não existe padrão /pt
no app, e nenhum alias novo pode tocar nas rotas reais. A página
404 amigável bilíngue (E404) continua cobrindo o que não existe.
"""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app, follow_redirects=False)


@pytest.fixture(scope="module")
def client_seguro():
    return TestClient(main.app, follow_redirects=True)


# ---------- os aliases redirecionam (307, padrão /quiz e /en/quiz) ----------
def test_en_venda_redireciona_para_en(client):
    r = client.get("/en/venda")
    assert r.status_code == 307
    assert r.headers["location"] == "/en"


def test_en_calculadora_redireciona_para_en_calculator(client):
    r = client.get("/en/calculadora")
    assert r.status_code == 307
    assert r.headers["location"] == "/en/calculator"


def test_en_venda_preserva_query_de_medicao(client):
    r = client.get("/en/venda?utm_source=parceiro&utm_medium=link")
    assert r.status_code == 307
    assert r.headers["location"] == (
        "/en?utm_source=parceiro&utm_medium=link")


def test_en_calculadora_preserva_query_de_medicao(client):
    r = client.get("/en/calculadora?utm_source=parceiro")
    assert r.status_code == 307
    assert r.headers["location"] == "/en/calculator?utm_source=parceiro"


def test_aliases_nao_sao_cacheados(client):
    # Mesmo cabeçalho dos aliases existentes (_SEM_CACHE_HTML):
    # se um dia o destino mudar, nenhum navegador fica preso.
    for url in ("/en/venda", "/en/calculadora"):
        r = client.get(url)
        assert r.headers["cache-control"] == "no-cache, must-revalidate"


# ---------- seguindo o redirect, a pessoa chega na página real ----------
def test_en_venda_seguido_entrega_a_venda_en(client_seguro):
    r = client_seguro.get("/en/venda")
    assert r.status_code == 200
    assert "Personalized Running Plan" in r.text


def test_en_calculadora_seguido_entrega_a_calculadora_en(client_seguro):
    r = client_seguro.get("/en/calculadora")
    assert r.status_code == 200
    assert "Pace and treadmill speed calculator" in r.text


def test_alias_com_barra_final_tambem_chega(client_seguro):
    # redirect_slashes do Starlette: /en/venda/ -> /en/venda -> /en.
    r = client_seguro.get("/en/venda/")
    assert r.status_code == 200
    assert "Personalized Running Plan" in r.text
    r = client_seguro.get("/en/calculadora/")
    assert r.status_code == 200
    assert "Pace and treadmill speed calculator" in r.text


def test_head_no_alias_responde_307_sem_corpo(client):
    r = client.head("/en/venda")
    assert r.status_code == 307
    assert r.headers["location"] == "/en"
    assert r.content == b""


# ---------- EN desligado: alias reverte a 404 como toda rota /en ----------
def test_aliases_revertem_com_en_desligado(client, monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "0")
    for url in ("/en/venda", "/en/calculadora"):
        r = client.get(url, headers={"accept": "application/json"})
        assert r.status_code == 404


# ---------- nada quebrou: rotas reais e o 404 amigável seguem ----------
def test_rotas_reais_intactas_pt_e_en(client):
    for url in ("/en", "/en/calculator", "/venda", "/calculadora",
                "/en/quiz", "/quiz"):
        r = client.get(url)
        assert r.status_code in (200, 307), url
    assert client.get("/en").status_code == 200
    assert client.get("/en/calculator").status_code == 200
    assert client.get("/venda").status_code == 200
    assert client.get("/calculadora").status_code == 200


def test_quase_alias_continua_404_amigavel(client):
    # Erro de digitação NÃO vira redirect: só as duas formas do F5
    # ganharam destino; o resto segue na página 404 bilíngue (E404).
    r = client.get("/en/vendaa", headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Page not found" in r.text
    r = client.get("/en/calculadoras", headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Page not found" in r.text
