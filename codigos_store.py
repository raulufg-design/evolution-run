"""Armazenamento seguro dos códigos de acesso (Postgres ou SQLite).

Os códigos NÃO ficam mais em arquivos JSON ou TXT dentro do repositório.

Qual banco é usado:
- Se a variável de ambiente DATABASE_URL estiver definida, usa Postgres
  (produção: Supabase, plano gratuito sem expiração). A conexão usa
  sslmode=require quando a URL não trouxer sslmode. As conexões do
  Postgres vêm de um pool (psycopg_pool, min 1 / max 5) criado uma vez
  por processo; sem o pacote instalado, cai para uma conexão nova por
  operação (comportamento anterior).
- Se DATABASE_URL não estiver definida, usa SQLite local (codes.db,
  caminho via CODIGOS_DB_PATH). É o fallback para desenvolvimento.
  Em produção a API se recusa a subir sem DATABASE_URL, salvo se
  PERMITIR_SQLITE=1 estiver definido (ver o lifespan em main.py):
  sem isso, um banco vazio ressuscitaria códigos já queimados.

O banco Postgres sobrevive a deploys e reinícios do Render; o SQLite em
arquivo não (disco efêmero no plano gratuito), por isso o Postgres é o
recomendado em produção.

Regeneração do PDF (janela de 30 minutos): um código continua válido
por 30 minutos após a PRIMEIRA GERAÇÃO do PDF — `validar()` aceita o
código se usado=0, se foi reservado por uma venda mas ainda não gerou
o PDF (usado_em NULL: a reserva não é o primeiro uso), ou se usado_em
estiver dentro dos últimos 30 minutos; `queimar()` carimba usado_em
na primeira geração de um código reservado e devolve True sem tocar
em usado_em nas regenerações dentro da janela (a janela não se estende
a cada regeneração). A comparação é feita no SQL de cada dialeto;
usado_em é gravado em UTC nos dois bancos. A regeneração só vale para
o MESMO atleta (nome normalizado igual ao gravado na queima original):
outro nome dentro da janela recebe False em `queimar()` e None em
`validar(codigo, atleta)` quando o nome é informado.

Vendas (webhooks Hotmart/Asaas): a tabela `vendas` registra cada venda
que reservou um código (email, nome, codigo, produto, transacao,
criado_em). `reservar_codigo()` escolhe um código disponível e o marca
como usado na mesma transação em que insere a venda — dois webhooks
concorrentes nunca levam o mesmo código. O código reservado é interno
e nunca vai para a resposta do webhook. A entrega por e-mail usa as
colunas `email_enviado` (0 = pendente, 1 = enviado) e
`email_enviado_em`; bancos criados antes delas ganham as colunas por
migração automática em `_migrar_colunas_envio()` (ver abaixo).

Uso:
    from codigos_store import validar, queimar

    codigo = validar("EVO-XXXX-XXXX")      # devolve o código limpo, ou None
    ok = queimar(codigo, "Nome do Atleta")  # True só se marcou agora
    codigo = reservar_codigo("a@b.com", "Nome", "Produto", "tx-123")
"""

import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

DB_PATH = os.environ.get("CODIGOS_DB_PATH", "codes.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS codigos (
    codigo TEXT PRIMARY KEY,
    usado INTEGER NOT NULL DEFAULT 0,
    usado_em TEXT,
    atleta TEXT,
    revogado INTEGER NOT NULL DEFAULT 0,
    plano_hash TEXT NOT NULL DEFAULT ''
);
"""

# A tabela vendas tem sintaxe diferente por dialeto (AUTOINCREMENT no
# SQLite, SERIAL no Postgres). As colunas email_enviado/email_enviado_em
# registram a entrega do código por e-mail (ver _migrar_colunas_envio:
# bancos antigos ganham as colunas automaticamente).
_SCHEMA_VENDAS_SQLITE = """
CREATE TABLE IF NOT EXISTS vendas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL DEFAULT '',
    nome TEXT NOT NULL DEFAULT '',
    codigo TEXT NOT NULL,
    produto TEXT NOT NULL DEFAULT '',
    transacao TEXT NOT NULL DEFAULT '',
    criado_em TEXT,
    email_enviado INTEGER NOT NULL DEFAULT 0,
    email_enviado_em TEXT,
    revogado INTEGER NOT NULL DEFAULT 0,
    email_tentativas INTEGER NOT NULL DEFAULT 0,
    email_ultima_tentativa TEXT,
    email_proxima_tentativa TEXT,
    idioma TEXT NOT NULL DEFAULT 'pt'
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
    criado_em TIMESTAMPTZ,
    email_enviado INTEGER NOT NULL DEFAULT 0,
    email_enviado_em TIMESTAMPTZ,
    revogado INTEGER NOT NULL DEFAULT 0,
    email_tentativas INTEGER NOT NULL DEFAULT 0,
    email_ultima_tentativa TIMESTAMPTZ,
    email_proxima_tentativa TIMESTAMPTZ,
    idioma TEXT NOT NULL DEFAULT 'pt'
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
    # Timeout de conexão: consulta/conexão travada não segura o pool.
    params.setdefault("connect_timeout", "5")
    return urlunparse(partes._replace(query=urlencode(params)))


