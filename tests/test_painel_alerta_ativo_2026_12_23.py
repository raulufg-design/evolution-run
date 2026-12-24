"""L-ALERTA-ATIVO — observabilidade mínima ativa do painel/sistema.

Candidato N-A1 do confronto com o Antigravity (23/12): o sistema já
alertava venda pendente por e-mail (ALERTA_EMAIL_DESTINO), mas dois
sinos críticos ficavam mudos: (1) erro 500 em rota — ninguém ficava
sabendo até o cliente reclamar; (2) abertura de lockout do login do
admin (L-F) — o print de log não distingue ataque de erro do próprio
Raul, e ninguém lê log em tempo real.

O desenho: reusar o destino e o canal que já existem (ALERTA_EMAIL_
DESTINO + Gmail SMTP de _config_email, o mesmo de _alertar_venda_
pendente) para os dois sinais novos, com anti-flood (no máximo 1
alerta por tipo de erro a cada 15 min — alerta que vira spam é pior
que silêncio) e fail-open total (falha do alerta nunca derruba a
requisição nem o login). Sem ALERTA_EMAIL_DESTINO, nada dispara e
nada quebra. Nenhum e-mail real é enviado: SMTP sempre stubado.
"""

import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main

DESTINO = "alerta@teste.com"
EMAIL_ADMIN = "raul.ufg@gmail.com"
SENHA_ADMIN = "senha-teste-alerta"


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
def alerta(monkeypatch):
    """Ambiente de alerta completo + SMTP falso + estado limpo."""
    _SMTPFalso.enviados = []
    _SMTPFalso.falhar = False
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    monkeypatch.setenv("ALERTA_EMAIL_DESTINO", DESTINO)
    monkeypatch.setenv("EMAIL_REMETENTE", "remetente@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste")
    main._limpar_alertas_ativos()
    yield _SMTPFalso
    main._limpar_alertas_ativos()


@pytest.fixture()
def sem_destino(monkeypatch):
    """SMTP falso e credenciais ok, mas SEM ALERTA_EMAIL_DESTINO."""
    _SMTPFalso.enviados = []
    _SMTPFalso.falhar = False
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    monkeypatch.delenv("ALERTA_EMAIL_DESTINO", raising=False)
    monkeypatch.setenv("EMAIL_REMETENTE", "remetente@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste")
    main._limpar_alertas_ativos()
    yield _SMTPFalso
    main._limpar_alertas_ativos()


