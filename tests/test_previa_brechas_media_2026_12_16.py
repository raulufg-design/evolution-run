"""Prévia brechas médias B5-B11 (16/12/2026) — cópia, não publicado."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import cerebro_software
import main


def _plano(semanas, exibidas, polimento=0):
    dados = []
    for i in range(1, exibidas + 1):
        fase = "Polimento" if i > exibidas - polimento else "Base"
        dados.append({"semana": i, "fase": fase, "volume": 40,
                      "resumo_8020": {"qualidade_pct": 10,
                                      "estimulos_qualidade": 1},
                      "treinos": [{"Dia": "Seg", "Treino": "8 km leve",
                                   "Estrutura": "8 km leve"}]})
    return {"semanas_totais": semanas, "dados_pdf": dados,
            "aviso_ciclo_longo": semanas > exibidas}


def test_b5_ciclo_longo_truncado_sem_falso_positivo():
    ficha = SimpleNamespace(dias_treino=["Seg", "Qua", "Sex", "Dom"],
                            distancia="42 km")
    assert cerebro_software.verificar_invariantes(
        _plano(30, 24, polimento=0), ficha) == []


def test_b5_ciclo_curto_polimento_errado_acusa():
    ficha = SimpleNamespace(dias_treino=["Seg", "Qua", "Sex", "Dom"],
                            distancia="42 km")
    viol = cerebro_software.verificar_invariantes(
        _plano(16, 16, polimento=2), ficha)
    assert any("polimento" in v for v in viol)


def test_b6_amostra_sem_vazamento_agregado():
    client = TestClient(main.app)
    r = client.post("/amostra", json={
        "objetivo": "21 km", "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma", "idade_faixa": "30_39"})
    assert r.status_code == 200
    semana = r.json()["semana"]
    assert "volume_total_km" not in semana
    assert set(semana["resumo_8020"]) <= {
        "leve_pct", "qualidade_pct", "modulo_forca", "combustivel_longo"}


def test_b6_tempo_elite_iniciante_avisa():
    client = TestClient(main.app)
    r = client.post("/amostra", json={
        "objetivo": "42 km", "nivel": "iniciante", "rotina": "forte",
        "dor": "nenhuma", "idade_faixa": "30_39", "tempo_distancia": "5 km",
        "tempo_recente": "0:15:00"})
    assert r.status_code == 200
    painel = r.json()["painel"]
    assert painel["vdot"] > 55
    assert "aviso_coerencia" in painel


def test_b9_replay_webhook_barrado(monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-teste-media")
    main._REPLAY_WEBHOOK.clear()
    client = TestClient(main.app)
    payload = {"event": "PURCHASE_APPROVED",
               "data": {"purchase": {"transaction": "TX-MEDIA-1",
                                     "status": "APPROVED"},
                        "buyer": {"email": "a@b.com", "name": "A"},
                        "product": {"name": "Planilha"}}}
    r1 = client.post("/webhook/hotmart", json=payload,
                     headers={"x-hottok": "tok-teste-media"})
    r2 = client.post("/webhook/hotmart", json=payload,
                     headers={"x-hottok": "tok-teste-media"})
    assert r1.status_code in (200, 503)  # sem código no banco de teste
    assert len(main._REPLAY_WEBHOOK) == 1  # replay registrado; banco decide idempotencia


def test_b10_csp_endurecida_sem_quebrar():
    client = TestClient(main.app)
    r = client.get("/venda")
    assert r.status_code == 200
    csp = r.headers["Content-Security-Policy"]
    assert "form-action" in csp
    assert "upgrade-insecure-requests" in csp
    assert "object-src 'none'" in csp
