"""Hierarquia de volume entre dias (correção 12/12, teste do Raul).

Caso real: meia, 5 dias, pico 95 km — pré-longo de 22 km na véspera
de longo de 20 km. Regras: pré-longo <= 60% do longo e nunca maior
que o menor leve; nenhum dia maior que o longo; volume semanal é
teto quando não cabe; descarga/polimento menores dia a dia.
"""
import itertools

import main
from main import distribuir_volumes_proporcionais, encontrar_dia_pre_longo

DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def _dist(v, n, fase="Fase Específica", dist="21 km", fator=1.0, descarga=False):
    dias = DIAS[7 - n:]
    longo = dias[-1]
    outros = [d for d in dias if d != longo]
    pre = encontrar_dia_pre_longo(dias, longo)
    forte = outros[0] if outros[0] != pre else outros[1]
    q2 = None
    if n >= 5:
        cand = [d for d in outros if d not in (forte, pre)]
        q2 = cand[len(cand) // 2] if cand else None
    vols = distribuir_volumes_proporcionais(
        v, dias, longo, forte, q2, pre, "Avançado", fase, dist,
        fator_longao=fator, descarga=descarga)
    return vols, longo, pre, forte, q2


def test_caso_raul_pre_longo_nunca_maior_que_longo():
    dias = ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
    for v, fator, descarga in [(60, 0.8, False), (95, 1.0, False),
                               (84, 0.65, True), (66, 0.55, False),
                               (52, 0.4, False)]:
        vols = distribuir_volumes_proporcionais(
            v, dias, "Domingo", "Terça", "Quinta", "Sábado",
            "Avançado", "Fase Específica", "21 km",
            fator_longao=fator, descarga=descarga)
        assert vols["Sábado"] <= 0.60 * vols["Domingo"] + 0.01, (v, vols)
        assert vols["Sábado"] <= vols["Quarta"], (v, vols)
        assert max(vols.values()) == vols["Domingo"], (v, vols)
        assert sum(vols.values()) <= v, (v, vols)


def test_propriedade_hierarquia_varredura():
    for v, n, fase, dist, fator in itertools.product(
            [10, 20, 35, 60, 95, 140], range(3, 8),
            ["Base Aeróbica", "Fase Específica", "Polimento (Tapering)"],
            ["5 km", "21 km", "42 km"], [0.4, 0.65, 0.88, 1.0]):
        vols, longo, pre, forte, q2 = _dist(v, n, fase, dist, fator,
                                            descarga=(fator == 0.65))
        assert sum(vols.values()) <= v, (v, n, fase, dist, fator, vols)
        assert all(vols[d] <= vols[longo] for d in vols), (v, n, vols)
        if pre and vols[longo] >= 5:
            # +0,99: dias inteiros em km (13/16 = 81,3% é o teto
            # de 80% com arredondamento, sem destino com folga).
            assert vols[pre] <= (0.80 if n <= 3 else 0.60) * vols[longo] + 0.99, (v, n, vols)
            leves = [d for d in vols if d not in (longo, pre, forte, q2)]
            if leves:
                assert vols[pre] <= min(vols[d] for d in leves), (v, n, vols)


def test_descarga_e_polimento_menores_dia_a_dia():
    dias = ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
    construcao = distribuir_volumes_proporcionais(
        95, dias, "Domingo", "Terça", "Quinta", "Sábado",
        "Avançado", "Fase Específica", "21 km", fator_longao=1.0)
    descarga = distribuir_volumes_proporcionais(
        84, dias, "Domingo", "Terça", "Quinta", "Sábado",
        "Avançado", "Fase Específica", "21 km",
        fator_longao=0.65, descarga=True)
    polimento = distribuir_volumes_proporcionais(
        66, dias, "Domingo", "Terça", "Quinta", "Sábado",
        "Avançado", "Polimento (Tapering)", "21 km", fator_longao=0.55)
    for dia in dias:
        assert descarga[dia] < construcao[dia], (dia, descarga, construcao)
        assert polimento[dia] < construcao[dia], (dia, polimento, construcao)


def test_aviso_capacidade_volume_alto_poucos_dias():
    class Ficha:
        distancia = "21 km"
        volume_semanal = 60
        dias_treino = ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
        experiencia = "Avançado"
        tempo_atual = "1:31:00"
        tempo_alvo = "1:27:00"
        dor_atual = False
        fortalecimento = "sim"
        idade = 32
        anos_correndo = 5
        lesoes = "nenhuma"
    avisos = main.avisos_do_plano(Ficha(), semanas_totais=16)
    # Lote Correções Potencialização (C-1c): avisos_do_plano NÃO
    # emite mais o aviso de capacidade — ele citava a capacidade
    # estimada ANTES do plano existir (caso P4 da auditoria: citava
    # ~117 com pico exibido de 92). O aviso agora nasce em
    # _montar_dados_plano, depois da montagem, só quando o pico
    # exibido encosta na capacidade, citando o pico exibido —
    # travado em tests/test_lote_correcoes_potencializacao.py
    # (test_c1c_*). A função de capacidade em si não mudou.
    assert not any("Volume alto para" in a for a in avisos), avisos
    assert main.capacidade_semana_coerente(5, "21 km") == 87
