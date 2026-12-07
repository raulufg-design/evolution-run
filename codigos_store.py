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

Regeneração do PDF (janela de 30 minutos): um código já usado continua
válido por 30 minutos após o primeiro uso — `validar()` aceita o código
se usado=0 ou se usado_em estiver dentro dos últimos 30 minutos, e
`queimar()` devolve True sem tocar em usado_em nesse caso (a janela não
se estende a cada regeneração). A comparação é feita no SQL de cada
dialeto; usado_em é gravado em UTC nos dois bancos.

Vendas (webhooks Hotmart/Asaas): a tabela `vendas` registra cada venda
que reservou um código (email, nome, codigo, produto, transacao,
criado_em). `reservar_codigo()` escolhe um código disponível e o marca
como usado na mesma transação em que insere a venda — dois webhooks
concorrentes nunca levam o mesmo código. O código reservado é interno
e nunca vai para a resposta do webhook.

Uso:
    from codigos_store import validar, queimar

    codigo = validar("EVO-XXXX-XXXX")      # devolve o código limpo, ou None
    ok = queimar(codigo, "Nome do Atleta")  # True só se marcou agora
    codigo = reservar_codigo("a@b.com", "Nome", "Produto", "tx-123")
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

# A tabela vendas tem sintaxe diferente por dialeto (AUTOINCREMENT no
# SQLite, SERIAL no Postgres).
_SCHEMA_VENDAS_SQLITE = """
CREATE TABLE IF NOT EXISTS vendas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL DEFAULT '',
    nome TEXT NOT NULL DEFAULT '',
    codigo TEXT NOT NULL,
    produto TEXT NOT NULL DEFAULT '',
    transacao TEXT NOT NULL DEFAULT '',
    criado_em TEXT
);
"""

_SCHEMA_VENDAS_POSTGRES = """
CREATE TABLE IF NOT EXISTS vendas (
    id SERIAL PRIMARY KEY,
    email TEXT NOT NULL DEFAULT '',
    nome TEXT NOT NULL DEFAULT '',
    codigo TEXT NOT NULL,
    produto TEXT NOT NULL DEFAULT '',
    transacao TEXT NOT NULL DEFAULT '',
    criado_em TIMESTAMPTZ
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
        cur.execute(_SCHEMA_VENDAS_POSTGRES if url else _SCHEMA_VENDAS_SQLITE)
    conn.commit()
    return conn


def _dentro_janela_sql():
    """Condição SQL: o código foi usado há menos de 30 minutos.

    Comparação feita no SQL de cada dialeto (nunca por parsing de string
    em Python). usado_em é gravado em UTC nos dois bancos (ver
    _agora_sql), então a comparação é consistente.
    """
    if _usar_postgres():
        return "usado_em > NOW() - INTERVAL '30 minutes'"
    return "datetime(usado_em, '+30 minutes') > datetime('now')"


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
    # UTC nos dois bancos: a janela de regeneração (30 min) compara
    # usado_em com o "agora" do banco, então os dois precisam estar no
    # mesmo fuso. (Antes o SQLite gravava em hora local, o que quebraria
    # a comparação com datetime('now').)
    if _usar_postgres():
        return "NOW()"
    return "datetime('now')"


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
    """Devolve o código limpo se ele existe e ainda pode gerar o PDF.

    Aceita o código se ainda não foi usado, ou se foi usado há menos de
    30 minutos (janela de regeneração: o aluno pode gerar o PDF de novo
    sem gastar outro código). A comparação é feita no SQL de cada
    dialeto; usado_em é gravado em UTC nos dois bancos.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT usado FROM codigos WHERE codigo = {_ph()} "
                f"AND (usado = 0 OR {_dentro_janela_sql()})",
                (codigo,),
            )
            row = cur.fetchone()
    if row is None:
        return None
    return codigo


def queimar(codigo, atleta):
    """Marca o código como usado de forma atômica.

    O UPDATE só afeta a linha se ela ainda estiver como não usada, então
    dois pedidos simultâneos com o mesmo código só conseguem queimar um:
    o primeiro recebe True, o segundo recebe False.

    Janela de regeneração (30 min): se o código já foi usado há menos
    de 30 minutos, devolve True SEM alterar usado_em — a janela NÃO se
    estende a cada regeneração. Se já foi usado há mais de 30 minutos,
    devolve False.

    Devolve True se este pedido marcou o código, ou se o código já
    estava usado dentro da janela; False caso contrário.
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
            if cur.rowcount == 1:
                return True
            # Já usado: só vale se ainda estiver dentro da janela de 30 min.
            cur.execute(
                f"SELECT 1 FROM codigos WHERE codigo = {_ph()} "
                f"AND usado = 1 AND {_dentro_janela_sql()}",
                (codigo,),
            )
            return cur.fetchone() is not None


def reservar_codigo(email, nome, produto, transacao):
    """Reserva um código ainda não usado para uma venda e registra em `vendas`.

    Atômico: o UPDATE escolhe e marca um código disponível numa única
    instrução (RETURNING) e a inserção em `vendas` acontece na mesma
    transação — dois webhooks concorrentes nunca levam o mesmo código.
    Se a mesma transação já tiver uma reserva, devolve o código já
    reservado (idempotência contra reentrega do webhook).
    Devolve o código reservado, ou None se não houver código disponível.
    O código devolvido aqui é interno: nunca vá para a resposta do webhook.
    """
    email = (email or "").strip()
    nome = (nome or "").strip()
    produto = (produto or "").strip()
    transacao = (transacao or "").strip()
    with _banco() as conn:
        with _cursor(conn) as cur:
            if transacao:
                cur.execute(
                    f"SELECT codigo FROM vendas WHERE transacao = {_ph()}",
                    (transacao,),
                )
                row = cur.fetchone()
                if row:
                    return row[0]
            cur.execute(
                f"UPDATE codigos SET usado = 1, usado_em = {_agora_sql()},"
                f" atleta = {_ph()} WHERE codigo = (SELECT codigo FROM codigos"
                f" WHERE usado = 0 ORDER BY codigo LIMIT 1) RETURNING codigo",
                (nome,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            codigo = row[0]
            cur.execute(
                f"INSERT INTO vendas (email, nome, codigo, produto, transacao, criado_em)"
                f" VALUES ({_ph()}, {_ph()}, {_ph()}, {_ph()}, {_ph()}, {_agora_sql()})",
                (email, nome, codigo, produto, transacao),
            )
            return codigo
