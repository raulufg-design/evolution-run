"""Testes da entrega do código por e-mail (Fase 3).

Cobre: montagem do e-mail (assunto/corpo, link do site, link do
e-book só quando EBOOK_URL existe), webhook Hotmart com SMTP stubado
(200, código reservado, e-mail enviado, venda marcada como enviada),
falha de SMTP (200, código reservado, venda pendente), sem
configuração de e-mail (200, pendente), não reenvio em reentrega do
webhook, ausência do código em logs/respostas, migração das colunas
de envio num banco antigo e a fila de envios pendentes. Nenhum e-mail
real é enviado: o SMTP é sempre stubado. Usa só códigos de teste.
"""

import sqlite3

import pytest
import smtplib
from fastapi.testclient import TestClient

import codigos_store as cs
import main
from main import app


class _SMTPFalso:
    """SMTP stubado: grava as mensagens em vez de enviá-las."""

    enviados = []
    falhar = False

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self):
        pass

    def login(self, usuario, senha):
        self.usuario = usuario
        self.senha = senha

    def send_message(self, mensagem):
        if _SMTPFalso.falhar:
            raise RuntimeError("SMTP indisponível (teste)")
        _SMTPFalso.enviados.append(mensagem)


@pytest.fixture()
def smtp_falso(monkeypatch):
    _SMTPFalso.enviados = []
    _SMTPFalso.falhar = False
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    return _SMTPFalso


@pytest.fixture()
def email_env(monkeypatch):
    monkeypatch.setenv("EMAIL_REMETENTE", "loja@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste-16")
    monkeypatch.setenv("EBOOK_URL", "https://exemplo.com/guia-do-corredor.pdf")
    yield


@pytest.fixture()
def sem_email_env(monkeypatch):
    monkeypatch.delenv("EMAIL_REMETENTE", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    monkeypatch.delenv("EBOOK_URL", raising=False)
    yield


@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-EMAIL-1", "EVO-TEST-EMAIL-2"])
    return TestClient(app)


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
            "purchase": {"transaction": "tx-email-1", "status": "approved"},
            "product": {"name": "Planilha Evolution Run"},
            "buyer": {"email": "a@teste.com", "name": "Comprador A"},
        },
    }
    dados.update(overrides)
    return dados


def _corpo(mensagem, preferencia):
    return mensagem.get_body(preferencelist=(preferencia,)).get_content()


# --- Montagem do e-mail ------------------------------------------------------

def test_enviar_codigo_monta_email_com_ebook(smtp_falso, email_env, monkeypatch):
    # Bônus agora vai como link assinado do próprio domínio; a
    # verificação de alcance é injetada (sem rede no teste).
    import entrega_email
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-de-teste")
    monkeypatch.setattr(entrega_email, "verificar_ebook_url",
                        lambda url=None, buscar=None: (True, "HTTP 200"))
    assert main.enviar_codigo_por_email("a@teste.com", "Comprador A", "EVO-TEST-EMAIL-1") is True
    assert len(_SMTPFalso.enviados) == 1
    mensagem = _SMTPFalso.enviados[0]
    # A11: assunto exato aprovado + remetente nomeado.
    assert mensagem["Subject"] == "Seu código chegou — gere sua planilha, Comprador"
    assert mensagem["To"] == "a@teste.com"
    assert mensagem["From"] == "Raul Romão — Corrida <loja@teste.com>"
    texto = _corpo(mensagem, "plain")
    assert "EVO-TEST-EMAIL-1" in texto
    assert "https://raulromao.com.br/" in texto
    assert "30 minutos" in texto
    assert "15 dias" in texto
    assert "https://wa.me/5562981045600" in texto
    assert "https://raulromao.com.br/bonus/ebook?t=" in texto
    assert "exemplo.com/guia-do-corredor.pdf" not in texto
    assert "EVO-TEST-EMAIL-1" in _corpo(mensagem, "html")


