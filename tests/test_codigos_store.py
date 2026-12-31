"""Testes de codigos_store.py — agnósticos de dialeto.

Cobre: inserir/contar, validar aceita/rejeita, queima, popular_se_vazio,
janela de regeneração de 30 minutos e reservar_codigo (webhooks).
Usa apenas códigos de teste inventados (EVO-TEST-*).

Até a inversão de 30/12/2026 (Postgres-padrão) os ajudantes deste
arquivo abriam o ARQUIVO SQLite direto (sqlite3.connect em
cs.DB_PATH) — no padrão novo eles leem/escrevem pela conexão da
própria loja (cs._banco + cs._ph), então o arquivo inteiro roda
nos dois dialetos.
"""

from datetime import datetime, timedelta, timezone

import pytest

import codigos_store as cs


CODIGOS = ["EVO-TEST-0001", "EVO-TEST-0002", "EVO-TEST-0003"]


def _usado_em(codigo):
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT usado, usado_em FROM codigos"
                f" WHERE codigo = {ph}", (codigo,))
            return cur.fetchone()


def _retroceder_usado_em(codigo, minutos):
    """Simula uso antigo: move usado_em N minutos para o passado."""
    alvo = (datetime.now(timezone.utc) - timedelta(minutes=minutos)
            ).strftime("%Y-%m-%d %H:%M:%S")
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET usado_em = {ph}"
                f" WHERE codigo = {ph}", (alvo, codigo))


# --- inserir / contar -------------------------------------------------------

def test_inserir_e_contar():
    assert cs.inserir_codigos(CODIGOS) == 3
    assert cs.contar_total() == 3
    assert cs.contar_disponiveis() == 3


def test_inserir_ignora_duplicados():
    assert cs.inserir_codigos(CODIGOS) == 3
    assert cs.inserir_codigos(["EVO-TEST-0001", "EVO-TEST-0004"]) == 1
    assert cs.contar_total() == 4
    assert cs.contar_disponiveis() == 4


def test_inserir_vazio_nao_faz_nada():
    assert cs.inserir_codigos([]) == 0
    assert cs.inserir_codigos(["   ", ""]) == 0
    assert cs.contar_total() == 0


# --- validar ----------------------------------------------------------------

def test_validar_aceita_codigo_disponivel():
    cs.inserir_codigos(CODIGOS)
    assert cs.validar("EVO-TEST-0001") == "EVO-TEST-0001"


def test_validar_normaliza_minusculas_e_espacos():
    cs.inserir_codigos(CODIGOS)
    assert cs.validar("  evo-test-0002  ") == "EVO-TEST-0002"


def test_validar_rejeita_inexistente_vazio_e_none():
    cs.inserir_codigos(CODIGOS)
    assert cs.validar("EVO-TEST-9999") is None
    assert cs.validar("") is None
    assert cs.validar("   ") is None
    assert cs.validar(None) is None


# --- queimar ----------------------------------------------------------------

def test_queimar_marca_como_usado_e_reduz_disponiveis():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    assert cs.contar_disponiveis() == 2
    assert _usado_em("EVO-TEST-0001")[0] == 1


def test_queimar_codigo_inexistente_retorna_false():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-9999", "Atleta Teste") is False


def test_queimar_codigo_vazio_retorna_false():
    assert cs.queimar("", "Atleta Teste") is False
    assert cs.queimar(None, "Atleta Teste") is False


# --- popular_se_vazio -------------------------------------------------------

def test_popular_se_vazio_insere_so_na_primeira_vez():
    assert cs.popular_se_vazio(CODIGOS) == 3
    assert cs.contar_total() == 3
    # Segunda chamada não insere nada (banco já tem códigos).
    assert cs.popular_se_vazio(["EVO-TEST-0004", "EVO-TEST-0005"]) == 0
    assert cs.contar_total() == 3
    assert cs.contar_disponiveis() == 3


# --- janela de regeneração (30 min) ------------------------------------------

def test_janela_dentro_de_30_min_validar_aceita():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    # Código usado há poucos segundos: ainda vale para regenerar o PDF.
    assert cs.validar("EVO-TEST-0001") == "EVO-TEST-0001"


def test_janela_dentro_de_30_min_queimar_true_sem_mudar_usado_em():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    usado_em_antes = _usado_em("EVO-TEST-0001")[1]
    assert usado_em_antes is not None
    # Segunda queima dentro da janela: True, mas a janela NÃO se estende.
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    assert _usado_em("EVO-TEST-0001")[1] == usado_em_antes


def test_janela_fora_de_30_min_validar_rejeita_e_queimar_false():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    # Simula uso há 31 minutos: fora da janela de regeneração.
    _retroceder_usado_em("EVO-TEST-0001", 31)
    assert cs.validar("EVO-TEST-0001") is None
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is False
    # O código continua marcado como usado.
    assert _usado_em("EVO-TEST-0001")[0] == 1