def _ph():
    """Placeholder de parâmetro do dialeto em uso (? no SQLite, %s no Postgres)."""
    return "%s" if _usar_postgres() else "?"


def _colunas_tabela(conn, tabela):
    """Nomes das colunas atuais de uma tabela, no dialeto em uso."""
    if _usar_postgres():
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = %s", (tabela,))
            return {row[0] for row in cur.fetchall()}
    with _cursor(conn) as cur:
        cur.execute(f"PRAGMA table_info({tabela})")
        return {row[1] for row in cur.fetchall()}


def _colunas_vendas(conn):
    return _colunas_tabela(conn, "vendas")


def _adicionar_coluna(cur, conn, tabela, nome, definicao, existentes):
    """ALTER aditivo imune à corrida de primeiro acesso (G-3/Bloco 4).

    O padrão antigo (checar _colunas_tabela e então ALTER) tem uma
    janela: duas conexões de primeiro acesso veem a coluna faltando
    e as duas tentam criar — a perdedora recebia "duplicate column
    name" e a requisição caía (reproduzido no experimento de carga
    do Bloco 4: 8/30 gerações simultâneas num banco novo). Postgres
    resolve no próprio comando (IF NOT EXISTS); no SQLite, o erro
    de duplicada é absorvido quando a coluna existe na re-checagem
    — qualquer outro erro continua sendo erro.
    """
    if nome in existentes:
        return
    if _usar_postgres():
        cur.execute(
            f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS"
            f" {nome} {definicao}")
        return
    try:
        cur.execute(
            f"ALTER TABLE {tabela} ADD COLUMN {nome} {definicao}")
    except Exception:
        if nome in _colunas_tabela(conn, tabela):
            return
        raise


def _migrar_colunas_envio(conn):
    """Migrações aditivas e idempotentes (auditoria 13/12).

    Adiciona o que falta em `vendas` (entrega, revogação, tentativas)
    e em `codigos` (revogado, plano_hash da exportação C1) e cria o
    índice UNIQUE parcial em vendas(transacao) — a trava de
    idempotência no banco (A2): duas entregas simultâneas da mesma
    compra não reservam dois códigos. Se um banco antigo já tiver
    transações duplicadas, o índice não nasce e o alerta vai ao log
    (a reserva continua idempotente pela inserção com conflito
    tratado em reservar_codigo); nada é apagado automaticamente.
    """
    ts = "TIMESTAMPTZ" if _usar_postgres() else "TEXT"
    desejadas = {
        "vendas": {
            "email_enviado": "INTEGER NOT NULL DEFAULT 0",
            "email_enviado_em": ts,
            "revogado": "INTEGER NOT NULL DEFAULT 0",
            "email_tentativas": "INTEGER NOT NULL DEFAULT 0",
            "email_ultima_tentativa": ts,
            "email_proxima_tentativa": ts,
            "idioma": "TEXT NOT NULL DEFAULT 'pt'",
            # Bloco 3 (pós-venda): descadastro dos contatos de
            # relacionamento (E-1 v2). Os transacionais (código/PDF)
            # NÃO respeitam esta flag — não são marketing.
            "opt_out_relacionamento": "INTEGER NOT NULL DEFAULT 0",
        },
        "codigos": {
            "revogado": "INTEGER NOT NULL DEFAULT 0",
            "plano_hash": "TEXT NOT NULL DEFAULT ''",
        },
    }
    with _cursor(conn) as cur:
        for tabela, colunas in desejadas.items():
            existentes = _colunas_tabela(conn, tabela)
            for nome, definicao in colunas.items():
                _adicionar_coluna(cur, conn, tabela, nome, definicao,
                                  existentes)
        try:
            cur.execute("SAVEPOINT idx_transacao")
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_vendas_transacao_unica "
                "ON vendas (transacao) WHERE transacao <> ''")
            cur.execute("RELEASE SAVEPOINT idx_transacao")
        except Exception as exc:  # duplicadas antigas: alerta, não derruba
            try:
                cur.execute("ROLLBACK TO SAVEPOINT idx_transacao")
                cur.execute("RELEASE SAVEPOINT idx_transacao")
            except Exception:
                pass
            print("ALERTA banco: índice UNIQUE de vendas(transacao) não "
                  f"criado ({type(exc).__name__}); conferir transações "
                  "duplicadas antigas.")


