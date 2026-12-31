"""Testes das correções de segurança e layout (auditoria 07/12/2026).

Cobre: A1 (rate limiting + pool), M1 (regeneração vinculada ao atleta),
M2 (webhook ignora transação vazia), M3 (produto esperado), M4 (evento
Hotmart), B1 (filename sanitizado + max_length), B2 (/health mínimo +
endpoint protegido), B3 (docs desligados), B4 (cabeçalhos de segurança),
M6a (falha sem DATABASE_URL), B5 (sem prints de códigos de exemplo) e
B7 (sem requests, sem grafico_temp.png). Usa só códigos de teste.
"""

import re
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import codigos_store as cs
import gerar_codigos
import main
from main import FichaAluno, app


@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-SEG-1", "EVO-TEST-SEG-2"])
    return TestClient(app)


def _ficha(codigo="EVO-TEST-SEG-1", **overrides):
    dados = {
        "codigo_acesso": codigo,
        "nome": "Atleta Teste",
        "distancia": "10 km",
        "tempo_atual": "60:00",
        "tempo_alvo": "50:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(days=90)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado"],
        "dia_longo": "Sábado", "idade": 35,
    }
    dados.update(overrides)
    return dados


def _ficha_modelo(**overrides):
    dados = _ficha()
    dados.update(overrides)
    return FichaAluno(**dados)


# --- A1: rate limiting -------------------------------------------------------

def test_rate_limit_health_30_por_minuto(cliente):
    for _ in range(30):
        assert cliente.get("/health").status_code == 200
    r = cliente.get("/health")
    assert r.status_code == 429
    assert "retry-after" in r.headers
    assert int(r.headers["retry-after"]) >= 1


def test_rate_limit_gerar_planilha_10_por_minuto(cliente):
    # Payload inválido (422) também conta para o limite.
    for _ in range(10):
        assert cliente.post("/gerar_planilha", json={}).status_code == 422
    r = cliente.post("/gerar_planilha", json={})
    assert r.status_code == 429
    assert "retry-after" in r.headers


def test_rate_limit_webhook_20_por_minuto(cliente):
    # Token inválido (401) também conta para o limite.
    for _ in range(20):
        assert cliente.post("/webhook/hotmart?hottok=errado", json={}).status_code == 401
    r = cliente.post("/webhook/hotmart?hottok=errado", json={})
    assert r.status_code == 429


def test_rate_limit_zera_ao_limpar_registro(cliente):
    for _ in range(30):
        cliente.get("/health")
    assert cliente.get("/health").status_code == 429
    main._limpar_limites_taxa()
    assert cliente.get("/health").status_code == 200


# --- A1: pool de conexões ----------------------------------------------------

def test_pool_retorna_none_sem_psycopg_pool(monkeypatch):
    # Sem o pacote instalado, _pool() devolve None e _banco() usa o
    # comportamento anterior (uma conexão por operação).
    monkeypatch.setenv("DATABASE_URL", "postgresql://teste")
    monkeypatch.setattr(cs, "_POOL", None)
    monkeypatch.setattr(cs, "_POOL_URL", None)
    monkeypatch.setitem(__import__("sys").modules, "psycopg_pool", None)
    assert cs._pool() is None


def test_banco_usa_pool_quando_disponivel(monkeypatch):
    # Pool falso: prova que _banco() usa a conexão do pool (e dá
    # commit nela) em vez de abrir uma conexão nova por operação.
    class ConexaoFalsa:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    class PoolFalso:
        def __init__(self, conn):
            self.conn = conn

        @contextmanager
        def connection(self):
            yield self.conn

    falsa = ConexaoFalsa()
    monkeypatch.setenv("DATABASE_URL", "postgresql://teste")
    monkeypatch.setattr(cs, "_pool", lambda: PoolFalso(falsa))
    with cs._banco() as conn:
        assert conn is falsa
    assert falsa.commits == 1
    assert falsa.rollbacks == 0
    with pytest.raises(ValueError):
        with cs._banco():
            raise ValueError("falha simulada")
    assert falsa.rollbacks == 1


