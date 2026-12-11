"""Regra 80/20 do Raul (11/12/2026).

- 4 dias/semana ou menos: UM estímulo de qualidade por semana.
- 2 estímulos só com 5+ dias/semana.
- Km de qualidade (parte principal + bloco em pace de prova do
  longo) no máximo ~20% do volume semanal; o resto é leve.
"""
import random
from types import SimpleNamespace

from main import (
    _calcular_zonas_pace,
    escolher_dias_qualidade,
    montar_tabela_semana_detalhada,
    planejar_semanas,
)

PERFIS = {
    "iniciante_3dias": SimpleNamespace(
        distancia="5 km", experiencia="Iniciante", volume_semanal=15,
        dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado",
        tempo_atual="32:00", tempo_alvo="28:00", data_prova="2027-03-07",
        dor_atual=False, semanas=13,
    ),
    "meia_4dias": SimpleNamespace(
        distancia="21 km", experiencia="Intermediário", volume_semanal=35,
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"], dia_longo="Domingo",
        tempo_atual="1:52:00", tempo_alvo="1:45:00", data_prova="2027-04-11",
        dor_atual=False, semanas=18,
    ),
    "maratona_6dias": SimpleNamespace(
        distancia="42 km", experiencia="Avançado", volume_semanal=65,
        dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"],
        dia_longo="Domingo", tempo_atual="3:08:00", tempo_alvo="2:58:00",
        data_prova="2027-04-25", dor_atual=False, semanas=20,
    ),
}


def _semanas(ficha, semente=42):
    zonas = _calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
    rng = random.Random(semente)
    return [
        (info, *montar_tabela_semana_detalhada(info, ficha, zonas, rng=rng))
        for info in planejar_semanas(
            ficha.volume_semanal, ficha.semanas, ficha.distancia, ficha.experiencia)
    ]


def test_quatro_dias_ou_menos_um_estimulo():
    casos = [
        (["Terça", "Quinta", "Sábado"], "Sábado"),
        (["Terça", "Quinta", "Sábado", "Domingo"], "Domingo"),
        (["Segunda", "Quarta", "Sexta", "Sábado"], "Sábado"),
        (["Quarta", "Domingo"], "Domingo"),
    ]
    for dias, longo in casos:
        forte, q2 = escolher_dias_qualidade(dias, longo)
        assert forte is not None
        assert q2 is None, (dias, forte, q2)


def test_meia_4dias_qualidade_na_terca():
    # O caso que o Raul apontou: meia, 4 dias, qualidade terça E
    # quinta. Agora é um estímulo só, na terça.
    forte, q2 = escolher_dias_qualidade(
        ["Terça", "Quinta", "Sábado", "Domingo"], "Domingo")
    assert (forte, q2) == ("Terça", None)


def test_cinco_ou_mais_dias_pode_dois_estimulos():
    forte, q2 = escolher_dias_qualidade(
        ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"], "Domingo")
    assert (forte, q2) == ("Terça", "Quinta")
    forte, q2 = escolher_dias_qualidade(
        ["Segunda", "Terça", "Quarta", "Quinta", "Domingo"], "Domingo")
    assert forte is not None and q2 is not None


def test_perfil_4dias_um_estimulo_e_qualidade_ate_20pct():
    for info, tabela, total, resumo in _semanas(PERFIS["meia_4dias"]):
        assert resumo["estimulos_qualidade"] <= 1, (info, resumo)
        assert resumo["qualidade_km"] <= total * 0.20 + 0.01, (info, total, resumo)
        assert resumo["leve_km"] + resumo["qualidade_km"] == total
        assert resumo["qualidade_pct"] <= 20


def test_perfil_3dias_qualidade_ate_20pct():
    for info, tabela, total, resumo in _semanas(PERFIS["iniciante_3dias"]):
        assert resumo["estimulos_qualidade"] <= 1, (info, resumo)
        assert resumo["qualidade_km"] <= total * 0.20 + 0.01, (info, total, resumo)


def test_perfil_6dias_dois_estimulos_e_qualidade_ate_20pct():
    semanas = _semanas(PERFIS["maratona_6dias"])
    construcao = [r for info, _, _, r in semanas
                  if not info["descarga"] and "Polimento" not in info["fase"]]
    assert any(r["estimulos_qualidade"] == 2 for r in construcao)
    for info, tabela, total, resumo in semanas:
        assert resumo["estimulos_qualidade"] <= 2, (info, resumo)
        assert resumo["qualidade_km"] <= total * 0.20 + 0.01, (info, total, resumo)
        if info["descarga"]:
            assert resumo["estimulos_qualidade"] <= 1, (info, resumo)


def test_8020_vale_com_variacao_de_estimulos():
    # Sementes diferentes mudam o formato, nunca furam o orçamento.
    for semente in range(10):
        for ficha in PERFIS.values():
            for info, tabela, total, resumo in _semanas(ficha, semente=semente):
                assert resumo["qualidade_km"] <= total * 0.20 + 0.01, (
                    semente, ficha.distancia, info, total, resumo)
                limite = 1 if len(ficha.dias_treino) < 5 else 2
                assert resumo["estimulos_qualidade"] <= limite
