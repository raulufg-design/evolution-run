"""Item 5 do Pacote de Marketing v2 — funil EN (prévia 23/12/2026).

Ordem interna do desenho (mapa de paridade, lote-05): A2+A3 -> A1 ->
B1/B2 -> C4/C7. A reverificação de produção de 23/12 mediu que A1
(pixel), A2 (funil_id persistente) e a conclusão B3 já estavam no ar
(MED-EN/C-3/F-1); estas travas cobrem o que seguia aberto:

- A3: as UTMs da URL viajam nos eventos internos EN e no payload da
  amostra EN (o evento amostra_gerada as carrega) — antes, `utms:{}`
  fixo nas duas superfícies e o handler EN nem repassava o campo.
- A4: `quiz_iniciado` + QuizStart (pixel) disparam no INÍCIO REAL do
  quiz (primeira resposta), uma única vez — antes, qualquer clique
  dentro de #quiz (inclusive "Back") disparava, e o pixel nem tinha
  QuizStart no EN. Refina a trava F-3 de 22/12, que só limitava o
  clique à caixa do quiz.
- B3: a amostra EN volta a carregar `whatsapp_url` — com o texto da
  mensagem em inglês (antes, `amostra_en` removia a URL porque o
  texto montado pelo motor é PT).
- 5-B (B1/B2): o bloco de contato EN (F3, textos da fonte) existe no
  resultado do /en, salva via POST /leads com origem EN, dispara o
  Lead da Meta na captura confirmada (B3 herdado) — e o servidor
  grava o consentimento EM INGLÊS para origens EN (antes gravava o
  texto PT para qualquer lead) e o gancho LEAD-1 (e-mail da amostra
  em PT) NÃO dispara para lead EN.
- C4: o resultado EN renderiza o que o payload já carrega (chips das
  respostas, perfil do corredor, painel VDOT/nível, ritmo-base,
  aviso de dor, cartões, raio-X com fases, glossário, nota de valor,
  garantia dedicada, compartilhar e WhatsApp) — antes era um resumo.
- C7: caminho único — /en/quiz redireciona (307) para /en#quiz
  preservando a query, espelho do /quiz -> /venda do PT; a superfície
  viva do quiz EN passa a ser só o en.html.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store
import main

RAIZ = Path(__file__).resolve().parent.parent

PAYLOAD_EN = {
    "goal": "10k", "level": "intermediate", "routine": "moderate",
    "days": ["Mon", "Wed", "Fri", "Sat"], "pain": "none",
    "age": "30_39", "years": "2y_5y", "strength": "once",
    "time_distance": "10k", "time_recent": "50:00",
    "funil_id": "en-item5-trava",
    "utms": {"utm_source": "pinterest", "utm_campaign": "item5"},
}


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def _en_html():
    return (RAIZ / "en.html").read_text(encoding="utf-8")


# ---------- C7: caminho único ----------

def test_en_quiz_redireciona_para_superficie_unica(client):
    resp = client.get("/en/quiz", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"].startswith("/en")
    assert resp.headers["location"].endswith("#quiz")


def test_en_quiz_preserva_utms_no_redirect(client):
    resp = client.get("/en/quiz?utm_source=pinterest&utm_medium=pin",
                      follow_redirects=False)
    assert resp.status_code == 307
    loc = resp.headers["location"]
    assert "utm_source=pinterest" in loc and "utm_medium=pin" in loc


# ---------- A3: UTMs de verdade ----------

def test_amostra_en_carrega_utms_no_evento(client):
    resp = client.post("/en/sample", json=PAYLOAD_EN)
    assert resp.status_code == 200
    eventos = [e for e in fundacao_store.listar_eventos()
               if e.get("evento") == "amostra_gerada"
               and e.get("funil_id") == "en-item5-trava"]
    assert eventos, "evento amostra_gerada do funil de teste não achado"
    utms = json.loads(eventos[-1].get("utms_json") or "{}")
    assert utms.get("utm_source") == "pinterest"
    assert utms.get("utm_campaign") == "item5"


def test_en_html_utms_reais_nos_eventos():
    html = _en_html()
    assert "function utmsEN()" in html
    assert "utms:utmsEN()" in html.replace(" ", "")
    assert "utms:{}}" not in html.replace(" ", "")


# ---------- A4: início real do quiz ----------

def test_en_quiz_iniciado_no_inicio_real():
    html = _en_html()
    assert "marcarInicioEN" in html
    assert "QuizStart" in html
    # o disparo é chamado pelo handler de resposta (definição + chamada)
    assert html.count("marcarInicioEN") >= 2
    # e o evento interno quiz_iniciado tem UM único ponto de disparo
    # no arquivo inteiro: o fetch dentro de marcarInicioEN — nada de
    # listener de clique genérico (o padrão antigo) sobrando.
    assert html.count("evento:'quiz_iniciado'") == 1
    assert "enviado=true" not in html.replace(" ", "")


# ---------- B3: WhatsApp no resultado EN ----------

def test_amostra_en_traz_whatsapp_url_em_ingles(client):
    resp = client.post("/en/sample", json=PAYLOAD_EN)
    assert resp.status_code == 200
    url = resp.json().get("whatsapp_url") or ""
    assert url.startswith("https://wa.me/5562981045600?text=")
    assert "sample%20week" in url or "sample week" in url
    assert "semana%20de%20exemplo" not in url
    assert "quero%20tirar" not in url


# ---------- 5-B: bloco de contato EN + servidor ----------

def test_en_resultado_tem_bloco_contato_f3():
    html = _en_html()
    for texto in (
        "Not taking the full cycle right now?",
        "Leave <strong>one</strong> way to reach you",
        "Only to talk about the next steps of your cycle. No spam.",
        "You can reach out to me about my sample and the Personalized Running Plan.",
        "Get my next steps",
        "Contact saved ✓ I'll be in touch about the next steps of your cycle.",
        "I couldn't save it just now. Try again — your Week 1 is still right above.",
        "Your WhatsApp (with area code)",
    ):
        assert texto in html, texto
    assert "origem:'venda_en'" in html.replace(" ", "")
    # B3 herdado: o Lead da Meta dispara na captura confirmada do bloco
    assert "fbq('track','Lead'" in html.replace(" ", "") or \
        'fbq("track","Lead"' in html.replace(" ", "")


def test_lead_en_grava_consentimento_em_ingles(client):
    resp = client.post("/leads", json={
        "funil_id": "en-item5-lead", "nome": "", "email": "en5b@example.com",
        "whatsapp": "", "origem": "venda_en",
        "respostas": {"goal": "10k"}, "utms": {}, "consentimento": True})
    assert resp.status_code == 200
    leads = [l for l in fundacao_store.listar_leads()
             if (l.get("email") or "") == "en5b@example.com"]
    assert leads
    texto = leads[-1].get("consentimento_texto") or ""
    assert texto.startswith("I authorize Raul Romão Assessoria Esportiva")
    assert "Personalized Running Plan" in texto


def test_lead_pt_segue_gravando_consentimento_pt(client):
    resp = client.post("/leads", json={
        "funil_id": "pt-item5-lead", "nome": "", "email": "pt5b@example.com",
        "whatsapp": "", "origem": "quiz_embutido",
        "respostas": {}, "utms": {}, "consentimento": True})
    assert resp.status_code == 200
    leads = [l for l in fundacao_store.listar_leads()
             if (l.get("email") or "") == "pt5b@example.com"]
    assert leads
    texto = leads[-1].get("consentimento_texto") or ""
    assert texto.startswith("Autorizo Raul Romão Assessoria Esportiva")


def test_lead_en_nao_dispara_email_da_amostra_pt(client, monkeypatch):
    envios = []
    monkeypatch.setattr(main, "LEAD1_ENVIO_ATIVO", True)
    monkeypatch.setattr(main, "_enviar_amostra_lead",
                        lambda *a, **k: envios.append(a) or True)
    resp = client.post("/leads", json={
        "funil_id": "en-item5-hook", "nome": "", "email": "enhook@example.com",
        "whatsapp": "", "origem": "quiz_en",
        "respostas": {"goal": "10k"}, "utms": {}, "consentimento": True})
    assert resp.status_code == 200
    assert envios == []
    # e nem a tentativa: sem a guarda, o gancho tentava gerar a
    # amostra PT das respostas EN e registrava lead_amostra_email_falhou
    falhas = [e for e in fundacao_store.listar_eventos()
              if e.get("evento") == "lead_amostra_email_falhou"
              and e.get("funil_id") == "en-item5-hook"]
    assert falhas == []


# ---------- C4: riqueza do resultado EN ----------

def test_en_resultado_renderiza_payload_completo():
    html = _en_html()
    for marcador in (
        "Your profile",                # rótulo do resultado
        "perfil_corredor",             # caixa do perfil do corredor
        "Runner level",                # painel: nível do corredor
        "from the Daniels tables",
        "ritmo_base",                  # linha de ritmo-base
        "aviso_dor",                   # aviso de dor dedicado
        "Strength in your week",       # cartão de fortalecimento
        "Perceived effort (RPE)",      # cartão PSE
        "Long-run fuel",               # cartão combustível
        "Cycle X-ray",                 # raio-X com fases
        "In plain words:",             # glossário
        "Ask a question on WhatsApp first",
        "Share my Week 1 on WhatsApp",
        "Unconditional 15-day money-back guarantee through Hotmart",
    ):
        assert marcador in html, marcador
