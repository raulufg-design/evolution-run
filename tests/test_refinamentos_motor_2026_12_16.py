"""Refinamentos do teste extensivo da nova geração (16/12/2026)."""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_motor_p1_p2_p3_2026_12_16 import ciclo, especificas, ficha

from main import (
    _banco_estimulos, distribuir_volumes_proporcionais,
    montar_estrutura_qualidade,
)


def test_longo_3dias_teto_proporcional_38():
    dias = ["Terça", "Quinta", "Domingo"]
    for dist, v_sem in [("5 km", 20), ("5 km", 29), ("10 km", 35),
                        ("10 km", 45), ("21 km", 60), ("42 km", 80)]:
        vols = distribuir_volumes_proporcionais(
            v_sem, dias, "Domingo", "Terça", None, "Quinta",
            "Intermediário", "Fase Específica", dist)
        assert vols["Domingo"] / sum(vols.values()) <= 0.39, (v_sem, vols)
        assert sum(vols.values()) >= v_sem - 1, (v_sem, vols)


def test_segunda_exposicao_so_com_bloco_real():
    # Iniciante 5 dias 5/10 km era o caso do texto sem bloco.
    for dist, vol, atual, alvo in [("5 km", 25, "30:00", "27:00"),
                                   ("10 km", 30, "1:05:00", "58:00")]:
        f = ficha(dist, vol, atual, alvo, dias=5, experiencia="Iniciante")
        for info, tabela, total, resumo in ciclo(f, semanas=20):
            textos = " ".join(t["Estrutura"] for t in tabela)
            if "segunda exposição" in textos:
                assert resumo["bloco_pace_prova_km"] > 0, (dist, info)


def test_15km_4dias_tem_vo2_e_bloco():
    semanas = especificas(ficha("15 km", 45, "1:15:00", "1:10:00"),
                          semanas=20)
    textos = " ".join(t["Estrutura"] for _, tab, _, _ in semanas
                      for t in tab)
    assert re.search(r"Tiros (800|1000)m \(VO2", textos)
    blocos = [r["bloco_pace_prova_km"] for _, _, _, r in semanas]
    assert any(0 < b <= 6 for b in blocos), blocos
    for info, tabela, total, resumo in semanas:
        assert resumo["exposicoes_qualidade"] <= 1
        assert resumo["qualidade_pct"] <= 20


def test_strides_com_descanso_escrito():
    f = ficha("21 km", 45, "1:50:00", "1:44:00", dias=5)
    achou = 0
    for info, tabela, total, resumo in ciclo(f, semanas=20):
        for t in tabela:
            if "strides leves no final" in t["Estrutura"]:
                achou += 1
                assert "voltando trotando/caminhando entre eles" \
                    in t["Estrutura"]
    assert achou > 0


def test_sem_repeticao_3x_mesmo_estimulo_especifica():
    titulos = []
    for info, tabela, total, resumo in especificas(
            ficha("5 km", 35, "24:00", "22:30"), semanas=20):
        for t in tabela:
            m = re.search(r"\+ ([A-ZÀ-Ú][^:+]{3,40}):", t["Estrutura"])
            if m:
                titulos.append(m.group(1).strip())
    from collections import Counter
    repetidos = {k: v for k, v in Counter(titulos).items() if v >= 3}
    assert not repetidos, repetidos


def test_iniciante_nomenclatura_sem_vo2_em_pace_limiar():
    primario, secundario = _banco_estimulos(
        "Fase Específica", "10 km", "Iniciante",
        "06:30", "06:00", "05:30", "05:10", "04:50")
    textos = " ".join(e["desc_parte"] for e in primario + secundario)
    assert "(VO2" not in textos
    assert "Z5 (" not in textos
    # Faixa forte do iniciante não nasce de tiro em pace de limiar.
    f = ficha("10 km", 35, "1:05:00", "58:00", dias=5,
              experiencia="Iniciante")
    for info, tabela, total, resumo in ciclo(f, semanas=20):
        if "Específica" in info["fase"]:
            assert resumo["forte_pct"] <= 8


def test_ativacao_2km_com_desaquecimento():
    vol, estr = montar_estrutura_qualidade(
        2, 0.8, "Ativação Curta: 4x 200m em ritmo de prova",
        "06:30", "07:00", rec_km=0.6)
    assert vol == 2
    assert "Desaq" in estr
    assert "recuperações leves somam" in estr


def test_semana_prova_resumo_sem_percentual_sobre_zero():
    f = ficha("10 km", 40, "50:00", "47:00")
    prova = [(i, r) for i, _, _, r in ciclo(f, semanas=17)
             if i.get("semana_prova")]
    assert prova
    for info, resumo in prova:
        assert resumo["distribuicao_texto"] == "semana da prova"


def test_polimento_sem_dia_de_1km():
    for dist, vol, atual, alvo in [("10 km", 30, "1:05:00", "58:00"),
                                   ("21 km", 40, "2:10:00", "2:00:00")]:
        f = ficha(dist, vol, atual, alvo, dias=6, experiencia="Iniciante")
        for info, tabela, total, resumo in ciclo(f, semanas=20):
            if "Polimento" in info["fase"] and not info.get("semana_prova"):
                assert all(t["Treino"] != "1km" for t in tabela), \
                    (dist, info, tabela)