def _migrar_pos_venda(conn):
    """Bloco 3 (pós-venda, E-1 v2): tabelas da cadeia de relacionamento.

    `pos_venda_contatos` é o registro de contatos já enviados — a
    PRIMARY KEY (codigo, contato) é a trava de dedupe no banco:
    nenhum comprador recebe o mesmo contato duas vezes, mesmo com
    varreduras sobrepostas. `pos_venda_eventos` guarda os cliques
    medidos via redirect próprio (sem pixel de abertura).
    """
    id_evento = ("SERIAL PRIMARY KEY" if _usar_postgres()
                 else "INTEGER PRIMARY KEY AUTOINCREMENT")
    with _cursor(conn) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pos_venda_contatos (
                codigo TEXT NOT NULL,
                contato TEXT NOT NULL,
                enviado_em TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (codigo, contato)
            )""")
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS pos_venda_eventos (
                id {id_evento},
                codigo TEXT NOT NULL DEFAULT '',
                contato TEXT NOT NULL DEFAULT '',
                destino TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT ''
            )""")
        # Lote PV-A (avaliação 22/12, V-1/V-5): tentativas da cadeia
        # (falha de envio / supressão por teto) persistidas — sem isto
        # a varredura falhava no escuro e o contato no fim da janela
        # se perdia sem registro.
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS pos_venda_tentativas (
                id {id_evento},
                codigo TEXT NOT NULL DEFAULT '',
                contato TEXT NOT NULL DEFAULT '',
                resultado TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT ''
            )""")


def _conectar():
    url = _database_url()
    if url:
        import psycopg

        conn = psycopg.connect(_preparar_conninfo(url))
    else:
        conn = sqlite3.connect(DB_PATH, timeout=5)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    with _cursor(conn) as cur:
        cur.execute(_SCHEMA)
        cur.execute(_SCHEMA_VENDAS_POSTGRES if url else _SCHEMA_VENDAS_SQLITE)
    _migrar_colunas_envio(conn)
    _migrar_pos_venda(conn)
    conn.commit()
    return conn


# --- Pool de conexões do Postgres (A1) -------------------------------------
# Um pool por processo (min 1 / max 5): cada operação de /gerar_planilha
# e /health deixava de abrir 1–2 conexões novas no Supabase gratuito.
# O pool só existe para o Postgres; o SQLite continua com uma conexão
# por operação (barato e sem concorrência real em dev/testes).

_POOL = None
_POOL_URL = None
_POOL_AVISO_DADO = False

# Trava da criação do pool (micro-lote 30/12/2026 — o achado vizinho
# da B-2): sem ela, threads chegando juntas com o banco VAZIO criavam
# pools em paralelo e o CREATE TABLE IF NOT EXISTS simultâneo batia
# no índice único do pg_type (UniqueViolation:
# pg_type_typname_nsp_index) — o Postgres não torna esse comando
# imune a corrida entre sessões. Reproduzido em laboratório contra
# Postgres 16 descartável: 15 de 16 threads da rajada morriam com o
# erro, em 5 de 5 rodadas. A trava serializa SÓ a criação, com
# checagem dupla — o caminho quente (pool pronto) nem a toca — no
# mesmo padrão da TRAVA_PYPLOT da B-1 (trava_graficos.py). As
# regressões moram em tests/test_postgres_ci.py (banco real) e em
# tests/test_pool_codigos_trava_2026_12_30.py (estrutural, local).
_TRAVA_POOL = threading.Lock()


def _pool():
    """Pool do Postgres, ou None quando não há Postgres ou não há
    psycopg_pool instalado (nesse caso _banco() usa _conectar())."""
    global _POOL, _POOL_URL, _POOL_AVISO_DADO
    url = _database_url()
    if not url:
        return None
    if _POOL is not None and _POOL_URL == url:
        return _POOL
    with _TRAVA_POOL:
        # Dentro da trava, confere de novo: quem esperou recebe o
        # pool que a primeira thread acabou de criar.
        if _POOL is not None and _POOL_URL == url:
            return _POOL
        try:
            from psycopg_pool import ConnectionPool
        except ImportError:
            if not _POOL_AVISO_DADO:
                _POOL_AVISO_DADO = True
                print("AVISO: psycopg_pool não instalado; Postgres sem pool"
                      " (uma conexão nova por operação).")
            return None
        pool = ConnectionPool(
            _preparar_conninfo(url), min_size=1, max_size=5, timeout=10)
        with pool.connection() as conn:
            with _cursor(conn) as cur:
                cur.execute(_SCHEMA)
                cur.execute(_SCHEMA_VENDAS_POSTGRES)
            _migrar_colunas_envio(conn)
            # Paridade com _conectar() (lote Postgres-padrão,
            # 30/12/2026): a subida do pool NÃO chamava
            # _migrar_pos_venda — as tabelas da cadeia de pós-venda
            # nunca nasciam no caminho de produção (pool), só no
            # caminho sem pool. Provado contra Postgres descartável
            # do zero e conferido no banco real (as 3 tabelas não
            # existiam em produção em 30/12/2026): a cadeia, quando
            # ligada, falharia em silêncio e a seção de pós-venda
            # do painel degradaria marcada. Regressão travada em
            # tests/test_postgres_contratos_escrita.py.
            _migrar_pos_venda(conn)
            conn.commit()
        _POOL = pool
        _POOL_URL = url
        return _POOL


def _fechar_pool():
    """Fecha o pool (usado em testes e no desligamento)."""
    global _POOL, _POOL_URL
    with _TRAVA_POOL:
        if _POOL is not None:
            _POOL.close()
            _POOL = None
            _POOL_URL = None


def _dentro_janela_sql():
    """Condição SQL: o código foi usado há menos de 30 minutos.

    Comparação feita no SQL de cada dialeto (nunca por parsing de string
    em Python). usado_em é gravado em UTC nos dois bancos (ver
    _agora_sql), então a comparação é consistente.

    No Postgres, usado_em é coluna TEXT (mesmo DDL do SQLite) e precisa
    do cast ::timestamptz: sem ele o Postgres rejeita a comparação
    `text > timestamptz` com UndefinedFunction e TODA validação de
    código quebra com HTTP 500 (foi o que travou a geração em produção).
    """
    if _usar_postgres():
        return "usado_em::timestamptz > NOW() - INTERVAL '30 minutes'"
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
    """Entrega uma conexão com o banco (com commit no fim).

    No Postgres, a conexão vem do pool (A1) e volta para ele no fim;
    no SQLite (ou sem psycopg_pool), abre e fecha uma conexão por
    operação, como antes.

    Usa cursor explícito em todas as operações: o psycopg 3 não tem
    executemany na conexão (só no cursor), então nada aqui chama
    métodos de execução direto na conexão.
    """
    pool = _pool() if _usar_postgres() else None
    if pool is not None:
        with pool.connection() as conn:
            try:
                yield conn
            except Exception:
                conn.rollback()
                raise
            else:
                conn.commit()
        return
    conn = _conectar()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _normalizar_atleta(atleta):
    """Nome normalizado: sem acentos, espaços colapsados, maiúsculas.

    A5 (auditoria 13/12): "Maria Clara Silva" na compra e "Maria
    Silva" no formulário (ou com/sem acento) é a mesma pessoa — a
    igualdade exata antiga travava quem pagou.
    """
    texto = unicodedata.normalize("NFKD", atleta or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().upper()


def nomes_compativeis(a, b):
    """True se os nomes podem ser da mesma pessoa (A5).

    Igualdade normalizada, ou primeiro+último nome iguais (nome do
    meio presente num cadastro e ausente no outro). Nome de uma
    palavra só exige igualdade exata normalizada.
    """
    na, nb = _normalizar_atleta(a), _normalizar_atleta(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = na.split(), nb.split()
    if len(ta) >= 2 and len(tb) >= 2:
        return ta[0] == tb[0] and ta[-1] == tb[-1]
    return False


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
            cur.execute("SELECT COUNT(*) FROM codigos WHERE usado = 0 AND revogado = 0")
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


def validar(codigo, atleta=None):
    """Devolve o código limpo se ele existe e ainda pode gerar o PDF.

    Aceita se não usado, se reservado mas ainda não gerado
    (usado_em NULL — primeira geração NÃO exige nome igual ao da
    compra, A5: quem pagou não trava por variação de nome), ou se
    gerado há menos de 30 minutos (regeneração, só nome compatível).
    Código revogado (reembolso/chargeback, A3) nunca valida.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT usado, atleta, usado_em FROM codigos "
                f"WHERE codigo = {_ph()} AND revogado = 0 "
                f"AND (usado = 0 OR usado_em IS NULL OR {_dentro_janela_sql()})",
                (codigo,),
            )
            row = cur.fetchone()
    if row is None:
        return None
    # Só a regeneração (já gerou) exige nome compatível.
    if row[0] == 1 and row[2] is not None and atleta is not None:
        if not nomes_compativeis(row[1], atleta):
            return None
    return codigo


