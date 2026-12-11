"""Área administrativa de auditoria: bloqueada sem senha, somente leitura."""

import pytest
from fastapi.testclient import TestClient

import fundacao_store as fs
import main


@pytest.fixture()
def client():
    return TestClient(main.app, base_url="https://testserver")


def _semear():
    fs.salvar_plano_gerado(
        {"nome": "Maria Auditoria", "distancia": "Meia maratona",
         "experiencia": "Intermediário", "email": "maria@exemplo.com"},
        {"semanas_totais": 18, "semanas": [], "zonas": {"Z2": "5:40"}},
        "funil-admin-1",
    )
    fs.salvar_lead("Maria Auditoria", "maria@exemplo.com", "", "quiz",
                   {}, {}, True, "texto", "funil-admin-1")
    fs.registrar_evento("funil-admin-1", "planilha_gerada", "gerador", {}, {})
    fs.registrar_desfecho("hotmart", "TX1", "PURCHASE_APPROVED",
                          "approved", "maria@exemplo.com",
                          "Maria Auditoria", "Planilha", {})


def test_admin_bloqueado_sem_variavel(client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "ADMIN_TOKEN" in resp.text
    assert "Maria" not in resp.text
    resp = client.post("/admin/entrar", data={"email": "raul.ufg@gmail.com", "senha": "qualquer"})
    assert resp.status_code == 401


def test_admin_senha_errada_e_certa(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-admin")
    _semear()
    # Sem login: só a tela de senha, nenhum dado.
    resp = client.get("/admin")
    assert "E-mail" in resp.text
    assert "Maria Auditoria" not in resp.text
    # Senha errada: 401.
    resp = client.post("/admin/entrar", data={"email": "raul.ufg@gmail.com", "senha": "errada"})
    assert resp.status_code == 401
    # Senha certa: entra e vê planilha, lead, evento e desfecho.
    resp = client.post("/admin/entrar", data={"email": "raul.ufg@gmail.com", "senha": "senha-teste-admin"})
    assert resp.status_code == 200
    assert "Maria Auditoria" in resp.text
    assert "Meia maratona" in resp.text
    assert "PURCHASE_APPROVED" in resp.text
    # Busca por e-mail encontra; busca sem match esvazia a lista.
    resp = client.get("/admin", params={"q": "maria@exemplo.com"})
    assert "Maria Auditoria" in resp.text
    resp = client.get("/admin", params={"q": "ninguem-xyz"})
    assert "Nada registrado ainda." in resp.text
    # Detalhe com ficha e plano.
    plano_id = fs.admin_planos()[0]["id"]
    resp = client.get(f"/admin/plano/{plano_id}")
    assert resp.status_code == 200
    assert "Ficha completa" in resp.text
    assert "semanas_totais" in resp.text
    # Cookie adulterado não entra.
    client.cookies.clear()
    client.cookies.set("admin_sessao", "9999999999.assinatura-falsa")
    resp = client.get("/admin")
    assert "Maria Auditoria" not in resp.text
