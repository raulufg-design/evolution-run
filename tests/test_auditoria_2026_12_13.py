"""Auditoria técnica 13/12/2026 — regressões C1/C2/A1-A6/A9/A15 + médias.

Só códigos de teste (EVO-TEST-*), SMTP stubado, nenhum e-mail real.
"""

import sqlite3
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main

RAIZ = Path(__file__).resolve().parent.parent


class _SMTPFalso:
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
        pass

    def send_message(self, mensagem):
        if _SMTPFalso.falhar:
            raise RuntimeError("SMTP indisponível (teste)")
        _SMTPFalso.enviados.append(mensagem)


@pytest.fixture()
def smtp_falso(monkeypatch):
    _SMTPFalso.enviados = []
    _SMTPFalso.falhar = False
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    monkeypatch.setenv("EMAIL_REMETENTE", "loja@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste")
    monkeypatch.delenv("ALERTA_EMAIL_DESTINO", raising=False)
    return _SMTPFalso


@pytest.fixture()
def cliente():
    cs.inserir_codigos([f"EVO-TEST-AUD-{i}" for i in range(1, 8)])
    return TestClient(main.app)


def _ficha(codigo="EVO-TEST-AUD-1", **overrides):
    dados = {
        "codigo_acesso": codigo,
        "nome": "Maria Clara Silva",
        "distancia": "10 km",
        "tempo_atual": "60:00",
        "tempo_alvo": "50:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(days=112)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
    }
    dados.update(overrides)
    return dados


def _payload_hotmart(evento="PURCHASE_APPROVED", transacao="tx-aud-1",
                     produto="Planilha Personalizada de Corrida de Rua",
                     nome="Maria Silva"):
    return {
        "event": evento,
        "data": {
            "purchase": {"transaction": transacao, "status": "approved"},
            "product": {"name": produto},
            "buyer": {"email": "a@teste.com", "name": nome},
        },
    }


# --- C1: exportação vinculada à ficha comprada -------------------------------

def test_c1_exportacao_rejeita_ficha_divergente(cliente):
    ficha = _ficha()
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    # Mesma ficha exporta; horário do calendário pode mudar.
    assert cliente.post("/exportar/calendario.ics", json=ficha).status_code == 200
    assert cliente.post(
        "/exportar/calendario.ics",
        json=dict(ficha, horario_treino="18:30")).status_code == 200
    # Nome sem nome do meio / sem acento continua a mesma pessoa (A5).
    assert cliente.post(
        "/exportar/calendario.ics",
        json=dict(ficha, nome="Maria Silva")).status_code == 200
    # Ficha divergente = ciclo novo: recusado em todos os formatos.
    for mudanca in ({"distancia": "21 km", "tempo_atual": "120:00",
                     "tempo_alvo": "105:00"},
                    {"volume_semanal": 45},
                    {"data_prova": (date.today() + timedelta(days=140)).isoformat()},
                    {"tempo_alvo": "48:00"}):
        divergente = dict(ficha, **mudanca)
        main._limpar_limites_taxa()
        for rota in ("/exportar/calendario.ics", "/exportar/garmin.zip",
                     "/exportar/coros.txt"):
            assert cliente.post(rota, json=divergente).status_code == 401, rota


def test_c1_regeneracao_janela_exige_mesma_ficha(cliente):
    ficha = _ficha()
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    assert cliente.post(
        "/gerar_planilha",
        json=dict(ficha, volume_semanal=50)).status_code == 401


# --- C2/A1/A2: pendência com alerta, backoff, claim, idempotência ------------

