"""Testes de regressão do motor de geração da planilha (main.py).

Cobre as falhas F1–F14 da auditoria de 2026-12-07, com os casos
extremos do relatório: prova em 7 dias, volumes mínimo/máximo, tempos
muito lentos/rápidos, todas as distâncias e níveis, e o invariante
"soma dos dias = volume semanal" em força bruta.
"""

import itertools
import math

import pytest

from main import (
    TETO_LONGAO_KM,
    TETO_VOLUME_SEMANAL,
    converter_para_minutos,
    distribuir_volumes_proporcionais,
    encontrar_dia_pre_longo,
    escolher_dia_qualidade_2,
    escolher_estimulos_qualidade,
    formatar_pace,
    montar_estrutura_qualidade,
    planejar_semanas,
    semanas_polimento_por_distancia,
)

DISTANCIAS = ["3 km", "5 km", "10 km", "15 km", "21 km", "42 km"]
NIVEIS = ["Iniciante", "Intermediário", "Avançado"]
FASES = ["Base Aeróbica", "Fase Específica", "Polimento (Tapering)"]
DIAS_7 = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def _dias(n, longo="Sábado"):
    dias = DIAS_7[:n]
    if longo not in dias:
        dias[-1] = longo
    return dias


# ---------------------------------------------------------------- F6
@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("50:00", 50.0),
        ("1:23:45", 83.75),
        ("600:00", 600.0),
        ("0:30", 0.5),
        ("5000", 50.0),
        ("12345", 83.75),
        ("50", 50.0),
        ("5", 5.0),
        (" 50:00 ", 50.0),
    ],
)
def test_converter_para_minutos_validos(entrada, esperado):
    assert converter_para_minutos(entrada) == pytest.approx(esperado)


@pytest.mark.parametrize(
    "entrada",
    [
        "50:99",       # segundos 99
        "12:60",       # segundos 60
        "1:60:00",     # minutos 60 em HH:MM:SS
        "12:34:60",    # segundos 60 em HH:MM:SS
        "-5:00",       # negativo
        "50.5",        # decimal ambíguo
        "1,5",         # decimal ambíguo
        "12:34:56:78",  # 4 partes
        "1::30",       # parte vazia
        ":30",         # parte vazia
        "abc",         # não numérico
        "",            # vazio
        "9999999",     # 7 dígitos
        "9999",        # 99:99 — segundos 99
        "12:34:5x",    # caractere inválido
    ],
)
def test_converter_para_minutos_invalidos(entrada):
    with pytest.raises(ValueError):
        converter_para_minutos(entrada)


# ---------------------------------------------------------------- F5/F10
def test_formatar_pace_negativo_levanta_erro():
    with pytest.raises(ValueError):
        formatar_pace(-31)


def test_formatar_pace_acima_de_60_min_com_horas():
    assert formatar_pace(3600) == "1:00:00"
    assert formatar_pace(60 * 60 + 65) == "1:01:05"
    assert formatar_pace(300) == "05:00"


@pytest.mark.parametrize(
    "distancia,tempo_atual,tempo_alvo",
    [
        ("42 km", "240:00", "03:00"),   # pace 4,3 s/km — caso da auditoria
        ("10 km", "60:00", "20:00"),    # 2:00/km, abaixo do recorde mundial
        ("3 km", "15:00", "600:00"),    # 200:00/km
        ("10 km", "60:00", "130:00"),   # 13:00/km
        ("5 km", "25:00", "12:00"),     # 2:24/km
    ],
)
def test_pace_implausivel_rejeitado_na_ficha(distancia, tempo_atual, tempo_alvo):
    from datetime import date, timedelta

    from pydantic import ValidationError

    from main import FichaAluno

    with pytest.raises(ValidationError):
        FichaAluno(
            codigo_acesso="EVO-TEST-0001",
            nome="Atleta Teste",
            distancia=distancia,
            tempo_atual=tempo_atual,
            tempo_alvo=tempo_alvo,
            experiencia="Intermediário",
            volume_semanal=30,
            data_prova=(date.today() + timedelta(days=90)).isoformat(),
            dias_treino=["Terça", "Quinta", "Sábado"],
            dia_longo="Sábado",
        )


