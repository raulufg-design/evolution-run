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
    email_enviado_em TEXT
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
    email_enviado_em TIMESTAMPTZ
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


def _colunas_vendas(conn):
    """Nomes das colunas atuais da tabela vendas, no dialeto em uso."""
    if _usar_postgres():
        with _cursor(conn) as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'vendas'"
            )
            return {row[0] for row in cur.fetchall()}
    with _cursor(conn) as cur:
        cur.execute("PRAGMA table_info(vendas)")
        return {row[1] for row in cur.fetchall()}


def _migrar_colunas_envio(conn):
    """Adiciona as colunas de entrega de e-mail a um banco antigo.

    Bancos criados antes da Fase 3 têm a tabela `vendas` sem
    email_enviado/email_enviado_em. A migração só adiciona o que falta
    (ALTER TABLE ... ADD COLUMN com DEFAULT, seguro com linhas
    existentes) e é idempotente: roda a cada conexão no SQLite e uma
    vez por processo no pool do Postgres.
    """
    colunas = _colunas_vendas(conn)
    faltando = []
    if "email_enviado" not in colunas:
        faltando.append("email_enviado INTEGER NOT NULL DEFAULT 0")
    if "email_enviado_em" not in colunas:
        tipo = "TIMESTAMPTZ" if _usar_postgres() else "TEXT"
        faltando.append(f"email_enviado_em {tipo}")
    if not faltando:
        return
    with _cursor(conn) as cur:
        for definicao in faltando:
            cur.execute(f"ALTER TABLE vendas ADD COLUMN {definicao}")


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
    _migrar_colunas_envio(conn)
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


def _pool():
    """Pool do Postgres, ou None quando não há Postgres ou não há
    psycopg_pool instalado (nesse caso _banco() usa _conectar())."""
    global _POOL, _POOL_URL, _POOL_AVISO_DADO
    url = _database_url()
    if not url:
        return None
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
    pool = ConnectionPool(_preparar_conninfo(url), min_size=1, max_size=5)
    with pool.connection() as conn:
        with _cursor(conn) as cur:
            cur.execute(_SCHEMA)
            cur.execute(_SCHEMA_VENDAS_POSTGRES)
        _migrar_colunas_envio(conn)
        conn.commit()
    _POOL = pool
    _POOL_URL = url
    return _POOL


def _fechar_pool():
    """Fecha o pool (usado em testes e no desligamento)."""
    global _POOL, _POOL_URL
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
    """Nome do atleta normalizado para vincular a regeneração (M1):
    sem espaços nas pontas e em maiúsculas."""
    return (atleta or "").strip().upper()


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


def validar(codigo, atleta=None):
    """Devolve o código limpo se ele existe e ainda pode gerar o PDF.

    Aceita o código se ainda não foi usado, ou se foi reservado por uma
    venda mas ainda não gerou o PDF (usado_em NULL: a reserva NÃO é o
    primeiro uso — o código vale até a primeira geração, sem prazo a
    partir da compra), ou se foi usado há menos de 30 minutos (janela
    de regeneração: o aluno pode gerar o PDF de novo sem gastar outro
    código). A comparação é feita no SQL de cada dialeto; usado_em é
    gravado em UTC nos dois bancos.

    Quando `atleta` é informado e o código já foi usado, a regeneração
    só vale para o mesmo atleta (M1): outro nome devolve None.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return None
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT usado, atleta FROM codigos WHERE codigo = {_ph()} "
                f"AND (usado = 0 OR usado_em IS NULL OR {_dentro_janela_sql()})",
                (codigo,),
            )
            row = cur.fetchone()
    if row is None:
        return None
    if row[0] == 1 and atleta is not None:
        if _normalizar_atleta(row[1]) != _normalizar_atleta(atleta):
            return None
    return codigo


def validar_exportacao(codigo, atleta):
    """True só se o código JÁ gerou a planilha para este atleta.

    Downloads da adaptação do ciclo (calendário/Garmin/COROS) e o
    check-in de reteste ficam atrás do código de acesso, mas NÃO
    queimam código novo e NÃO têm a janela de 30 minutos da
    regeneração do PDF: quem comprou e gerou pode baixar quando
    quiser, com o mesmo código e o mesmo nome. Código ainda não
    gerado (usado=0 ou reservado com usado_em NULL) NÃO libera
    download — senão o ciclo completo sairia sem consumir o código
    e ele poderia ser repassado. Outro nome também não libera.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo or not (atleta or "").strip():
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT atleta FROM codigos WHERE codigo = {_ph()} "
                "AND usado = 1 AND usado_em IS NOT NULL",
                (codigo,),
            )
            row = cur.fetchone()
    if row is None:
        return False
    return _normalizar_atleta(row[0]) == _normalizar_atleta(atleta)