def test_c2_falha_smtp_alerta_backoff_e_reenvio(
        cliente, smtp_falso, monkeypatch, capsys):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-aud")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    smtp_falso.falhar = True
    r = cliente.post("/webhook/hotmart?hottok=tok-aud",
                     json=_payload_hotmart())
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    venda = cs.buscar_venda_por_transacao("tx-aud-1")
    assert venda["email_enviado"] == 0
    assert venda["email_tentativas"] == 1
    assert venda["email_proxima_tentativa"]  # backoff agendado
    assert "ALERTA VENDA_PENDENTE" in capsys.readouterr().out
    # Ainda não vencida: worker não tenta antes da hora.
    assert cs.listar_envios_pendentes(somente_devidos=True) == []
    # Venceu o backoff e o SMTP voltou: reenvio entrega uma vez só.
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute("UPDATE vendas SET email_proxima_tentativa = "
                        "'2000-01-01T00:00:00+00:00'")
    smtp_falso.falhar = False
    devidas = cs.listar_envios_pendentes(somente_devidos=True)
    assert [v["transacao"] for v in devidas] == ["tx-aud-1"]
    assert main._entregar_codigo(
        devidas[0]["email"], devidas[0]["nome"],
        devidas[0]["codigo"], "tx-aud-1") is True
    assert cs.buscar_venda_por_transacao("tx-aud-1")["email_enviado"] == 1
    # Claim: segunda entrega não reenvia.
    assert main._entregar_codigo(
        "a@teste.com", "Maria Silva", "x", "tx-aud-1") is True
    assert len(smtp_falso.enviados) == 1


def test_a2_unique_transacao_e_reserva_concorrente(cliente):
    resultados = []
    def reservar():
        resultados.append(cs.reservar_codigo(
            "a@teste.com", "Maria Silva", "Planilha", "tx-concorrente"))
    threads = [threading.Thread(target=reservar) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(resultados)) == 1 and resultados[0]
    assert cs.contar_disponiveis() == 6  # só um código saiu do estoque
    # UNIQUE no banco: duplicar transação na mão é recusado — a
    # exceção é a do driver de cada dialeto (sqlite3.IntegrityError
    # no SQLite, psycopg UniqueViolation no Postgres-padrão).
    import psycopg.errors
    with pytest.raises(
            (sqlite3.IntegrityError, psycopg.errors.UniqueViolation)):
        with cs._banco() as conn:
            with cs._cursor(conn) as cur:
                cur.execute(
                    "INSERT INTO vendas (email, nome, codigo, produto,"
                    " transacao) VALUES ('x', 'x', 'x', 'x',"
                    " 'tx-concorrente')")


def test_a1_webhook_email_em_background_e_banco_em_threadpool():
    fonte = (RAIZ / "main.py").read_text(encoding="utf-8")
    assert "background.add_task(_entregar_codigo" in fonte
    assert "run_in_threadpool(\n        _processar_webhook_hotmart" in fonte
    assert "run_in_threadpool(\n        _enviar_pdf_recuperacao" in fonte


# --- A3: revogação -------------------------------------------------------------

def test_a3_reembolso_revoga_codigo_e_exportacao(
        cliente, smtp_falso, monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-aud")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    assert cliente.post("/webhook/hotmart?hottok=tok-aud",
                        json=_payload_hotmart()).status_code == 200
    codigo = cs.buscar_venda_por_transacao("tx-aud-1")["codigo"]
    ficha = _ficha(codigo=codigo)
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    assert cliente.post("/exportar/calendario.ics", json=ficha).status_code == 200
    # Reembolso: exportação e regeneração morrem.
    r = cliente.post(
        "/webhook/hotmart?hottok=tok-aud",
        json=_payload_hotmart(evento="PURCHASE_REFUNDED"))
    assert r.json() == {"status": "ignored"}
    assert cliente.post("/exportar/calendario.ics", json=ficha).status_code == 401
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 401
    assert cs.validar(codigo, ficha["nome"]) is None
    # Reentrega da compra aprovada não ressuscita nem reenvia.
    enviados = len(smtp_falso.enviados)
    r = cliente.post("/webhook/hotmart?hottok=tok-aud",
                     json=_payload_hotmart())
    assert r.json() == {"status": "ignored"}
    assert len(smtp_falso.enviados) == enviados


