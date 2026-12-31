"""EN parity closure (17/12/2026): sale/quiz/calculator depth,
e-mails wired to purchase/webhook/store with fail-safe PT language,
complete manual, PDF visual parity guards. Flag off = PT untouched.
"""
import os

import pytest

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

from fastapi.testclient import TestClient

import codigos_store as cs
import main
from i18n_en import build_code_email_en, build_pdf_email_en

client = TestClient(main.app, raise_server_exceptions=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def test_venda_en_profundidade_paridade():
    en = _read("en.html")
    assert len(en) > 18000  # era 4.177 bytes (enxuta)
    for marker in ("One path, three steps", "Why it is not generic",
                   "17.4–18.6 mi", "Built by someone who runs",
                   "What you receive", "30-minute correction window",
                   "Honest comparison, no hype", "US$39",
                   "15-day money-back guarantee", "Quick questions",
                   "Privacy, cookies and your data", "Summarized terms",
                   "Question 1 of 9", "Pace min/mi", "Speed mph",
                   "18+ only", "CREF 12582-G/GO"):
        assert marker in en, marker
    assert "R$ 97" not in en and "min/km" not in en


def test_quiz_en_passo_a_passo():
    quiz = _read("quiz-en.html")
    for marker in ("Question ", "of 9", "q-bar", "q-back",
                   "Which days do you train", "Choose ",
                   "I don't know my time", "Building your week",
                   "Try again", "Cycle X-ray", "Get my complete cycle"):
        assert marker in quiz, marker
    assert "<select" not in quiz  # não é mais formulário único


def test_calculadora_en_paridade():
    calc = _read("calculadora-en.html")
    for marker in ("Pace ⇄ treadmill speed", "min:sec per mile",
                   "Speed (mph)", "At this pace, you run",
                   "26.22 mi", "See my free Week 1"):
        assert marker in calc, marker
    assert "km/h" not in calc


def test_manual_en_completo():
    manual = _read("runners-guide-en.md")
    assert len(manual) > 5000
    for marker in ("## 1.", "## 10.", "## Glossary", "17.4",
                   "4-week taper counting race week", "pain lock",
                   "seek medical advice"):
        assert marker.lower() in manual.lower(), marker


@pytest.mark.sqlite  # fixa o SQLite na mão (arquivo próprio, sem DATABASE_URL)
def test_store_idioma_failsafe_pt(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "DB_PATH", str(tmp_path / "codes.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cs.popular_se_vazio(["ENPARITY01", "ENPARITY02", "ENPARITY03"])
    cs.reservar_codigo("a@teste.com", "Ana", "Personalized Running Plan",
                       "tx-en-1", idioma="en")
    cs.reservar_codigo("b@teste.com", "Bia", "Planilha", "tx-pt-1")
    cs.reservar_codigo("c@teste.com", "Cid", "Planilha", "tx-xx-1",
                       idioma="fr")
    assert cs.buscar_venda_por_transacao("tx-en-1")["idioma"] == "en"
    assert cs.buscar_venda_por_transacao("tx-pt-1")["idioma"] == "pt"
    assert cs.buscar_venda_por_transacao("tx-xx-1")["idioma"] == "pt"


def test_webhook_en_so_com_flag_ligada(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "0")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    assert main._produto_confere("Personalized Running Plan") is False
    assert main._produto_confere(
        "Planilha Personalizada de Corrida de Rua") is True
    monkeypatch.setenv("EN_ENABLED", "1")
    assert main._produto_confere("Personalized Running Plan") is True
    assert main._idioma_da_compra(
        {}, "Personalized Running Plan — Raul Romão") == "en"
    assert main._idioma_da_compra(
        {"data": {"buyer": {"locale": "en-US"}}}, "Planilha") == "en"
    assert main._idioma_da_compra({}, "Planilha") == "pt"
    assert main._idioma_da_compra(
        {"data": {"purchase": {"language": "pt-BR"}}},
        "Planilha") == "pt"


def test_emails_en_espelho_pt():
    codigo = build_code_email_en("Ana Silva", "ABC123")
    assert codigo["subject"] == \
        "Your code is here — generate your plan, Ana"
    for marker in ("4 steps", "30 minutes", "15-day", "CREF",
                   "WhatsApp", "bonus is guaranteed", "18+"):
        assert marker in codigo["text"], marker
    com_bonus = build_code_email_en(
        "Ana", "ABC123", bonus_url="https://x.test/bonus?lang=en")
    assert "lang=en" in com_bonus["text"]
    pdf = build_pdf_email_en("Ana", 42.195, "04/11/2027",
                             redownload_url="https://x.test/r")
    assert "26.22 mi by Apr 11, 2027" in pdf["subject"]
    for marker in ("Pace min/mi", "Speed mph", "30 days",
                   "seek medical advice", "Garmin", "COROS"):
        assert marker in pdf["text"], marker


def test_amostra_en_campos_milhas(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    r = client.post("/en/sample", json={
        "goal": "marathon", "level": "intermediate",
        "routine": "moderate", "days": ["Tue", "Thu", "Sat", "Sun"],
        "pain": "none", "age": "30_39", "years": "2y_5y",
        "strength": "once", "time_distance": "10k",
        "time_recent": "0:50:00"})
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["distancia"] == "26.22 mi"
    xray = dados["semana"]["raio_x_ciclo"]
    assert "volume_pico_mi" in xray and "volume_pico_km" not in xray
    texto = str(dados)
    assert "min/km" not in texto and "26.10 mi" not in texto
    assert "28-18.64" not in texto


def test_flag_desligada_rotas_en_404(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "0")
    for rota in ("/en", "/en/quiz", "/en/calculator"):
        assert client.get(rota).status_code == 404
    assert client.get("/venda").status_code == 200


def test_checkout_en_oficial_ligado_sem_checkout_br():
    # Checkout oficial Hotmart EN (17/12): selo garantia via
    # checkoutMode=10; EN nunca cai no checkout brasileiro.
    url = ("https://pay.hotmart.com/D109028906H"
           "?off=v4tn6czs&checkoutMode=10")
    en = _read("en.html")
    assert en.count(url) >= 2  # compra direta + secao de preco
    for name in ("en.html", "quiz-en.html", "calculadora-en.html"):
        html = _read(name)
        assert "K108837364X" not in html, name
        assert "opening soon" not in html and "opens soon" not in html