def test_enviar_codigo_sem_ebook_url_nao_inclui_link(smtp_falso, email_env, monkeypatch):
    monkeypatch.delenv("EBOOK_URL")
    assert main.enviar_codigo_por_email("a@teste.com", "Comprador A", "EVO-TEST-EMAIL-1") is True
    mensagem = _SMTPFalso.enviados[0]
    assert "exemplo.com" not in _corpo(mensagem, "plain")
    assert "exemplo.com" not in _corpo(mensagem, "html")


def test_enviar_codigo_sem_configuracao_nao_envia(smtp_falso, sem_email_env):
    assert main.enviar_codigo_por_email("a@teste.com", "Comprador A", "EVO-TEST-EMAIL-1") is False
    assert _SMTPFalso.enviados == []


def test_enviar_codigo_email_invalido_nao_envia(smtp_falso, email_env):
    assert main.enviar_codigo_por_email("", "Comprador A", "EVO-TEST-EMAIL-1") is False
    assert main.enviar_codigo_por_email("sem-arroba", "Comprador A", "EVO-TEST-EMAIL-1") is False
    assert _SMTPFalso.enviados == []


# --- Webhook Hotmart com envio ------------------------------------------------

def test_webhook_hotmart_envia_email_e_marca_enviado(
    webhooks_env, cliente, smtp_falso, email_env
):
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=_payload_hotmart())
    assert r.json() == {"status": "ok"}
    assert cs.contar_disponiveis() == 1
    assert len(_SMTPFalso.enviados) == 1
    assert _SMTPFalso.enviados[0]["To"] == "a@teste.com"
    venda = cs.buscar_venda_por_transacao("tx-email-1")
    assert venda is not None
    assert venda["email_enviado"] == 1
    assert venda["email_enviado_em"] is not None
    assert venda["codigo"] == "EVO-TEST-EMAIL-1"
    assert cs.listar_envios_pendentes() == []


def test_webhook_hotmart_falha_smtp_mantem_200_e_marca_pendente(
    webhooks_env, cliente, smtp_falso, email_env
):
    _SMTPFalso.falhar = True
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=_payload_hotmart())
    assert r.json() == {"status": "ok"}
    assert cs.contar_disponiveis() == 1
    assert _SMTPFalso.enviados == []
    venda = cs.buscar_venda_por_transacao("tx-email-1")
    assert venda["email_enviado"] == 0
    pendentes = cs.listar_envios_pendentes()
    assert [p["transacao"] for p in pendentes] == ["tx-email-1"]


def test_webhook_hotmart_sem_config_email_marca_pendente(
    webhooks_env, cliente, smtp_falso, sem_email_env
):
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=_payload_hotmart())
    assert r.json() == {"status": "ok"}
    assert cs.contar_disponiveis() == 1
    assert _SMTPFalso.enviados == []
    venda = cs.buscar_venda_por_transacao("tx-email-1")
    assert venda["email_enviado"] == 0


def test_webhook_hotmart_nao_reenvia_email_em_reentrega(
    webhooks_env, cliente, smtp_falso, email_env
):
    payload = _payload_hotmart()
    assert cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload).json() == {"status": "ok"}
    assert cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=payload).json() == {"status": "ok"}
    assert len(_SMTPFalso.enviados) == 1
    assert cs.contar_disponiveis() == 1


def test_webhook_asaas_envia_email(
    webhooks_env, cliente, smtp_falso, email_env
):
    payload = {
        "event": "PAYMENT_CONFIRMED",
        "payment": {
            "id": "pay-email-1",
            "description": "Planilha Evolution Run",
            "customer": "cus-1",
            "email": "b@teste.com",
        },
    }
    r = cliente.post("/webhook/asaas?token=tok-asaas-teste", json=payload)
    assert r.json() == {"status": "ok"}
    assert len(_SMTPFalso.enviados) == 1
    assert _SMTPFalso.enviados[0]["To"] == "b@teste.com"
    assert cs.buscar_venda_por_transacao("pay-email-1")["email_enviado"] == 1


