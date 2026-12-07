"""Armazenamento seguro dos códigos de acesso (Postgres ou SQLite).

Os códigos NÃO ficam mais em arquivos JSON ou TXT dentro do repositório.

Qual banco é usado:
- Se a variável de ambiente DATABASE_URL estiver definida, usa Postgres
  (produção: Supabase, plano gratuito sem expiração). A conexão usa
  sslmode=require quando a URL não trouxer sslmode.
- Se DATABASE_URL não estiver definida, usa SQLite local (codes.db,
  caminho via CODIGOS_DB_PATH). É o fallback para desenvolvimento.

O banco Postgres sobrevive a deploys e reinícios do Render; o SQLite em
arquivo não (disco efêmero no plano gratuito), por isso o Postgres é o
recomendado em produção.

Uso:
    from codigos_store import validar, queimar

    codigo = validar("EVO-XXXX-XXXX")      # devolve o código limpo, ou None
    ok = queimar(codigo, "Nome do Atleta")  # True só se marcou agora
"""

import os
import sqlite3
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

DB_PATH = os.environ.get("CODIGOS_DB_PATH", "codes.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS codigos (
    codigo TEXT PRIMARY KEY,
    usado INTEGER NOT NULL DEFAULT 0,
    usado_em TEXT,
    atleta TEXT
);
"""


def _database_url():
    """URL do Postgres, ou None quando o SQLite deve ser usado."""
    url = os.environ.get("DATABASE_URL", "").strip()
    return url or None


def _usar_postgres():
    return _database_url() is not None


def _preparar_conninfo(url):
    """Ajusta a connection string do Postgres para o psycopg.

    - Remove o parâmetro pgbouncer (só faz sentido para outros drivers;
      o libpq rejeita opção desconhecida).
    - Garante sslmode=require quando a URL não trouxer sslmode
      (o Supabase exige SSL).
    """
    partes = urlparse(url)
    params = dict(parse_qsl(partes.query, keep_blank_values=True))
    params.pop("pgbouncer", None)
    if "sslmode" not in {k.lower() for k in params}:
        params["sslmode"] = "require"
    return urlunparse(partes._replace(query=urlencode(params)))


def _ph():
    """Placeholder de parâmetro do dialeto em uso (? no SQLite, %s no Postgres)."""
    return "%s" if _usar_postgres() else "?"


def _conectar():
    url = _database_url()
    if url:
        import psycopg

        conn = psycopg.connect(_preparar_conninfo(url))
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("PRAGMA journal_mode=WAL;")
    with _cursor(conn) as cur:
        cur.execute(_SCHEMA)
    conn.commit()
    return conn


@contextmanager
def _cursor(conn):
    """Cursor que funciona nos dois drivers (o cursor do sqlite3 não
    suporta o protocolo de context manager, o do psycopg sim)."""
    cur = conn.cursor()
    try:
        yield cur
    finally:
        cur.close()


@contextmanager
def _banco():
    """Entrega uma conexão com o banco e a fecha no fim (com commit).

    Usa cursor explícito em todas as operações: o psycopg 3 não tem
    executemany na conexão (só no cursor), então nada aqui chama
    métodos de execução direto na conexão.
    """
    conn = _conectar()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _inserir_sql():
    if _usar_postgres():
        return "INSERT INTO codigos (codigo) VALUES (%s) ON CONFLICT (codigo) DO NOTHING"
    return "INSERT OR IGNORE INTO codigos (codigo) VALUES (?)"


def _agora_sql():
    if _usar_postgres():
        return "NOW()"
    return "datetime('now', 'localtime')"


def inserir_codigos(codigos):
    """Insere códigos novos (ignora os que já existem). Devolve quantos entraram."""
    codigos = [c.strip().upper() for c in codigos if c and c.strip()]
    if not codigos:
        return 0
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.executemany(
                _inserir_sql(),
                [(c,) for c in codigos],
            )
            return cur.rowcount


def contar_disponiveis():
    """Quantos códigos ainda não foram usados."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute("SELECT COUNT(*) FROM codigos WHERE usado = 0")
            row = cur.fetchone()
            return row[0] if row else 0


def contar_total():
    """Quantos códigos existem no banco (usados ou não)."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute("SELECT COUNT(*) FROM codigos")
            row = cur.fetchone()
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
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT usado FROM codigos WHERE codigo = {_ph()}", (codigo,)
            )
            row = cur.fetchone()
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
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET usado = 1, usado_em = {_agora_sql()},"
                f" atleta = {_ph()} WHERE codigo = {_ph()} AND usado = 0",
                (atleta, codigo),
            )
            return cur.rowcount == 1