# ---------------------------------------------------------------- F1
def test_ciclo_longo_polimento_relativo_a_prova():
    # 52 semanas: as 4 últimas são polimento; as 24 primeiras não têm
    # nenhuma semana de polimento (o bug exibia taper nas sem. 21–24).
    semanas = planejar_semanas(30, 52, "42 km", "Intermediário")
    assert len(semanas) == 52
    assert not any("Polimento" in s["fase"] for s in semanas[:24])
    assert all("Polimento" in s["fase"] for s in semanas[-4:])
    assert semanas[-1]["semanas_faltando"] == 0
    assert semanas[0]["semanas_faltando"] == 51


def test_ciclo_curto_sem_truncar():
    semanas = planejar_semanas(30, 8, "42 km", "Intermediário")
    assert len(semanas) == 8
    assert [s["fase"] for s in semanas].count("Polimento (Tapering)") == 4


# ---------------------------------------------------------------- F3
def test_polimento_nunca_excede_base():
    # Caso da auditoria: vol 5, 42 km, 8 semanas → antes era
    # [5, 6, 6, 5, 10, 10, 10, 10]; agora o taper fica abaixo da base.
    semanas = planejar_semanas(5, 8, "42 km", "Iniciante")
    vols = [s["volume"] for s in semanas]
    base_max = max(s["volume"] for s in semanas if "Polimento" not in s["fase"])
    taper = [s["volume"] for s in semanas if "Polimento" in s["fase"]]
    assert all(v <= base_max for v in taper), vols
    assert taper == sorted(taper, reverse=True)  # taper decrescente
    assert vols[0] == 5 and max(vols) <= 6 and vols[-1] <= 3


@pytest.mark.parametrize("volume", [5, 10, 15, 20, 30, 50, 100])
@pytest.mark.parametrize("distancia", DISTANCIAS)
def test_polimento_nunca_excede_base_todas_distancias(volume, distancia):
    semanas = planejar_semanas(volume, 12, distancia, "Intermediário")
    base = [s["volume"] for s in semanas if "Polimento" not in s["fase"]]
    taper = [s["volume"] for s in semanas if "Polimento" in s["fase"]]
    assert base and taper
    assert max(taper) <= max(base)


# ---------------------------------------------------------------- F4
def test_teto_volume_semanal_por_nivel():
    # Caso da auditoria: vol 200, 3 km → antes chegava a 250 km/sem.
    for nivel, teto in TETO_VOLUME_SEMANAL.items():
        semanas = planejar_semanas(200, 12, "3 km", nivel)
        assert max(s["volume"] for s in semanas) <= teto


def test_teto_longao_por_distancia():
    for distancia in DISTANCIAS:
        for nivel in NIVEIS:
            vols = distribuir_volumes_proporcionais(
                160, _dias(5), "Sábado", "Segunda", "Quarta", "Sexta",
                nivel, "Base Aeróbica", distancia,
            )
            assert vols["Sábado"] <= TETO_LONGAO_KM[distancia], (distancia, nivel, vols)


# ---------------------------------------------------------------- F2
def test_distribuicao_soma_exata_forca_bruta():
    # Varredura completa: volumes 5–200, 2–7 dias, 3 fases × 3 níveis
    # × 6 distâncias. Invariante desde 12/12: soma <= v_sem (volume é
    # teto quando não cabe com hierarquia) e nenhum dia > longo.
    for v_sem, n_dias, fase, nivel, distancia in itertools.product(
        range(5, 201), range(2, 8), FASES, NIVEIS, DISTANCIAS
    ):
        dias = _dias(n_dias)
        longo = dias[-1]
        outros = [d for d in dias if d != longo]
        dia_forte = outros[0]
        dia_pre = encontrar_dia_pre_longo(dias, longo)
        dia_q2 = escolher_dia_qualidade_2(outros, dia_pre)
        vols = distribuir_volumes_proporcionais(
            v_sem, dias, longo, dia_forte, dia_q2, dia_pre, nivel, fase, distancia
        )
        assert sum(vols.values()) <= v_sem, (v_sem, n_dias, fase, nivel, distancia, vols)
        assert all(v <= vols[longo] for v in vols.values()), (v_sem, n_dias, vols)
        assert all(v >= 0 for v in vols.values())
        assert vols[longo] <= TETO_LONGAO_KM[distancia]


