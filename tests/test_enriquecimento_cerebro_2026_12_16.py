"""Enriquecimento do cérebro especialista (16/12/2026).

Literatura triada: pico de sessão, piramidal p/ amador, força,
combustível/calor, predição corrigida, dor diferenciada,
talk test/PSE, iniciante flexível/retorno/aderência.
"""
from types import SimpleNamespace

import main


def _ficha(**kw):
    base = dict(distancia="42 km", experiencia="Intermediário",
                volume_semanal=45, dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
                dia_longo="Domingo", tempo_atual="4:00:00", tempo_alvo="3:45:00",
                dor_atual=False, fortalecimento="1x")
    base.update(kw)
    return SimpleNamespace(**base)


def test_trava_pico_corta_e_cria_semana_ponte():
    vols = {"Terça": 8, "Quinta": 10, "Sábado": 6, "Domingo": 20}
    novos, info = main.aplicar_trava_pico_sessao(vols, 15)
    assert info["teto_km"] == 16
    assert max(novos.values()) <= 16
    assert info["cortado_km"] == 4
    # Excedente redistribui só até o teto; o resto não entra.
    assert sum(novos.values()) <= sum(vols.values())


def test_trava_pico_prova_e_excecao_e_sem_historico_nao_inventa():
    assert main.teto_pico_sessao_km(15, semana_prova=True) is None
    vols, info = main.aplicar_trava_pico_sessao({"Domingo": 32}, None)
    assert vols["Domingo"] == 32 and info["teto_km"] is None


def test_piramidal_padrao_amador_polarizado_so_variante():
    assert main.distribuicao_padrao_cerebro(_ficha(), "evolucao")["modelo"] == "piramidal"
    experiente = main.distribuicao_padrao_cerebro(
        _ficha(volume_semanal=85), "experiente")
    assert "variante polarizada opcional" in experiente["modelo"]


def test_modulo_forca_separado_e_adaptado():
    assert "módulo separado" in main.modulo_forca_cerebro(_ficha())["texto"]
    iniciante = main.modulo_forca_cerebro(_ficha(experiencia="Iniciante"))
    assert "técnico e submáximo" in iniciante["texto"]
    dor = main.modulo_forca_cerebro(_ficha(tipo_dor="tendinea"))
    assert "sem pliometria" in dor["texto"]
    polimento = main.modulo_forca_cerebro(_ficha(), "Polimento (Tapering)", 1)
    assert "sem carga nova" in polimento["texto"]


def test_combustivel_por_duracao_e_calor():
    assert main.combustivel_longo_cerebro(45)["alvo_g_h"] == 0
    assert main.combustivel_longo_cerebro(180, "42 km", 8)["alvo_g_h"] == 75
    assert "60-90 g/h" in main.combustivel_longo_cerebro(180, "42 km", 8)["texto"]
    quente = main.ajuste_calor_cerebro(_ficha(calor_prova="muito_quente"))
    assert quente["ajuste_pct"] == -4 and "10-14 dias" in quente["texto"]


def test_predicao_maratona_corrigida_por_volume_e_pacing():
    baixo = main.predicao_e_pacing_cerebro(_ficha(volume_semanal=35))
    alto = main.predicao_e_pacing_cerebro(_ficha(volume_semanal=80))
    assert baixo["correcao_pct"] > alto["correcao_pct"]
    assert "primeiros 5 km" in baixo["texto"] and "2%" in baixo["texto"]


def test_dor_diferenciada_tendao_vs_osso():
    ossea = main.dor_diferenciada_cerebro(_ficha(tipo_dor="ossea_focal"))
    assert ossea["nivel"] == "trava_dura" and ossea["bloqueia_qualidade"]
    tendao = main.dor_diferenciada_cerebro(
        _ficha(tipo_dor="tendinea", dor_escala=3))
    assert tendao["nivel"] == "monitorada" and "≤5/10" in tendao["texto"]
    forte = main.dor_diferenciada_cerebro(
        _ficha(tipo_dor="tendinea", dor_escala=8))
    assert forte["nivel"] == "reduzir_e_encaminhar"


def test_talk_test_pse_retorno_iniciante_aderencia():
    ancoras = main.ancoras_campo_cerebro()
    assert "frases completas" in ancoras["leve"]
    assert "PSE 6-7/10" in ancoras["limiar"]
    retorno = main.retorno_e_aderencia_cerebro(
        _ficha(pausa_recente="mais_14d", experiencia="Iniciante"))
    assert retorno["fator_volume_inicial"] == 0.65
    assert "repetir a semana sem punição" in retorno["aderencia"]


def test_semana_enriquecida_no_resumo_e_trava_aplicada():
    # maior_distancia declarada: fora da construcao 28-30, a
    # trava generica de pico (+10%) e o que esta em teste.
    ficha = _ficha(maior_sessao_30d_km=12, maior_distancia="maratona_mais")
    zonas = main._calcular_zonas_pace(ficha.tempo_atual, ficha.distancia,
                                      ficha.tempo_alvo)
    info = {"semana": 8, "fase": "Fase Específica", "volume": 55,
            "semanas_faltando": 8, "descarga": False,
            "semana_prova": False, "fator_longao": 1.0,
            "maior_sessao_30d_km": 12}
    tabela, _vol, resumo = main.montar_tabela_semana_detalhada(
        info, ficha, zonas)
    vols = [float(t["Treino"].replace("km", "")) for t in tabela]
    assert max(vols) <= 13  # teto 12*1,10 arredondado p/ baixo
    for chave in ("distribuicao_padrao", "trava_pico_sessao", "modulo_forca",
                  "combustivel_longo", "ajuste_calor", "predicao_pacing",
                  "dor_diferenciada", "ancoras_campo", "retorno_aderencia"):
        assert chave in resumo


def test_nao_incorpora_descartados_como_regra():
    textos = " ".join([
        main.distribuicao_padrao_cerebro(_ficha())["texto"],
        main.modulo_forca_cerebro(_ficha())["texto"],
        main.ancoras_campo_cerebro()["texto"],
    ]).lower()
    for proibido in ("double-threshold", "train-low", "acwr", "180 spm",
                     "sauna"):
        assert proibido not in textos