def _esperar_enviados(smtp, n, timeout=3.0):
    """O envio roda em thread: espera até a lista ter n mensagens."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if len(smtp.enviados) >= n:
            return
        time.sleep(0.02)


def _cliente_500(monkeypatch):
    """TestClient que não relança + /health quebrada por exceção."""
    def _banco_morto():
        raise RuntimeError("falha simulada de banco")

    monkeypatch.setattr(main, "saude_banco", _banco_morto)
    return TestClient(main.app, raise_server_exceptions=False)


def _pedido(rota, metodo="GET"):
    return SimpleNamespace(
        method=metodo, url=SimpleNamespace(path=rota))


# ---------- sinal 1: erro 500 em rota ----------

def test_erro_500_dispara_um_alerta_com_rota_e_excecao(alerta, monkeypatch):
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    assert r.status_code == 500
    _esperar_enviados(alerta, 1)
    assert len(alerta.enviados) == 1
    msg = alerta.enviados[0]
    assert msg["To"] == DESTINO
    assert "/health" in msg["Subject"]
    corpo = msg.get_content()
    assert "RuntimeError" in corpo
    assert "/health" in corpo


def test_erro_500_resposta_e_json_sem_vazar_a_excecao(alerta, monkeypatch):
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    assert r.status_code == 500
    assert r.json()["detail"]
    assert "falha simulada de banco" not in r.text


def test_erro_500_flood_contido_na_janela(alerta, monkeypatch):
    c = _cliente_500(monkeypatch)
    for _ in range(5):
        assert c.get("/health").status_code == 500
    _esperar_enviados(alerta, 1)
    time.sleep(0.2)  # margem para um envio indevido aparecer
    assert len(alerta.enviados) == 1


def test_erro_500_apos_janela_volta_a_alertar_e_conta_suprimidos(
        alerta, monkeypatch):
    c = _cliente_500(monkeypatch)
    for _ in range(3):
        assert c.get("/health").status_code == 500
    _esperar_enviados(alerta, 1)
    assert len(alerta.enviados) == 1
    # A janela expira (relógio do anti-flood volta a zero).
    for estado in main._ALERTAS_ATIVOS.values():
        estado["ultimo"] = 0
    assert c.get("/health").status_code == 500
    _esperar_enviados(alerta, 2)
    assert len(alerta.enviados) == 2
    assert "suprimid" in alerta.enviados[1].get_content()


def test_tipos_de_erro_distintos_nao_se_suprimem(alerta):
    """Chave do anti-flood é o TIPO do erro: RuntimeError e ValueError
    na mesma rota são dois sinais, não um flood só."""
    main._alertar_erro_500(_pedido("/health"), RuntimeError("x"))
    main._alertar_erro_500(_pedido("/health"), ValueError("y"))
    _esperar_enviados(alerta, 2)
    assert len(alerta.enviados) == 2
    # Repetir um dos tipos dentro da janela NÃO gera terceiro alerta.
    main._alertar_erro_500(_pedido("/health"), RuntimeError("x2"))
    time.sleep(0.2)
    assert len(alerta.enviados) == 2


def test_falha_do_smtp_nao_derruba_a_rota(alerta, monkeypatch):
    alerta.falhar = True
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    # A rota responde o 500 dela (nem trava, nem vira outro erro).
    assert r.status_code == 500
    time.sleep(0.3)  # a thread do alerta morre sem propagar nada
    assert alerta.enviados == []


def test_sem_destino_500_nao_dispara_nem_quebra(sem_destino, monkeypatch):
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    assert r.status_code == 500
    time.sleep(0.2)
    assert sem_destino.enviados == []


# ---------- sinal 2: abertura de lockout do admin ----------

def _client_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA_ADMIN)
    return TestClient(main.app, base_url="https://testserver")


def _tentar(client, ip, senha="errada", email=EMAIL_ADMIN):
    return client.post(
        "/admin/entrar",
        data={"email": email, "senha": senha},
        headers={"x-forwarded-for": f"10.1.1.1, {ip}"},
        follow_redirects=False,
    )


def test_lockout_dispara_um_alerta_na_abertura(alerta, monkeypatch):
    c = _client_admin(monkeypatch)
    for _ in range(4):
        assert _tentar(c, "203.0.113.70").status_code == 401
    time.sleep(0.2)
    assert alerta.enviados == []  # 4 falhas: nenhum bloqueio, nenhum alerta
    assert _tentar(c, "203.0.113.70").status_code == 401  # 5ª: abre
    _esperar_enviados(alerta, 1)
    # As duas camadas (memória + persistida) abrem juntas: 1 alerta só.
    time.sleep(0.2)
    assert len(alerta.enviados) == 1
    msg = alerta.enviados[0]
    assert msg["To"] == DESTINO
    corpo = msg.get_content()
    assert EMAIL_ADMIN in corpo
    assert "15" in corpo  # duração do bloqueio em minutos


def test_lockout_falha_do_smtp_nao_derruba_o_login(alerta, monkeypatch):
    alerta.falhar = True
    c = _client_admin(monkeypatch)
    for _ in range(5):
        assert _tentar(c, "203.0.113.71").status_code == 401
    # O bloqueio vale do mesmo jeito: a senha certa recebe 429.
    assert _tentar(c, "203.0.113.71", senha=SENHA_ADMIN).status_code == 429
    assert alerta.enviados == []


def test_sem_destino_lockout_nao_dispara_nem_quebra(sem_destino, monkeypatch):
    c = _client_admin(monkeypatch)
    for _ in range(5):
        assert _tentar(c, "203.0.113.72").status_code == 401
    assert _tentar(c, "203.0.113.72", senha=SENHA_ADMIN).status_code == 429
    time.sleep(0.2)
    assert sem_destino.enviados == []


# ---------- o canal que já existia segue intacto ----------

def test_alerta_venda_pendente_intacto(alerta):
    """Não duplicação: o alerta de venda pendente continua sendo o
    mesmo — envia na 1ª e na 5ª tentativa, cala nas demais."""
    main._alertar_venda_pendente("TX-TESTE-ALERTA", 1)
    _esperar_enviados(alerta, 1)
    assert len(alerta.enviados) == 1
    assert "venda pendente" in alerta.enviados[0]["Subject"]
    main._alertar_venda_pendente("TX-TESTE-ALERTA", 2)
    time.sleep(0.2)
    assert len(alerta.enviados) == 1
