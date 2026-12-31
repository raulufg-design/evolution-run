"""Postgres real (A6 + correção B-2, 30/12/2026): a suíte SQLite
nunca tocava o dialeto de produção, onde a classe SQLite×Postgres
já quebrou em produção mais de uma vez.

Até a B-2, este arquivo NUNCA rodava em lugar nenhum: ele pula sem
TEST_DATABASE_URL e o ci.yml declarava o serviço postgres:16 sem
passar a variável a nenhum passo — o "1 skipped" de toda suíte
era ele, aqui e no CI. E tinha um segundo furo, que só apareceu
quando o teste finalmente rodou contra um Postgres de verdade: a
fixture derrubava as tabelas DEPOIS de o pool já ter rodado o DDL
de criação, e nada recriava — o primeiro INSERT morria com
UndefinedTable. A B-2 corrige os dois: o workflow passa a variável
(ao passo da suíte e a um passo dedicado que FALHA se este arquivo
pular) e a fixture reseta o banco ANTES de qualquer pool/DDL,
limpando também o cache de "schema garantido" da fundação.

Cobertura (os caminhos onde a classe morde):
- códigos/vendas: o fluxo completo original (A6);
- fundação: garantia de schema repetida (a cura "schema uma vez
  por processo"), as escritas com retentativa de deadlock e uma
  rajada concorrente de verdade;
- triagem: as DUAS regressões nomeadas dos defeitos de 30/12 —
  o ALTER cru que envenenava a transação e o hash de idempotência
  sem idioma que colidia PT×EN — e o expurgo em duas camadas.

Localmente, sem TEST_DATABASE_URL, o arquivo inteiro pula (o
comportamento local não muda). No CI a variável existe e pular é
falha: o passo dedicado confere o JUnit e exige skipped=0.

Inversão Postgres-padrão (30/12/2026, item 2): localmente o
arquivo NÃO pula mais — o conftest sobe um Postgres descartável
(pgserver) e define TEST_DATABASE_URL antes da coleta, então
este arquivo roda no local também. Ele só pula no modo convidado
(EVO_TESTES_SQLITE=1) ou sem o pgserver instalado. Os contratos
de escrita das demais rotas/lojas moram em
tests/test_postgres_contratos_escrita.py; o passo dedicado do CI
roda os dois arquivos e exige os dois executando.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

import codigos_store as cs
import fundacao_store as fs
import triagem_saude as ts

URL = os.environ.get("TEST_DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not URL, reason="TEST_DATABASE_URL não definida (Postgres padrão)")

_TABELAS = (
    "codigos", "vendas",
    "pos_venda_contatos", "pos_venda_eventos", "pos_venda_tentativas",
    "planos_gerados", "leads", "eventos_funil", "desfechos",
    "admin_acessos", "metas_admin", "admin_acoes", "anuncios_admin",
    "invariantes_violacoes", "pontes_uso", "admin_bloqueios",
    "triagens_saude", "triagens_expurgos",
)


@pytest.fixture()
def pg(banco_teste, monkeypatch):
    """Banco Postgres vazio e a certeza de estar no dialeto real.

    Depende da fixture comum (banco_teste) para rodar DEPOIS dela:
    é esta fixture quem define DATABASE_URL, por cima do SQLite
    descartável que a comum prepara. O reset é por conexão direta
    (fora do pool): derruba tudo primeiro, fecha o pool e limpa o
    cache de schema da fundação — assim a primeira operação de
    cada loja recria o próprio schema no banco vazio, como num
    deploy novo.
    """
    monkeypatch.setenv("DATABASE_URL", URL)
    # Guarda de dialeto: se um dia a ordem das fixtures mudar e o
    # Postgres não estiver ativo, o arquivo falha alto em vez de
    # "passar" contra o SQLite sem ninguém perceber.
    assert cs._usar_postgres(), "DATABASE_URL não ativou o Postgres"
    import psycopg

    with psycopg.connect(cs._preparar_conninfo(URL),
                         autocommit=True) as conn:
        versao = conn.execute("SELECT version()").fetchone()[0]
        assert versao.startswith("PostgreSQL"), versao
        lista = ", ".join(_TABELAS)
        conn.execute(f"DROP TABLE IF EXISTS {lista} CASCADE")
    cs._fechar_pool()
    fs._SCHEMA_GARANTIDO.clear()
    yield
    cs._fechar_pool()
    fs._SCHEMA_GARANTIDO.clear()


def _contar(tabela, onde="", params=()):
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM {tabela} {onde}", params)
            return cur.fetchone()[0]


def _respostas(detalhamentos=None):
    return ts.RespostasTriagem(
        consentimento_saude=True,
        versao_termo=ts.TERMO_TRIAGEM_VERSAO,
        parq={q: False for q in
              ("q1", "q2", "q3", "q4", "q5", "q6", "q7")},
        detalhamentos=detalhamentos or {},
    )


# ----------------------------------------------------------------------
# Códigos/vendas — o fluxo original (A6), agora alcançável.
# ----------------------------------------------------------------------

def test_postgres_fluxo_completo(pg):
    cs.inserir_codigos(["EVO-TEST-PG-1", "EVO-TEST-PG-2"])
    codigo = cs.reservar_codigo(
        "a@teste.com", "Maria Silva", "Planilha", "tx-pg-1")
    # Idempotência e UNIQUE no Postgres.
    assert cs.reservar_codigo(
        "a@teste.com", "Maria Silva", "Planilha", "tx-pg-1") == codigo
    assert cs.contar_disponiveis() == 1
    # Nome da ficha vincula; hash trava a exportação (C1/A5).
    assert cs.queimar(codigo, "Maria Clara Silva", "hash-ficha") is True
    assert cs.validar_exportacao(codigo, "Maria Silva", "hash-ficha")
    assert not cs.validar_exportacao(codigo, "Maria Silva", "outra-ficha")
    # Claim de e-mail + revogação (C2/A3).
    venda = cs.reivindicar_envio_email("tx-pg-1")
    assert venda and venda["email_tentativas"] == 1
    assert cs.reivindicar_envio_email("tx-pg-1") is None
    assert cs.marcar_email_pendente("tx-pg-1")
    assert cs.revogar_transacao("tx-pg-1")
    assert cs.validar(codigo) is None
    assert cs.saude_banco()
    # Fundação no mesmo banco.
    fs.salvar_plano_gerado({"nome": "Maria"}, {"semanas": []}, "funil-pg",
                           codigo_hash="abc", ficha_hash="hash-ficha")
    assert fs.admin_resumo()["planos_total"] == 1
    fs.registrar_acesso_admin("raul.ufg@gmail.com", True, "127.0.0.1")
    assert fs.admin_acessos(1)[0]["sucesso"] == 1


def test_postgres_dialeto_eh_o_de_producao(pg):
    # A rede só vale se o dialeto for o de produção: placeholder,
    # relógio do banco e tipo de id são os pontos onde SQLite e
    # Postgres divergem em silêncio.
    assert cs._usar_postgres()
    assert cs._ph() == "%s"
    assert "NOW()" in cs._agora_sql()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute("SELECT version()")
            assert cur.fetchone()[0].startswith("PostgreSQL")


# ----------------------------------------------------------------------
# Fundação — garantia de schema e escritas (a cura de 30/12 mora aqui).
# ----------------------------------------------------------------------

def test_postgres_fundacao_garantia_repetida_e_escritas(pg):
    # Boot em banco vazio cria tudo; a segunda garantia é cache
    # (não roda DDL); limpando o cache, a garantia roda o DDL de
    # novo SOBRE o schema existente — tudo IF NOT EXISTS e
    # _adicionar_coluna, nada pode quebrar.
    assert fs.garantir_schema_no_boot() is True
    assert fs.garantir_schema_no_boot() is True
    fs._SCHEMA_GARANTIDO.clear()
    with cs._banco() as conn:
        fs._garantir_schema(conn)

    pid = fs.salvar_plano_gerado(
        {"nome": "Maria"}, {"semanas": []}, "funil-pg-1",
        codigo_hash="h1", ficha_hash="f1")
    assert pid

    # Lead: sem consentimento nada grava (LGPD); com consentimento
    # grava; o mesmo funil reenviando ATUALIZA (dedupe), não duplica.
    assert fs.salvar_lead(
        "Maria", "maria@teste.com", "629999", "quiz",
        {}, {}, False, "texto", funil_id="funil-pg-1") is None
    assert _contar("leads") == 0
    lid = fs.salvar_lead(
        "Maria", "maria@teste.com", "629999", "quiz",
        {"p": 1}, {}, True, "texto", funil_id="funil-pg-1")
    assert lid
    fs.salvar_lead(
        "Maria Silva", "maria@teste.com", "629999", "quiz",
        {"p": 2}, {}, True, "texto", funil_id="funil-pg-1")
    assert _contar("leads") == 1
    assert fs.listar_leads()[0]["nome"] == "Maria Silva"

    assert fs.registrar_evento("funil-pg-1", "quiz_start") is True
    assert fs.registrar_evento("funil-pg-1", "quiz_fim") is True
    assert _contar("eventos_funil") == 2
    assert fs.evento_recente_identico(
        "funil-pg-1", "quiz_start", "", None, None) is True

    # Desfecho: a reentrega do webhook não duplica (UNIQUE +
    # ON CONFLICT DO NOTHING no dialeto real).
    assert fs.registrar_desfecho(
        "hotmart", "tx-pg-9", "compra", status="APPROVED",
        valor=97.0, moeda="BRL") is True
    assert fs.registrar_desfecho(
        "hotmart", "tx-pg-9", "compra", status="APPROVED",
        valor=97.0, moeda="BRL") is False
    assert _contar("desfechos") == 1

    resumo = fs.admin_resumo()
    assert resumo["planos_total"] == 1
    assert resumo["leads_total"] == 1
    assert resumo["compras"] == 1


def test_postgres_fundacao_escritas_concorrentes(pg):
    # Rajada concorrente de verdade nas escritas que o visitante
    # espera (lead) e nas que o servidor grava (evento, plano):
    # deadlock transitório é absorvido pela retentativa 40P01/
    # 40001 — o que não pode é exceção definitiva nem linha a
    # mais/a menos no fim. O aquecimento é serial de propósito,
    # como em produção (o lifespan garante o schema no boot, antes
    # de servir): a rajada mira as ESCRITAS; a criação do pool em
    # banco vazio sob rajada é outro caminho — ganhou trava e
    # teste próprio no micro-lote do pool (30/12/2026):
    # test_postgres_pool_criacao_concorrente_banco_vazio, abaixo.
    assert fs.garantir_schema_no_boot() is True

    def _uma_escrita(i):
        fs.salvar_lead(
            f"Corredor {i}", f"c{i}@teste.com", "629999", "quiz",
            {}, {}, True, "texto", funil_id=f"funil-conc-{i}")
        fs.registrar_evento(f"funil-conc-{i}", "quiz_start")
        fs.salvar_plano_gerado({"nome": f"Corredor {i}"},
                               {"semanas": []}, f"funil-conc-{i}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futuros = [pool.submit(_uma_escrita, i) for i in range(6)]
        for futuro in futuros:
            futuro.result()  # qualquer exceção definitiva falha aqui

    assert _contar("leads") == 6
    assert _contar("eventos_funil") == 6
    assert _contar("planos_gerados") == 6


# ----------------------------------------------------------------------
# Triagem — as regressões nomeadas dos dois defeitos de 30/12/2026.
# ----------------------------------------------------------------------

def test_postgres_triagem_garantia_repetida_nao_envenena(pg):
    """REGRESSÃO (defeito real de 30/12, prova ao vivo da C1).

    O _garantir_schema_triagem original fazia ALTER TABLE cru com
    try/except: no Postgres o ALTER que falha (coluna já existe)
    envenena a transação ("current transaction is aborted") e o
    INSERT do registro, na mesma transação, caía junto — a tabela
    nem nascia em produção e o registro se perdia em silêncio. No
    SQLite o mesmo código passava. Se alguém reintroduzir ALTER
    cru aqui, ESTE teste fica vermelho: é o caminho exato —
    garantia repetida (a coluna ciclo_fim já existe da primeira)
    seguida de INSERT, de novo e de novo.
    """
    r = _respostas()
    av = ts.avaliar(r)
    rid1 = ts.registrar_triagem("EVO-TEST-PG-1", r, av, "pt")
    rid2 = ts.registrar_triagem("EVO-TEST-PG-2", r, av, "pt")
    # Garantia explícita repetida dentro de UMA transação, como a
    # que cada registro abre — e um terceiro registro em seguida.
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            for _ in range(3):
                ts._garantir_schema_triagem(cur, conn)
    rid3 = ts.registrar_triagem("EVO-TEST-PG-3", r, av, "pt")
    assert _contar("triagens_saude") == 3
    for rid in (rid1, rid2, rid3):
        assert ts.buscar_triagem(rid) is not None


def test_postgres_triagem_pt_en_mesmo_codigo_nao_colide(pg):
    """REGRESSÃO (segundo defeito de 30/12, mesma prova ao vivo).

    Sem o idioma no hash de idempotência, a geração EN com
    respostas idênticas às do PT sob o MESMO código colidia no
    mesmo id e o ON CONFLICT DO NOTHING descartava a segunda como
    duplicata — o registro ficava "pt" sem conferir com o
    respondido no EN. Se o idioma sair do hash, este teste fica
    vermelho. A idempotência no MESMO idioma segue valendo:
    registrar de novo devolve o mesmo id e não duplica.
    """
    r = _respostas()
    av = ts.avaliar(r)
    rid_pt = ts.registrar_triagem("EVO-TEST-PG-4", r, av, "pt")
    rid_en = ts.registrar_triagem("EVO-TEST-PG-4", r, av, "en")
    assert rid_pt != rid_en
    assert ts.buscar_triagem(rid_pt)["idioma"] == "pt"
    assert ts.buscar_triagem(rid_en)["idioma"] == "en"
    assert ts.registrar_triagem("EVO-TEST-PG-4", r, av, "pt") == rid_pt
    assert _contar("triagens_saude") == 2


def test_postgres_triagem_expurgo_duas_camadas(pg):
    # O expurgo da C1 (retenção em duas camadas) também é SQL do
    # dialeto real: UPDATE do texto livre vencido, DELETE do
    # registro vencido e a trilha dos dois — com `agora` injetado,
    # sem esperar o calendário.
    r = _respostas(detalhamentos={"q6": "texto livre de teste"})
    av = ts.avaliar(r)
    rid = ts.registrar_triagem(
        "EVO-TEST-PG-5", r, av, "pt", ciclo_fim="2026-01-10")

    # Camada 1: ciclo + garantia (15) + margem (30) vencidos —
    # apaga SÓ o texto livre; o registro estruturado fica.
    res = ts.expurgar_triagens(
        agora=datetime(2026, 3, 1, tzinfo=timezone.utc))
    assert res == {"detalhamentos_apagados": 1,
                   "registros_apagados": 0}
    registro = ts.buscar_triagem(rid)
    assert registro is not None
    assert registro["respostas"]["detalhamentos"] == {}
    assert _contar("triagens_expurgos", "WHERE tipo = 'detalhamento'") == 1
    # Idempotente: rodar de novo não apaga nem registra nada.
    res = ts.expurgar_triagens(
        agora=datetime(2026, 3, 1, tzinfo=timezone.utc))
    assert res == {"detalhamentos_apagados": 0,
                   "registros_apagados": 0}

    # Registro novo, dentro do prazo: o expurgo não toca.
    rid_novo = ts.registrar_triagem(
        "EVO-TEST-PG-6", _respostas(), av, "pt", ciclo_fim="2027-06-01")
    res = ts.expurgar_triagens(
        agora=datetime(2026, 3, 2, tzinfo=timezone.utc))
    assert res == {"detalhamentos_apagados": 0,
                   "registros_apagados": 0}
    assert ts.buscar_triagem(rid_novo) is not None

    # Camada 2: 5 anos depois do registro, os dois saem inteiros,
    # cada um com sua trilha — sem guardar conteúdo nenhum.
    res = ts.expurgar_triagens(
        agora=datetime(2033, 1, 1, tzinfo=timezone.utc))
    assert res["registros_apagados"] == 2
    assert ts.buscar_triagem(rid) is None
    assert ts.buscar_triagem(rid_novo) is None
    assert _contar("triagens_expurgos", "WHERE tipo = 'registro'") == 2


# ----------------------------------------------------------------------
# Pool de códigos — a criação sob rajada em banco vazio (o achado
# vizinho da B-2, corrigido no micro-lote do pool de 30/12/2026).
# ----------------------------------------------------------------------

def test_postgres_pool_criacao_concorrente_banco_vazio(pg):
    """Micro-lote do pool (30/12/2026) — o achado vizinho da B-2.

    codigos_store._pool() não tinha trava: threads chegando juntas
    com o banco VAZIO criavam pools em paralelo e o CREATE TABLE
    IF NOT EXISTS simultâneo batia no índice único do pg_type
    (UniqueViolation: pg_type_typname_nsp_index) — o Postgres não
    torna esse comando imune a corrida entre sessões. Reproduzido
    em laboratório contra Postgres 16 descartável ANTES da
    correção: 15 de 16 threads morriam com o erro, em 5 de 5
    rodadas. Com a trava (checagem dupla em _pool), a rajada
    inteira recebe O MESMO pool, sem nenhum erro, e o schema nasce
    utilizável. Se a trava sair, este teste volta a ficar vermelho
    aqui — no dialeto real, onde a classe mora. A versão estrutural
    (sem banco) mora em tests/test_pool_codigos_trava_2026_12_30.py.
    """
    import psycopg

    def _derrubar():
        cs._fechar_pool()
        with psycopg.connect(cs._preparar_conninfo(URL),
                             autocommit=True) as conn:
            lista = ", ".join(_TABELAS)
            conn.execute(f"DROP TABLE IF EXISTS {lista} CASCADE")

    for _rodada in range(3):
        _derrubar()
        barreira = threading.Barrier(12)
        erros, pools = [], []

        def _chegar():
            try:
                barreira.wait(timeout=30)
                pools.append(cs._pool())
            except Exception as exc:  # noqa: BLE001
                erros.append(exc)

        threads = [threading.Thread(target=_chegar) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert erros == [], [
            f"{type(e).__name__}: {e}" for e in erros]
        assert pools and all(p is not None for p in pools)
        assert len({id(p) for p in pools}) == 1
        # O schema nasceu da criação serializada e responde.
        assert cs.contar_total() == 0
