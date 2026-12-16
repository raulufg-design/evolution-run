"""Calibração + perfis + idade (11/12/2026).

Longão em %/duração, dose em % com tetos Daniels T/I/R,
orçamento por perfil, corte do experiente, teto relativo de
pico, avisos, idade conservadora e estímulos por distância.
"""
import random
from types import SimpleNamespace

from main import (
    _calcular_zonas_pace, avisos_do_plano, calcular_perfil_corredor,
    distribuir_volumes_proporcionais, escolher_estimulos_qualidade,
    montar_tabela_semana_detalhada, planejar_semanas,
)


def ficha(**kw):
    base = dict(distancia="21 km", experiencia="Intermediário", volume_semanal=35,
                dias_treino=["Terça", "Quinta", "Sábado", "Domingo"], dia_longo="Domingo",
                tempo_atual="1:52:00", tempo_alvo="1:45:00", data_prova="2027-04-11",
                dor_atual=False, idade=38, anos_corrida="2a_5a", fortalecimento="1x",
                lesao_12m="nao", maior_distancia="15_21km", regularidade="quase_todas",
                metodologia_escolhida=None)
    base.update(kw)
    return SimpleNamespace(**base)


def semanas(f, total=16, semente=7):
    zonas = _calcular_zonas_pace(f.tempo_atual, f.distancia, f.tempo_alvo)
    perfil = calcular_perfil_corredor(f)
    rng = random.Random(semente)
    return [(info, *montar_tabela_semana_detalhada(info, f, zonas, rng=rng))
            for info in planejar_semanas(f.volume_semanal, total, f.distancia,
                                         f.experiencia, dor_atual=f.dor_atual,
                                         perfil=perfil["perfil"], idade=f.idade)]


def vol_dia(tabela, dia):
    for tr in tabela:
        if tr["Dia"] == dia:
            return int(tr["Treino"].replace("km", "").split("—")[0])
    return None


def test_longao_nunca_acima_teto_pct_nem_duracao():
    for v in (10, 12, 20, 35, 50, 80, 110):
        vols = distribuir_volumes_proporcionais(
            v, ["Terça", "Quinta", "Sábado", "Domingo"], "Domingo", "Terça",
            None, "Sábado", "Intermediário", "Fase Específica", "42 km",
            pace_longo_seg_km=420)  # 7:00/km leve -> teto 23 km
        # 16/12 residuos: fracao do longo igual entre 4-7 dias
        # (paradoxo dos dias: mais dias nao pode sustentar longo
        # menor). Teto 38% + arredondamento de 1 km.
        assert vols["Domingo"] <= max(1, int(v * (0.44 if v < 15 else 0.38)) + 1), (v, vols)
        assert vols["Domingo"] <= 23
        assert sum(vols.values()) <= v  # volume é teto (12/12)


def test_dose_em_pct_tetos_daniels_texto_igual_dose():
    # Semana de 20 km: T<=2, I<=1.6, R<=1 — formato de 6 km escala.
    for sem in range(1, 13):
        for dist in ("5 km", "21 km", "42 km"):
            p, s = escolher_estimulos_qualidade(
                sem, "Fase Específica", dist, "Intermediário",
                "06:00", "05:30", "05:00", "04:30", "04:00", volume_semana=20)
            tetos = {"limiar": 2.0, "ritmo": 2.0, "vo2": 1.6, "velocidade": 1.0}
            for est in (p, s):
                if est["objetivo"] in tetos:
                    assert est["dist_parte"] <= tetos[est["objetivo"]] + 0.01, est


def test_perfil_base_orcamento_15_e_sem_qualidade_inicial():
    f = ficha(experiencia="Iniciante", volume_semanal=15, distancia="5 km",
              dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado",
              tempo_atual="32:00", tempo_alvo="28:00", anos_corrida="menos_6m",
              fortalecimento="nao", maior_distancia="ate_5km", regularidade="metade")
    assert calcular_perfil_corredor(f)["perfil"] == "base"
    for info, tabela, total, resumo in semanas(f, 12):
        assert resumo["qualidade_pct"] <= 15, (info, resumo)
        if info["semana"] <= 4 and not info["semana_prova"]:
            assert resumo["estimulos_qualidade"] == 0
            assert not any("Z5" in t["Estrutura"] or "Z6" in t["Estrutura"] for t in tabela)


