"""Postgres real no CI (A6): a suíte SQLite nunca tocava o dialeto
de produção, onde já houve quebra histórica. Roda só com
TEST_DATABASE_URL definida (serviço Postgres do GitHub Actions);
localmente, sem a variável, é pulado.
"""

import os

import pytest

import codigos_store as cs
import fundacao_store as fs

URL = os.environ.get("TEST_DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not URL, reason="TEST_DATABASE_URL não definida (só no CI)")


@pytest.fixture()
def pg(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    cs._fechar_pool()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            for tabela in ("vendas", "codigos", "planos_gerados", "leads",
                           "eventos_funil", "desfechos", "admin_acessos",
                           "metas_admin"):
                cur.execute(f"DROP TABLE IF EXISTS {tabela} CASCADE")
    yield
    cs._fechar_pool()


def test_postgres_fluxo_completo(pg):
    cs.inserir_codigos(["EVO-TEST-PG-1", "EVO-TEST-PG-2"])
    codigo = cs.reservar_codigo(
        "a@teste.com", "Maria Silva", "Planilha", "tx-pg-1")
    # Idempotência e UNIQUE no Postgres.
    assert cs.reservar_codigo(
        "a@teste.com", "Maria Silva", "Planilha", "tx-pg-1") == codigo
    assert cs.contar_disponiveis() == 1
    # Nome da ficha vincula; hash trava a exportação (C1/A5).
    assert cs.queimar(codigo, "Maria Clara Silva", "hash-ficha") is True
    assert cs.validar_exportacao(codigo, "Maria Silva", "hash-ficha")
    assert not cs.validar_exportacao(codigo, "Maria Silva", "outra-ficha")
    # Claim de e-mail + revogação (C2/A3).
    venda = cs.reivindicar_envio_email("tx-pg-1")
    assert venda and venda["email_tentativas"] == 1
    assert cs.reivindicar_envio_email("tx-pg-1") is None
    assert cs.marcar_email_pendente("tx-pg-1")
    assert cs.revogar_transacao("tx-pg-1")
    assert cs.validar(codigo) is None
    assert cs.saude_banco()
    # Fundação no mesmo banco.
    fs.salvar_plano_gerado({"nome": "Maria"}, {"semanas": []}, "funil-pg",
                           codigo_hash="abc", ficha_hash="hash-ficha")
    assert fs.admin_resumo()["planos_total"] == 1
    fs.registrar_acesso_admin("raul.ufg@gmail.com", True, "127.0.0.1")
    assert fs.admin_acessos(1)[0]["sucesso"] == 1