def test_a3_chargeback_asaas_revoga(cliente, smtp_falso, monkeypatch):
    monkeypatch.setenv("ASAAS_WEBHOOK_TOKEN", "tok-asaas-aud")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    compra = {"event": "PAYMENT_CONFIRMED", "payment": {
        "id": "pay-aud-1", "status": "CONFIRMED",
        "description": "Planilha de Corrida", "email": "a@teste.com"}}
    assert cliente.post("/webhook/asaas?token=tok-asaas-aud",
                        json=compra).json() == {"status": "ok"}
    codigo = cs.buscar_venda_por_transacao("pay-aud-1")["codigo"]
    estorno = {"event": "PAYMENT_CHARGEBACK_REQUESTED", "payment": {
        "id": "pay-aud-1", "status": "CHARGEBACK_REQUESTED",
        "description": "Planilha de Corrida", "email": "a@teste.com"}}
    assert cliente.post("/webhook/asaas?token=tok-asaas-aud",
                        json=estorno).json() == {"status": "ignored"}
    assert cs.validar(codigo) is None


# --- A4/A5 ---------------------------------------------------------------------

def test_a4_ciclo_longo_coerente_e_datado(cliente):
    ficha = _ficha(data_prova=(date.today() + timedelta(weeks=30)).isoformat())
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    ics = cliente.post("/exportar/calendario.ics", json=ficha).text
    assert "Gerar o ciclo final" in ics
    assert "Semana 24" in ics and "Semana 25" not in ics
    coros = cliente.post("/exportar/coros.txt", json=ficha).text
    assert "CICLO MAIOR QUE 24 SEMANAS" in coros
    assert "sem" in coros.lower() and "polimento" in coros


def test_a5_nome_compra_diferente_nao_trava(cliente, smtp_falso, monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-aud")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    cliente.post("/webhook/hotmart?hottok=tok-aud",
                 json=_payload_hotmart(nome="José Ávila"))
    codigo = cs.buscar_venda_por_transacao("tx-aud-1")["codigo"]
    ficha = _ficha(codigo=codigo, nome="Jose Carlos Avila")
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    assert cliente.post(
        "/exportar/calendario.ics",
        json=dict(ficha, nome="José Ávila")).status_code == 200
    assert cs.nomes_compativeis("Maria Silva", "Maria Clara Silva")
    assert not cs.nomes_compativeis("Maria Silva", "Maria Souza")


# --- A6/A9/A15 -----------------------------------------------------------------

def test_a6_ci_render_e_pin():
    ci_path = RAIZ / ".github/workflows/ci.yml"
    if ci_path.exists():
        ci = ci_path.read_text(encoding="utf-8")
        assert "pytest" in ci and "postgres" in ci and "3.12" in ci
    render = (RAIZ / "render.yaml").read_text(encoding="utf-8")
    assert "healthCheckPath: /health" in render
    assert "sync: false" in render
    assert (RAIZ / ".python-version").read_text().strip() == "3.12"