def validar_exportacao(codigo, atleta, plano_hash=None):
    """True só se o código JÁ gerou a planilha para este atleta E a
    ficha é a mesma do plano comprado (C1).

    `plano_hash` é o hash da ficha enviada; o hash gravado na
    geração precisa ser igual — ficha divergente (outra distância,
    data, volume...) não exporta ciclo novo. Código gerado antes
    desta trava (sem hash gravado) vincula na primeira exportação
    e fica preso a ela daí em diante (migração sem travar quem já
    comprou; com zero vendas reais, o caminho normal já nasce com
    hash). Revogado (A3) não exporta.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo or not (atleta or "").strip():
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT atleta, plano_hash FROM codigos "
                f"WHERE codigo = {_ph()} AND revogado = 0 "
                "AND usado = 1 AND usado_em IS NOT NULL",
                (codigo,),
            )
            row = cur.fetchone()
            if row is None or not nomes_compativeis(row[0], atleta):
                return False
            gravado = (row[1] or "").strip()
            if plano_hash:
                if gravado and gravado != plano_hash:
                    return False
                if not gravado:
                    # Migração: vincula a primeira exportação legada.
                    cur.execute(
                        f"UPDATE codigos SET plano_hash = {_ph()} "
                        f"WHERE codigo = {_ph()} AND plano_hash = ''",
                        (plano_hash, codigo),
                    )
    return True


def registrar_plano_hash(codigo, plano_hash):
    """Vincula o código ao hash da ficha gerada (C1)."""
    codigo = (codigo or "").strip().upper()
    if not codigo or not plano_hash:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET plano_hash = {_ph()} "
                f"WHERE codigo = {_ph()} AND revogado = 0",
                (plano_hash, codigo),
            )
            return cur.rowcount == 1


def queimar(codigo, atleta, plano_hash=None):
    """Marca o código como usado de forma atômica.

    - Código livre: queima e grava atleta (+ hash da ficha, C1).
    - Reservado por venda (usado=1, usado_em NULL): primeira
      geração carimba usado_em e ATUALIZA o atleta para o nome do
      formulário (A5 — nome da compra pode variar; é o nome da
      ficha que vincula regeneração/exportação). O claim é atômico:
      UPDATE ... WHERE usado_em IS NULL, um só vencedor.
    - Já gerado há <30 min: regeneração só com nome compatível E
      mesma ficha (hash igual, quando informado) — trocar a ficha
      dentro da janela não gera outro ciclo.
    - Revogado nunca queima.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return False
    atleta_norm = _normalizar_atleta(atleta)
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET usado = 1, usado_em = {_agora_sql()},"
                f" atleta = {_ph()}, plano_hash = {_ph()}"
                f" WHERE codigo = {_ph()} AND usado = 0 AND revogado = 0",
                (atleta_norm, plano_hash or "", codigo),
            )
            if cur.rowcount == 1:
                return True
            cur.execute(
                f"UPDATE codigos SET usado_em = {_agora_sql()},"
                f" atleta = {_ph()}, plano_hash = {_ph()}"
                f" WHERE codigo = {_ph()} AND usado = 1 AND revogado = 0"
                " AND usado_em IS NULL",
                (atleta_norm, plano_hash or "", codigo),
            )
            if cur.rowcount == 1:
                return True
            cur.execute(
                f"SELECT atleta, plano_hash FROM codigos "
                f"WHERE codigo = {_ph()} AND revogado = 0 "
                f"AND usado = 1 AND {_dentro_janela_sql()}",
                (codigo,),
            )
            row = cur.fetchone()
            if row is None or not nomes_compativeis(row[0], atleta):
                return False
            if plano_hash and (row[1] or "") and row[1] != plano_hash:
                return False
            return True


