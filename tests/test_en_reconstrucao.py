"""EN reconstruction in the official repo (17/12/2026).

Fresh tests for the rebuilt English layer: flag off by default
(404, PT untouched), conversions, PT plan never mutated, EN sample
from the same engine, EN e-mails fail-safe PT, manual/PDF generation.
"""
import copy
import hashlib
import json
import os

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

from fastapi.testclient import TestClient

import main
from i18n_en import (
    build_code_email_en,
    build_pdf_email_en,
    detect_language,
    display_plan_en,
    fmt_mi,
    fmt_pace_mi,
    translate_text,
)

client = TestClient(main.app, raise_server_exceptions=False)


def test_conversoes():
    assert fmt_mi(42.195) == "26.22 mi"
    assert fmt_mi(30) == "18.64 mi"
    assert fmt_mi(28) == "17.40 mi"
    assert fmt_pace_mi(300) == "8:03/mi"  # 5:00/km


def test_traducao_sem_hibridos():
    out = translate_text(
        "Aquecimento leve. Pace 05:59–06:27 min/km · "
        "Velocidade 9,3–10,0 km/h. Treino longo de 30 km no Sábado.")
    assert "Warm-up" in out and "Long run" in out
    assert "18.64 mi" in out and "Saturday" in out
    assert "min/km" not in out and "km/h" not in out
    assert "uecimento" not in out.replace("Warm-up", "")


def test_plano_pt_nao_mutado():
    plano = {"semanas": [{"volume_km": 30, "treinos": [
        {"dia": "Sábado", "treino": "Treino longo 30 km"}]}]}
    antes = hashlib.sha256(
        json.dumps(plano, sort_keys=True).encode()).hexdigest()
    en = display_plan_en(plano)
    depois = hashlib.sha256(
        json.dumps(plano, sort_keys=True).encode()).hexdigest()
    assert antes == depois
    assert "Saturday" in json.dumps(en)


def test_flag_desligada_404_e_pt_intacto(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "0")
    for rota in ("/en", "/en/quiz", "/en/calculator"):
        assert client.get(rota).status_code == 404
    assert client.post("/en/sample", json={}).status_code == 404
    assert client.get("/venda").status_code == 200
    assert client.get("/calculadora").status_code == 200


_PAYLOAD_EN = {
    "goal": "marathon", "level": "intermediate", "routine": "moderate",
    "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
    "age": "30_39", "years": "2y_5y", "strength": "once",
    "time_distance": "10k", "time_recent": "0:50:00",
}


def test_amostra_en_mesmo_motor(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    r = client.post("/en/sample", json=_PAYLOAD_EN)
    assert r.status_code == 200, r.text
    dados = r.json()
    # MED-EN (Bloco 1, pacote v3): o checkout da amostra EN carrega as
    # UTMs do funil, espelhando o PT (antes era a URL crua).
    # F-1 (Avaliação Funil 22/12) supersede o fallback "en-sem-funil":
    # o utm_content passa a ser o funil_id que a amostra realmente usou
    # (o do visitante, enviado pela página; sem ele, o cunhado pelo
    # servidor em gerar_amostra — paridade com o PT, que nunca teve
    # marcador "sem-funil": o checkout encadeia com o evento
    # amostra_gerada em vez de sair órfão).
    assert dados["checkout_url"] == (
        "https://pay.hotmart.com/D109028906H?off=v4tn6czs&checkoutMode=10"
        "&utm_source=site&utm_medium=venda&utm_campaign=quiz_embutido"
        "&utm_content=" + dados["funil_id"])
    assert "en-sem-funil" not in dados["checkout_url"]
    assert dados["checkout_status"] == "hotmart_en_active"
    texto = json.dumps(dados, ensure_ascii=False)
    assert "min/km" not in texto
    bloqueadas = [t for t in dados["semana"]["treinos"]
                  if not t.get("visivel")]
    assert bloqueadas and all("treino" not in t for t in bloqueadas)


def test_amostra_en_menor_18_e_sem_idade(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    menor = dict(_PAYLOAD_EN, age="under_18")
    r = client.post("/en/sample", json=menor)
    assert r.status_code == 422 and "18" in r.json()["detail"]
    sem = {k: v for k, v in _PAYLOAD_EN.items() if k != "age"}
    assert client.post("/en/sample", json=sem).status_code == 422


def test_emails_en_e_failsafe_pt():
    codigo = build_code_email_en("Ana", "ABC123")
    assert "Your code is here" in codigo["subject"]
    assert "30 minutes" in codigo["text"]
    assert "(30 minutes)" not in codigo["text"]
    assert "15-day" in codigo["text"] and "CREF" in codigo["text"]
    pdf = build_pdf_email_en("Ana", 42.195, "04/11/2027")
    assert "26.22 mi by Apr 11, 2027" in pdf["subject"]
    assert detect_language({}) == "pt"
    assert detect_language({"language": "en"}) == "en"
    assert detect_language(
        {"product": "Personalized Running Plan"}) == "en"
    assert detect_language({"product": "Planilha"}) == "pt"


def test_manual_e_pdf_en_geram(tmp_path, monkeypatch):
    monkeypatch.chdir(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from gerar_manual_en import gerar_manual_en
    from gerar_pdf_en import gerar_pdf_en
    manual = gerar_manual_en(str(tmp_path / "manual-en.pdf"))
    assert os.path.getsize(manual) > 1000
    plano = {
        "atleta": {"Nome": "Ana", "Prova": "42 km"},
        "zonas": {"Z2": "Pace 05:59–06:27 min/km · "
                         "Velocidade 9,3–10,0 km/h"},
        "semanas": [{
            "numero": 1, "fase": "Base", "volume_km": 30,
            "sugestao": "Corrida leve", "distribuicao": {"leve": "80%"},
            "combustivel_longo": "gel a cada 30 min",
            "treinos": [{
                "dia": "Sábado", "etiqueta": "LONG",
                "distancia_km": 18,
                "aquecimento": "Aquecimento 2 km",
                "principal": "Treino longo 14 km",
                "desaquecimento": "Desaquecimento 2 km",
            }],
        }],
        "avisos": ["Dor atual: procure médico"],
    }
    copia = copy.deepcopy(plano)
    pdf = gerar_pdf_en(plano, str(tmp_path / "plan-en.pdf"))
    assert os.path.getsize(pdf) > 1000
    assert plano == copia