# --- M1: regeneração vinculada ao atleta --------------------------------------

def test_janela_outro_atleta_nao_regenera():
    cs.inserir_codigos(["EVO-TEST-SEG-1"])
    assert cs.queimar("EVO-TEST-SEG-1", "Atleta Teste") is True
    # Mesmo código, outro atleta, dentro da janela: não vale.
    assert cs.validar("EVO-TEST-SEG-1", "Outra Pessoa") is None
    assert cs.queimar("EVO-TEST-SEG-1", "Outra Pessoa") is False
    # O mesmo atleta (caixa/espaços diferentes) ainda regenera.
    assert cs.validar("EVO-TEST-SEG-1", "  atleta teste ") == "EVO-TEST-SEG-1"
    assert cs.queimar("EVO-TEST-SEG-1", "ATLETA TESTE") is True


def test_regeneracao_outro_atleta_via_api_401(cliente):
    assert cliente.post("/gerar_planilha", json=_ficha()).status_code == 200
    # Outro nome com o mesmo código: 401 e nenhum PDF.
    r = cliente.post("/gerar_planilha", json=_ficha(nome="Outra Pessoa"))
    assert r.status_code == 401
    # O mesmo atleta regenera normalmente.
    assert cliente.post("/gerar_planilha", json=_ficha()).status_code == 200


# --- M2: webhook ignora transação vazia ---------------------------------------

def test_reservar_codigo_transacao_vazia_nao_reserva():
    cs.inserir_codigos(["EVO-TEST-SEG-1"])
    assert cs.reservar_codigo("a@teste.com", "Comprador", "Planilha", "") is None
    assert cs.reservar_codigo("a@teste.com", "Comprador", "Planilha", "   ") is None
    assert cs.contar_disponiveis() == 1


@pytest.fixture()
def webhooks_env(monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-hotmart-teste")
    monkeypatch.setenv("ASAAS_WEBHOOK_TOKEN", "tok-asaas-teste")
    monkeypatch.setenv("PRODUTO_ESPERADO", "Planilha Evolution Run")
    yield


def _payload_hotmart(**overrides):
    dados = {
        "event": "PURCHASE_APPROVED",
        "data": {
            "purchase": {"transaction": "tx-hot-1", "status": "approved"},
            "product": {"name": "Planilha Evolution Run"},
            "buyer": {"email": "a@teste.com", "name": "Comprador A"},
        },
    }
    dados.update(overrides)
    return dados


def test_webhook_hotmart_transacao_vazia_ignora(webhooks_env, cliente):
    payload = _payload_hotmart()
    payload["data"]["purchase"]["transaction"] = ""
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload)
    assert r.status_code == 200
    assert r.json() == {"status": "ignored"}
    assert cs.contar_disponiveis() == 2


def test_webhook_asaas_transacao_vazia_ignora(webhooks_env, cliente):
    payload = {
        "event": "PAYMENT_CONFIRMED",
        "payment": {
            "id": "",
            "description": "Planilha Evolution Run",
            "customer": "cus-1",
            "email": "b@teste.com",
        },
    }
    r = cliente.post("/webhook/asaas?token=tok-asaas-teste", json=payload)
    assert r.status_code == 200
    assert r.json() == {"status": "ignored"}
    assert cs.contar_disponiveis() == 2


# --- M3: produto esperado ------------------------------------------------------

def test_webhook_hotmart_produto_errado_ignora(webhooks_env, cliente):
    payload = _payload_hotmart()
    payload["data"]["product"]["name"] = "Outro Produto"
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload)
    assert r.json() == {"status": "ignored"}
    assert cs.contar_disponiveis() == 2


def test_webhook_hotmart_produto_certo_reserva(webhooks_env, cliente):
    r = cliente.post(
        "/webhook/hotmart?hottok=tok-hotmart-teste", json=_payload_hotmart()
    )
    assert r.json() == {"status": "ok"}
    assert cs.contar_disponiveis() == 1


