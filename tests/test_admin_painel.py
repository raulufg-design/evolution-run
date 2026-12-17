"""Painel central /admin: seções, códigos agregados, sem vazar código."""

from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-painel")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={"email": "raul.ufg@gmail.com", "senha": "senha-teste-painel"})
    assert resp.status_code == 200
    return client


def test_painel_secoes_e_codigos_sem_listar(monkeypatch):
    cs.inserir_codigos(["EVO-TESTE-PAINEL1", "EVO-TESTE-PAINEL2"])
    fs.registrar_evento("funil-painel", "quiz_iniciado", "quiz", {}, {})
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    for secao in ("Visão geral", "Controle de códigos", "Vendas e desfechos",
                  "Funil", "Planilhas geradas", "Leads do quiz",
                  "Anúncios Meta", "Parceiros e afiliados",
                  "Links operacionais"):
        assert secao in resp.text
    # Números agregados aparecem; a lista de códigos, nunca.
    assert "Válidos restantes" in resp.text
    assert "EVO-TESTE-PAINEL1" not in resp.text
    assert "EVO-TESTE-PAINEL2" not in resp.text
    # Dado de anúncio rotulado com data, sem fingir tempo real.
    assert "11/12/2026" in resp.text


def test_estatisticas_codigos_agregadas():
    cs.inserir_codigos(["EVO-TESTE-STAT1"])
    stats = cs.estatisticas_codigos()
    assert stats["total"] >= 1
    assert stats["disponiveis"] >= 1
    assert stats["usados"] == (
        stats["usados_venda"] + stats["usados_sem_venda"])
    assert "alerta" in stats


def test_painel_bloqueado_sem_login(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-painel")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.get("/admin")
    assert "E-mail" in resp.text
    assert "Controle de códigos" not in resp.text


def test_login_bonito_sem_vazar_dado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-painel")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.get("/admin")
    assert resp.status_code == 200
    for trecho in ("Painel do Raul", "Raul Romão Assessoria",
                   "E-mail", "/admin/logo-clara.png",
                   "/admin/foto-corrida.jpg", ">Entrar<"):
        assert trecho in resp.text
    # Sem login, nenhum dado do painel aparece.
    for dado in ("Controle de códigos", "Válidos restantes",
                 "Leads do quiz", "senha-teste-painel"):
        assert dado not in resp.text
    foto = client.get("/admin/foto-corrida.jpg")
    assert foto.status_code == 200
    assert foto.headers["content-type"].startswith("image/jpeg")
    assert len(foto.content) > 50000


def test_painel_graficos_e_icones(monkeypatch):
    fs.registrar_evento("funil-grafico", "quiz_iniciado", "quiz", {}, {})
    serie = fs.admin_series(30)
    assert len(serie) == 30
    assert serie[-1]["eventos"] >= 1
    assert all(set(d) == {"dia", "vendas", "vendas_pt", "vendas_en", "leads", "planos", "eventos"}
               for d in serie)
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    for trecho in ("Evolução (últimos 30 dias)",
                   "Vendas BR aprovadas por dia", "Vendas EN aprovadas por dia", "Leads do quiz por dia",
                   "Planilhas geradas por dia", "Eventos do funil por dia",
                   "class='grafico'", "funil-barra",
                   "aria-label='Visão geral'", "aria-label='Códigos'",
                   "aria-label='Sair'", "class='ico'"):
        assert trecho in resp.text, trecho