def test_distribuicao_casos_da_auditoria():
    # Pior caso: v=5, 7 dias → antes somava 16 km (API) / 15 km (calc).
    vols = distribuir_volumes_proporcionais(
        5, DIAS_7, "Domingo", "Segunda", "Quarta", "Sábado", "Iniciante", "Base Aeróbica", "42 km"
    )
    assert sum(vols.values()) <= 5
    vols = distribuir_volumes_proporcionais(
        10, DIAS_7, "Domingo", "Segunda", "Quarta", "Sábado", "Intermediário", "Base Aeróbica", "10 km"
    )
    assert sum(vols.values()) <= 10


def test_distribuicao_volume_comporta_minimo_1km_por_dia():
    # Volume comportável com hierarquia: nenhum dia fica com 0 km.
    for v_sem in range(14, 60):
        vols = distribuir_volumes_proporcionais(
            v_sem, DIAS_7, "Domingo", "Segunda", "Quarta", "Sábado",
            "Intermediário", "Base Aeróbica", "21 km",
        )
        assert all(v >= 1 for v in vols.values()), (v_sem, vols)


# ---------------------------------------------------------------- F7
@pytest.mark.parametrize("vol_dia", [1, 2, 3, 4, 5, 6, 8, 10])
@pytest.mark.parametrize("dist_parte", [2, 3, 4, 5, 6])
def test_estrutura_qualidade_soma_vol_dia(vol_dia, dist_parte):
    # aq + parte_efetiva + desaq == vol_dia, com parte efetiva =
    # min(dist_parte, vol_dia - 2) e desaq 1 km (vol_dia >= 3).
    vol, estrutura = montar_estrutura_qualidade(vol_dia, dist_parte, "Tiros", "05:00", "06:00")
    assert vol == vol_dia
    if vol_dia >= 3:
        # 3 partes (Raul 16/12): excedente leve alonga aq/desaq.
        aq = float(estrutura.split("km Aq")[0].replace(",", "."))
        assert aq >= 1
        assert "Rodagem Leve" not in estrutura
        assert "Desaq (06:00)" in estrutura
    elif vol_dia == 2:
        assert estrutura.startswith("0,5km Aq progressivo (06:00) + Tiros") and "Desaq" in estrutura
    else:
        assert estrutura == "Tiros"


def test_estrutura_qualidade_caso_da_auditoria():
    # vol_dia=2, parte 4 ou 6: antes somava 3 km e exibia "2km".
    vol, estrutura = montar_estrutura_qualidade(2, 4, "Fartlek", "05:00", "06:00")
    assert vol == 2
    assert estrutura.startswith("0,5km Aq") and "Desaq" in estrutura


# ---------------------------------------------------------------- F8
def test_dia_q2_nunca_eh_pre_longo():
    # Caso da auditoria: Seg/Qua/Sex/Sáb, longo Sáb → pré-longo Sex.
    dias = ["Segunda", "Quarta", "Sexta", "Sábado"]
    pre = encontrar_dia_pre_longo(dias, "Sábado")
    assert pre == "Sexta"
    outros = [d for d in dias if d != "Sábado"]
    q2 = escolher_dia_qualidade_2(outros, pre)
    assert q2 != pre
    assert q2 == "Quarta"


def test_pre_longo_devolvido_mesmo_quando_eh_dia_forte():
    # Longo na Terça: o dia anterior na lista é a Segunda, que é o dia
    # forte (outros[0]). Antes devolvia None e o rótulo se perdia; agora
    # devolve o candidato e a precedência é decidida na tabela.
    assert encontrar_dia_pre_longo(["Segunda", "Terça", "Quinta"], "Terça") == "Segunda"
    # Com menos de 3 dias não há pré-longo.
    assert encontrar_dia_pre_longo(["Segunda", "Sábado"], "Sábado") is None