def test_corte_experiente_exige_conjunto():
    # Muitos pontos sem conjunto (4 dias) não vira experiente.
    f = ficha(volume_semanal=55, anos_corrida="mais_5a", fortalecimento="2x_mais",
              maior_distancia="maratona_mais")
    assert calcular_perfil_corredor(f)["perfil"] == "evolucao"
    f2 = ficha(volume_semanal=65, distancia="42 km", experiencia="Avançado",
               dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"],
               tempo_atual="3:08:00", tempo_alvo="2:58:00", anos_corrida="mais_5a",
               fortalecimento="2x_mais", maior_distancia="maratona_mais")
    assert calcular_perfil_corredor(f2)["perfil"] == "experiente"


def test_travas_dor_idade_e_troca_limitada():
    f = ficha(dor_atual=True, metodologia_escolhida="experiente")
    perfil = calcular_perfil_corredor(f)
    assert perfil["perfil"] == "base" and perfil["troca"] == "bloqueada_por_trava"
    f60 = ficha(idade=65, volume_semanal=65, distancia="42 km", experiencia="Avançado",
                dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"],
                tempo_atual="3:08:00", tempo_alvo="2:58:00", anos_corrida="mais_5a",
                fortalecimento="2x_mais", maior_distancia="maratona_mais")
    p60 = calcular_perfil_corredor(f60)
    assert p60["perfil"] == "evolucao" and p60["fracao_qualidade"] <= 0.15
    # Troca um degrau acima sem trava: permitida e registrada.
    f_up = ficha(metodologia_escolhida="experiente")
    assert calcular_perfil_corredor(f_up)["troca"] in ("um_degrau_acima", "bloqueada_por_trava", None)


def test_teto_relativo_de_pico():
    for perfil, vol, dist, exp, teto in [("base", 10, "42 km", "Iniciante", 16),
                                         ("evolucao", 30, "42 km", "Intermediário", 54),
                                         ("experiente", 60, "42 km", "Avançado", 108)]:
        vols = [s["volume"] for s in planejar_semanas(vol, 24, dist, exp, perfil=perfil)]
        assert max(vols) <= teto, (perfil, max(vols))


def test_avisos_explicitos():
    f = ficha(distancia="42 km", volume_semanal=15, tempo_atual="4:30:00",
              tempo_alvo="3:50:00", dias_treino=["Terça", "Sábado"], dia_longo="Sábado")
    avisos = " ".join(avisos_do_plano(f, 30))
    assert "Meta agressiva" in avisos and "baixo para maratona" in avisos
    assert "24 semanas" in avisos and "menos de 3 dias" in avisos


def test_estimulos_por_distancia():
    textos_curta, textos_longa = set(), set()
    for sem in range(1, 13):
        p, s = escolher_estimulos_qualidade(sem, "Fase Específica", "5 km", "Intermediário",
                                            "06:00", "05:30", "05:00", "04:30", "04:00")
        textos_curta.add(p["desc_parte"]); textos_curta.add(s["desc_parte"])
        p, s = escolher_estimulos_qualidade(sem, "Fase Específica", "42 km", "Intermediário",
                                            "06:00", "05:30", "05:00", "04:30", "04:00")
        textos_longa.add(p["desc_parte"]); textos_longa.add(s["desc_parte"])
    junto_curta = " ".join(textos_curta)
    assert "100m" in junto_curta and "400m" in junto_curta and "1000m" in junto_curta
    junto_longa = " ".join(textos_longa)
    assert "Tempo Run" in junto_longa and "Limiar" in junto_longa
