"""Smoke tests do endpoint POST /gerar_planilha (main.py).

Gera PDFs reais com códigos de teste (EVO-TEST-*) num SQLite isolado
(ver conftest.py) e verifica: status 200 + PDF válido, regeneração na
janela de 30 min sem gastar outro código, e rejeição (422) de alvo
implausível. Não toca no banco de produção nem em códigos reais.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
from main import app


@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-PDF-1", "EVO-TEST-PDF-2"])
    return TestClient(app)


def _ficha(codigo="EVO-TEST-PDF-1", **overrides):
    dados = {
        "codigo_acesso": codigo,
        "nome": "Atleta Teste",
        "distancia": "10 km",
        "tempo_atual": "60:00",
        "tempo_alvo": "50:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(days=90)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado"],
        "dia_longo": "Sábado", "idade": 35,
    }
    dados.update(overrides)
    return dados


def test_gerar_planilha_pdf_ok(cliente):
    r = cliente.post("/gerar_planilha", json=_ficha())
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:5] == b"%PDF-"
    assert len(r.content) > 10_000


def test_gerar_planilha_ciclo_longo_52_semanas(cliente):
    # F1: ciclo de 52 semanas gera PDF (24 primeiras semanas + aviso).
    r = cliente.post(
        "/gerar_planilha",
        json=_ficha(
            distancia="42 km",
            tempo_atual="240:00",
            tempo_alvo="200:00",
            data_prova=(date.today() + timedelta(days=365)).isoformat(),
        ),
    )
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"


def test_gerar_planilha_volume_minimo_7_dias(cliente):
    # F2: volume 7 com 7 dias (1 km/dia) gera PDF sem erro.
    r = cliente.post(
        "/gerar_planilha",
        json=_ficha(
            codigo="EVO-TEST-PDF-2",
            volume_semanal=7,
            data_prova=(date.today() + timedelta(days=56)).isoformat(),
            dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"],
            dia_longo="Domingo", idade=35,
        ),
    )
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"


def test_regeneracao_mesmo_codigo_30_min(cliente):
    assert cliente.post("/gerar_planilha", json=_ficha()).status_code == 200
    # Mesmo código, segunda geração dentro da janela: 200 de novo.
    assert cliente.post("/gerar_planilha", json=_ficha()).status_code == 200


def test_alvo_implausivel_rejeitado_422(cliente):
    r = cliente.post("/gerar_planilha", json=_ficha(tempo_alvo="20:00"))
    assert r.status_code == 422
