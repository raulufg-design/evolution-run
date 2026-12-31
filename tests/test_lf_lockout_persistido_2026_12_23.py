"""L-F/S2 — lockout do painel persistido por e-mail na fundação.

O defeito (S2, auditoria do painel 21/12, vivo na Avaliação
Completa 22/12): `_ADMIN_FALHAS` morava num dict em memória — todo
deploy/restart zerava os contadores e a proteção contra força bruta
evaporava; e o teto era por (IP, e-mail), sem soma global por
e-mail (trocar de IP reiniciava a contagem).

A correção: a camada em memória segue como primeira linha e os
contadores são persistidos POR E-MAIL na fundação (tabela
`admin_bloqueios`), sobrevivendo a restart e somando todos os IPs.
Política intacta: 5 falhas seguidas → 15 min de bloqueio, dobrando
a cada novo bloqueio; sucesso zera as duas camadas.
"""
import subprocess
import sys
import time

from fastapi.testclient import TestClient

import codigos_store
import fundacao_store
import main

EMAIL = "raul.ufg@gmail.com"
SENHA = "senha-teste-lf"


def _client(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    return TestClient(main.app, base_url="https://testserver")


def _tentar(client, ip, senha="errada", email=EMAIL):
    # _ip_cliente usa o ÚLTIMO item do X-Forwarded-For (o que o
    # proxy viu): é assim que os testes simulam IPs distintos.
    return client.post(
        "/admin/entrar",
        data={"email": email, "senha": senha},
        headers={"x-forwarded-for": f"10.1.1.1, {ip}"},
        follow_redirects=False,
    )


def _falhar(client, ip, vezes, email=EMAIL):
    for _ in range(vezes):
        r = _tentar(client, ip, email=email)
        assert r.status_code == 401


def _linha_db(email=EMAIL):
    # Pela API da fundação (agnóstico de dialeto — até a inversão
    # de 30/12/2026 este ajudante lia o arquivo SQLite direto).
    reg = fundacao_store.admin_bloqueio(email)
    if reg is None:
        return None
    return (email, reg["falhas"], reg["bloqueios"],
            reg["bloqueado_ate"])


def test_politica_intacta_e_registro_persistido(monkeypatch):
    """5 falhas → bloqueio de 15 min, com a linha gravada na fundação."""
    c = _client(monkeypatch)
    _falhar(c, "203.0.113.10", 5)
    # Bloqueado: nem a senha certa entra (a checagem é anterior).
    r = _tentar(c, "203.0.113.10", senha=SENHA)
    assert r.status_code == 429
    assert "Muitas tentativas" in r.text
    linha = _linha_db()
    assert linha is not None
    _, falhas, bloqueios, bloqueado_ate = linha
    assert falhas == 0 and bloqueios == 1
    assert 800 < bloqueado_ate - time.time() <= 900


def test_lockout_sobrevive_a_restart(monkeypatch):
    """O coração do S2: zerar a memória (restart) NÃO libera o login."""
    c = _client(monkeypatch)
    _falhar(c, "203.0.113.20", 5)
    assert _tentar(c, "203.0.113.20", senha=SENHA).status_code == 429
    # Simula o restart do processo: a camada em memória some inteira.
    main._ADMIN_FALHAS.clear()
    # Mesmo de outro IP, o e-mail segue bloqueado pela camada
    # persistida — no código antigo este login passava (303).
    r = _tentar(c, "203.0.113.99", senha=SENHA)
    assert r.status_code == 429
    assert "Muitas tentativas" in r.text


def test_soma_global_por_email_entre_ips(monkeypatch):
    """3 falhas de um IP + 2 de outro = 5 por e-mail → bloqueia."""
    c = _client(monkeypatch)
    _falhar(c, "203.0.113.30", 3)
    _falhar(c, "203.0.113.31", 2)
    # Nenhuma chave (IP, e-mail) chegou a 5 na memória; quem bloqueia
    # é o contador persistido por e-mail.
    r = _tentar(c, "203.0.113.32", senha=SENHA)
    assert r.status_code == 429


def test_dobro_persistido_no_segundo_bloqueio(monkeypatch):
    """Expirado o 1º bloqueio, 5 novas falhas → 30 min, persistido."""
    c = _client(monkeypatch)
    _falhar(c, "203.0.113.40", 5)
    # O tempo passa: o prazo do 1º bloqueio vence (nos dois relógios).
    ph = codigos_store._ph()
    with codigos_store._banco() as conn:
        with codigos_store._cursor(conn) as cur:
            cur.execute(
                "UPDATE admin_bloqueios SET bloqueado_ate = 0"
                f" WHERE email = {ph}", (EMAIL,))
    main._ADMIN_FALHAS.clear()  # restart junto: só a fundação lembra
    _falhar(c, "203.0.113.41", 5)
    linha = _linha_db()
    assert linha is not None
    _, _, bloqueios, bloqueado_ate = linha
    assert bloqueios == 2
    assert 1700 < bloqueado_ate - time.time() <= 1800
    assert _tentar(c, "203.0.113.41", senha=SENHA).status_code == 429


def test_sucesso_limpa_as_duas_camadas(monkeypatch):
    """Sucesso zera o contador persistido: a contagem recomeça do 0."""
    c = _client(monkeypatch)
    _falhar(c, "203.0.113.50", 3)
    assert fundacao_store.admin_bloqueio(EMAIL)["falhas"] == 3
    r = _tentar(c, "203.0.113.50", senha=SENHA)
    assert r.status_code == 303
    assert fundacao_store.admin_bloqueio(EMAIL) is None
    # Recomeçou: 4 falhas novas NÃO bloqueiam (3+4=7 bloquearia se o
    # sucesso não tivesse zerado).
    _falhar(c, "203.0.113.51", 4)
    assert _tentar(c, "203.0.113.51", senha=SENHA).status_code == 303


def test_store_contadores_diretos():
    """A API da fundação aplica a política sozinha (sem o main)."""
    for _ in range(4):
        reg = fundacao_store.admin_bloqueio_registrar_falha(EMAIL)
        assert reg["novo_bloqueio"] is False
    reg = fundacao_store.admin_bloqueio_registrar_falha(EMAIL)
    assert reg["novo_bloqueio"] is True
    assert reg["bloqueios"] == 1 and reg["falhas"] == 0
    assert 800 < reg["bloqueado_ate"] - time.time() <= 900
    fundacao_store.admin_bloqueio_limpar(EMAIL)
    assert fundacao_store.admin_bloqueio(EMAIL) is None


def test_fundacao_fora_do_ar_nao_derruba_login(monkeypatch):
    """Guarda de comportamento: se a fundação falhar, a camada em
    memória segue protegendo e o login segue funcionando."""
    def _quebrado(*args, **kwargs):
        raise RuntimeError("fundação indisponível no teste")

    monkeypatch.setattr(
        fundacao_store, "admin_bloqueio", _quebrado, raising=False)
    monkeypatch.setattr(
        fundacao_store, "admin_bloqueio_registrar_falha", _quebrado,
        raising=False)
    monkeypatch.setattr(
        fundacao_store, "admin_bloqueio_limpar", _quebrado,
        raising=False)
    c = _client(monkeypatch)
    # Login bom passa mesmo sem a fundação.
    assert _tentar(c, "203.0.113.60", senha=SENHA).status_code == 303
    # E a primeira linha (memória) bloqueia como sempre.
    _falhar(c, "203.0.113.60", 5)
    assert _tentar(c, "203.0.113.60", senha=SENHA).status_code == 429


def test_restart_real_entre_processos(tmp_path):
    """Prova de restart de verdade: dois interpretadores separados.

    O processo 1 erra a senha 5 vezes; o processo 2 (processo novo,
    memória zerada por construção) tenta a senha CERTA e recebe 429
    — só a fundação persistida explica o bloqueio.
    """
    import os
    from pathlib import Path

    raiz = Path(__file__).resolve().parent.parent
    banco = tmp_path / "restart" / "codes.db"
    banco.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.pop("DATABASE_URL", None)
    env["PERMITIR_SQLITE"] = "1"
    env["CODIGOS_DB_PATH"] = str(banco)
    env["ADMIN_TOKEN"] = SENHA
    env["PYTHONPATH"] = str(raiz)
    linhas = [
        "import sys",
        "from fastapi.testclient import TestClient",
        "import main",
        "c = TestClient(main.app, base_url='https://testserver')",
        "modo = sys.argv[1]",
        "if modo == 'falhar':",
        "    for _ in range(5):",
        "        r = c.post('/admin/entrar', data={'email': %r,"
        " 'senha': 'errada'}, follow_redirects=False)" % EMAIL,
        "        assert r.status_code == 401, r.status_code",
        "    print('P1 OK: 5 falhas registradas')",
        "else:",
        "    r = c.post('/admin/entrar', data={'email': %r,"
        " 'senha': %r}, follow_redirects=False)" % (EMAIL, SENHA),
        "    print('P2 status:', r.status_code)",
        "    assert r.status_code == 429, r.status_code",
        "    print('P2 OK: bloqueio sobreviveu ao restart')",
    ]
    roteiro = "\n".join(linhas) + "\n"
    for modo in ("falhar", "conferir"):
        proc = subprocess.run(
            [sys.executable, "-c", roteiro, modo],
            cwd=str(raiz), env=env, capture_output=True, text=True,
            timeout=300,
        )
        assert proc.returncode == 0, (
            f"processo {modo} falhou:\n{proc.stdout}\n{proc.stderr}")
