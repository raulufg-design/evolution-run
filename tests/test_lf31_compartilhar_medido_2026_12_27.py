"""Trava do L-F3-1 COMPARTILHAR-MEDIDO (Rodada 1 da Ofensiva, 27/12/2026).

Achado F3-1 da Frente Funil: o evento `compartilhar_semana1` — o
clique no botão de compartilhar a Semana 1 no WhatsApp, o único gesto
viral do funil — era invisível nos dois idiomas, por mecanismos
opostos:
- PT: a /venda disparava (`eventoQE`, atrás da flag
  `cartaoCompartilhavel`), mas o tipo não estava em `_EVENTOS_FUNIL`
  e o servidor descartava com 422 "Evento desconhecido." (o fetch
  do `eventoQE` engole o erro em silêncio);
- EN: o botão "Share my Week 1 on WhatsApp" era só o link `wa.me`
  — nenhuma emissão de evento interno.

A correção, no vocabulário que o funil já usa (espelho do L-F3-2):
- Servidor: `compartilhar_semana1` entra em `_EVENTOS_FUNIL`.
- EN: a âncora Share ganha um id e o clique dispara o mesmo evento
  via POST /eventos, no funil_id da sessão EN (`funilIdEN`), origem
  `venda_en`, dados `{idioma: 'en', arquetipo}` — o espelho do PT
  (origem `quiz_embutido`, dados `{arquetipo}` via `eventoQE`).
- PT: nenhuma mudança na página — já disparava; o evento passa a
  ser aceito e gravado.

O compartilhamento em si (link wa.me, textos, comportamento
visível) fica exatamente como está nos dois idiomas.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store as fs
import main

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


# --- Servidor: o evento existe e grava --------------------------------

def test_evento_compartilhar_aceito_e_gravado_pt(client):
    resp = client.post("/eventos", json={
        "funil_id": "lf31-share-pt", "evento": "compartilhar_semana1",
        "origem": "quiz_embutido", "dados": {"arquetipo": "maratonista"},
        "utms": {"utm_source": "instagram", "utm_medium": "social"}})
    assert resp.status_code == 200
    assert resp.json()["funil_id"] == "lf31-share-pt"
    eventos = fs.listar_eventos("lf31-share-pt")
    assert [e["evento"] for e in eventos] == ["compartilhar_semana1"]
    assert eventos[0]["origem"] == "quiz_embutido"
    assert json.loads(eventos[0]["dados_json"])["arquetipo"] == "maratonista"
    assert json.loads(eventos[0]["utms_json"])["utm_source"] == "instagram"


def test_evento_compartilhar_aceito_e_gravado_en(client):
    resp = client.post("/eventos", json={
        "funil_id": "lf31-share-en", "evento": "compartilhar_semana1",
        "origem": "venda_en",
        "dados": {"idioma": "en", "arquetipo": "maratonista"},
        "utms": {"utm_source": "pinterest", "utm_medium": "social"}})
    assert resp.status_code == 200
    assert resp.json()["funil_id"] == "lf31-share-en"
    eventos = fs.listar_eventos("lf31-share-en")
    assert [e["evento"] for e in eventos] == ["compartilhar_semana1"]
    assert eventos[0]["origem"] == "venda_en"
    dados = json.loads(eventos[0]["dados_json"])
    assert dados["idioma"] == "en"
    assert dados["arquetipo"] == "maratonista"
    assert json.loads(eventos[0]["utms_json"])["utm_source"] == "pinterest"


def test_compartilhar_encadeia_no_mesmo_funil_pt_en(client):
    # A perna fecha sob um id só por idioma: o quiz abre o funil e o
    # clique no Share cai no mesmo funil_id da sessão.
    for fid, origem, dados in (
        ("lf31-cadeia-pt", "quiz_embutido", {"arquetipo": "velocista"}),
        ("lf31-cadeia-en", "venda_en",
         {"idioma": "en", "arquetipo": "velocista"}),
    ):
        r1 = client.post("/eventos", json={
            "funil_id": fid, "evento": "quiz_iniciado",
            "origem": origem, "dados": {}})
        r2 = client.post("/eventos", json={
            "funil_id": fid, "evento": "compartilhar_semana1",
            "origem": origem, "dados": dados})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert [e["evento"] for e in fs.listar_eventos(fid)] == [
            "quiz_iniciado", "compartilhar_semana1"]


# --- Servido PT: já disparava; comportamento intacto (guarda) ----------

def test_venda_pt_dispara_e_comportamento_intacto(client):
    html = client.get("/venda").text
    # O disparo que já existia: eventoQE no clique da âncora Share.
    assert "eventoQE('compartilhar_semana1'" in html
    assert "cartaoCompartilhavel" in html
    # O compartilhamento em si, byte a byte no que o visitante vê/usa:
    # mesmo link wa.me, mesma mensagem, mesmo texto do botão.
    assert "https://wa.me/?text=" in html
    assert ("Acabei de ver minha semana 1 de treino grátis, com meus "
            "ritmos: https://raulromao.com.br/venda") in html
    assert "Compartilhar minha semana 1 no WhatsApp" in html


# --- Servido EN: o clique passa a disparar o mesmo evento --------------

def test_en_share_dispara_evento(client):
    html = client.get("/en").text
    # A âncora Share ganha o id que a fiação procura.
    assert 'id="shareW1EN"' in html
    # A fiação: listener no clique disparando o evento interno no
    # funil_id da sessão EN, origem venda_en — espelho do PT.
    assert "$('shareW1EN')" in html
    assert "compartilhar_semana1" in html
    assert "evento:'compartilhar_semana1',origem:'venda_en'" in html
    assert "funilIdEN()" in html


def test_en_share_comportamento_intacto(client):
    html = client.get("/en").text
    # Mesmo link wa.me, mesma mensagem, mesmo texto do botão.
    assert "https://wa.me/?text=" in html
    assert ("I just saw my free Week 1 of training, at my paces: "
            "https://raulromao.com.br/en") in html
    assert ">Share my Week 1 on WhatsApp</a>" in html


# --- Arquivo-fonte: a trava vale também sem subir o app -----------------

def test_fontes_carregam_a_medicao_do_compartilhar():
    principal = (RAIZ / "main.py").read_text(encoding="utf-8")
    pt = (RAIZ / "venda.html").read_text(encoding="utf-8")
    en = (RAIZ / "en.html").read_text(encoding="utf-8")
    # Servidor: o tipo entrou na whitelist.
    assert '"compartilhar_semana1"' in principal
    # PT: o disparo que já existia segue lá.
    assert "eventoQE('compartilhar_semana1'" in pt
    # EN: a fiação nova está na fonte.
    assert 'id="shareW1EN"' in en
    assert "compartilhar_semana1" in en
