"""L1 (Varredura de Links Pós-Vertente, 21/12/2026): o gerador
pós-compra mora em /gerar — a raiz virou a casa (vertente).

Trava: o item "Site (início)" da seção Links do painel admin, cuja
descrição é "Gerador da planilha", aponta para
https://raulromao.com.br/gerar (e não para a raiz), e o README
documenta o link do gerador no mesmo endereço. Se alguém devolver o
item para a raiz, esta trava quebra.
"""

from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parent.parent


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-painel")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post(
        "/admin/entrar",
        data={"email": "raul.ufg@gmail.com", "senha": "senha-teste-painel"})
    assert resp.status_code == 200
    return client


def test_painel_link_gerador_aponta_para_gerar(monkeypatch):
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    esperado = (
        "<a href='https://raulromao.com.br/gerar' target='_blank' "
        "rel='noopener'>Site (início)<span>Gerador da planilha</span></a>")
    assert esperado in resp.text
    antigo = (
        "<a href='https://raulromao.com.br/' target='_blank' "
        "rel='noopener'>Site (início)<span>Gerador da planilha</span></a>")
    assert antigo not in resp.text


def test_readme_documenta_gerador_em_gerar():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "do gerador (`https://raulromao.com.br/gerar`)" in readme
    assert "do gerador (`https://raulromao.com.br/`)" not in readme