def test_webhook_asaas_produto_errado_ignora(webhooks_env, cliente):
    payload = {
        "event": "PAYMENT_RECEIVED",
        "payment": {
            "id": "pay-1",
            "description": "Outro Produto",
            "customer": "cus-1",
            "email": "b@teste.com",
        },
    }
    r = cliente.post("/webhook/asaas?token=tok-asaas-teste", json=payload)
    assert r.json() == {"status": "ignored"}
    assert cs.contar_disponiveis() == 2


# --- M4: evento Hotmart ---------------------------------------------------------

def test_webhook_hotmart_reembolso_com_status_approved_ignora(webhooks_env, cliente):
    payload = _payload_hotmart(event="PURCHASE_REFUNDED")
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload)
    assert r.json() == {"status": "ignored"}
    assert cs.contar_disponiveis() == 2


def test_webhook_hotmart_sem_evento_status_approved_vale(webhooks_env, cliente):
    payload = _payload_hotmart()
    del payload["event"]
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload)
    assert r.json() == {"status": "ok"}
    assert cs.contar_disponiveis() == 1


# --- B1: filename sanitizado + max_length ---------------------------------------

def test_nome_arquivo_seguro():
    assert main._nome_arquivo_seguro('João "Teste"; X/Y\\Z') == "Joao__Teste___X_Y_Z"
    assert main._nome_arquivo_seguro("Maria da Silva") == "Maria_da_Silva"
    assert main._nome_arquivo_seguro('";\r\n/\\') == "Atleta"
    assert len(main._nome_arquivo_seguro("A" * 100)) == 60
    assert re.fullmatch(r"[A-Za-z0-9_-]+", main._nome_arquivo_seguro("a!b@c#d$e%"))


def test_content_disposition_sanitizado(cliente):
    r = cliente.post("/gerar_planilha", json=_ficha(nome='João "X"; Y/Z'))
    assert r.status_code == 200
    header = r.headers["content-disposition"]
    assert re.fullmatch(
        r'attachment; filename="Planilha_RaulRomao_[A-Za-z0-9_-]{1,60}\.pdf"',
        header,
    ), header


def test_ficha_nome_e_codigo_com_max_length():
    with pytest.raises(ValidationError):
        _ficha_modelo(nome="A" * 81)
    with pytest.raises(ValidationError):
        _ficha_modelo(codigo_acesso="X" * 33)
    _ficha_modelo(nome="A" * 80)
    _ficha_modelo(codigo_acesso="X" * 32)


# --- B2: /health mínimo + endpoint protegido ------------------------------------

def test_health_devolve_status_e_banco(cliente):
    r = cliente.get("/health")
    assert r.status_code == 200
    corpo = r.json()
    # B-5 (30/12/2026): o contrato mínimo do B2 ganha UMA chave,
    # por desenho aprovado (emenda do confronto §5.2): o contador
    # de falhas de GRAVAÇÃO de erro — só um número, nenhum dado —
    # pra cegueira da observabilidade ser visível ao monitor. O
    # conjunto de chaves segue FECHADO e travado: chave nova no
    # /health continua proibida sem desenho aprovado.
    assert set(corpo) == {"status", "db", "erros_gravacao_falhas"}
    assert corpo["status"] == "ok"
    assert corpo["db"] is True
    assert isinstance(corpo["erros_gravacao_falhas"], int)
    assert corpo["erros_gravacao_falhas"] >= 0


def test_admin_codigos_sem_token_401(cliente):
    assert cliente.get("/admin/codigos_disponiveis").status_code == 401