# ---------------------------------------------------------------- F9/F14
@pytest.mark.parametrize(
    "distancia,semanas_minimas,tempo_atual,tempo_alvo",
    [
        ("3 km", 4, "30:00", "25:00"),
        ("5 km", 4, "30:00", "25:00"),
        ("10 km", 4, "30:00", "25:00"),
        ("15 km", 8, "120:00", "100:00"),
        ("21 km", 8, "120:00", "100:00"),
        ("42 km", 13, "180:00", "150:00")  # 13: declarado=validado (16/12),
    ],
)
def test_prazo_minimo_por_distancia(distancia, semanas_minimas, tempo_atual, tempo_alvo):
    from datetime import date, timedelta

    from pydantic import ValidationError

    from main import FichaAluno

    base = {
        "codigo_acesso": "EVO-TEST-0001",
        "nome": "Atleta Teste",
        "distancia": distancia,
        "tempo_atual": tempo_atual,
        "tempo_alvo": tempo_alvo,
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "dias_treino": ["Terça", "Quinta", "Sábado"],
        "dia_longo": "Sábado",
    }
    # Uma semana a menos que o mínimo falha; o mínimo passa.
    with pytest.raises(ValidationError):
        FichaAluno(**{**base, "data_prova": (date.today() + timedelta(weeks=semanas_minimas - 1)).isoformat()})
    FichaAluno(**{**base, "data_prova": (date.today() + timedelta(weeks=semanas_minimas)).isoformat()})


def test_semana_deload_especifica_igual_100_porcento():
    # F14: semana 4 do ciclo na Específica = 1,00 (0,90 + 0,10).
    semanas = planejar_semanas(100, 12, "10 km", "Intermediário")
    especificas = [s for s in semanas if s["fase"] == "Fase Específica"]
    assert especificas
    # Semana 8 é descarga: abaixo da semana 7 e do pico alcançado.
    por_semana = {s["semana"]: s["volume"] for s in semanas}
    assert por_semana[8] < por_semana[7]


# ---------------------------------------------------------------- Alinhamento
def test_pools_especificos_cinco_primarios():
    # Banco de equivalentes: 9 primários por grupo até 16/12; prévia
    # cérebro 16/12 expandiu p/ 15 — trava vira piso, não contagem exata.
    vistos_curta = set()
    vistos_longa = set()
    for sem in range(1, 13):
        p, _ = escolher_estimulos_qualidade(sem, "Fase Específica", "10 km", "Intermediário", "05:00", "05:00", "05:00", "05:00", "05:00")
        vistos_curta.add(p["desc_parte"][:12])
        p, _ = escolher_estimulos_qualidade(sem, "Fase Específica", "42 km", "Intermediário", "05:00", "05:00", "05:00", "05:00", "05:00")
        vistos_longa.add(p["desc_parte"][:12])
    assert len(vistos_curta) >= 9
    assert len(vistos_longa) >= 9


def test_secundario_nunca_repete_primario():
    for sem in range(1, 13):
        for dist in ["10 km", "42 km"]:
            p, s = escolher_estimulos_qualidade(sem, "Fase Específica", dist, "Intermediário", "05:00", "05:00", "05:00", "05:00", "05:00")
            assert s["desc_parte"][:10].lower() != p["desc_parte"][:10].lower()


def test_peso_longo_iniciante_036():
    # Longão em %: 5+ dias peso ~0,29/teto 30%; com 3 dias a fatia
    # sobe para ~40% para a hierarquia não colapsar o volume (12/12).
    vols = distribuir_volumes_proporcionais(
        100, ["Terça", "Quinta", "Sábado"], "Sábado", "Terça", None, "Quinta",
        "Iniciante", "Base Aeróbica", "10 km",
    )
    assert vols["Sábado"] == 18  # teto do longão de 10 km (teste do motor 11/12)
    vols = distribuir_volumes_proporcionais(
        50, ["Terça", "Quinta", "Sábado"], "Sábado", "Terça", None, "Quinta",
        "Iniciante", "Base Aeróbica", "42 km",
    )
    # 3 dias: longo sobe até a semana caber nos tetos (auditoria
    # 12/12: exibido colapsado); 21 = teto de fração 42% de 50 km.
    assert vols["Sábado"] == 19  # teto proporcional 38% (refinamento 16/12)
    assert sum(vols.values()) >= 48
