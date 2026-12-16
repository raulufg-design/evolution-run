"""Regressões do teste do motor de 11/12/2026 (9 pontos).

Perfis do teste: iniciante 5 km (32:00→28:00, 15 km/sem, Ter/Qui/Sáb,
13 semanas), intermediário meia (1:52→1:45, 35 km/sem,
Ter/Qui/Sáb/Dom, 18 semanas) e avançado maratona sub-3
(3:08→2:58, 65 km/sem, 6 dias, 20 semanas).
"""
from types import SimpleNamespace

import main
from main import (
    _calcular_zonas_pace,
    distribuir_volumes_proporcionais,
    escolher_dias_qualidade,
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


def _semanas(ficha):
    zonas = _calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
    planejadas = planejar_semanas(
        ficha.volume_semanal, ficha.semanas, ficha.distancia, ficha.experiencia)
    return [(info, *montar_tabela_semana(info, ficha, zonas)) for info in planejadas]


def _vol(tabela, dia):
    for tr in tabela:
        if tr["Dia"] == dia:
            return int(tr["Treino"].split("km")[0])
    raise AssertionError(f"dia {dia} fora da tabela {tabela}")


def _pace_seg(faixa, ponta=0):
    return main.converter_para_minutos(faixa.split(" a ")[ponta].split("/")[0].split()[0]) * 60


# ---------------------------------------------------------- 1) Zonas VDOT
def test_z5_z6_iniciante_coerentes_com_forma_atual():
    z = _calcular_zonas_pace("32:00", "5 km", "28:00")
    pace_atual = 32 * 60 / 5       # 6:24/km
    pace_alvo = 28 * 60 / 5        # 5:36/km
    # Tiro mais rápido que o pace atual de prova (antes Z5 era
    # 6:09–6:29 e Z6 5:49–6:09, sem chegar perto do alvo).
    assert _pace_seg(z["Z5"]) < pace_atual
    assert _pace_seg(z["Z6"]) <= pace_alvo + 10
    # Z2 continua leve de verdade.
    assert _pace_seg(z["Z2"]) > pace_atual + 30


def test_z6_avancado_sem_ritmo_de_5km_17min():
    z = _calcular_zonas_pace("3:08:00", "42 km", "2:58:00")
    # Antes Z6 era 3:22–3:42/km. Agora a ponta rápida fica acima de
    # 3:30/km e a lenta é ritmo de repetição de maratonista.
    assert _pace_seg(z["Z6"]) >= 210
    assert _pace_seg(z["Z6"], 1) >= 220
    assert _pace_seg(z["Z2"]) > 188 * 60 / 42.195  # mais lenta que o pace atual


def test_zonas_ordenadas_e_vdot():
    for ficha in PERFIS.values():
        z = _calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
        pontas = [_pace_seg(z[nome]) for nome in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6")]
        assert pontas == sorted(pontas, reverse=True), z


# ------------------------------------------- 2) Qualidade sem colar dias
def test_qualidade_nunca_dias_consecutivos():
    casos = [
        (["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"], "Domingo"),
        (["Terça", "Quinta", "Sábado"], "Sábado"),
        (["Terça", "Quinta", "Sábado", "Domingo"], "Domingo"),
        (["Segunda", "Quarta", "Sexta", "Sábado"], "Sábado"),
        (["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"], "Domingo"),
    ]
    for dias, longo in casos:
        forte, q2 = escolher_dias_qualidade(dias, longo)
        assert forte is not None
        if q2:
            assert main._distancia_circular_semana(forte, q2) >= 2, (dias, forte, q2)
            assert main._distancia_circular_semana(forte, longo) >= 2
            assert main._distancia_circular_semana(q2, longo) >= 2


def test_avancado_qualidade_terca_e_quinta():
    dias = PERFIS["maratona"].dias_treino
    assert escolher_dias_qualidade(dias, "Domingo") == ("Terça", "Quinta")


# --------------------------------- 3) Longão: descarga e pico sem repetir
def test_longao_descarga_descarrega_e_pico_nao_repete():
    ficha = PERFIS["maratona"]
    longos = []
    for info, tabela, _ in _semanas(ficha):
        longo = _vol(tabela, "Domingo") if not info["semana_prova"] else None
        longos.append((info, longo))
    maior_antes = 0
    for info, longo in longos:
        if info["descarga"] and maior_antes:
            # 16/12 residuos: descarga menos profunda (retorno
            # pos-descarga saltava +37,8%), mas ainda descarga:
            # longo <= 85% do maior ja feito (antes: 32 km na
            # descarga; teto absoluto nao escala com o volume).
            assert longo <= 0.85 * maior_antes + 1, (info, longo, maior_antes)
        if longo:
            maior_antes = max(maior_antes, longo)
    # Pico relativo menor (auditoria 12/12): longo máximo não
    # precisa bater no teto absoluto de 32 km; se bater, é
    # exposição rara, nunca rotina.
    valores = [longo for _, longo in longos if longo]
    assert max(valores) <= 32
    assert valores.count(max(valores)) <= 3


# --------------------------------------- 4) Teto da sessão de qualidade
def test_sessao_qualidade_com_teto():
    ficha = PERFIS["maratona"]
    for info, tabela, _ in _semanas(ficha):
        if info["semana_prova"]:
            continue
        assert _vol(tabela, "Terça") <= 18
        assert _vol(tabela, "Quinta") <= 18
    vols = distribuir_volumes_proporcionais(
        110, ficha.dias_treino, "Domingo", "Terça", "Quinta", "Sexta",
        "Avançado", "Fase Específica", "42 km")
    assert sum(vols.values()) <= 110
    assert vols["Terça"] <= 18 and vols["Quinta"] <= 18


# ------------------------------------------ 5) Rótulo do longo específico
def test_longo_especifico_sem_aquecimento_gigante():
    for ficha in PERFIS.values():
        for info, tabela, _ in _semanas(ficha):
            for tr in tabela:
                assert "km Aq" not in tr["Estrutura"] or "Longo" not in tr["Estrutura"]
                if "Longo específico" in tr["Estrutura"]:
                    assert "rodagem leve" in tr["Estrutura"]
                    assert "pace de prova" in tr["Estrutura"]


# --------------------------------------------- 6) Semana culmina na prova
def test_semana_da_prova_culmina_no_dia_da_prova():
    for nome, ficha in PERFIS.items():
        info, tabela, volume_treino = _semanas(ficha)[-1]
        assert info["semana_prova"]
        prova = [tr for tr in tabela if "PROVA" in tr["Treino"]]
        assert len(prova) == 1 and prova[0]["Dia"] == "Domingo", (nome, tabela)
        vespera = [tr for tr in tabela if tr["Dia"] == "Sábado"][0]
        assert int(vespera["Treino"].split("km")[0]) <= 2
        # Volume de treino da semana não inclui a prova.
        assert volume_treino < info["volume"] + 5


# ------------------------------------------- 7) Salto pós-descarga suave
def test_salto_pos_descarga_suavizado():
    for ficha in PERFIS.values():
        vols = [s["volume"] for s in planejar_semanas(
            ficha.volume_semanal, ficha.semanas, ficha.distancia, ficha.experiencia)]
        for i in range(1, len(vols) - 1):
            if (i + 1) % 4 == 0:  # semana i+1 é descarga; i+2 é retorno
                salto = vols[i + 1] / vols[i] - 1
                assert salto <= 0.20, (ficha.distancia, vols)  # antes ~26%


# --------------------------------- 8) Iniciante 3 dias proporcional/base
def test_iniciante_3_dias_proporcional_e_base_longa():
    ficha = PERFIS["iniciante"]
    planejadas = planejar_semanas(15, 13, "5 km", "Iniciante")
    construcao = [s for s in planejadas if "Polimento" not in s["fase"]]
    assert max(s["volume"] for s in construcao) <= 22  # antes: pico 26
    base = [s for s in planejadas if s["fase"] == "Base Aeróbica"]
    assert len(base) >= 6  # antes: 4 semanas de base
    for info, tabela, total in _semanas(ficha):
        if info["semana_prova"]:
            continue
        assert _vol(tabela, "Terça") <= _vol(tabela, "Sábado")  # qualidade nunca > longo


# -------------------------------------- 9) Meia: progressão conservadora
def test_meia_progressao_conservadora():
    planejadas = planejar_semanas(35, 18, "21 km", "Intermediário")
    construcao = [s["volume"] for s in planejadas if "Polimento" not in s["fase"]]
    assert max(construcao) <= 60  # antes: 70 (volume dobrado)
    ficha = PERFIS["meia"]
    longos = [_vol(t, "Domingo") for info, t, _ in _semanas(ficha)
              if not info["semana_prova"]]
    assert max(longos) <= 24