def test_admin_codigos_com_token(cliente, monkeypatch):
    # Bloco 4 (A-SEG1 v3): o monitoramento mudou de contrato —
    # token em QUERY STRING não é mais aceito em nenhum caso
    # (vazava em log/histórico); vale só header, com segredo
    # próprio MONITOR_TOKEN. Ponte: enquanto MONITOR_TOKEN não
    # existe, o header X-Admin-Token com ADMIN_TOKEN ainda vale;
    # criada a variável, só o MONITOR_TOKEN passa.
    monkeypatch.setenv("ADMIN_TOKEN", "tok-admin-teste")
    monkeypatch.delenv("MONITOR_TOKEN", raising=False)
    assert cliente.get("/admin/codigos_disponiveis?token=errado").status_code == 401
    r = cliente.get("/admin/codigos_disponiveis?token=tok-admin-teste")
    assert r.status_code == 401
    r = cliente.get(
        "/admin/codigos_disponiveis", headers={"X-Admin-Token": "tok-admin-teste"}
    )
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "codigos_disponiveis": 2}
    monkeypatch.setenv("MONITOR_TOKEN", "tok-monitor-teste")
    r = cliente.get(
        "/admin/codigos_disponiveis", headers={"X-Monitor-Token": "tok-monitor-teste"}
    )
    assert r.status_code == 200
    r = cliente.get(
        "/admin/codigos_disponiveis", headers={"X-Admin-Token": "tok-admin-teste"}
    )
    assert r.status_code == 401


# --- B3: docs desligados ---------------------------------------------------------

@pytest.mark.parametrize("rota", ["/docs", "/redoc", "/openapi.json"])
def test_docs_desligados(cliente, rota):
    assert cliente.get(rota).status_code == 404


# --- B4: cabeçalhos de segurança --------------------------------------------------

def test_cabecalhos_seguranca(cliente):
    r = cliente.get("/health")
    assert r.headers["strict-transport-security"].startswith("max-age=63072000")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_cabecalhos_tambem_no_429(cliente):
    for _ in range(30):
        cliente.get("/health")
    r = cliente.get("/health")
    assert r.status_code == 429
    assert r.headers["x-frame-options"] == "DENY"


# --- B4b: regressão CSP × Meta Pixel (bloqueio descoberto em 09/12/2026) -----------
#
# Sem os domínios da Meta no CSP, o navegador bloqueia o fbevents.js e os
# beacons do pixel e a medição morre em silêncio — foi o que zerou os
# eventos de todos os pixels. Estes testes fixam a liberação por diretiva.


def _diretivas_csp(cliente, rota="/health"):
    politica = cliente.get(rota).headers["content-security-policy"]
    diretivas = {}
    for parte in politica.split(";"):
        tokens = parte.split()
        if tokens:
            diretivas[tokens[0]] = tokens[1:]
    return diretivas


def test_csp_libera_script_do_meta_pixel(cliente):
    diretivas = _diretivas_csp(cliente)
    assert "https://connect.facebook.net" in diretivas["script-src"]


def test_csp_libera_imagem_do_meta_pixel(cliente):
    diretivas = _diretivas_csp(cliente)
    assert "https://www.facebook.com" in diretivas["img-src"]


def test_csp_libera_conexao_do_meta_pixel(cliente):
    diretivas = _diretivas_csp(cliente)
    assert "https://www.facebook.com" in diretivas["connect-src"]


# --- M6a: falha sem DATABASE_URL ---------------------------------------------------

def test_lifespan_falha_sem_database_url_nem_permitir_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PERMITIR_SQLITE", raising=False)
    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass


def test_lifespan_ok_com_permitir_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PERMITIR_SQLITE", "1")
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200


# --- B5: sem prints de códigos de exemplo -------------------------------------------

def test_gerar_lote_nao_imprime_codigos(tmp_path, capsys):
    gerar_codigos.gerar_lote(2, str(tmp_path / "lista.txt"))
    saida = capsys.readouterr().out
    assert "Exemplo" not in saida
    assert "EVO-" not in saida


def test_gerar_codigos_sem_print_de_exemplo_no_codigo():
    from pathlib import Path

    fonte = Path(gerar_codigos.__file__).read_text(encoding="utf-8")
    assert "Exemplo dos 3 primeiros" not in fonte


# --- B7: sem requests, sem grafico_temp.png ------------------------------------------

def test_requirements_sem_requests():
    from pathlib import Path

    reqs = Path("requirements.txt").read_text(encoding="utf-8")
    assert "requests" not in reqs
    assert "psycopg_pool" in reqs


def test_grafico_temp_nao_referenciado_nem_presente():
    from pathlib import Path

    assert not Path("grafico_temp.png").exists()
    assert "grafico_temp" not in Path("main.py").read_text(encoding="utf-8")