def reservar_codigo(email, nome, produto, transacao, idioma='pt'):
    """Reserva um código para uma venda, idempotente no banco (A2).

    A linha em `vendas` nasce primeiro com ON CONFLICT DO NOTHING
    sobre o UNIQUE(transacao): reentrega simultânea espera a
    transação vencedora e devolve o MESMO código, sem reservar
    outro nem enviar outro e-mail. Só o vencedor escolhe um código
    disponível (UPDATE ... RETURNING, atômico) e o grava na venda,
    tudo na mesma transação. Sem código disponível, a linha
    provisória é apagada e devolve None (webhook responde 503 e o
    gateway tenta de novo). Transação vazia não reserva (M2).
    Venda revogada (reembolso) não ressuscita: devolve None.
    O código devolvido é interno: nunca vai para a resposta.
    """
    email = (email or "").strip()
    nome = (nome or "").strip()
    produto = (produto or "").strip()
    transacao = (transacao or "").strip()
    # Idioma da compra: só 'en' explícito; qualquer outra coisa = 'pt'
    # (fail-safe: comprador PT nunca recebe e-mail em inglês).
    idioma = 'en' if str(idioma or '').strip().lower() in ('en','en-us','en_us','english') else 'pt'
    if not transacao:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            if _usar_postgres():
                sql = (
                    f"INSERT INTO vendas (email, nome, codigo, produto,"
                    f" transacao, criado_em, idioma) VALUES ({_ph()}, {_ph()}, '',"
                    f" {_ph()}, {_ph()}, {_agora_sql()}, {_ph()})"
                    # Sem alvo: funciona com o UNIQUE parcial e,
                    # se um banco antigo ainda não tiver o índice,
                    # não quebra a venda (só perde a trava).
                    " ON CONFLICT DO NOTHING")
            else:
                sql = (
                    f"INSERT OR IGNORE INTO vendas (email, nome, codigo,"
                    f" produto, transacao, criado_em, idioma) VALUES ({_ph()},"
                    f" {_ph()}, '', {_ph()}, {_ph()}, {_agora_sql()}, {_ph()})")
            cur.execute(sql, (email, nome, produto, transacao, idioma))
            if cur.rowcount == 0:
                # Reentrega: devolve o já reservado (ou None se revogada
                # ou ainda provisória de uma transação que falhou).
                cur.execute(
                    f"SELECT codigo, revogado FROM vendas"
                    f" WHERE transacao = {_ph()}", (transacao,))
                row = cur.fetchone()
                if row is None or row[1] or not row[0]:
                    return None
                return row[0]
            cur.execute(
                f"UPDATE codigos SET usado = 1, atleta = {_ph()}"
                " WHERE codigo = (SELECT codigo FROM codigos"
                " WHERE usado = 0 AND revogado = 0"
                " ORDER BY codigo LIMIT 1) RETURNING codigo",
                (_normalizar_atleta(nome),),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    f"DELETE FROM vendas WHERE transacao = {_ph()}"
                    " AND codigo = ''", (transacao,))
                return None
            codigo = row[0]
            cur.execute(
                f"UPDATE vendas SET codigo = {_ph()}"
                f" WHERE transacao = {_ph()}", (codigo, transacao))
            return codigo


