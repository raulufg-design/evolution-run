"""B-5 — OBSERVABILIDADE (30/12/2026): o erro vira registro.

Até este lote, um erro 500 deixava só o TIPO da exceção num print
(`main.py`, handler global) e o alerta de e-mail dizia "detalhes
completos no log do serviço (Render)" — um log que não tinha os
detalhes (foi essa a falha concreta no incidente do HEAD ×
Content-Length de 29/12: o alerta apontava pra um vazio). E toda
falha engolida pelo `_fundacao_segura` era um print de uma linha:
a fundação falhava em silêncio.

Desenho (Avaliação Master Dev B-5 + emenda do estudo de
confronto §5.2, convergência 3/3): a fonte primária da evidência
vira uma TABELA de erros na fundação (`erros_sistema`) + uma
seção no painel — o alerta passa a apontar pra uma página que
existe, carregando o ID da requisição. O ID nasce num middleware
ASGI puro que só ADICIONA uma chave ao scope e o header de
resposta (nunca reescreve método nem lê corpo — a lição do bug
do HEAD). Gravar é best-effort: falha de gravação NUNCA muda a
resposta — mas CONTA (contador exposto no /health), pra cegueira
ser visível. Retenção de 30 dias no passo diário de retenção.

Nenhum e-mail real é enviado: SMTP sempre stubado, como no lote
do alerta ativo (L-ALERTA-ATIVO, 23/12).
"""

import time

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main

DESTINO = "alerta@teste.com"
EMAIL_ADMIN = "raul.ufg@gmail.com"
SENHA_ADMIN = "senha-teste-b5"


class _SMTPFalso:
    """SMTP stubado: grava as mensagens em vez de enviá-las."""

    enviados = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self):
        pass

    def login(self, usuario, senha):
        pass

    def send_message(self, mensagem):
        _SMTPFalso.enviados.append(mensagem)


@pytest.fixture()
def alerta(monkeypatch):
    """Ambiente de alerta completo + SMTP falso + estado limpo."""
    _SMTPFalso.enviados = []
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    monkeypatch.setenv("ALERTA_EMAIL_DESTINO", DESTINO)
    monkeypatch.setenv("EMAIL_REMETENTE", "remetente@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste")
    main._limpar_alertas_ativos()
    main._limpar_falhas_gravacao_erro()
    yield _SMTPFalso
    main._limpar_alertas_ativos()
    main._limpar_falhas_gravacao_erro()


