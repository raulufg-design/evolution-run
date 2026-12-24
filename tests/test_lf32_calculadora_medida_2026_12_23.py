"""Trava do L-F3-2 CALCULADORA-MEDIDA (Rodada 1 da Ofensiva, 23/12/2026).

Achado F3-2 da Frente Funil: a calculadora (páginas /calculadora e
/en/calculator) não tinha pixel, evento nem UTM em nenhum idioma —
a perna calculadora→quiz era imensurável: quem chegava dela entrava
no quiz como tráfego direto anônimo.

A correção, no vocabulário que o funil já usa:
- Pixel da Meta (PageView) nas 2 calculadoras — o MESMO pixel das
  vitrines (init 1915602596523769), com noscript.
- Evento interno `calculadora_cta` no clique do CTA, via POST
  /eventos, no MESMO funil_id da sessão (PT: sessionStorage
  'funil_id', a chave do funilIdQE da /venda; EN: 'funil_id_en', a
  chave do funilIdEN) — o clique encadeia com o quiz_iniciado de
  quem segue para o quiz.
- O CTA passa a carregar utm_source=calculadora (o quiz captura as
  UTMs da URL nos dois idiomas — utmsQE/utmsEN).

Comportamento visível e números da calculadora: intocados.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store as fs
import main

RAIZ = Path(__file__).resolve().parent.parent
PIXEL_ID = "1915602596523769"


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


# --- Servidor: o evento existe e grava --------------------------------

def test_evento_calculadora_cta_aceito_e_gravado_pt(client):
    resp = client.post("/eventos", json={
        "funil_id": "lf32-calc-pt", "evento": "calculadora_cta",
        "origem": "calculadora", "dados": {"idioma": "pt"},
        "utms": {"utm_source": "pinterest", "utm_medium": "social"}})
    assert resp.status_code == 200
    assert resp.json()["funil_id"] == "lf32-calc-pt"
    eventos = fs.listar_eventos("lf32-calc-pt")
    assert [e["evento"] for e in eventos] == ["calculadora_cta"]
    assert eventos[0]["origem"] == "calculadora"
    assert json.loads(eventos[0]["dados_json"])["idioma"] == "pt"
    assert json.loads(eventos[0]["utms_json"])["utm_source"] == "pinterest"


def test_evento_calculadora_cta_aceito_e_gravado_en(client):
    resp = client.post("/eventos", json={
        "funil_id": "lf32-calc-en", "evento": "calculadora_cta",
        "origem": "calculadora_en", "dados": {"idioma": "en"},
        "utms": {"utm_source": "youtube", "utm_medium": "social"}})
    assert resp.status_code == 200
    eventos = fs.listar_eventos("lf32-calc-en")
    assert [e["evento"] for e in eventos] == ["calculadora_cta"]
    assert eventos[0]["origem"] == "calculadora_en"
    assert json.loads(eventos[0]["dados_json"])["idioma"] == "en"
    assert json.loads(eventos[0]["utms_json"])["utm_source"] == "youtube"


# --- Servido PT: pixel + evento + CTA com UTM --------------------------

def test_calculadora_pt_servida_com_medicao(client):
    html = client.get("/calculadora").text
    # Pixel da Meta: mesmo ID das vitrines, PageView + noscript.
    assert "connect.facebook.net/en_US/fbevents.js" in html
    assert f"fbq('init', '{PIXEL_ID}')" in html
    assert "fbq('track', 'PageView')" in html
    assert f"facebook.com/tr?id={PIXEL_ID}&ev=PageView&noscript=1" in html
    # Evento interno no clique do CTA.
    assert "calculadora_cta" in html
    assert "fetch('/eventos'" in html
    assert "origem: 'calculadora'" in html
    # CTA atribui a origem: utm_source=calculadora antes da âncora.
    assert 'href="/venda?utm_source=calculadora#quiz-embutido"' in html
    # Encadeamento: a mesma chave de sessão do funilIdQE da /venda.
    assert "sessionStorage.getItem('funil_id')" in html


# --- Servido EN: espelho ------------------------------------------------

def test_calculadora_en_servida_com_medicao(client):
    html = client.get("/en/calculator").text
    assert "connect.facebook.net/en_US/fbevents.js" in html
    assert f"fbq('init', '{PIXEL_ID}')" in html
    assert "fbq('track', 'PageView')" in html
    assert f"facebook.com/tr?id={PIXEL_ID}&ev=PageView&noscript=1" in html
    assert "calculadora_cta" in html
    assert "fetch('/eventos'" in html
    assert "origem: 'calculadora_en'" in html
    assert 'href="/en?utm_source=calculadora#quiz"' in html
    # Encadeamento: a mesma chave de sessão do funilIdEN.
    assert "sessionStorage.getItem('funil_id_en')" in html


# --- Comportamento visível e números: intocados -------------------------

def test_calculadora_pt_comportamento_intacto(client):
    html = client.get("/calculadora").text
    # Núcleo de cálculo original, byte a byte nos trechos que mandam.
    assert "function render(segKm)" in html
    assert "const kmh=3600/segKm" in html
    assert "render(330);" in html
    # Saídas iniciais renderizadas no HTML: 5:30/km -> 10,9 km/h.
    assert '<div class="out" id="kmh">10,9 km/h</div>' in html
    assert '<div class="out" id="paceOut">5:30/km</div>' in html
    # Texto do CTA inalterado.
    assert ">Ver minha semana 1 grátis</a>" in html


def test_calculadora_en_comportamento_intacto(client):
    html = client.get("/en/calculator").text
    assert "function render(segMi)" in html
    assert "const mph=3600/segMi" in html
    assert "render(540);" in html
    assert '<div class="out" id="mph">6.7 mph</div>' in html
    assert '<div class="out" id="paceOut">9:00/mi</div>' in html
    assert ">See my free Week 1</a>" in html


# --- Arquivo-fonte: a trava vale também sem subir o app -----------------

def test_fontes_das_calculadoras_carregam_a_medicao():
    pt = (RAIZ / "calculadora.html").read_text(encoding="utf-8")
    en = (RAIZ / "calculadora-en.html").read_text(encoding="utf-8")
    for fonte in (pt, en):
        assert "calculadora_cta" in fonte
        assert PIXEL_ID in fonte
    assert "utm_source=calculadora#quiz-embutido" in pt
    assert "utm_source=calculadora#quiz" in en
