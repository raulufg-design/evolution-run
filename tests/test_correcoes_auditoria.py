"""Regressões da auditoria de 11/12/2026 (funil/motor)."""
import main
from main import _calcular_zonas_pace, planejar_semanas, montar_estrutura_qualidade


def _pace_min(zona):
    return main.converter_para_minutos(zona.split(" a ")[0])


def test_z2_nunca_mais_rapida_que_pace_prova_maratona_4h():
    # Atual 4:20, alvo 4:00: Z2 (leve) tem de ser mais lenta que o
    # pace da prova-alvo (5:41/km) e que o pace atual (6:10/km).
    z = _calcular_zonas_pace("4:20:00", "42 km", "4:00:00")
    assert _pace_min(z["Z2"]) > 4 * 60 / 42.195
    assert _pace_min(z["Z2"]) > (4 * 60 + 20) / 42.195


def test_z2_acima_do_pace_atual_10km_55_para_45():
    z = _calcular_zonas_pace("55:00", "10 km", "45:00")
    assert _pace_min(z["Z2"]) > 5.5  # pace atual 5:30/km


def test_progressao_maratonista_iniciante_25km():
    semanas = planejar_semanas(25, 20, "42 km", "Iniciante")
    vols = [s["volume"] for s in semanas]
    construcao = [s["volume"] for s in semanas if "Polimento" not in s["fase"]]
    assert vols[0] == 25
    assert max(construcao) == 38  # teto relativo base 1,5x (auditoria 12/12 comprador: pico +69% era extremo)
    # crescimento semanal contido (sem saltos absurdos fora da descarga)
    for a, b in zip(vols, vols[1:]):
        assert b <= max(a + 8, round(a * 1.35))  # retomada pós-descarga volta ao patamar


def test_longao_coerente_no_pico():
    semanas = planejar_semanas(25, 20, "42 km", "Iniciante")
    pico = max(s["volume"] for s in semanas if "Polimento" not in s["fase"])
    vols = main.distribuir_volumes_proporcionais(
        pico, ["Terça", "Quinta", "Sábado", "Domingo"], "Domingo",
        "Terça", "Quinta", "Sábado", "Iniciante", "Fase Específica", "42 km")
    assert vols["Domingo"] == 14  # 16/12: fracao igual 4-7 dias (sem paradoxo); 14/38=37% no pico
    assert sum(vols.values()) == pico  # semana exibida fecha o planejado


def test_sem_subbloco_leve_tres_partes():
    # Raul 16/12: só aquecimento, parte principal e desaquecimento;
    # excedente leve alonga aq/desaq, nunca vira sub-bloco interno.
    vol, estr = montar_estrutura_qualidade(15, 2, "8x 200m", "06:00", "06:30")
    assert vol == 15
    assert "Aq progressivo" in estr and "Desaq" in estr
    assert "Rodagem Leve" not in estr


def test_dor_reduz_pico_e_crescimento():
    sem_dor = planejar_semanas(25, 20, "42 km", "Iniciante")
    com_dor = planejar_semanas(25, 20, "42 km", "Iniciante", dor_atual=True)
    pico = lambda ss: max(s["volume"] for s in ss if "Polimento" not in s["fase"])
    assert pico(com_dor) < pico(sem_dor)