def revogar_transacao(transacao):
    """Revoga a venda e o código dela (A3: reembolso/chargeback).

    Código ainda não gerado deixa de validar; já gerado perde
    regeneração e exportação. Devolve True se havia venda.
    Idempotente: revogar de novo continua True.
    """
    transacao = (transacao or "").strip()
    if not transacao:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET revogado = 1 WHERE codigo IN"
                f" (SELECT codigo FROM vendas WHERE transacao = {_ph()}"
                " AND codigo <> '')", (transacao,))
            cur.execute(
                f"UPDATE vendas SET revogado = 1"
                f" WHERE transacao = {_ph()}", (transacao,))
            return cur.rowcount == 1


def saude_banco():
    """True se o banco responde SELECT 1 (para /health, sem vazar dado)."""
    try:
        with _banco() as conn:
            with _cursor(conn) as cur:
                cur.execute("SELECT 1")
                return cur.fetchone() is not None
    except Exception:
        return False


# --- Entrega do código por e-mail (Fase 3) -----------------------------------

_COLUNAS_VENDA = (
    "id, email, nome, codigo, produto, transacao, criado_em,"
    " email_enviado, email_enviado_em, revogado, email_tentativas,"
    " email_ultima_tentativa, email_proxima_tentativa, idioma,"
    " opt_out_relacionamento"
)


def _venda_para_dict(row):
    if row is None:
        return None
    chaves = (
        "id",
        "email",
        "nome",
        "codigo",
        "produto",
        "transacao",
        "criado_em",
        "email_enviado",
        "email_enviado_em",
        "revogado",
        "email_tentativas",
        "email_ultima_tentativa",
        "email_proxima_tentativa",
        "idioma",
        "opt_out_relacionamento",
    )
    return dict(zip(chaves, row))


def buscar_venda_por_transacao(transacao):
    """Devolve a venda (dict) da transação, ou None se não existir."""
    transacao = (transacao or "").strip()
    if not transacao:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT {_COLUNAS_VENDA} FROM vendas"
                f" WHERE transacao = {_ph()}",
                (transacao,),
            )
            return _venda_para_dict(cur.fetchone())


