"""Correção B-9 (Avaliação Master Dev, 30/12/2026): rate limiting
nos endpoints de avaliação da triagem de saúde.

/triagem/avaliar e /en/triage/evaluate nasceram com a C1 (30/12)
FORA do mapa _LIMITES_TAXA: rota pública de escrita sem o teto que
as irmãs têm (/leads, /amostra, /gerar_planilha — 10/min por IP).
Este arquivo trava o defeito nos dois idiomas:

- abaixo do teto, as condutas de hoje seguem intactas (APTO,
  bandeira, INCOMPLETA e recusa de consentimento respondem igual);
- acima do teto, 429 com Retry-After e a mensagem padrão da casa;
- os tetos são por rota: estourar o PT não limita o EN.

O teto (10/min por IP) é o mesmo das rotas irmãs de escrita do
fluxo do comprador — a avaliação da triagem acontece dentro da
geração, e um comprador real avalia poucas vezes por minuto
(preenche, corrige, reavalia); quem dispara dezenas de avaliações
por minuto no mesmo IP é robô ou abuso, não comprador.
"""

import pytest
from fastapi.testclient import TestClient

import main
import triagem_saude as ts


@pytest.fixture()
def client():
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _modo_ciencia(monkeypatch):
    monkeypatch.setenv("TRIAGEM_GERACAO_MODO", "ciencia")


def _corpo(**over):
    base = {
        "consentimento_saude": True,
        "versao_termo": ts.TERMO_TRIAGEM_VERSAO,
        "parq": {q: False for q in
                 ("q1", "q2", "q3", "q4", "q5", "q6", "q7")},
        "condicoes": {},
        "liberacao_medica": False,
        "detalhamentos": {},
        "ciencia_orientacao": False,
        "liberacao_pos_triagem": False,
    }
    for chave, valor in over.items():
        if chave in ("parq", "condicoes", "detalhamentos"):
            base[chave].update(valor)
        else:
            base[chave] = valor
    return {"respostas": ts.RespostasTriagem(**base).model_dump()}


# --- o mapa: as duas rotas dentro do rate limiting --------------------

def test_mapa_inclui_triagem_pt_en():
    assert main._LIMITES_TAXA["/triagem/avaliar"] == (10, 60)
    assert main._LIMITES_TAXA["/en/triage/evaluate"] == (10, 60)
    rota, limite = main._limite_para("/triagem/avaliar")
    assert (rota, limite) == ("/triagem/avaliar", (10, 60))
    rota, limite = main._limite_para("/en/triage/evaluate")
    assert (rota, limite) == ("/en/triage/evaluate", (10, 60))


# --- abaixo do teto: as condutas de hoje, intactas --------------------

def test_uso_normal_pt_condutas_intactas(client):
    # As 4 condutas da avaliação ao vivo, repetidas como um
    # comprador real faria (preenche, corrige, reavalia): 10
    # avaliações no minuto, nenhuma barrada.
    casos = [
        (_corpo(), "APTO"),
        (_corpo(parq={"q2": True}), "BLOQUEADO_PENDENTE_MEDICO"),
        (_corpo(parq={"q3": None}), "INCOMPLETA"),
        (_corpo(consentimento_saude=False), "SEM_CONSENTIMENTO"),
        (_corpo(condicoes={"diabetes": True}), "REQUER_DETALHAMENTO"),
        (_corpo(), "APTO"),
        (_corpo(parq={"q2": True}), "BLOQUEADO_PENDENTE_MEDICO"),
        (_corpo(parq={"q3": None}), "INCOMPLETA"),
        (_corpo(consentimento_saude=False), "SEM_CONSENTIMENTO"),
        (_corpo(), "APTO"),
    ]
    for corpo, estado in casos:
        r = client.post("/triagem/avaliar", json=corpo)
        assert r.status_code == 200, r.text
        assert r.json()["estado"] == estado


def test_uso_normal_en_condutas_intactas(client):
    casos = [
        (_corpo(), "APTO"),
        (_corpo(parq={"q2": True}), "BLOQUEADO_PENDENTE_MEDICO"),
        (_corpo(parq={"q3": None}), "INCOMPLETA"),
        (_corpo(consentimento_saude=False), "SEM_CONSENTIMENTO"),
    ]
    orientacao_bloqueio = None
    for corpo, estado in casos:
        r = client.post("/en/triage/evaluate", json=corpo)
        assert r.status_code == 200, r.text
        assert r.json()["estado"] == estado
        if estado == "BLOQUEADO_PENDENTE_MEDICO":
            orientacao_bloqueio = r.json()["orientacao"]
    # A orientação do bloqueio sai em inglês, com a avaliação médica.
    assert "medical evaluation" in orientacao_bloqueio


# --- acima do teto: 429 nos dois idiomas -------------------------------

def test_rajada_pt_dispara_429(client):
    corpo = _corpo()
    for _ in range(10):
        assert client.post(
            "/triagem/avaliar", json=corpo).status_code == 200
    r = client.post("/triagem/avaliar", json=corpo)
    assert r.status_code == 429
    assert "retry-after" in r.headers
    assert int(r.headers["retry-after"]) >= 1
    assert r.json()["detail"] == \
        "Muitas requisições. Tente novamente em instantes."


def test_rajada_en_dispara_429(client):
    corpo = _corpo()
    for _ in range(10):
        assert client.post(
            "/en/triage/evaluate", json=corpo).status_code == 200
    r = client.post("/en/triage/evaluate", json=corpo)
    assert r.status_code == 429
    assert "retry-after" in r.headers
    assert int(r.headers["retry-after"]) >= 1


def test_tetos_independentes_por_rota(client):
    # Estourar o teto do PT não limita o EN (baldes por rota),
    # como nas rotas irmãs do mapa.
    corpo = _corpo()
    for _ in range(11):
        client.post("/triagem/avaliar", json=corpo)
    assert client.post(
        "/triagem/avaliar", json=corpo).status_code == 429
    assert client.post(
        "/en/triage/evaluate", json=corpo).status_code == 200


def test_limpar_registro_restaura(client):
    corpo = _corpo()
    for _ in range(11):
        client.post("/triagem/avaliar", json=corpo)
    assert client.post(
        "/triagem/avaliar", json=corpo).status_code == 429
    main._limpar_limites_taxa()
    assert client.post(
        "/triagem/avaliar", json=corpo).status_code == 200
