"""Expurgo no prazo da triagem C1 (lote de publicação, 30/12/2026).

Retenção em duas camadas (decisão do Raul sobre a prévia revisada):
o texto livre do detalhamento apaga ao fim do ciclo + garantia de
15 dias + margem de 30 dias; o registro estruturado apaga aos
5 anos. Cada expurgo deixa trilha (registro, camada, quando) sem
guardar nada do conteúdo apagado. A prova é com datas simuladas
(o parâmetro `agora` de expurgar_triagens), nunca forçando
vencimento em produção.
"""

from datetime import datetime, timedelta, timezone

import codigos_store as cs
import triagem_saude as ts

AGORA = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
DETALHE = "Texto livre sensivel de teste, nao pode restar."


def _registrar(codigo, criado_em, ciclo_fim=""):
    r = ts.RespostasTriagem(
        consentimento_saude=True,
        versao_termo=ts.TERMO_TRIAGEM_VERSAO,
        parq={"q1": False, "q2": False, "q3": False, "q4": True,
              "q5": False, "q6": False, "q7": False},
        detalhamentos={"q4": DETALHE},
        ciencia_orientacao=True,
    )
    av = ts.avaliar(r)
    rid = ts.registrar_triagem(codigo, r, av, "pt", ciclo_fim=ciclo_fim)
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            ph = cs._ph()
            cur.execute(
                f"UPDATE triagens_saude SET criado_em = {ph}"
                f" WHERE id = {ph}",
                (criado_em, rid))
    return rid


def _trilha(rid):
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            ts._garantir_schema_triagem(cur, conn)
            cur.execute(
                "SELECT registro_id, tipo, executado_em "
                f"FROM triagens_expurgos WHERE registro_id = {cs._ph()}", (rid,))
            return cur.fetchall()


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def test_dentro_do_prazo_nao_apaga_nada():
    # Ciclo termina daqui a 30 dias: texto e registro intactos.
    rid = _registrar("EVO-TEST-EXP-1", _iso(AGORA - timedelta(days=10)),
                     ciclo_fim="2027-01-29")
    res = ts.expurgar_triagens(agora=AGORA)
    assert res == {"detalhamentos_apagados": 0, "registros_apagados": 0}
    reg = ts.buscar_triagem(rid)
    assert reg["respostas"]["detalhamentos"] == {"q4": DETALHE}
    assert _trilha(rid) == []


def test_texto_vencido_apaga_so_o_texto():
    # Ciclo acabou há 100 dias (> 45 de margem): o texto sai, a
    # estrutura (respostas/veredito/bandeiras) fica.
    rid = _registrar("EVO-TEST-EXP-2", _iso(AGORA - timedelta(days=200)),
                     ciclo_fim="2026-09-21")
    res = ts.expurgar_triagens(agora=AGORA)
    assert res["detalhamentos_apagados"] == 1
    assert res["registros_apagados"] == 0
    reg = ts.buscar_triagem(rid)
    assert reg is not None
    assert reg["respostas"]["detalhamentos"] == {}
    assert reg["respostas"]["parq"]["q4"] is True
    assert reg["estado"] == "LIBERADO_COM_CIENCIA"
    trilha = _trilha(rid)
    assert len(trilha) == 1 and trilha[0][1] == "detalhamento"
    # A trilha não guarda NADA do conteúdo apagado.
    assert DETALHE not in str(trilha)


def test_sem_data_do_ciclo_usa_o_teto_de_24_semanas():
    # Sem ciclo_fim: vence em criado + 168 + 45 = 213 dias.
    rid_cedo = _registrar("EVO-TEST-EXP-3A",
                          _iso(AGORA - timedelta(days=200)))
    rid_vencido = _registrar("EVO-TEST-EXP-3B",
                             _iso(AGORA - timedelta(days=220)))
    res = ts.expurgar_triagens(agora=AGORA)
    assert res["detalhamentos_apagados"] == 1
    assert ts.buscar_triagem(rid_cedo)["respostas"]["detalhamentos"]
    assert ts.buscar_triagem(rid_vencido)["respostas"]["detalhamentos"] == {}


def test_registro_apaga_aos_cinco_anos():
    rid = _registrar("EVO-TEST-EXP-4",
                     _iso(AGORA - timedelta(days=5 * 365 + 1)),
                     ciclo_fim="2021-06-01")
    res = ts.expurgar_triagens(agora=AGORA)
    assert res["registros_apagados"] == 1
    assert ts.buscar_triagem(rid) is None
    trilha = _trilha(rid)
    assert [t[1] for t in trilha] == ["registro"]


def test_expurgo_e_idempotente():
    rid = _registrar("EVO-TEST-EXP-5", _iso(AGORA - timedelta(days=200)),
                     ciclo_fim="2026-09-21")
    primeiro = ts.expurgar_triagens(agora=AGORA)
    assert primeiro["detalhamentos_apagados"] == 1
    segundo = ts.expurgar_triagens(agora=AGORA + timedelta(days=30))
    assert segundo == {"detalhamentos_apagados": 0, "registros_apagados": 0}
    assert len(_trilha(rid)) == 1  # nenhuma trilha duplicada
