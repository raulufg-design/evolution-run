"""FB-C3 (Fase Brutal, 22/12/2026) — trava da distância da prova em
milhas no PDF EN.

O defeito (achado pelo confronto com IA auxiliar e reproduzido no
PDF público): o cartão do dia da prova e a célula da prova no
resumo do ciclo exibiam "26.10 mi" para a maratona — a conversão
usava os 42,0 km nominais lidos do texto do treino (_parse_km),
enquanto capa e dados do atleta já usavam a distância exata via
_race_km (42,195 km = 26.22 mi). A meia sofria do mesmo: 21,0 km
rendia "13.05 mi" onde o certo é 21,0975 km = 13.11 mi. 5/10/15 km
não têm distância fracionada — nominal e exata coincidem.

A correção mora no adaptar (gerar_pdf_en.adaptar_plano_real): a
sessão RACE passa a carregar a distância exata da ficha. Distâncias
de TREINO seguem o valor do texto (um longo de 21,0 km continua
13.05 mi — é treino, não é a prova).

Estas travas cobrem a classe inteira: as 5 distâncias vendidas,
nos dados adaptados (a fonte dos dois pontos de render) e no PDF
EN renderizado de 21 e 42 km.
"""
import os
import re
import subprocess
from datetime import date

import pytest

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

import gerar_pdf_en
import i18n_en
import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes

_EXATA = {"5 km": (5.0, "3.11 mi"), "10 km": (10.0, "6.21 mi"),
          "15 km": (15.0, "9.32 mi"), "21 km": (21.0975, "13.11 mi"),
          "42 km": (42.195, "26.22 mi")}
_TEMPOS = {"5 km": ("35:00", "32:00"), "10 km": ("1:10:00", "1:05:00"),
           "15 km": ("1:45:00", "1:38:00"),
           "21 km": ("2:20:00", "2:10:00"),
           "42 km": ("4:40:00", "4:20:00")}


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 18)


def _ficha(distancia):
    atual, alvo = _TEMPOS[distancia]
    return main.FichaAluno(
        codigo_acesso="FBC3-TRAVA", nome="Trava FB-C3",
        distancia=distancia, idade=35, data_prova="2027-05-16",
        dias_treino=["Segunda", "Terça", "Quinta", "Sábado",
                     "Domingo"],
        dia_longo="Domingo", fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas", tempo_atual=atual,
        tempo_alvo=alvo, volume_semanal=45,
        experiencia="Iniciante", anos_corrida="menos_6m",
        maior_distancia="ate_5km")


@pytest.fixture(scope="module", params=list(_EXATA))
def _adaptado(request):
    antigo = main.date
    main.date = _DataCongelada
    try:
        ficha = _ficha(request.param)
        plano = main._montar_dados_plano(ficha, "FBC3-TRAVA")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        return request.param, adaptado
    finally:
        main.date = antigo


def test_conversao_das_distancias_exatas():
    """A régua da conversão: exata -> milhas exibidas."""
    for rotulo, (km, milhas) in _EXATA.items():
        assert gerar_pdf_en._race_km(rotulo) == km, rotulo
        assert i18n_en.fmt_mi(km) == milhas, rotulo


def test_sessao_da_prova_carrega_a_distancia_exata(_adaptado):
    rotulo, adaptado = _adaptado
    km, milhas = _EXATA[rotulo]
    assert adaptado["distancia_km"] == km  # capa/dados do atleta
    provas = [t for s in adaptado["semanas"] for t in s["treinos"]
              if t["etiqueta"] == "RACE"]
    assert len(provas) == 1, rotulo
    assert provas[0]["distancia_km"] == km, (
        f"{rotulo}: sessão RACE com {provas[0]['distancia_km']} km "
        f"renderia {i18n_en.fmt_mi(provas[0]['distancia_km'])} "
        f"em vez de {milhas}")
    assert i18n_en.fmt_mi(provas[0]["distancia_km"]) == milhas


def test_treino_com_distancia_redonda_nao_vira_prova(_adaptado):
    """Um treino de exatamente 21,0 km num plano de maratona segue
    13.05 mi: só a sessão RACE ganha a distância exata."""
    rotulo, adaptado = _adaptado
    if rotulo != "42 km":
        return
    for s in adaptado["semanas"]:
        for t in s["treinos"]:
            if t["etiqueta"] != "RACE":
                assert t["distancia_km"] != 42.195


@pytest.mark.skipif(
    not __import__("shutil").which("pdftotext"),
    reason="pdftotext (poppler) é necessário para inspecionar o PDF")
@pytest.mark.parametrize("rotulo,errada", [
    ("42 km", "26.10 mi"), ("21 km", "13.05 mi")])
def test_pdf_en_renderiza_a_prova_certa(rotulo, errada):
    antigo = main.date
    main.date = _DataCongelada
    try:
        ficha = _ficha(rotulo)
        plano = main._montar_dados_plano(ficha, "FBC3-TRAVA")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
    finally:
        main.date = antigo
    texto = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=gerar_pdf_en_bytes(adaptado),
        capture_output=True, check=True).stdout.decode(
            "utf-8", "ignore")
    _, milhas = _EXATA[rotulo]
    assert re.search(rf"RACE - {re.escape(milhas)}", texto), rotulo
    assert not re.search(rf"RACE - {re.escape(errada)}", texto), rotulo
    if rotulo == "42 km":
        # Na maratona, nenhum treino tem 42,0 km: o valor errado
        # não pode aparecer em lugar nenhum do PDF.
        assert errada not in texto