def buscar_venda_por_codigo(codigo):
    """Venda (dict) do código reservado, ou None (VIP/teste/sem venda).

    Usada na entrega híbrida (A10): o e-mail do comprador vem da
    venda, nunca de campo digitado na geração.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT {_COLUNAS_VENDA} FROM vendas"
                f" WHERE UPPER(codigo) = {_ph()} AND revogado = 0",
                (codigo,),
            )
            return _venda_para_dict(cur.fetchone())


def reivindicar_envio_email(transacao, forcar=False):
    """Claim atômico do envio (C2/A2): um só processo envia por vez.

    email_enviado: 0=pendente, 1=enviado, 2=enviando (claim).
    Claim vencido (>10 min, processo morreu no meio) pode ser
    retomado. `forcar` ignora o backoff (reenvio manual do painel).
    Devolve a venda (dict) se reivindicou, senão None.
    """
    transacao = (transacao or "").strip()
    if not transacao:
        return None
    agora = datetime.now(timezone.utc)
    vencido = (agora - timedelta(minutes=10)).isoformat()
    with _banco() as conn:
        with _cursor(conn) as cur:
            condicao_tempo = "" if forcar else (
                f" AND (email_proxima_tentativa IS NULL"
                f" OR email_proxima_tentativa <= {_ph()})")
            params = [agora.isoformat(), transacao, vencido]
            if not forcar:
                params.append(agora.isoformat())
            cur.execute(
                f"UPDATE vendas SET email_enviado = 2,"
                f" email_tentativas = email_tentativas + 1,"
                f" email_ultima_tentativa = {_ph()}"
                f" WHERE transacao = {_ph()} AND revogado = 0"
                f" AND (email_enviado = 0"
                f" OR (email_enviado = 2"
                f" AND email_ultima_tentativa <= {_ph()}))"
                + condicao_tempo,
                tuple(params),
            )
            if cur.rowcount != 1:
                return None
            cur.execute(
                f"SELECT {_COLUNAS_VENDA} FROM vendas"
                f" WHERE transacao = {_ph()}", (transacao,))
            return _venda_para_dict(cur.fetchone())


# Backoff do reenvio automático (segundos): 1min, 5min, 15min, 1h, 6h, 24h.
_BACKOFF_EMAIL = (60, 300, 900, 3600, 21600, 86400)


def marcar_email_enviado(transacao):
    """Marca a venda como e-mail enviado (com o horário UTC do banco)."""
    transacao = (transacao or "").strip()
    if not transacao:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE vendas SET email_enviado = 1,"
                f" email_enviado_em = {_agora_sql()},"
                " email_proxima_tentativa = NULL"
                f" WHERE transacao = {_ph()}",
                (transacao,),
            )
            return cur.rowcount == 1


def marcar_email_pendente(transacao):
    """Volta para pendente e agenda a próxima tentativa (backoff C2)."""
    transacao = (transacao or "").strip()
    if not transacao:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT email_tentativas FROM vendas"
                f" WHERE transacao = {_ph()}", (transacao,))
            row = cur.fetchone()
            tentativas = int(row[0] or 0) if row else 0
            espera = _BACKOFF_EMAIL[min(tentativas, len(_BACKOFF_EMAIL) - 1)]
            proxima = (datetime.now(timezone.utc)
                       + timedelta(seconds=espera)).isoformat()
            cur.execute(
                f"UPDATE vendas SET email_enviado = 0,"
                f" email_enviado_em = NULL,"
                f" email_proxima_tentativa = {_ph()}"
                f" WHERE transacao = {_ph()}",
                (proxima, transacao),
            )
            return cur.rowcount == 1


def listar_envios_pendentes(somente_devidos=False):
    """Vendas pendentes de e-mail (não revogadas, com e-mail).

    Com `somente_devidos`, só as cuja próxima tentativa já venceu
    (fila do worker de reenvio automático).
    """
    agora = datetime.now(timezone.utc).isoformat()
    with _banco() as conn:
        with _cursor(conn) as cur:
            sql = (
                f"SELECT {_COLUNAS_VENDA} FROM vendas"
                " WHERE email_enviado = 0 AND revogado = 0 AND email <> ''")
            params = ()
            if somente_devidos:
                sql += (f" AND (email_proxima_tentativa IS NULL"
                        f" OR email_proxima_tentativa <= {_ph()})")
                params = (agora,)
            sql += " ORDER BY criado_em"
            cur.execute(sql, params)
            return [_venda_para_dict(row) for row in cur.fetchall()]


def estatisticas_codigos():
    """Números agregados dos códigos para o painel (nunca lista códigos).

    Tipo venda x VIP não existe como coluna: código ligado a uma linha
    em `vendas` é venda; usado sem venda é VIP/manual (aproximação
    rotulada no painel). Consumo = usado_em nos últimos 7/30 dias.
    """
    from datetime import datetime, timedelta, timezone

    agora = datetime.now(timezone.utc)
    stats = {
        "total": 0, "disponiveis": 0, "usados": 0, "reservados": 0,
        "gerados": 0, "usados_venda": 0, "usados_sem_venda": 0,
        "consumo_7d": 0, "consumo_30d": 0,
        "vendas_total": 0, "vendas_7d": 0, "emails_pendentes": 0,
        "vendas_pt": 0, "vendas_en": 0, "vendas_7d_pt": 0,
        "vendas_7d_en": 0, "emails_pendentes_pt": 0,
        "emails_pendentes_en": 0, "reservados_pt": 0,
        "reservados_en": 0,
    }
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT c.usado, c.usado_em, "
                "EXISTS (SELECT 1 FROM vendas v WHERE v.codigo = c.codigo) "
                "FROM codigos c"
            )
            for usado, usado_em, tem_venda in cur.fetchall():
                stats["total"] += 1
                if not usado:
                    stats["disponiveis"] += 1
                    continue
                stats["usados"] += 1
                if tem_venda:
                    stats["usados_venda"] += 1
                else:
                    stats["usados_sem_venda"] += 1
                if usado_em is None:
                    stats["reservados"] += 1
                    continue
                stats["gerados"] += 1
                quando = usado_em
                if isinstance(quando, str):
                    try:
                        quando = datetime.fromisoformat(
                            quando.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if quando.tzinfo is None:
                    quando = quando.replace(tzinfo=timezone.utc)
                if quando >= agora - timedelta(days=7):
                    stats["consumo_7d"] += 1
                if quando >= agora - timedelta(days=30):
                    stats["consumo_30d"] += 1
            cur.execute("SELECT v.criado_em, v.email_enviado, v.idioma,"
                        " c.usado_em FROM vendas v LEFT JOIN codigos c"
                        " ON c.codigo = v.codigo WHERE v.revogado = 0")
            for criado_em, email_enviado, idioma, usado_em in cur.fetchall():
                idioma = "en" if idioma == "en" else "pt"
                stats["vendas_total"] += 1
                stats[f"vendas_{idioma}"] += 1
                if usado_em is None:
                    stats[f"reservados_{idioma}"] += 1
                if email_enviado != 1:
                    stats["emails_pendentes"] += 1
                    stats[f"emails_pendentes_{idioma}"] += 1
                quando = criado_em
                if isinstance(quando, str):
                    try:
                        quando = datetime.fromisoformat(
                            quando.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if quando is None:
                    continue
                if quando.tzinfo is None:
                    quando = quando.replace(tzinfo=timezone.utc)
                if quando >= agora - timedelta(days=7):
                    stats["vendas_7d"] += 1
                    stats[f"vendas_7d_{idioma}"] += 1
    # Ritmo e projeção simples, só com dado real de consumo.
    stats["ritmo_semana"] = round(stats["consumo_30d"] / 30 * 7, 1)
    stats["semanas_restantes"] = (
        round(stats["disponiveis"] / stats["ritmo_semana"], 1)
        if stats["ritmo_semana"] > 0 else None
    )
    stats["alerta"] = stats["disponiveis"] < 100 or (
        stats["semanas_restantes"] is not None
        and stats["semanas_restantes"] < 4
    )
    return stats


# --- Bloco 3 (pós-venda, E-1 v2): leitura e registro da cadeia ---------

def listar_vendas_pos_venda():
    """Vendas + estado do código (usado/usado_em) para a varredura.

    Só leitura: a varredura decide os contatos devidos a partir
    destes dados reais (comprou, gerou ou não, idioma, revogado,
    opt-out). Nenhuma inferência além do que está gravado.
    """
    colunas_v = ", ".join(
        f"v.{c.strip()}" for c in _COLUNAS_VENDA.split(","))
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT {colunas_v}, c.usado, c.usado_em"
                " FROM vendas v LEFT JOIN codigos c"
                " ON c.codigo = v.codigo")
            linhas = cur.fetchall()
    chaves = [c.strip() for c in _COLUNAS_VENDA.split(",")] + [
        "usado", "usado_em"]
    return [dict(zip(chaves, row)) for row in linhas]


def registrar_contato_pos_venda(codigo, contato, enviado_em):
    """Registra o contato como enviado; False se já estava (dedupe).

    A PRIMARY KEY (codigo, contato) é a trava: duas varreduras
    sobrepostas não mandam o mesmo contato duas vezes.
    """
    try:
        with _banco() as conn:
            with _cursor(conn) as cur:
                cur.execute(
                    "INSERT INTO pos_venda_contatos"
                    " (codigo, contato, enviado_em) VALUES"
                    f" ({_ph()}, {_ph()}, {_ph()})",
                    (codigo, contato, enviado_em))
        return True
    except Exception:
        return False


def contatos_pos_venda(codigo):
    """Conjunto dos contatos já enviados para um código."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT contato FROM pos_venda_contatos"
                f" WHERE codigo = {_ph()}", (codigo,))
            return {row[0] for row in cur.fetchall()}