def test_janela_ainda_vale_aos_29_min():
    cs.inserir_codigos(CODIGOS)
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True
    _retroceder_usado_em("EVO-TEST-0001", 29)
    assert cs.validar("EVO-TEST-0001") == "EVO-TEST-0001"
    assert cs.queimar("EVO-TEST-0001", "Atleta Teste") is True


# --- reservar_codigo (webhooks) ----------------------------------------------

def test_reservar_codigo_duas_reservas_dao_codigos_diferentes():
    cs.inserir_codigos(CODIGOS)
    primeiro = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    segundo = cs.reservar_codigo("b@teste.com", "Comprador B", "Planilha", "tx-2")
    assert primeiro in CODIGOS
    assert segundo in CODIGOS
    assert primeiro != segundo
    assert cs.contar_disponiveis() == 1


def test_reservar_codigo_idempotente_por_transacao():
    cs.inserir_codigos(CODIGOS)
    primeiro = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    repetido = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    assert repetido == primeiro
    # A reentrega não consumiu um segundo código.
    assert cs.contar_disponiveis() == 2


def test_reservar_codigo_registra_venda():
    cs.inserir_codigos(CODIGOS)
    codigo = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                "SELECT email, nome, codigo, produto, transacao"
                f" FROM vendas WHERE transacao = {ph}",
                ("tx-1",),
            )
            row = cur.fetchone()
    assert tuple(row) == (
        "a@teste.com", "Comprador A", codigo, "Planilha", "tx-1")


def test_reservar_codigo_sem_disponivel_retorna_none():
    assert cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1") is None


# --- SQL do Postgres: cast de usado_em (regressão do 500 em produção) ------
# Em produção, validar() quebrava com UndefinedFunction porque usado_em é
# TEXT e a comparação era `usado_em > NOW() - INTERVAL`: o Postgres não
# tem operador text > timestamptz. O cast ::timestamptz é obrigatório.
# Estes testes só verificam a string SQL gerada (sem conectar no Postgres).

def test_dentro_janela_sql_postgres_tem_cast_timestamptz(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://usuario:senha@localhost:5432/banco"
    )
    assert cs._dentro_janela_sql() == (
        "usado_em::timestamptz > NOW() - INTERVAL '30 minutes'"
    )


def test_dentro_janela_sql_sqlite_sem_cast(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert cs._dentro_janela_sql() == (
        "datetime(usado_em, '+30 minutes') > datetime('now')"
    )


# --- reserva não é o primeiro uso -------------------------------------------
# A reserva (webhook) marca usado=1 mas NÃO carimba usado_em: o código
# reservado vale até a primeira geração, sem prazo a partir da compra.
# É a primeira geração que carimba usado_em e abre a janela de 30 min.

def test_reservar_nao_carimba_usado_em_e_validar_aceita():
    cs.inserir_codigos(CODIGOS)
    codigo = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    assert _usado_em(codigo) == (1, None)
    # Mesmo atleta: vale (reservado, nunca gerado).
    assert cs.validar(codigo, "Comprador A") == codigo
    # A5: primeira geração não exige nome igual ao da compra (quem
    # pagou não trava por variação de nome); a posse do código é a
    # credencial e o nome da ficha vincula daí em diante.
    assert cs.validar(codigo, "Outra Pessoa") == codigo


def test_reservar_primeira_geracao_carimba_usado_em_e_abre_janela():
    cs.inserir_codigos(CODIGOS)
    codigo = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    # Primeira geração: True e carimba usado_em (antes era NULL).
    assert cs.queimar(codigo, "Comprador A") is True
    usado_em_geracao = _usado_em(codigo)[1]
    assert usado_em_geracao is not None
    # Regeneração dentro da janela: True, sem estender a janela.
    assert cs.queimar(codigo, "Comprador A") is True
    assert _usado_em(codigo)[1] == usado_em_geracao
    assert cs.validar(codigo, "Comprador A") == codigo


def test_reservar_primeira_geracao_nome_da_ficha_vincula():
    # A5: nome da ficha diferente do da compra gera e vincula;
    # regeneração depois só com nome compatível com o da ficha.
    cs.inserir_codigos(CODIGOS)
    codigo = cs.reservar_codigo("a@teste.com", "Maria Silva", "Planilha", "tx-1")
    assert cs.queimar(codigo, "Maria Clara Silva") is True
    assert cs.validar(codigo, "Maria Silva") == codigo
    assert cs.validar(codigo, "Outra Pessoa") is None


def test_reservar_janela_corre_a_partir_da_geracao_nao_da_compra():
    cs.inserir_codigos(CODIGOS)
    codigo = cs.reservar_codigo("a@teste.com", "Comprador A", "Planilha", "tx-1")
    assert cs.queimar(codigo, "Comprador A") is True
    # Simula primeira geração há 31 minutos: fora da janela.
    _retroceder_usado_em(codigo, 31)
    assert cs.validar(codigo, "Comprador A") is None
    assert cs.queimar(codigo, "Comprador A") is False
