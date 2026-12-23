"""Provas do Bloco 1 (pacote v3): E404 bilingue, MED-EN, C-1/C-2 e
LEAD-1 (mecanismo construido, envio DESATIVADO por padrao)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


# ---------- E404 ----------
def test_404_en_em_ingles(client):
    r = client.get("/en/rota-que-nao-existe",
                   headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Page not found" in r.text
    assert "href='/en'" in r.text
    assert "Página não encontrada" not in r.text


def test_404_pt_em_portugues(client):
    r = client.get("/rota-que-nao-existe",
                   headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Página não encontrada" in r.text
    assert "href='/venda'" in r.text


def test_404_json_en_continua_bilingue(client):
    r = client.get("/en/rota-que-nao-existe",
                   headers={"accept": "application/json"})
    assert r.status_code == 404
    assert "Page or resource not found" in r.text


# ---------- MED-EN ----------
def test_en_tem_pixel_e_initiatecheckout_usd(client):
    r = client.get("/en")
    assert r.status_code == 200
    assert "fbq('init', '1915602596523769')" in r.text
    assert "fbq('track', 'PageView')" in r.text
    assert ("fbq('track', 'InitiateCheckout', "
            "{value: 39.00, currency: 'USD'})") in r.text
    assert "utm_campaign=compra_direta" in r.text


def test_quiz_en_tem_pixel(client):
    r = client.get("/en/quiz")
    assert r.status_code == 200
    assert "fbq('init', '1915602596523769')" in r.text


def test_amostra_en_checkout_com_utm(client):
    r = client.post("/en/sample", json={
        "goal": "10k", "level": "intermediate", "routine": "moderate",
        "days": ["Mon", "Wed", "Fri", "Sat"], "pain": "none",
        "age": "30_39", "years": "2y_5y", "strength": "once",
        "time_distance": "10k", "time_recent": "50:00"})
    assert r.status_code == 200
    url = r.json()["checkout_url"]
    assert "utm_source=site" in url
    assert "utm_campaign=quiz_embutido" in url


# ---------- C-1 / C-2 ----------
def test_c1_mecanismo_presente_pt_en():
    venda = (ROOT / "venda.html").read_text(encoding="utf-8")
    indice = (ROOT / "gerar.html").read_text(encoding="utf-8")
    en = (ROOT / "en.html").read_text(encoding="utf-8")
    quiz_en = (ROOT / "quiz-en.html").read_text(encoding="utf-8")
    # quiz grava o rascunho (os dois idiomas)
    assert "localStorage.setItem('quiz-rascunho'" in venda
    assert "localStorage.setItem('quiz-draft-en'" in en
    assert "localStorage.setItem('quiz-draft-en'" in quiz_en
    # gerador PT aplica o rascunho do quiz; seletor C-2 presente
    assert "aplicarRascunhoQuiz" in indice
    assert "convite-amostra" in indice
    # gerador EN: rascunho proprio de 7 dias (aceite do C-1 v3)
    assert "gerar-planilha-rascunho-en" in en
    assert "quiz-draft-en" in en


# ---------- LEAD-1 ----------
_RESPOSTAS_LEAD = {
    "objetivo": "10 km", "nivel": "intermediario", "rotina": "moderada",
    "dias_treino": ["Segunda", "Quarta", "Sexta", "Sábado"],
    "dor": "nenhuma", "idade_faixa": "30_39", "anos_corrida": "2a_5a",
    "fortalecimento": "1x", "tempo_distancia": "10 km",
    "tempo_recente": "50:00"}


def _post_lead(client):
    return client.post("/leads", json={
        "funil_id": "teste-lead1", "nome": "Corredora Teste",
        "email": "lead1@example.com", "whatsapp": "",
        "origem": "quiz_embutido", "respostas": _RESPOSTAS_LEAD,
        "utms": {}, "consentimento": True})


def test_lead1_desativado_por_padrao(client, monkeypatch):
    assert main.LEAD1_ENVIO_ATIVO is False
    chamadas = []
    monkeypatch.setattr(
        main, "_enviar_amostra_lead",
        lambda *a: chamadas.append(a) or True)
    r = _post_lead(client)
    assert r.status_code == 200
    assert chamadas == [], "com a flag desligada, nada pode ser enviado"


def test_lead1_ligado_envia_uma_vez(client, monkeypatch):
    chamadas = []

    def fake_enviar(email, nome, amostra):
        chamadas.append((email, nome, amostra))
        return True

    monkeypatch.setattr(main, "_enviar_amostra_lead", fake_enviar)
    monkeypatch.setattr(main, "LEAD1_ENVIO_ATIVO", True)
    r = _post_lead(client)
    assert r.status_code == 200
    assert len(chamadas) == 1
    email, nome, amostra = chamadas[0]
    assert email == "lead1@example.com"
    assert amostra["semana"]["treinos"], "amostra real, nao vazia"
    assert any(t.get("visivel") for t in amostra["semana"]["treinos"])


def test_lead1_email_renderiza_amostra_real():
    amostra = main.gerar_amostra(
        main.RespostasQuizCurto(**_RESPOSTAS_LEAD), None)
    texto = main._corpo_email_amostra_lead_texto("Corredora", amostra)
    html = main._corpo_email_amostra_lead_html("Corredora", amostra)
    visiveis = [t for t in amostra["semana"]["treinos"]
                if t.get("visivel")]
    assert visiveis
    for t in visiveis:
        assert t["dia"] in texto and t["dia"] in html
    # Pacote da Virada, Item 3 (prévia 23/12/2026): a amostra ganhou
    # nome de vitrine — Desafio Semana 1 — e o assunto do LEAD-1
    # acompanha. A entrega é a MESMA (a semana 1 real da amostra);
    # o que esta asserção trava é o assunto identificar a entrega.
    assert main.LEAD1_ASSUNTO.startswith("Seu Desafio Semana 1 chegou")
    assert "uma única" in main.LEAD1_CONSENTIMENTO_TEXTO
