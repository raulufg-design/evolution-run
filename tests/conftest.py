"""Configuração comum da suíte de testes do evolution-run.

- Coloca a raiz do projeto no sys.path para que `import main`,
  `import codigos_store` e `import gerar_codigos` funcionem com
  `python -m pytest tests/ -v` rodado a partir da raiz do repo.
- Garante que os testes NUNCA toquem no Postgres de produção nem no
  codes.db do repositório: DATABASE_URL é removida do ambiente e
  cada teste roda contra um banco descartável (ver o modo abaixo).
- Usa apenas códigos de teste inventados (EVO-TEST-*); nenhum código
  real, seed real ou código VIP real aparece aqui.
- Item 4 (19/12/2026): o banco descartável de apoio (o que as
  fixtures de escopo de módulo enxergam antes do patch por teste) é
  ISOLADO POR PROCESSO — um diretório temporário novo por execução
  do pytest. O caminho fixo antigo (/tmp/evo-tests-codes.db)
  persistia entre corridas e o código EVO-TEST-F2L2-ED ficava
  marcado como usado, quebrando o setup do módulo editorial em
  toda corrida seguinte (incidente corrigido à mão 4+ vezes).
  Isolado por processo, nenhuma corrida herda estado de outra e
  duas suítes simultâneas não dividem o mesmo arquivo.
- Item 4 (19/12/2026): a sessão materializa os ativos que só
  existem como .b64 versionado (og-en.jpg e
  runners-guide-en-parity.pdf) usando o MESMO helper do app
  (main._garantir_arquivo_b64) — num clone limpo a suíte se
  autoabastece, sem passo manual e sem versionar binário novo.

POSTGRES COMO PADRÃO (inversão SQLite×Postgres, 30/12/2026 —
item 2 dos itens seguros; desenho da Frente 3 do estudo de
confronto, com as emendas 1 e 2):

Até aqui a suíte local rodava em SQLite e a rede de Postgres só
existia no push (o arquivo test_postgres_ci.py, via
TEST_DATABASE_URL do CI) — a classe SQLite×Postgres mordeu em
produção mais de uma vez antes de qualquer teste local enxergar
(dois defeitos no dia da triagem C1). A lógica inverteu:

- PADRÃO (local e CI): Postgres real descartável. Sem
  TEST_DATABASE_URL no ambiente, o conftest sobe um servidor
  descartável pelo `pgserver` (fixado no requirements-dev.txt —
  emenda 1: a ferramenta é dependência declarada, não ambiente
  presumido) e aponta TEST_DATABASE_URL pra ele. No CI a variável
  já vem do serviço postgres:16 e nada sobe aqui.
- O isolamento entre testes é RESET (TRUNCATE de todas as tabelas
  a cada teste), NÃO transação com rollback — emenda 2: as lojas
  comitam pelas próprias conexões do pool, e uma transação
  externa do teste não enxerga nem desfaz esses commits.
- SQLite vira o CONVIDADO: só roda nos testes marcados com
  @pytest.mark.sqlite — os que validam a própria camada de
  dialeto ou o arquivo SQLite em si (alvo: menos de 20). Nenhum
  teste de rota de escrita roda em SQLite. Pra rodar a suíte
  inteira no modo antigo (convidado global), EVO_TESTES_SQLITE=1.

Comando único (o mesmo na VM e no CI):
    python -m pytest tests/ -q
"""

import atexit
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Antes de qualquer import de codigos_store: sem Postgres e com um
# caminho descartável (a fixture por teste substitui pelo tmp_path).
os.environ.pop("DATABASE_URL", None)
_DIR_BANCO_APOIO = Path(tempfile.mkdtemp(prefix="evo-tests-codes-"))
os.environ["CODIGOS_DB_PATH"] = str(_DIR_BANCO_APOIO / "codes.db")
# M6a — a API se recusa a subir sem DATABASE_URL, salvo com
# PERMITIR_SQLITE=1: os testes usam SQLite e definem a variável aqui.
os.environ.setdefault("PERMITIR_SQLITE", "1")


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "sqlite: roda no SQLite convidado (camada de dialeto ou o "
        "arquivo em si), fora do Postgres padrão",
    )


# ----------------------------------------------------------------------
# Postgres descartável como padrão (inversão de 30/12/2026)
# ----------------------------------------------------------------------

# Convidado global forçado: a suíte inteira no comportamento antigo.
_SQLITE_FORCADO = bool(os.environ.get("EVO_TESTES_SQLITE"))

_PG_SERVER = None
_PG_DIRETORIO = None
_PG_BASE = None