def contar_contatos_pos_venda_desde(iso_inicio):
    """Quantos contatos de relacionamento saíram desde um instante.

    É a leitura da trava de volume diário (o remetente é um Gmail
    pessoal: a reputação dele é a entregabilidade de tudo).
    """
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT COUNT(*) FROM pos_venda_contatos"
                f" WHERE enviado_em >= {_ph()}", (iso_inicio,))
            return int(cur.fetchone()[0])


def registrar_tentativa_pos_venda(codigo, contato, resultado, criado_em):
    """Lote PV-A: persiste uma tentativa não-enviada da cadeia."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "INSERT INTO pos_venda_tentativas"
                " (codigo, contato, resultado, criado_em) VALUES"
                f" ({_ph()}, {_ph()}, {_ph()}, {_ph()})",
                (codigo, contato, resultado, criado_em))


def tentativas_pos_venda(codigo):
    """Tentativas não-enviadas de um código (mais recentes primeiro)."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT contato, resultado, criado_em"
                " FROM pos_venda_tentativas"
                f" WHERE codigo = {_ph()} ORDER BY id DESC",
                (codigo,))
            return [{"contato": r[0], "resultado": r[1],
                     "criado_em": r[2]} for r in cur.fetchall()]


def definir_opt_out_relacionamento(codigo):
    """Marca o descadastro dos contatos de relacionamento da venda."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "UPDATE vendas SET opt_out_relacionamento = 1"
                f" WHERE codigo = {_ph()}", (codigo,))
            return cur.rowcount > 0


def registrar_evento_pos_venda(codigo, contato, destino, criado_em):
    """Registra um clique medido via redirect próprio (sem pixel)."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "INSERT INTO pos_venda_eventos"
                " (codigo, contato, destino, criado_em) VALUES"
                f" ({_ph()}, {_ph()}, {_ph()}, {_ph()})",
                (codigo, contato, destino, criado_em))


def estatisticas_pos_venda():
    """Contadores da cadeia para o painel: enviados e cliques."""
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT contato, COUNT(*) FROM pos_venda_contatos"
                " GROUP BY contato")
            enviados = {row[0]: int(row[1]) for row in cur.fetchall()}
            cur.execute(
                "SELECT contato, destino, COUNT(*)"
                " FROM pos_venda_eventos GROUP BY contato, destino")
            cliques = {f"{row[0]}:{row[1]}": int(row[2])
                       for row in cur.fetchall()}
            cur.execute(
                "SELECT COUNT(*) FROM vendas"
                " WHERE opt_out_relacionamento = 1")
            opt_outs = int(cur.fetchone()[0])
    return {"enviados": enviados, "cliques": cliques,
            "opt_outs": opt_outs}
