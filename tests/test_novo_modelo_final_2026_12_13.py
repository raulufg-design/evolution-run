"""Correções finais do comparativo (13/12): polimento com 1 qualidade,
ativação com strides na semana da prova, PDF enxuto e novo modelo
na amostra e no exemplo."""
import base64
import os
import subprocess
from datetime import date, timedelta

from fastapi.testclient import TestClient

import main
from main import app
from tests.test_motor_v2 import PERFIS, _semanas


def test_polimento_uma_qualidade_so():
    for nome, ficha in PERFIS.items():
        for info, _tabela, _vol in _semanas(ficha):
            if "Polimento" in info["fase"] and not info["semana_prova"]:
                _t, _v, resumo = main.montar_tabela_semana_detalhada(
                    info, ficha, main._calcular_zonas_pace(
                        ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo))
                assert resumo["estimulos_qualidade"] <= 1, (nome, info, resumo)


def test_semana_prova_ativacao_com_strides():
    ficha = PERFIS["meia"]
    for info, tabela, _vol in _semanas(ficha):
        if info["semana_prova"]:
            textos = " ".join(t["Estrutura"] for t in tabela
                              if not t["Treino"].startswith("0")
                              and "PROVA" not in t["Treino"])
            assert "strides" in textos, tabela
            assert "educativos" not in textos


def test_amostra_novo_modelo_tres_partes():
    cliente = TestClient(app)
    r = cliente.post("/amostra", json={
        "objetivo": "21 km", "nivel": "avancado", "rotina": "forte",
        "dias_treino": ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
        "dor": "nenhuma", "idade_faixa": "30_39", "tempo_distancia": "21 km",
        "tempo_recente": "1:31:00",
    })
    assert r.status_code == 200, r.text
    visiveis = [t for t in r.json()["semana"]["treinos"] if t.get("visivel")]
    assert visiveis and all(t.get("blocos") for t in visiveis)
    junto = "\n".join(t["estrutura"] for t in visiveis)
    assert "Parte principal:" in junto
    assert "Pace " in junto and "Velocidade " in junto
    assert "educativos" not in junto and "volta calma" not in junto.lower()
    # Bloqueados continuam sem vazar estrutura.
    for t in r.json()["semana"]["treinos"]:
        if not t.get("visivel"):
            assert "estrutura" not in t and "blocos" not in t


def test_exemplo_pdf_novo_modelo():
    caminho = os.path.join(os.path.dirname(main.__file__),
                           "amostra-planilha.pdf.b64")
    pdf = base64.b64decode(open(caminho, "rb").read())
    assert pdf[:5] == b"%PDF-"
    texto = subprocess.run(
        ["pdftotext", "-", "-"], input=pdf,
        capture_output=True, check=True).stdout.decode("utf-8", "ignore")
    assert "Parte principal:" in texto
    assert "Pace " in texto and "Velocidade " in texto
    assert "AVISO IMPORTANTE" in texto
    assert "educativos" not in texto
    assert "volta calma" not in texto.lower()