def _subir_pg_descartavel():
    """Sobe o Postgres descartável da sessão via pgserver.

    Devolve o objeto do servidor, ou None quando o pgserver não
    está instalado/falha — nesse caso a suíte degrada pro SQLite
    convidado COM AVISO (máquina de desenvolvimento sem as
    dependências não fica sem suíte; o CI, que instala o
    requirements-dev.txt, nunca cai aqui).
    """
    global _PG_SERVER, _PG_DIRETORIO, _PG_BASE
    # O XDG_RUNTIME_DIR precisa existir ANTES do import do
    # pgserver: ele resolve o diretório via platformdirs na
    # importação (atributo de classe) e só aceita um XDG sob
    # pais que nenhum outro usuário pode substituir, com modo
    # 0700 — sob o /home compartilhado desta VM (grupo com
    # escrita), a checagem reprova e a queda pro TMPDIR morre
    # com PermissionError. Por isso a base do descartável nasce
    # no temporário do SISTEMA (/tmp, sticky), nunca sob o
    # TMPDIR da suíte: é banco descartável de processo, não
    # artefato — morre com a execução. O runtime fica IRMÃO do
    # pgdata (dentro dele o initdb recusaria: diretório não
    # vazio).
    base = Path(tempfile.mkdtemp(prefix="evo-pg-", dir="/tmp"))
    _PG_BASE = str(base)
    _PG_DIRETORIO = str(base / "data")
    if not os.environ.get("XDG_RUNTIME_DIR"):
        runtime = base / "runtime"
        runtime.mkdir(mode=0o700)
        os.environ["XDG_RUNTIME_DIR"] = str(runtime)
    try:
        import pgserver
    except ImportError:
        print(
            "AVISO (conftest): pgserver não instalado — suíte no "
            "SQLite convidado. Instale com: pip install -r "
            "requirements-dev.txt",
            file=sys.stderr,
        )
        return None
    try:
        _PG_SERVER = pgserver.get_server(_PG_DIRETORIO)
    except Exception as exc:  # noqa: BLE001
        print(
            f"AVISO (conftest): pgserver não subiu ({exc!r}) — "
            "suíte no SQLite convidado.",
            file=sys.stderr,
        )
        _PG_SERVER = None
        return None

    def _encerrar():
        try:
            _PG_SERVER.cleanup()
        except Exception:  # noqa: BLE001
            pass
        # O cleanup do pgserver para o servidor mas NÃO apaga o
        # diretório de dados (~40 MB por execução): sem esta
        # remoção, execuções repetidas enchem o /tmp até o initdb
        # passar a falhar — provado no lote da inversão, quando a
        # suíte degradou pro convidado em silêncio por disco.
        if _PG_BASE:
            import shutil

            shutil.rmtree(_PG_BASE, ignore_errors=True)

    atexit.register(_encerrar)
    return _PG_SERVER


# O bootstrap roda na importação do conftest — antes da coleta dos
# módulos de teste — pra que TEST_DATABASE_URL já exista quando
# tests/test_postgres_ci.py avaliar o skipif do módulo (ele pula
# sem a variável; com o padrão novo, ela existe também no local).
if not _SQLITE_FORCADO and not os.environ.get("TEST_DATABASE_URL"):
    if _subir_pg_descartavel() is not None:
        os.environ["TEST_DATABASE_URL"] = _PG_SERVER.get_uri()


def _pg_padrao_ativo():
    """Postgres é o padrão desta execução? (CI ou descartável.)"""
    return not _SQLITE_FORCADO and bool(
        os.environ.get("TEST_DATABASE_URL"))


_ULTIMO_MODO = None
_CONN_RESET = None


def _resetar_postgres():
    """Isolamento por RESET: TRUNCATE de todas as tabelas públicas.

    Uma conexão direta persistente (fora do pool das lojas); a
    lista de tabelas é relida a cada reset — tabela nova de lote
    futuro entra no isolamento sem ninguém lembrar de cadastrá-la.
    """
    global _CONN_RESET
    import psycopg

    import codigos_store

    url = os.environ["TEST_DATABASE_URL"]
    if _CONN_RESET is None or _CONN_RESET.closed:
        _CONN_RESET = psycopg.connect(
            codigos_store._preparar_conninfo(url), autocommit=True)
    try:
        linhas = _CONN_RESET.execute(
            "SELECT tablename FROM pg_tables "
            "WHERE schemaname = 'public'").fetchall()
    except Exception:  # noqa: BLE001 — conexão morreu; reconecta 1x
        _CONN_RESET = psycopg.connect(
            codigos_store._preparar_conninfo(url), autocommit=True)
        linhas = _CONN_RESET.execute(
            "SELECT tablename FROM pg_tables "
            "WHERE schemaname = 'public'").fetchall()
    if linhas:
        lista = ", ".join(f'"{linha[0]}"' for linha in linhas)
        _CONN_RESET.execute(
            f"TRUNCATE TABLE {lista} RESTART IDENTITY CASCADE")


