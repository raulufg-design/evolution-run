import main

PZ2 = "04:52 a 05:24/km · 11,1–12,3 km/h"

def test_blocos_enxutos_rotula_pace_velocidade_e_descanso():
    linhas = main._blocos_enxutos(
        "3km Aq (04:52 a 05:24/km · 11,1–12,3 km/h) + "
        "4x 1000m (04:14 a 04:24/km · 13,7–14,2 km/h) c/ 3' leves entre repetições + "
        "recuperações leves somam 0,5km, já contadas nos 11km do dia + "
        "1km Desaq (05:24 a 05:50/km · 10,3–11,1 km/h)", "11km", PZ2)
    texto = "\n".join(linhas)
    assert "3 km leve (aquecimento)" in texto
    assert "Pace 04:52–05:24 min/km · Velocidade 11,1–12,3 km/h" in texto
    assert "descanso de 3 minutos caminhando" in texto
    assert "1 km volta calma" in texto
    assert "já contadas" not in texto and "Aq" not in texto

def test_tipo_curto_grade():
    assert main._tipo_curto_dia("Longo específico: 12km") == "longo"
    assert main._tipo_curto_dia("Descanso — recuperação") == "descanso"