def queimar(codigo, atleta):
    """Marca o código como usado de forma atômica.

    O UPDATE só afeta a linha se ela ainda estiver como não usada, então
    dois pedidos simultâneos com o mesmo código só conseguem queimar um:
    o primeiro recebe True, o segundo recebe False.

    Código reservado por uma venda (usado=1, usado_em NULL): a primeira
    geração carimba usado_em com a hora atual — é a PRIMEIRA geração que
    abre a janela de 30 minutos, não a compra. Só o atleta da reserva
    gera (M1).

    Janela de regeneração (30 min): se o código já foi gerado há menos
    de 30 minutos, devolve True SEM alterar usado_em — a janela NÃO se
    estende a cada regeneração — mas só para o MESMO atleta (M1): o
    nome normalizado precisa ser igual ao gravado na queima original.
    Se já foi gerado há mais de 30 minutos, ou por outro atleta,
    devolve False.

    O nome gravado é normalizado (maiúsculas, sem espaços nas pontas).
    Devolve True se este pedido marcou o código, ou se o código já
    estava usado dentro da janela pelo mesmo atleta; False caso contrário.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return False
    atleta_norm = _normalizar_atleta(atleta)
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE codigos SET usado = 1, usado_em = {_agora_sql()},"
                f" atleta = {_ph()} WHERE codigo = {_ph()} AND usado = 0",
                (atleta_norm, codigo),
            )
            if cur.rowcount == 1:
                return True
            # Primeira geração de um código reservado por uma venda
            # (usado=1, usado_em NULL): carimba a hora da geração —
            # a janela de 30 min corre a partir daqui, não da compra.
            # Só o atleta da reserva gera; o UPDATE é atômico.
            cur.execute(
                f"UPDATE codigos SET usado_em = {_agora_sql()}"
                f" WHERE codigo = {_ph()} AND usado = 1"
                f" AND usado_em IS NULL AND atleta = {_ph()}",
                (codigo, atleta_norm),
            )
            if cur.rowcount == 1:
                return True
            # Já usado: só vale se ainda estiver dentro da janela de
            # 30 min E for o mesmo atleta (a comparação é em Python
            # para valer também para nomes gravados antes da
            # normalização, com caixa mista).
            cur.execute(
                f"SELECT atleta FROM codigos WHERE codigo = {_ph()} "
                f"AND usado = 1 AND {_dentro_janela_sql()}",
                (codigo,),
            )
            row = cur.fetchone()
            if row is None:
                return False
            return _normalizar_atleta(row[0]) == atleta_norm


def reservar_codigo(email, nome, produto, transacao):
    """Reserva um código ainda não usado para uma venda e registra em `vendas`.

    Atômico: o UPDATE escolhe e marca um código disponível numa única
    instrução (RETURNING) e a inserção em `vendas` acontece na mesma
    transação — dois webhooks concorrentes nunca levam o mesmo código.
    Se a mesma transação já tiver uma reserva, devolve o código já
    reservado (idempotência contra reentrega do webhook).
    Transação vazia NÃO reserva nada (M2): sem ID de transação não há
    como detectar reentrega, e cada reentrega drenaria um código novo.
    Devolve o código reservado, ou None se não houver código disponível
    (ou se a transação estiver vazia).
    O código devolvido aqui é interno: nunca vá para a resposta do webhook.

    A reserva marca usado=1 (o código sai do estoque) mas NÃO carimba
    usado_em: usado_em NULL significa "reservado, nunca gerado". É a
    primeira geração (queimar) que carimba usado_em e abre a janela de
    30 minutos — o comprador NÃO tem prazo de 30 minutos a partir da
    compra para gerar a planilha.
    """
    email = (email or "").strip()
    nome = (nome or "").strip()
    produto = (produto or "").strip()
    transacao = (transacao or "").strip()
    if not transacao:
        return None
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
                f"UPDATE codigos SET usado = 1,"
                f" atleta = {_ph()} WHERE codigo = (SELECT codigo FROM codigos"
                f" WHERE usado = 0 ORDER BY codigo LIMIT 1) RETURNING codigo",
                (_normalizar_atleta(nome),),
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


# --- Entrega do código por e-mail (Fase 3) -----------------------------------

_COLUNAS_VENDA = (
    "id, email, nome, codigo, produto, transacao, criado_em,"
    " email_enviado, email_enviado_em"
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


def marcar_email_enviado(transacao):
    """Marca a venda como e-mail enviado (com o horário UTC do banco)."""
    transacao = (transacao or "").strip()
    if not transacao:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE vendas SET email_enviado = 1,"
                f" email_enviado_em = {_agora_sql()}"
                f" WHERE transacao = {_ph()}",
                (transacao,),
            )
            return cur.rowcount == 1


def marcar_email_pendente(transacao):
    """Marca a venda como envio pendente (para envio manual/reenvio)."""
    transacao = (transacao or "").strip()
    if not transacao:
        return False
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"UPDATE vendas SET email_enviado = 0,"
                f" email_enviado_em = NULL WHERE transacao = {_ph()}",
                (transacao,),
            )
            return cur.rowcount == 1


def listar_envios_pendentes():
    """Vendas com e-mail do comprador e envio ainda pendente.

    É a fila de reenvio manual: quem tem e-mail vazio não entra, porque
    não há para onde enviar (nesse caso o código precisa ser entregue
    por outro canal, ex.: WhatsApp).
    """
    with _banco() as conn:
        with _cursor(conn) as cur:
            cur.execute(
                f"SELECT {_COLUNAS_VENDA} FROM vendas"
                " WHERE email_enviado = 0 AND email <> ''"
                " ORDER BY criado_em"
            )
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
            cur.execute("SELECT criado_em, email_enviado FROM vendas")
            for criado_em, email_enviado in cur.fetchall():
                stats["vendas_total"] += 1
                if not email_enviado:
                    stats["emails_pendentes"] += 1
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
