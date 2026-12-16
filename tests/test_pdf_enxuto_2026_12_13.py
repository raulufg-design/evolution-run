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
    assert "descanso de 3 minutos trotando leve" in texto
    assert "Descanso ativo (leve): Pace 04:52–05:24" in texto
    assert "1 km desaquecimento leve" in texto
    assert "volta calma" not in texto
    assert "já contadas" not in texto and "km Aq" not in texto
    assert "recuperações leves entre os tiros" not in texto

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

def test_tres_partes_e_strides_explicitos():
    linhas = main._blocos_enxutos(
        "3km Aq (04:52 a 05:24/km · 11,1–12,3 km/h) + "
        "8x 100m progressivos até Z4 (04:14 a 04:24/km · 13,7–14,2 km/h) c/ retorno leve + "
        "1km Desaq (05:24 a 05:50/km · 10,3–11,1 km/h)", "5km", PZ2)
    texto = "\n".join(linhas)
    assert "Aquecimento:" in texto and "Parte principal:" in texto and "Desaquecimento:" in texto
    assert "8 strides de 100 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando" in texto
    assert "recuperação de" not in texto

def test_grafico_treino_blocos():
    blocos = main._blocos_grafico_treino(
        "3km Aq + 4x 1000m c/ 3' rec + 1km Desaq")
    assert len(blocos) == 1 + 7 + 1  # aq + 4 tiros/3 descansos + desaq
    assert blocos[0][1] < blocos[1][1] > blocos[2][1]

def test_grafico_mini_cores_das_zonas():
    blocos = main._blocos_grafico_treino(
        "3km Aq Z2 + 4x 1000m forte Z5 c/ 2' rec + 2km limiar Z4 + 1km Desaq Z1")
    cores = [b[2] for b in blocos]
    assert main._CORES_ZONA_GRAFICO["Z2"] in cores
    assert main._CORES_ZONA_GRAFICO["Z5"] in cores
    assert main._CORES_ZONA_GRAFICO["Z4"] in cores
    assert main._CORES_ZONA_GRAFICO["Z1"] in cores

PZ6 = "03:30 a 03:45/km · 16,0–17,1 km/h"

def test_strides_com_velocidade_alvo_sem_educativos():
    linhas = main._blocos_enxutos(
        "2km leve (04:52 a 05:24/km · 11,1–12,3 km/h) + 4x 80m educativos leves",
        "3km", PZ2, p_z6=PZ6, fase="Base Aeróbica")
    texto = "\n".join(linhas)
    assert "educativos" not in texto
    assert "4 strides de 80 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando" in texto
    assert "recuperação de" not in texto
    assert "Alcançar nos strides: Pace 03:30–03:45 min/km · Velocidade 16,0–17,1 km/h" in texto

def test_descanso_passivo_observacao_por_fase():
    for fase, trecho in [("Base Aeróbica", "trote leve é o padrão"),
                         ("Fase Específica", "se não sustentar o pace"),
                         ("Polimento (Tapering)", "qualidade acima de volume")]:
        linhas = main._blocos_enxutos(
            "5x 1000m (04:00 a 04:10/km · 14,4–15,0 km/h) c/ 2' rec",
            "8km", PZ2, p_z6=PZ6, fase=fase)
        texto = "\n".join(linhas)
        assert "Obs. descanso:" in texto and trecho in texto and "passivo" in texto


def test_sem_distancia_de_recuperacao_entre_tiros():
    linhas = main._blocos_enxutos(
        "5x 800m (04:00 a 04:10/km · 14,4–15,0 km/h) c/ 200m leves entre repetições + "
        "recuperações leves somam 0,8km, já contadas nos 9km do dia",
        "9km", PZ2)
    texto = "\n".join(linhas)
    assert "descanso de 2 minutos trotando leve entre cada tiro" in texto
    assert "200 m" not in texto and "recuperações leves" not in texto

def test_fartlek_descanso_distancia_vira_tempo():
    estr = main.aplicar_descanso_proporcional(
        "Fartlek Leve de Reatividade: 4x 300m Z5 (04:00 a 04:10/km · 14,4–15,0 km/h) "
        "c/ 300m leves Z2 (05:00 a 05:30/km · 10,9–12,0 km/h) entre trechos")
    assert "300m leves" not in estr and "rec" in estr

def test_mini_grafico_opcao_b_altinho_aprovado():
    # Trava da aprovacao de Raul (B+): 54 mm de comprimento, ate 11 mm
    # de altura; leve ~4,4 mm e moderado ~6,9 mm.
    assert main._MINI_GRAFICO_LARGURA == 54
    assert main._MINI_GRAFICO_ALTURA == 11
    assert abs(main._ALTURA_ZONA_GRAFICO["Z2"] * 11 - 4.4) < 0.05
    assert abs(main._ALTURA_ZONA_GRAFICO["Z3"] * 11 - 6.9) < 0.05
    assert main._ALTURA_ZONA_GRAFICO["Z6"] * 11 == 11

    class FakePDF:
        def __init__(self):
            self.rects = []
        def set_fill_color(self, *a): pass
        def set_draw_color(self, *a): pass
        def set_line_width(self, *a): pass
        def rect(self, x, y, w, h, style=""):
            self.rects.append((x, y, w, h))
        def line(self, *a): pass

    pdf = FakePDF()
    main._desenhar_grafico_treino_mini(
        pdf, "3km Aq Z2 + 8x 1000m moderados Z3 c/ 200m leves + 1km Desaq Z1",
        138, 10)
    assert pdf.rects
    assert max(r[3] for r in pdf.rects) >= 6.8
    assert max(r[0] + r[2] for r in pdf.rects) <= 138 + 54 + 0.01
