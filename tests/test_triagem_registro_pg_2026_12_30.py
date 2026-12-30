"""Trava do defeito de registro em Postgres (prova ao vivo, 30/12).

O _garantir_schema_triagem original fazia ALTER TABLE cru com
try/except em volta. No Postgres, o ALTER que falha (coluna já
existe) envenena a transação ("current transaction is aborted") e
o INSERT do registro, na mesma transação, caía junto — como a
porta de geração é best-effort, o registro da triagem se perdia
EM SILÊNCIO e a tabela nem chegava a existir em produção. No
SQLite o mesmo código passava (o erro não envenena a transação),
por isso a suíte local estava verde e só a prova ao vivo, com a
conferência no Supabase, pegou. A correção usa o
_adicionar_coluna da casa (G-3), que no Postgres resolve no
próprio comando (ADD COLUMN IF NOT EXISTS).
"""

import inspect

import codigos_store as cs
import triagem_saude as ts


def _respostas():
    return ts.RespostasTriagem(
        consentimento_saude=True,
        versao_termo=ts.TERMO_TRIAGEM_VERSAO,
        parq={q: False for q in
              ("q1", "q2", "q3", "q4", "q5", "q6", "q7")},
    )


def test_garantia_repetida_e_registros_seguem():
    # A garantia roda a cada registro: da segunda vez em diante a
    # coluna ciclo_fim JÁ existe — é exatamente o caminho que
    # envenenava a transação no Postgres.
    r = _respostas()
    av = ts.avaliar(r)
    rid1 = ts.registrar_triagem("EVO-TEST-PG-1", r, av, "pt")
    rid2 = ts.registrar_triagem("EVO-TEST-PG-2", r, av, "pt")
    assert ts.buscar_triagem(rid1) is not None
    assert ts.buscar_triagem(rid2) is not None
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            for _ in range(3):
                ts._garantir_schema_triagem(cur, conn)
            cur.execute("SELECT COUNT(*) FROM triagens_saude")
            assert cur.fetchone()[0] == 2


def test_garantia_delega_ao_adicionar_coluna_da_casa():
    fonte = inspect.getsource(ts._garantir_schema_triagem)
    assert "_adicionar_coluna" in fonte
    # Nenhum ALTER cru pode voltar aqui: é ele que envenena a
    # transação do Postgres quando a coluna já existe.
    assert "ALTER TABLE" not in fonte