def _trocar_modo(modo):
    """Ao alternar SQLite×Postgres entre testes, o pool aberto e o
    cache de schema da fundação são do OUTRO banco: fecha/limpa."""
    global _ULTIMO_MODO
    if _ULTIMO_MODO is not None and _ULTIMO_MODO != modo:
        import codigos_store
        import fundacao_store

        codigos_store._fechar_pool()
        fundacao_store._SCHEMA_GARANTIDO.clear()
    _ULTIMO_MODO = modo


@pytest.fixture(autouse=True)
def banco_teste(tmp_path, monkeypatch, request):
    """Isola o banco de cada teste, no dialeto padrão da execução.

    Postgres (padrão): DATABASE_URL aponta pro banco real
    (descartável local ou o serviço do CI) e o reset é o TRUNCATE
    de todas as tabelas. SQLite (convidado, @pytest.mark.sqlite ou
    EVO_TESTES_SQLITE=1): um arquivo vazio e isolado em tmp_path,
    como sempre foi.
    """
    import codigos_store

    if _pg_padrao_ativo() and not request.node.get_closest_marker(
            "sqlite"):
        _trocar_modo("pg")
        monkeypatch.setenv(
            "DATABASE_URL", os.environ["TEST_DATABASE_URL"])
        _resetar_postgres()
    else:
        _trocar_modo("sqlite")
        monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setattr(
            codigos_store, "DB_PATH", str(tmp_path / "codes.db")
        )
    # Rate limiting é por IP em memória e compartilhado entre testes:
    # zera o registro para nenhum teste herdar o limite de outro.
    import main

    main._limpar_limites_taxa()
    yield tmp_path


@pytest.fixture()
def pg(banco_teste, monkeypatch):
    """Banco Postgres vazio e a certeza de estar no dialeto real.

    Fixture dos testes de contrato contra o banco real (o arquivo
    test_postgres_ci.py define a dele, com a MESMA semântica; esta
    é a versão compartilhada). O reset aqui é mais fundo que o do
    banco_teste: derruba as tabelas (não só as linhas) e limpa o
    cache de schema — a primeira operação de cada loja recria o
    próprio schema no banco vazio, como num deploy novo.
    """
    import codigos_store as cs
    import fundacao_store as fs

    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    assert url, "TEST_DATABASE_URL não definida (Postgres padrão)"
    monkeypatch.setenv("DATABASE_URL", url)
    assert cs._usar_postgres(), "DATABASE_URL não ativou o Postgres"
    import psycopg

    with psycopg.connect(cs._preparar_conninfo(url),
                         autocommit=True) as conn:
        versao = conn.execute("SELECT version()").fetchone()[0]
        assert versao.startswith("PostgreSQL"), versao
        linhas = conn.execute(
            "SELECT tablename FROM pg_tables "
            "WHERE schemaname = 'public'").fetchall()
        if linhas:
            lista = ", ".join(f'"{linha[0]}"' for linha in linhas)
            conn.execute(f"DROP TABLE IF EXISTS {lista} CASCADE")
    cs._fechar_pool()
    fs._SCHEMA_GARANTIDO.clear()
    yield
    cs._fechar_pool()
    fs._SCHEMA_GARANTIDO.clear()


@pytest.fixture(scope="session", autouse=True)
def _materializar_ativos_b64():
    """Item 4: materializa og-en.jpg e runners-guide-en-parity.pdf
    dos .b64 versionados, como o app faz na primeira chamada
    (main._garantir_arquivo_b64 confere o disco contra o .b64 e
    redecodifica se divergir). Sem isto, num clone limpo dois
    testes que leem o arquivo do disco falham até alguém abrir a
    rota correspondente no app."""
    import main

    for nome in ("og-en.jpg", "runners-guide-en-parity.pdf"):
        main._garantir_arquivo_b64(nome)
    yield


@pytest.fixture(autouse=True)
def _limpar_replay_webhook():
    try:
        import main as _main
        _main._REPLAY_WEBHOOK.clear()
    except Exception:
        pass
    yield
