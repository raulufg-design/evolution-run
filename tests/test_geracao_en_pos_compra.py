"""EN post-purchase generation lock (17/12/2026).

A buyer who paid in English must be able to generate the complete
plan in English/miles from /en, with the same code rules as PT, and
a sale recorded with idioma="en" must produce the EN PDF even if it
arrives through the PT endpoint. Staging only: invented test codes,
isolated SQLite (conftest), no real purchase/e-mail.
"""
import os
import re
import shutil
import subprocess
from datetime import date, timedelta

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

from fastapi.testclient import TestClient

import codigos_store as cs
import main
from gerar_pdf_en import adaptar_plano_real

client = TestClient(main.app, raise_server_exceptions=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _payload_en(code="EN-GEN-0001"):
    return {
        "access_code": code,
        "name": "Ana Runner",
        "goal": "marathon",
        "race_date": (date.today() + timedelta(weeks=20)).isoformat(),
        "current_time": "4:00:00",
        "goal_time": "3:45:00",
        "experience": "intermediate",
        "weekly_miles": 27.96,
        "training_days": ["Tue", "Thu", "Sat", "Sun"],
        "long_day": "Sun",
        "current_pain": False,
        "age": 35,
        "years_running": "2y_5y",
        "strength": "once",
        "injury_12m": "none",
        "longest_distance": "9_32_13_11mi",
        "regularity": "almost_all",
        "longest_session_miles": 11.18,
        "workout_time": "06:00",
    }


def _payload_pt(code):
    return {
        "codigo_acesso": code,
        "nome": "Ana Runner",
        "distancia": "42 km",
        "tempo_atual": "4:00:00",
        "tempo_alvo": "3:45:00",
        "experiencia": "Intermediário (Melhorar Tempo)",
        "volume_semanal": 45,
        "data_prova": (date.today() + timedelta(weeks=20)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo",
        "idade": 35,
        "anos_corrida": "2a_5a",
        "fortalecimento": "1x",
        "lesao_12m": "nao",
        "maior_distancia": "15_21km",
        "regularidade": "quase_todas",
        "maior_sessao_30d_km": 18,
    }


def _pdf_text(pdf_bytes, tmp_path):
    if not shutil.which("pdftotext"):
        return ""
    path = tmp_path / "plan-en.pdf"
    path.write_bytes(pdf_bytes)
    out = tmp_path / "plan-en.txt"
    subprocess.run(
        ["pdftotext", "-layout", str(path), str(out)],
        check=True, capture_output=True)
    return out.read_text(encoding="utf-8", errors="ignore")


_RESIDUE = [
    "Aquecimento", "Desaquecimento", "Parte principal", "semana",
    "Semana", "prova", "treino", "leve", "longo", "Descanso",
    "ritmo", "moderado", "limiar", "trotando", "caminhando",
    "parado", "descarga", "soltura", "terço", "tiro", "km",
    "min/km", "km/h", "força", "você", "não",
]


def _assert_zero_pt_residue(text):
    for word in _RESIDUE:
        assert not re.search(
            r"(?<!\w)" + re.escape(word) + r"(?!\w)", text,
            flags=re.I), word


def test_formulario_geracao_en_em_en():
    with open(os.path.join(ROOT, "en.html"), encoding="utf-8") as f:
        en = f.read()
    for marker in (
            "Already bought? Generate your complete plan",
            "Step 1 · Your access", "Step 2 · Your race",
            "Step 3 · Where you are now", "Step 4 · Your week",
            "Access code (after purchase)",
            "Current weekly volume (miles)",
            "For runners 18+ only",
            "/en/validate-code", "/en/generate",
            "weekly_miles", "longest_session_miles",
            "30 minutes"):
        assert marker in en, marker
    assert "min/km" not in en and "km/h" not in en


def test_milhas_na_borda_km_dentro():
    ficha = main._ficha_pt_da_en(
        main.FichaAlunoEN(**_payload_en()))
    assert ficha.volume_semanal == 45
    assert ficha.maior_sessao_30d_km == 18.0
    assert ficha.distancia == "42 km"
    assert ficha.dia_longo == "Domingo"


def test_geracao_en_ponta_a_ponta_codigo_teste(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    cs.popular_se_vazio(["EN-GEN-0001", "EN-GEN-0002"])
    cs.reservar_codigo(
        "ana@example.com", "Ana Runner",
        "Personalized Running Plan", "tx-en-gen-1", idioma="en")

    r = client.post("/en/validate-code",
                    json={"access_code": "EN-GEN-0001"})
    assert r.status_code == 200 and r.json() == {"valid": True}

    r = client.post("/en/generate", json=_payload_en())
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"
    assert "Personalized_Running_Plan_" in r.headers[
        "content-disposition"]
    texto = _pdf_text(r.content, tmp_path)
    if texto:
        semanas = re.findall(r"WEEK (\d+) -", texto)
        assert semanas == [str(i) for i in range(1, 21)], semanas
        for marker in ("Warm-up:", "Main set:", "Cool-down:",
                       "Pace ", "Speed ", "mph", "26.22 mi",
                       "FINAL NOTICES", "CYCLE SUMMARY"):
            assert marker in texto, marker
        _assert_zero_pt_residue(texto)


def test_idioma_da_venda_gera_pdf_en(tmp_path, monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    cs.popular_se_vazio(["EN-SALE-01", "PT-SALE-01"])
    cs.reservar_codigo(
        "ana@example.com", "Ana Runner",
        "Personalized Running Plan", "tx-en-sale", idioma="en")
    cs.reservar_codigo(
        "ana@example.com", "Ana Runner", "Planilha",
        "tx-pt-sale", idioma="pt")

    r_en = client.post("/gerar_planilha",
                       json=_payload_pt("EN-SALE-01"))
    assert r_en.status_code == 200, r_en.text
    assert "Personalized_Running_Plan_" in r_en.headers[
        "content-disposition"]
    texto = _pdf_text(r_en.content, tmp_path)
    if texto:
        assert "WEEK 1 -" in texto and "WEEK 20 -" in texto
        _assert_zero_pt_residue(texto)

    r_pt = client.post("/gerar_planilha",
                       json=_payload_pt("PT-SALE-01"))
    assert r_pt.status_code == 200, r_pt.text
    assert "Planilha_RaulRomao_" in r_pt.headers[
        "content-disposition"]


def test_adaptador_plano_real_semanas_e_zero_residuo():
    ficha = main.FichaAluno(**_payload_pt("TESTE"))
    plano = main._montar_dados_plano(ficha, "TESTE")
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos,
        main._blocos_grafico_treino)
    assert len(adaptado["semanas"]) == 20
    assert [s["numero"] for s in adaptado["semanas"]] == list(
        range(1, 21))
    assert adaptado["distancia_km"] == 42.195
    texto = str(adaptado)
    _assert_zero_pt_residue(texto)
    for semana in adaptado["semanas"]:
        for treino in semana["treinos"]:
            assert treino["etiqueta"] in (
                "EASY", "QUALITY", "LONG", "SHAKEOUT", "RACE",
                "REST")


def test_erros_en_e_flag_desligada(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    menor = _payload_en("EN-GEN-0009")
    menor["age"] = 17
    r = client.post("/en/generate", json=menor)
    assert r.status_code == 422
    assert "18 and over" in r.json()["detail"]

    r = client.post("/en/validate-code",
                    json={"access_code": "NOPE-0000"})
    assert r.status_code == 401
    assert "Invalid or already used" in r.json()["detail"]

    monkeypatch.setenv("EN_ENABLED", "0")
    assert client.post(
        "/en/validate-code",
        json={"access_code": "EN-GEN-0001"}).status_code == 404
    assert client.post(
        "/en/generate", json=_payload_en()).status_code == 404
    assert client.get("/venda").status_code == 200
