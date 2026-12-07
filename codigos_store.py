"""Armazenamento seguro dos códigos de acesso (SQLite).

Os códigos NÃO ficam mais em arquivos JSON ou TXT dentro do repositório.
O banco (codes.db) vive apenas no servidor (Render) e nunca é commitado
(veja o .gitignore).

Uso:
    from codigos_store import validar, queimar

    codigo = validar("EVO-XXXX-XXXX")      # devolve o código limpo, ou None
    ok = queimar(codigo, "Nome do Atleta")  # True só se marcou agora
"""

import os
import sqlite3

DB_PATH = os.environ.get("CODIGOS_DB_PATH", "codes.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS codigos (
    codigo TEXT PRIMARY KEY,
    usado INTEGER NOT NULL DEFAULT 0,
    usado_em TEXT,
    atleta TEXT
);
"""


def _conectar():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(_SCHEMA)
    conn.commit()
    return conn


def inserir_codigos(codigos):
    """Insere códigos novos (ignora os que já existem). Devolve quantos entraram."""
    codigos = [c.strip().upper() for c in codigos if c and c.strip()]
    if not codigos:
        return 0
    with _conectar() as conn:
        cur = conn.executemany(
            "INSERT OR IGNORE INTO codigos (codigo) VALUES (?)",
            [(c,) for c in codigos],
        )
        return cur.rowcount


def contar_disponiveis():
    """Quantos códigos ainda não foram usados."""
    with _conectar() as conn:
        row = conn.execute("SELECT COUNT(*) FROM codigos WHERE usado = 0").fetchone()
        return row[0] if row else 0


def contar_total():
    """Quantos códigos existem no banco (usados ou não)."""
    with _conectar() as conn:
        row = conn.execute("SELECT COUNT(*) FROM codigos").fetchone()
        return row[0] if row else 0


def popular_se_vazio(codigos):
    """Se o banco ainda não tem nenhum código, insere a lista dada.

    É o que a API usa na inicialização (seed automático): num servidor
    novo ou com o disco zerado, o banco nasce populado sem precisar do
    Shell. Se o banco já tem códigos, não faz nada. Devolve quantos entraram.
    """
    if contar_total() > 0:
        return 0
    return inserir_codigos(codigos)


def validar(codigo):
    """Devolve o código limpo se ele existe e ainda não foi usado; senão None."""
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    with _conectar() as conn:
        row = conn.execute(
            "SELECT usado FROM codigos WHERE codigo = ?", (codigo,)
        ).fetchone()
    if row is None or row[0]:
        return None
    return codigo


def queimar(codigo, atleta):
    """Marca o código como usado de forma atômica.

    O UPDATE só afeta a linha se ela ainda estiver como não usada, então
    dois pedidos simultâneos com o mesmo código só conseguem queimar um:
    o primeiro recebe True, o segundo recebe False.
    Devolve True se este pedido marcou o código; False caso contrário.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return False
    with _conectar() as conn:
        cur = conn.execute(
            "UPDATE codigos SET usado = 1, usado_em = datetime('now', 'localtime'),"
            " atleta = ? WHERE codigo = ? AND usado = 0",
            (atleta, codigo),
        )
        return cur.rowcount == 1