def _esperar_enviados(smtp, n, timeout=3.0):
    """O envio roda em thread: espera até a lista ter n mensagens."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if len(smtp.enviados) >= n:
            return
        time.sleep(0.02)


def _banco_morto():
    raise RuntimeError("falha simulada de banco")


def _cliente_500(monkeypatch):
    """TestClient que não relança + /health quebrada por exceção."""
    monkeypatch.setattr(main, "saude_banco", _banco_morto)
    return TestClient(main.app, raise_server_exceptions=False)


# ---------- (a) o 500 vira registro completo e o alerta carrega o ID ----------

def test_500_vira_registro_completo_e_alerta_carrega_o_id(
        alerta, monkeypatch):
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    assert r.status_code == 500
    # A resposta ao visitante segue genérica, sem vazar a exceção.
    assert "falha simulada de banco" not in r.text
    req_id = r.headers.get("x-request-id")
    assert req_id  # o ID volta no header da própria resposta

    erros = fs.admin_erros_sistema(10)
    assert len(erros) == 1
    erro = erros[0]
    assert erro["req_id"] == req_id
    assert erro["metodo"] == "GET"
    assert erro["rota"] == "/health"
    assert erro["tipo"] == "RuntimeError"
    assert "falha simulada de banco" in erro["mensagem"]
    # Traceback COMPLETO gravado: a mensagem da exceção está nele.
    assert "falha simulada de banco" in erro["traceback"]
    assert "RuntimeError" in erro["traceback"]
    assert erro["origem"] == "http500"
    assert erro["versao_motor"]  # a versão do motor acompanha

    _esperar_enviados(alerta, 1)
    assert len(alerta.enviados) == 1
    corpo = alerta.enviados[0].get_content()
    assert req_id in corpo  # o alerta carrega o ID…
    assert "Erros do sistema" in corpo  # …e aponta pra página que existe
    assert "log do serviço" not in corpo  # nunca mais pro vazio


def test_fundacao_segura_registra_o_erro_engolido():
    """A falha que a fundação engole não é mais um print: vira linha."""
    def _falha():
        raise ValueError("escrita simulada falhou")

    assert main._fundacao_segura("operacao b5", _falha) is None
    erros = fs.admin_erros_sistema(10)
    assert len(erros) == 1
    erro = erros[0]
    assert erro["origem"] == "fundacao"
    assert erro["tipo"] == "ValueError"
    assert "operacao b5" in erro["mensagem"]
    assert "escrita simulada falhou" in erro["traceback"]


# ---------- (b) gravar falhando NÃO muda a resposta — e conta ----------

def test_gravacao_quebrada_nao_muda_a_resposta_e_conta(monkeypatch):
    def _gravacao_morta(*args, **kwargs):
        raise RuntimeError("tabela de erros fora do ar (teste)")

    monkeypatch.setattr(fs, "registrar_erro_sistema", _gravacao_morta)
    main._limpar_falhas_gravacao_erro()
    c = _cliente_500(monkeypatch)
    r = c.get("/health")
    # A resposta é o 500 genérico de sempre: nem trava, nem outro erro.
    assert r.status_code == 500
    assert r.json()["detail"]
    assert "falha simulada de banco" not in r.text
    # A cegueira é visível: a falha de gravar contou.
    assert main._falhas_gravacao_erro() >= 1


def test_health_expoe_o_contador_de_falhas_de_gravacao(monkeypatch):
    main._limpar_falhas_gravacao_erro()
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json()["erros_gravacao_falhas"] == 0


# ---------- o ID da requisição: header, unicidade e HEAD intacto ----------

def test_id_da_requisicao_no_header_e_head_intacto():
    c = TestClient(main.app, raise_server_exceptions=False)
    r1 = c.get("/")
    r2 = c.get("/")
    assert r1.status_code == 200 and r2.status_code == 200
    id1 = r1.headers.get("x-request-id")
    id2 = r2.headers.get("x-request-id")
    assert id1 and id2 and id1 != id2
    # HEAD segue 200 com o ID — o middleware novo é ASGI puro e
    # não repete o bug do HEAD × Content-Length (29/12).
    rh = c.head("/")
    assert rh.status_code == 200
    assert rh.headers.get("x-request-id")


# ---------- (c) a página do painel: login, lista e busca pelo ID ----------

def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA_ADMIN)
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post(
        "/admin/entrar",
        data={"email": EMAIL_ADMIN, "senha": SENHA_ADMIN})
    assert resp.status_code == 200
    return client


def test_painel_exige_login_e_lista_e_busca_o_erro(monkeypatch):
    gravou = main._registrar_erro_sistema(
        RuntimeError("falha do painel b5"),
        req_id="b5painel12345678", metodo="GET", rota="/health",
        origem="http500")
    assert gravou

    # Sem login: a página de erros NÃO aparece (só o login).
    anon = TestClient(main.app, base_url="https://testserver")
    resp = anon.get("/admin")
    assert "b5painel12345678" not in resp.text
    assert "falha do painel b5" not in resp.text

    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "Erros do sistema" in resp.text
    assert "b5painel12345678" in resp.text
    assert "falha do painel b5" in resp.text

    # A busca pelo ID acha o registro; um ID inexistente, não.
    resp = client.get("/admin", params={"erro_q": "b5painel12345678"})
    assert "b5painel12345678" in resp.text
    resp = client.get("/admin", params={"erro_q": "id-que-nao-existe"})
    assert "b5painel12345678" not in resp.text


# ---------- (d) retenção: 30 dias — o velho sai, o recente fica ----------

def test_retencao_erros_30_dias_expurgar():
    fs.registrar_erro_sistema(
        "b5velho000000001", "GET", "/health", "RuntimeError",
        "erro velho", "traceback velho", "http500")
    fs.registrar_erro_sistema(
        "b5novo0000000001", "GET", "/health", "RuntimeError",
        "erro novo", "traceback novo", "http500")
    # Envelhece o primeiro além da retenção, direto no banco,
    # como o tempo faria (nos dois dialetos).
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            if cs._usar_postgres():
                cur.execute(
                    "UPDATE erros_sistema SET criado_em = NOW()"
                    " - INTERVAL '40 days' WHERE req_id = %s",
                    ("b5velho000000001",))
            else:
                cur.execute(
                    "UPDATE erros_sistema SET criado_em ="
                    " datetime('now', '-40 days') WHERE req_id = ?",
                    ("b5velho000000001",))
    assert fs.expurgar_erros_sistema() == 1
    restantes = fs.admin_erros_sistema(10)
    assert [e["req_id"] for e in restantes] == ["b5novo0000000001"]
    # Idempotente: rodar de novo não apaga mais nada.
    assert fs.expurgar_erros_sistema() == 0
    assert fs.contar_erros_sistema(1) == 1
