"""Variação randômica controlada de estímulos (pedido do Raul, 11/12).

Dois alunos com a MESMA ficha não podem receber planilhas gêmeas:
o formato dos estímulos sai de um banco de equivalentes por
objetivo/fase, escolhido por semente registrada por plano. A carga
(volume semanal, volumes por dia, zonas, tetos) não muda com a
semente — só o formato.
"""
import random
from types import SimpleNamespace

from main import (
    _banco_estimulos,
    _calcular_zonas_pace,
    escolher_estimulos_qualidade,
    montar_tabela_semana,
    planejar_semanas,
)

PERFIS = {
    "iniciante": SimpleNamespace(
        distancia="5 km", experiencia="Iniciante", volume_semanal=15,
        dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado",
        tempo_atual="32:00", tempo_alvo="28:00", data_prova="2027-03-07",
        dor_atual=False, semanas=13,
    ),
    "meia": SimpleNamespace(
        distancia="21 km", experiencia="Intermediário", volume_semanal=35,
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"], dia_longo="Domingo",
        tempo_atual="1:52:00", tempo_alvo="1:45:00", data_prova="2027-04-11",
        dor_atual=False, semanas=18,
    ),
    "maratona": SimpleNamespace(
        distancia="42 km", experiencia="Avançado", volume_semanal=65,
        dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"],
        dia_longo="Domingo", tempo_atual="3:08:00", tempo_alvo="2:58:00",
        data_prova="2027-04-25", dor_atual=False, semanas=20,
    ),
}


def _plano(ficha, semente):
    zonas = _calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
    planejadas = planejar_semanas(
        ficha.volume_semanal, ficha.semanas, ficha.distancia, ficha.experiencia)
    rng = random.Random(semente)
    return [(info, *montar_tabela_semana(info, ficha, zonas, rng=rng))
            for info in planejadas]


def _assinatura(plano):
    return tuple(
        (tr["Dia"], tr["Treino"], tr["Estrutura"])
        for _, tabela, _ in plano for tr in tabela
    )


def _volumes(plano):
    return tuple(
        (info["semana"], info["fase"], volume,
         tuple((tr["Dia"], tr["Treino"]) for tr in tabela))
        for info, tabela, volume in plano
    )


def test_mesmo_perfil_sementes_diferentes_planos_diferentes():
    for ficha in PERFIS.values():
        assinaturas = {_assinatura(_plano(ficha, f"SEMENTE-{i}")) for i in range(8)}
        # 8 gerações do mesmo perfil: nenhuma gêmea da outra.
        assert len(assinaturas) == 8


def test_variacao_nao_muda_carga():
    for ficha in PERFIS.values():
        referencia = _volumes(_plano(ficha, "SEMENTE-0"))
        for i in range(1, 8):
            # Volume semanal, fase e volume de cada dia idênticos:
            # muda o formato do estímulo, não a carga.
            assert _volumes(_plano(ficha, f"SEMENTE-{i}")) == referencia


def test_mesma_semente_reproduz_o_plano():
    for ficha in PERFIS.values():
        assert _assinatura(_plano(ficha, "ABC123")) == _assinatura(_plano(ficha, "ABC123"))


def test_secundario_nunca_repete_primario_com_rng():
    for i in range(200):
        rng = random.Random(i)
        for fase in ("Base Aeróbica", "Fase Específica", "Polimento (Tapering)"):
            for dist in ("5 km", "21 km", "42 km"):
                p, s = escolher_estimulos_qualidade(
                    3, fase, dist, "Intermediário",
                    "05:00", "05:00", "05:00", "05:00", "05:00", rng=rng)
                assert p["desc_parte"] != s["desc_parte"]


def test_banco_equivalentes_mesma_faixa_de_carga():
    # Dentro de cada pool, dist_parte fica numa faixa controlada:
    # trocar o formato não infla nem esvazia a sessão. A faixa
    # alargou em 12/12 porque a dose virou honesta (strides de
    # 0,6-0,8 km contam 0,6-0,8, não 1-2 km).
    for fase in ("Base Aeróbica", "Fase Específica", "Polimento (Tapering)"):
        for dist in ("5 km", "42 km"):
            for pool in _banco_estimulos(fase, dist, "Intermediário",
                                         "05:00", "05:00", "05:00", "05:00", "05:00"):
                partes = [e["dist_parte"] for e in pool]
                assert max(partes) - min(partes) <= 4
                assert len({e["desc_parte"] for e in pool}) == len(pool)


def test_banco_cobre_objetivos_por_fase():
    primario, _ = _banco_estimulos(
        "Fase Específica", "42 km", "Avançado",
        "05:00", "05:00", "05:00", "05:00", "05:00")
    objetivos = {e["objetivo"] for e in primario}
    assert {"vo2", "limiar", "ritmo"} <= objetivos
    textos = " ".join(e["desc_parte"] for e in primario)
    for formato in ("400m", "800m", "1000m", "Fartlek", "subida"):
        assert formato in textos
