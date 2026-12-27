"""Resíduo das Auditorias Noturnas nº 2 e nº 4–7 — frase híbrida da
validação EN (dimensão 16, governança do fallback EN).

Achado (nº 2, 21/12, carregado como resíduo nomeado nas nº 4–7):
payload malformado nas rotas EN de exportação/geração respondia 422
com "Check dados and try again." — "dados" em português no meio da
frase inglesa. Causa: no handler _erro_validacao_amigavel, quando o
erro não traz segmento de campo (corpo que nem é objeto), o rótulo
caía no fallback "dados" também no ramo EN.

Defeito adjacente achado na reprodução (27/12, mesmo ramo): item
inválido de lista vazava o ÍNDICE como rótulo — EN "Choose a valid
option for 0." / PT "Escolha uma opção válida para 0." — porque o
loc do Pydantic inclui o índice do item e o handler pegava o último
segmento.

Travas:
- EN sem campo no erro: "Check data and try again." (sem "dados");
- EN item de lista inválido: rótulo é o campo (training days),
  nunca o índice;
- PT espelho intacto e corrigido: "Confira dados e tente de novo."
  e "dias de treino" (nunca "para 0");
- o caminho já correto não muda: payload vazio EN segue pedindo os
  campos em inglês puro.
"""
import os

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

from fastapi.testclient import TestClient

import main

client = TestClient(main.app, raise_server_exceptions=False)

_FICHA_EN = {
    "access_code": "X", "name": "Ana", "goal": "5k",
    "race_date": "2027-11-07", "current_time": "30:00",
    "goal_time": "28:00", "experience": "beginner",
    "weekly_miles": 20, "training_days": ["Sat"], "long_day": "Sat",
    "age": 30,
}

_QUIZ_PT = {
    "objetivo": "10 km", "nivel": "intermediario", "rotina": "moderada",
    "dor": "nenhuma", "idade_faixa": "30_39",
}


def test_en_corpo_lista_exportacao_sem_hibrido():
    r = client.post("/en/export/calendar.ics", json=[])
    assert r.status_code == 422
    detalhe = r.json()["detail"]
    assert "dados" not in detalhe
    assert detalhe == "Check data and try again."


def test_en_corpo_lista_generate_sem_hibrido():
    r = client.post("/en/generate", json=[])
    assert r.status_code == 422
    detalhe = r.json()["detail"]
    assert "dados" not in detalhe
    assert detalhe == "Check data and try again."


def test_en_item_lista_invalido_rotulo_e_o_campo():
    ficha = dict(_FICHA_EN, training_days=["Xyz"])
    r = client.post("/en/generate", json=ficha)
    assert r.status_code == 422
    detalhe = r.json()["detail"]
    assert "training days" in detalhe
    assert "for 0" not in detalhe


def test_pt_corpo_lista_espelho_intacto():
    r = client.post("/gerar_planilha", json=[])
    assert r.status_code == 422
    assert r.json()["detail"] == "Confira dados e tente de novo."


def test_pt_item_lista_invalido_rotulo_e_o_campo():
    quiz = dict(_QUIZ_PT, dias_treino=["Xyz"])
    r = client.post("/amostra", json=quiz)
    assert r.status_code == 422
    detalhe = r.json()["detail"]
    assert "dias de treino" in detalhe
    assert "para 0" not in detalhe


def test_en_payload_vazio_segue_ingles_puro():
    r = client.post("/en/generate", json={})
    assert r.status_code == 422
    detalhe = r.json()["detail"]
    assert "Please enter access code." in detalhe
    assert "dados" not in detalhe
