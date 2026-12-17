"""Painel /admin: metas editáveis, progresso e projeções honestas."""

from fastapi.testclient import TestClient

import fundacao_store as fs
import main


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-metas")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": "senha-teste-metas"})
    assert resp.status_code == 200
    return client


def test_metas_secao_e_projecao_rotulada(monkeypatch):
    fs.salvar_lead("Lead Meta", "lead@exemplo.com", "", "quiz", {}, {},
                   True, "autorizo", funil_id="funil-meta")
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    for trecho in ("Metas e projeções", "Vendas BR no mês", "Vendas EN no mês", "Leads no mês",
                   "Planilhas no mês", "Salvar metas",
                   "Projeções para os próximos 30 dias (estimativa)",
                   "aria-label='Metas'", "meta-trilho"):
        assert trecho in resp.text, trecho
    # Projeção sempre com base e aviso de estimativa.
    assert "Estimativa" in resp.text
    assert "não é promessa" in resp.text


def test_salvar_meta_e_meta_batida(monkeypatch):
    fs.salvar_lead("Lead Meta", "lead@exemplo.com", "", "quiz", {}, {},
                   True, "autorizo", funil_id="funil-meta-2")
    client = _client_logado(monkeypatch)
    import re
    pagina = client.get("/admin").text
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", pagina).group(1)
    # Sem token CSRF, o POST é recusado mesmo logado.
    resp = client.post("/admin/metas", data={"vendas_mes": "99"},
                       follow_redirects=False)
    assert resp.status_code == 403
    resp = client.post("/admin/metas", data={
        "vendas_mes": "10", "vendas_br_mes": "10", "leads_mes": "1", "planilhas_mes": "0",
        "csrf": csrf})
    assert resp.status_code == 200
    assert fs.admin_metas() == {"vendas_mes": 10, "vendas_br_mes": 10, "vendas_en_mes": 0, "leads_mes": 1,
                                "planilhas_mes": 0}
    resp = client.get("/admin")
    assert "Meta batida" in resp.text  # 1 lead no mês, meta 1
    assert "faltam 10" in resp.text    # vendas: 0 de 10


def test_metas_bloqueadas_sem_login(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-metas")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/metas", data={"vendas_mes": "99"},
                       follow_redirects=False)
    assert resp.status_code == 401
    assert fs.admin_metas()["vendas_mes"] == 0
    resp = client.get("/admin")
    assert "Metas e projeções" not in resp.text


def test_salvar_metas_valida_valores():
    metas = fs.salvar_metas({"vendas_mes": "-5", "leads_mes": "abc",
                             "planilhas_mes": "999999999",
                             "chave_inventada": "7"})
    assert metas["vendas_mes"] == 0
    assert metas["leads_mes"] == 0
    assert metas["planilhas_mes"] == 100000
    assert "chave_inventada" not in metas
    mes = fs.admin_mes_atual()
    assert set(mes) >= {"vendas", "leads", "planos", "mes", "dia",
                        "dias_no_mes"}
    assert 28 <= mes["dias_no_mes"] <= 31
