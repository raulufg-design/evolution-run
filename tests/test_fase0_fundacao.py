"""Testes da Fase 0 — fundação silenciosa (roadmap além da planilha).

Cobre: plano gerado salvo (ficha sem código + plano + versão do
motor) sem bloquear o PDF; lead só com consentimento e contato
válido; eventos do funil ligados pelo funil_id; amostra registrando
evento e devolvendo funil_id no checkout; desfechos de webhook
(compra e reembolso) idempotentes; falha de salvamento nunca
bloqueia entrega.
"""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main


@pytest.fixture()
def client():
    return TestClient(main.app)


def _ficha_payload(**over):
    payload = {
        "codigo_acesso": "EVO-TEST-FASE0",
        "nome": "Atleta Teste",
        "distancia": "10 km",
        "tempo_atual": "50:00",
        "tempo_alvo": "45:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(weeks=16)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
        "funil_id": "funil-teste-123",
    }
    payload.update(over)
    return payload


def test_gerar_planilha_salva_ficha_plano_e_versao(client):
    cs.inserir_codigos(["EVO-TEST-FASE0"])
    resp = client.post("/gerar_planilha", json=_ficha_payload())
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"

    planos = fs.listar_planos_gerados()
    assert len(planos) == 1
    plano = planos[0]
    assert plano["funil_id"] == "funil-teste-123"
    assert plano["nome"] == "Atleta Teste"
    assert plano["versao_motor"] == fs.VERSAO_MOTOR
    ficha = json.loads(plano["ficha_json"])
    assert ficha["distancia"] == "10 km"
    assert "codigo_acesso" not in ficha  # código nunca é salvo
    dados = json.loads(plano["plano_json"])
    assert dados["semanas"] and dados["zonas"]["Z2"]

    eventos = fs.listar_eventos("funil-teste-123")
    assert [e["evento"] for e in eventos] == ["planilha_gerada"]


def test_falha_ao_salvar_plano_nao_bloqueia_pdf(client, monkeypatch):
    cs.inserir_codigos(["EVO-TEST-FASE0"])

    def explode(*a, **k):
        raise RuntimeError("banco fora do ar (teste)")

    monkeypatch.setattr(fs, "salvar_plano_gerado", explode)
    monkeypatch.setattr(fs, "registrar_evento", explode)
    resp = client.post("/gerar_planilha", json=_ficha_payload())
    assert resp.status_code == 200
    assert resp.content[:4] == b"%PDF"


def test_lead_exige_consentimento_e_contato(client):
    base = {"funil_id": "funil-lead-1", "nome": "Maria",
            "email": "maria@teste.com", "origem": "quiz_embutido"}
    # Sem consentimento: rejeita e nada salva
    resp = client.post("/leads", json={**base, "consentimento": False})
    assert resp.status_code == 422
    assert fs.listar_leads() == []
    # Sem contato: rejeita
    resp = client.post("/leads", json={
        "funil_id": "funil-lead-1", "consentimento": True})
    assert resp.status_code == 422
    # E-mail inválido: rejeita
    resp = client.post("/leads", json={
        **base, "email": "sem-arroba", "consentimento": True})
    assert resp.status_code == 422
    assert fs.listar_leads() == []


def test_lead_salvo_com_origem_utms_e_consentimento(client):
    resp = client.post("/leads", json={
        "funil_id": "funil-lead-2", "nome": "Maria",
        "email": "Maria@Teste.com", "whatsapp": "62 99999-0000",
        "origem": "quiz_embutido",
        "respostas": {"objetivo": "21 km", "nivel": "intermediario"},
        "utms": {"utm_source": "instagram", "utm_campaign": "quiz",
                 "lixo": "descartar"},
        "consentimento": True,
    })
    assert resp.status_code == 200
    leads = fs.listar_leads()
    assert len(leads) == 1
    lead = leads[0]
    assert lead["email"] == "maria@teste.com"
    assert lead["origem"] == "quiz_embutido"
    assert lead["consentimento"] == 1
    assert "Autorizo" in lead["consentimento_texto"]
    assert lead["consentimento_em"] is not None
    utms = json.loads(lead["utms_json"])
    assert utms == {"utm_source": "instagram", "utm_campaign": "quiz"}
    assert json.loads(lead["respostas_json"])["objetivo"] == "21 km"
    eventos = fs.listar_eventos("funil-lead-2")
    assert [e["evento"] for e in eventos] == ["lead_capturado"]

    # Reenvio do mesmo funil atualiza, não duplica
    client.post("/leads", json={
        "funil_id": "funil-lead-2", "nome": "Maria Silva",
        "email": "maria@teste.com", "origem": "quiz_embutido",
        "consentimento": True,
    })
    leads = fs.listar_leads()
    assert len(leads) == 1
    assert leads[0]["nome"] == "Maria Silva"