def test_webhook_asaas_sem_email_marca_pendente(
    webhooks_env, cliente, smtp_falso, email_env
):
    payload = {
        "event": "PAYMENT_CONFIRMED",
        "payment": {
            "id": "pay-email-2",
            "description": "Planilha Evolution Run",
            "customer": "cus-1",
        },
    }
    r = cliente.post("/webhook/asaas?token=tok-asaas-teste", json=payload)
    assert r.json() == {"status": "ok"}
    assert _SMTPFalso.enviados == []
    assert cs.buscar_venda_por_transacao("pay-email-2")["email_enviado"] == 0
    # Sem e-mail do comprador, não há para onde enviar: fora da fila.
    assert cs.listar_envios_pendentes() == []


# --- O código não vaza ----------------------------------------------------------

def test_codigo_nao_vaza_em_logs_nem_respostas(
    webhooks_env, cliente, smtp_falso, email_env, capsys
):
    _SMTPFalso.falhar = True
    r = cliente.post("/webhook/hotmart?hottok=tok-hotmart-teste", json=_payload_hotmart())
    assert r.status_code == 200
    assert "EVO-TEST-EMAIL-1" not in r.text
    saida = capsys.readouterr().out
    assert "EVO-TEST-EMAIL-1" not in saida


# --- Store: migração e fila ------------------------------------------------------

@pytest.mark.sqlite  # camada de arquivo: monta um SQLite antigo na mão
def test_migracao_adiciona_colunas_em_banco_antigo(tmp_path, monkeypatch):
    """Banco com o esquema antigo de `vendas` ganha as colunas de envio."""
    caminho = str(tmp_path / "codes.db")
    conn = sqlite3.connect(caminho)
    conn.execute(
        "CREATE TABLE codigos (codigo TEXT PRIMARY KEY, usado INTEGER"
        " NOT NULL DEFAULT 0, usado_em TEXT, atleta TEXT)"
    )
    conn.execute(
        "CREATE TABLE vendas (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " email TEXT NOT NULL DEFAULT '', nome TEXT NOT NULL DEFAULT '',"
        " codigo TEXT NOT NULL, produto TEXT NOT NULL DEFAULT '',"
        " transacao TEXT NOT NULL DEFAULT '', criado_em TEXT)"
    )
    conn.execute("INSERT INTO codigos (codigo) VALUES ('EVO-TEST-MIG-1')")
    conn.commit()
    conn.close()
    # Qualquer operação dispara a migração em _conectar().
    assert cs.contar_disponiveis() == 1
    conn = sqlite3.connect(caminho)
    colunas = {row[1] for row in conn.execute("PRAGMA table_info(vendas)")}
    conn.close()
    assert "email_enviado" in colunas
    assert "email_enviado_em" in colunas
    codigo = cs.reservar_codigo("a@teste.com", "Comprador", "Planilha", "tx-mig-1")
    assert codigo == "EVO-TEST-MIG-1"
    venda = cs.buscar_venda_por_transacao("tx-mig-1")
    assert venda["email_enviado"] == 0


def test_marcar_enviado_e_pendente_e_fila():
    cs.inserir_codigos(["EVO-TEST-FILA-1", "EVO-TEST-FILA-2"])
    cs.reservar_codigo("a@teste.com", "A", "Planilha", "tx-fila-1")
    cs.reservar_codigo("b@teste.com", "B", "Planilha", "tx-fila-2")
    assert {p["transacao"] for p in cs.listar_envios_pendentes()} == {
        "tx-fila-1",
        "tx-fila-2",
    }
    assert cs.marcar_email_enviado("tx-fila-1") is True
    assert cs.buscar_venda_por_transacao("tx-fila-1")["email_enviado"] == 1
    assert [p["transacao"] for p in cs.listar_envios_pendentes()] == ["tx-fila-2"]
    assert cs.marcar_email_pendente("tx-fila-1") is True
    assert cs.buscar_venda_por_transacao("tx-fila-1")["email_enviado"] == 0
    assert cs.buscar_venda_por_transacao("tx-inexistente") is None
    assert cs.marcar_email_enviado("tx-inexistente") is False
