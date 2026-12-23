"""Trava da Avaliação Funil 22/12/2026 — achado F-1/F-3.

F-1: a amostra EN tem que nascer ligada ao funil_id DO VISITANTE
(o mesmo dos eventos quiz_iniciado/quiz_concluido/checkout_clicado),
o checkout da amostra tem que carregar esse id no utm_content
(nunca "en-sem-funil" para quem respondeu o quiz) e o evento
amostra_gerada da EN tem que ser classificado como EN no
admin_resumo (funis_en), não como PT.

F-3 (estático): o quiz_iniciado EN só pode disparar em clique
DENTRO do quiz (#quiz), nunca no primeiro clique em qualquer
lugar da página (link de checkout direto incluído).
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store
import main

RAIZ = Path(__file__).resolve().parent.parent

PAYLOAD_EN = {
    "goal": "half", "level": "intermediate", "routine": "moderate",
    "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
    "age": "30_39", "years": "2y_5y", "strength": "once",
    "time_distance": None, "time_recent": None,
    "funil_id": "en-testeavaliacao1",
}


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def test_amostra_en_usa_funil_do_visitante(client):
    resp = client.post("/en/sample", json=PAYLOAD_EN)
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["funil_id"] == "en-testeavaliacao1"
    assert "utm_content=en-testeavaliacao1" in dados["checkout_url"]
    assert "en-sem-funil" not in dados["checkout_url"]


def test_amostra_en_classificada_en_no_painel(client):
    resp = client.post("/en/sample", json=PAYLOAD_EN)
    assert resp.status_code == 200
    resumo = fundacao_store.admin_resumo()
    assert resumo["funis_en"].get("amostra_gerada", 0) >= 1
    assert resumo["funis_pt"].get("amostra_gerada", 0) == 0


def test_quiz_iniciado_en_so_dentro_do_quiz():
    # Item 5/A4 (23/12/2026) supersede o mecanismo desta trava: o
    # quiz_iniciado EN não dispara mais em clique (nem dentro de
    # #quiz — a trava F-3 só limitava o clique à caixa) e sim na
    # PRIMEIRA RESPOSTA, via marcarInicioEN, uma única vez; e o
    # quiz-en.html deixou de ser servido (C7: /en/quiz redireciona
    # para a superfície única do en.html). O espírito da trava —
    # nenhum disparo fora do início real do quiz — segue, com o
    # mecanismo novo verificado aqui e nas travas do Item 5.
    html = (RAIZ / "en.html").read_text(encoding="utf-8")
    assert "marcarInicioEN" in html
    assert "enviado=true" not in html.replace(" ", "")