def test_eventos_funil_e_evento_desconhecido(client):
    resp = client.post("/eventos", json={
        "funil_id": "funil-ev-1", "evento": "quiz_iniciado",
        "origem": "quiz_completo", "utms": {"utm_source": "tiktok"}})
    assert resp.status_code == 200
    assert resp.json()["funil_id"] == "funil-ev-1"
    resp = client.post("/eventos", json={
        "funil_id": "funil-ev-1", "evento": "inventado"})
    assert resp.status_code == 422
    eventos = fs.listar_eventos("funil-ev-1")
    assert [e["evento"] for e in eventos] == ["quiz_iniciado"]


def test_amostra_registra_evento_e_liga_checkout(client):
    resp = client.post("/amostra", json={
        "objetivo": "21 km", "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma", "idade_faixa": "30_39",
        "funil_id": "funil-amostra-1",
        "utms": {"utm_source": "instagram"},
    })
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["funil_id"] == "funil-amostra-1"
    assert "utm_content=funil-amostra-1" in dados["checkout_url"]
    eventos = fs.listar_eventos("funil-amostra-1")
    assert [e["evento"] for e in eventos] == ["amostra_gerada"]
    assert json.loads(eventos[0]["dados_json"])["arquetipo"] == "C"


def test_webhook_hotmart_registra_compra_e_reembolso(client, monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-teste")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    cs.inserir_codigos(["EVO-TEST-WH-1"])
    compra = {
        "event": "PURCHASE_APPROVED",
        "data": {
            "purchase": {"transaction": "tx-fase0-1", "status": "approved"},
            "product": {"name": "Planilha Personalizada de Corrida de Rua"},
            "buyer": {"email": "a@teste.com", "name": "Comprador A"},
        },
    }
    assert client.post("/webhook/hotmart?hottok=tok-teste", json=compra).json() == {"status": "ok"}
    # Reentrega não duplica desfecho nem reserva outro código
    assert client.post("/webhook/hotmart?hottok=tok-teste", json=compra).json() == {"status": "ok"}
    reembolso = {
        "event": "PURCHASE_REFUNDED",
        "data": {
            "purchase": {"transaction": "tx-fase0-1", "status": "refunded"},
            "product": {"name": "Planilha Personalizada de Corrida de Rua"},
            "buyer": {"email": "a@teste.com", "name": "Comprador A"},
        },
    }
    assert client.post("/webhook/hotmart?hottok=tok-teste", json=reembolso).json() == {"status": "ignored"}

    desfechos = fs.listar_desfechos()
    assert [(d["provedor"], d["evento"]) for d in desfechos] == [
        ("hotmart", "PURCHASE_APPROVED"),
        ("hotmart", "PURCHASE_REFUNDED"),
    ]
    assert desfechos[1]["status"] == "refunded"
    assert cs.contar_disponiveis() == 0


def test_webhook_asaas_registra_desfecho(client, monkeypatch):
    monkeypatch.setenv("ASAAS_WEBHOOK_TOKEN", "tok-asaas")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    payload = {
        "event": "PAYMENT_REFUNDED",
        "payment": {"id": "pay-fase0-1", "status": "REFUNDED",
                    "description": "Planilha de Corrida", "email": "b@teste.com"},
    }
    resp = client.post("/webhook/asaas?token=tok-asaas", json=payload)
    assert resp.json() == {"status": "ignored"}
    desfechos = fs.listar_desfechos()
    assert len(desfechos) == 1
    assert desfechos[0]["provedor"] == "asaas"
    assert desfechos[0]["evento"] == "PAYMENT_REFUNDED"


def test_paginas_tem_campo_opcional_de_contato(client):
    # Item 4 do Pacote de Marketing v2 (F3, prévia 23/12/2026): o botão
    # do bloco de contato passa a ser o do desenho F3 ("Receber os
    # próximos passos"); "Salvar meu contato" era o botão do formulário
    # antigo de 3 campos que o F3 substitui. A caixinha de consentimento
    # continua presente nas duas superfícies.
    venda = client.get("/venda").text
    assert "Receber os próximos passos" in venda
    assert "Autorizo Raul Romão Assessoria Esportiva" in venda
    quiz = client.get("/quiz").text
    assert "Receber os próximos passos" in quiz
    assert "Autorizo Raul Romão Assessoria Esportiva" in quiz
