"""Trava do pool de códigos (micro-lote 30/12/2026 — achado vizinho
da B-2).

Defeito: ``codigos_store._pool()`` não tinha trava. Threads chegando
juntas com o banco VAZIO criavam pools em paralelo e o
``CREATE TABLE IF NOT EXISTS`` simultâneo batia no índice único do
``pg_type`` (``UniqueViolation: pg_type_typname_nsp_index``) — o
Postgres não torna esse comando imune a corrida entre sessões.
Reproduzido em laboratório contra Postgres 16 descartável antes da
correção: 15 de 16 threads da rajada morriam com o erro, em 5 de 5
rodadas. Em produção a janela é estreita (o lifespan garante o
schema no boot, antes de servir, com o banco já migrado), mas a
trava é o desenho certo: serializar a CRIAÇÃO, uma vez por processo.

Correção: ``_TRAVA_POOL`` em ``codigos_store``, com checagem dupla —
o caminho quente (pool pronto) nem toca a trava; quem espera recebe
o pool que a primeira thread criou. ``_fechar_pool`` usa a mesma
trava. Nenhum comportamento funcional muda: o pool criado é o
mesmo, as consultas são as mesmas.

Este arquivo é a versão ESTRUTURAL da trava, que roda em qualquer
ambiente (sem Postgres de verdade): injeta um ``psycopg_pool``
falso cuja construção é lenta e contada — a rajada tem que produzir
UMA construção só, nunca simultâneas. No código sem a trava, cada
thread da rajada constrói o seu (vermelho determinístico: a
construção lenta segura a janela aberta até todas passarem pela
checagem de "ainda não existe"). A versão contra o banco real —
rajada sobre banco vazio, no dialeto de produção — mora em
``tests/test_postgres_ci.py``
(``test_postgres_pool_criacao_concorrente_banco_vazio``).
"""
import sys
import threading
import time
import types
from contextlib import contextmanager

import codigos_store as cs


class _CursorFalso:
    def execute(self, *args, **kwargs):
        return None

    def fetchall(self):
        return []

    def close(self):
        pass


class _ConexaoFalsa:
    def cursor(self):
        return _CursorFalso()

    def commit(self):
        pass

    def rollback(self):
        pass


class _PoolFalso:
    """ConnectionPool falso: construção lenta (0,5 s) e contada."""

    criacoes = 0
    simultaneas = 0
    max_simultaneas = 0
    _conta = threading.Lock()

    def __init__(self, conninfo, **kwargs):
        with _PoolFalso._conta:
            _PoolFalso.criacoes += 1
            _PoolFalso.simultaneas += 1
            _PoolFalso.max_simultaneas = max(
                _PoolFalso.max_simultaneas, _PoolFalso.simultaneas)
        # A lentidão É o desenho: mantém aberta a janela entre a
        # checagem "pool ainda não existe" e a atribuição do global,
        # pra rajada inteira tentar construir ao mesmo tempo.
        time.sleep(0.5)
        with _PoolFalso._conta:
            _PoolFalso.simultaneas -= 1
        self.fechado = False

    @contextmanager
    def connection(self):
        yield _ConexaoFalsa()

    def close(self):
        self.fechado = True


def _rajada(n):
    barreira = threading.Barrier(n)
    erros, pools = [], []

    def _chegar():
        try:
            barreira.wait(timeout=30)
            pools.append(cs._pool())
        except Exception as exc:  # noqa: BLE001
            erros.append(exc)

    threads = [threading.Thread(target=_chegar) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert erros == [], [f"{type(e).__name__}: {e}" for e in erros]
    assert len(pools) == n
    assert all(p is not None for p in pools)
    assert len({id(p) for p in pools}) == 1
    return pools[0]


def test_criacao_do_pool_e_serializada(monkeypatch):
    modulo_falso = types.ModuleType("psycopg_pool")
    modulo_falso.ConnectionPool = _PoolFalso
    monkeypatch.setitem(sys.modules, "psycopg_pool", modulo_falso)
    # A URL nunca é conectada de verdade: o pool é o falso acima.
    # Ela só precisa existir pra _pool() sair do caminho SQLite.
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://falso:falso@localhost:9/falso?sslmode=disable")
    _PoolFalso.criacoes = 0
    _PoolFalso.simultaneas = 0
    _PoolFalso.max_simultaneas = 0
    cs._fechar_pool()
    try:
        primeiro = _rajada(8)
        # UMA construção só, nunca duas ao mesmo tempo — sem a
        # trava, a rajada constrói uma por thread.
        assert _PoolFalso.criacoes == 1
        assert _PoolFalso.max_simultaneas == 1
        # Fechar e reabrir continua funcionando sob a mesma trava:
        # a próxima rajada cria UM pool novo, distinto do anterior.
        cs._fechar_pool()
        assert primeiro.fechado
        segundo = _rajada(4)
        assert segundo is not primeiro
        assert _PoolFalso.criacoes == 2
        assert _PoolFalso.max_simultaneas == 1
    finally:
        cs._fechar_pool()