def test_a9_lockout_e_log_de_login(cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-aud-painel")
    c = TestClient(main.app, base_url="https://testserver")
    for _ in range(5):
        r = c.post("/admin/entrar", data={
            "email": "raul.ufg@gmail.com", "senha": "errada"})
        assert r.status_code == 401
    # Sexta tentativa, mesmo com a senha certa: bloqueado.
    r = c.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": "senha-aud-painel"})
    assert r.status_code == 429
    acessos = fs.admin_acessos(10)
    assert len(acessos) >= 6
    assert all(a["sucesso"] == 0 for a in acessos[:6])


def test_c2_painel_destaca_pendencia(cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-aud-painel")
    cs.reservar_codigo("pendente@teste.com", "Pendente", "Planilha",
                       "tx-painel-pendente")
    c = TestClient(main.app, base_url="https://testserver")
    c.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": "senha-aud-painel"})
    r = c.get("/admin")
    assert "VENDA PENDENTE DE ENTREGA" in r.text
    assert "Reenviar agora" in r.text
    assert "Acessos ao painel" in r.text
    assert "scope='col'" in r.text


def test_a15_retencao_expurgos_e_rascunho():
    fs.salvar_lead("Antigo", "antigo@teste.com", "", "quiz", {}, {},
                   True, "texto", "funil-antigo")
    fs.salvar_plano_gerado(
        {"nome": "Antigo", "dor_atual": True}, {"semanas": []}, "funil-x")
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute("UPDATE leads SET criado_em = '2020-01-01'")
            cur.execute("UPDATE planos_gerados SET criado_em = '2020-01-01'")
    resultado = fs.expurgar_retencao()
    assert resultado["leads"] == 1
    assert resultado["fichas_anonimizadas"] == 1
    planos = fs.listar_planos_gerados()
    assert planos[0]["nome"] == "[expurgado]"
    assert planos[0]["ficha_json"] == "{}"
    index = (RAIZ / "gerar.html").read_text(encoding="utf-8")
    assert "RASCUNHO_VALIDADE_MS" in index
    assert "btn-limpar-rascunho" in index
    assert "aria-pressed" in index


# --- Médias/baixas ---------------------------------------------------------------

def test_head_422_404_amigaveis(cliente):
    assert cliente.head("/health").status_code == 200
    assert cliente.head("/venda").status_code == 200
    r = cliente.post("/amostra", json={"objetivo": "SEGREDO-ECO"})
    assert r.status_code == 422
    assert "SEGREDO-ECO" not in r.text
    assert "Field required" not in r.text
    r = cliente.get("/nao-existe", headers={"accept": "text/html"})
    assert r.status_code == 404 and "Página não encontrada" in r.text
    r = cliente.get("/nao-existe")
    assert r.status_code == 404
    assert r.json() == {"detail": "Página ou recurso não encontrado."}


def test_rate_limit_xff_usa_ultimo_ip(cliente):
    # Forjar o início do XFF não zera o limite: o último IP manda.
    for i in range(30):
        r = cliente.get("/health", headers={
            "x-forwarded-for": f"10.0.0.{i}, 203.0.113.9"})
        assert r.status_code == 200
    r = cliente.get("/health", headers={
        "x-forwarded-for": "10.9.9.9, 203.0.113.9"})
    assert r.status_code == 429


def test_produto_fail_closed_sem_variavel(monkeypatch):
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    assert main._produto_confere(
        "Planilha Personalizada de Corrida de Rua — Evolution Run")
    assert not main._produto_confere("Curso de Violão")
    assert not main._produto_confere("")
    assert not main._produto_confere(None)


def test_versao_motor_no_pdf_e_amostra_deterministica(cliente):
    r = cliente.post("/gerar_planilha", json=_ficha())
    assert r.status_code == 200
    # Versão salva no plano; no PDF do atleta não vai código/motor (13/12).
    assert b"C\xc3\xb3digo do plano" not in r.content
    planos = fs.listar_planos_gerados()
    assert planos and planos[0]["versao_motor"] == fs.VERSAO_MOTOR
    payload = {"objetivo": "10 km", "nivel": "intermediario",
               "rotina": "moderada", "dor": "nenhuma", "idade_faixa": "30_39"}
    a = cliente.post("/amostra", json=payload).json()
    b = cliente.post("/amostra", json=payload).json()
    assert a["semana"] == b["semana"]
    assert "volume_km" not in a["semana"]


def test_acessibilidade_pontual():
    venda = (RAIZ / "venda.html").read_text(encoding="utf-8")
    assert "aria-pressed" in venda
    assert "text-slate-400" not in venda
    index = (RAIZ / "gerar.html").read_text(encoding="utf-8")
    assert 'class="sr-only"' in index  # dias alcançáveis por teclado
    assert "focus-visible" in index
