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
    assert "1 km desaquecimento leve" in texto
    assert "volta calma" not in texto
    assert "já contadas" not in texto and "Aq" not in texto

def test_tipo_curto_grade():
    assert main._tipo_curto_dia("Longo específico: 12km") == "longo"
    assert main._tipo_curto_dia("Descanso — recuperação") == "descanso"

def test_descanso_tiros_explicito_daniels():
    linhas = main._blocos_enxutos(
        "8x 200m (03:40 a 03:50/km · 15,7–16,4 km/h) c/ 1'30\" rec + "
        "5x 800m (04:00 a 04:10/km · 14,4–15,0 km/h) c/ 2' rec + "
        "2x 3000m (04:14 a 04:24/km · 13,7–14,2 km/h) c/ 3' rec", "11km", PZ2)
    texto = "\n".join(linhas)
    assert "descanso de 1 minuto e 30 segundos" in texto
    assert "descanso de 2 minutos" in texto
    assert "descanso de 3 minutos" in texto
    assert "c/" not in texto
