"""Item 2 (18/12/2026): exportações do ciclo localizadas para o
comprador EN — calendário .ics, Garmin .FIT e folha COROS nascem do
MESMO ciclo, em inglês e milhas no texto, pelas rotas espelhadas
/en/export/* e pela página EN. O PT segue byte a byte o de sempre
(regressão guardada aqui e na suíte PT existente).

Usa só códigos de teste (EVO-TEST-*).
"""

import io
import re
import zipfile
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import i18n_en
import main
from exportacao_ciclo import (Passo, Treino, folha_coros,
                              gerar_fit_garmin, gerar_ics)

# Palavras PT que o detector da governança NÃO marca (limite
# heurístico conhecido): a leitura da prova (a) varre também estas,
# como palavra inteira, nas saídas EN.
_PT_SEM_MARCADOR = ("Blocos", "Crescentes", "Retorno", "Desaq",
                    "Soltura", "Cruzeiros", "alongamento")


@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-EXPEN-1", "EVO-TEST-EXPEN-2"])
    return TestClient(main.app)


def _ficha_en(codigo="EVO-TEST-EXPEN-1", **overrides):
    dados = {
        "access_code": codigo,
        "name": "Test Athlete",
        "goal": "10k",
        "current_time": "60:00",
        "goal_time": "50:00",
        "experience": "intermediate",
        "weekly_miles": 18.6,
        "race_date": (date.today() + timedelta(days=112)).isoformat(),
        "training_days": ["Tue", "Thu", "Sat", "Sun"],
        "long_day": "Sun",
        "current_pain": False,
        "age": 35,
        "workout_time": "06:00",
    }
    dados.update(overrides)
    return dados


def _sem_residuo(texto):
    """Detector da governança + palavras PT fora da lista dele."""
    if i18n_en._marcadores_residuo(texto):
        return False
    return not any(re.search(rf"(?<!\w){p}(?!\w)", texto)
                   for p in _PT_SEM_MARCADOR)


def _gerar_en(cliente, **overrides):
    r = cliente.post("/en/generate", json=_ficha_en(**overrides))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-", r.text[:200]
    return r


# --- fluxo do comprador EN -------------------------------------------------

def test_fluxo_en_gera_e_baixa_tudo_em_ingles(cliente):
    _gerar_en(cliente)
    ficha = _ficha_en()

    ics = cliente.post("/en/export/calendar.ics", json=ficha)
    assert ics.status_code == 200
    assert "Personalized_Running_Plan_" in \
        ics.headers["content-disposition"]
    texto = ics.text
    assert "Week 1" in texto and "Semana" not in texto
    assert "Running Plan — Raul Romão" in texto
    assert "//EN" in texto and "PT-BR" not in texto
    assert "Planilha de Corrida" not in texto
    # A varredura de resíduo é sobre CONTEÚDO exibido: as linhas UID
    # são identificador opaco (@planilha.raulromao é o domínio de UID
    # do produto, igual nos dois idiomas — não é texto p/ o comprador).
    conteudo = "\n".join(
        l for l in texto.replace("\r\n ", "").split("\r\n")
        if not l.startswith("UID:"))
    assert _sem_residuo(conteudo), conteudo[:400]

    garmin = cliente.post("/en/export/garmin.zip", json=ficha)
    assert garmin.status_code == 200
    assert "Personalized_Running_Plan_Garmin_" in \
        garmin.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(garmin.content))
    nomes = z.namelist()
    assert "README-GARMIN.txt" in nomes
    assert "LEIA-ME-GARMIN.txt" not in nomes
    leia = z.read("README-GARMIN.txt").decode()
    assert "GARMIN/NewFiles" in leia and "does NOT import" in leia
    fits = [n for n in nomes if n.endswith(".fit")]
    assert len(fits) >= 40
    assert any("_Tuesday" in n or "_Thursday" in n
               or "_Saturday" in n or "_Sunday" in n for n in fits)

    coros = cliente.post("/en/export/coros.txt", json=ficha)
    assert coros.status_code == 200
    assert "Personalized_Running_Plan_COROS_" in \
        coros.headers["content-disposition"]
    assert "Workout Library" in coros.text
    assert "Biblioteca de Treinos" not in coros.text
    assert "Week 1" in coros.text and "/mi" in coros.text
    assert _sem_residuo(coros.text), coros.text[:400]


def test_en_export_antes_de_gerar_401_em_ingles(cliente):
    for rota in ("/en/export/calendar.ics", "/en/export/garmin.zip",
                 "/en/export/coros.txt"):
        r = cliente.post(rota, json=_ficha_en())
        assert r.status_code == 401
        assert "Downloads are released" in r.json()["detail"]


def test_pagina_en_tem_botoes_de_download(cliente):
    html = cliente.get("/en").text
    for trecho in ('id="pos-geracao"', "/en/export/calendar.ics",
                   "/en/export/garmin.zip", "/en/export/coros.txt",
                   "GARMIN/NewFiles", "no extra code spent"):
        assert trecho in html, trecho


# --- módulo: parâmetros novos com default PT --------------------------------

_TREINO = Treino(
    data=date(2026, 12, 15), titulo="Week 3 · Tuesday — 6.21 mi · Reps",
    descricao="Main set in English.", duracao_min=70,
    passos=[Passo("Warm-up", ("tempo", 900), "aquecimento"),
            Passo("800m reps", ("distancia", 800), "ativo",
                  pace_s_km=(255, 265), repeticoes=6),
            Passo("Cool-down", ("tempo", 600), "desaquecimento")])


def test_folha_coros_en_pace_milhas_e_rotulos():
    folha = folha_coros(_TREINO, "en")
    assert "Workout Library" in folha
    assert "Warm-up" in folha and "Cooldown" in folha
    # pace 255–265 s/km -> 6:50–7:06/mi
    assert "6:50/mi" in folha and "7:06/mi" in folha
    assert "/km" not in folha
    # distância de passo fica em metros (dose programada, como no PDF EN)
    assert "800 m" in folha


def test_folha_coros_pt_default_intacta():
    folha = folha_coros(_TREINO)
    assert "Biblioteca de Treinos" in folha
    assert "4:15/km a 4:25/km" in folha


def test_ics_prodid_parametrizado_e_default_pt():
    from datetime import datetime, timezone
    agora = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    padrao = gerar_ics([_TREINO], agora=agora).decode()
    assert "PRODID:-//Raul Romao//Planilha de Corrida//PT-BR" in padrao
    en = gerar_ics([_TREINO], agora=agora,
                   nome_calendario="Running Plan — Raul Romão",
                   prodid="-//Raul Romao//Running Plan//EN").decode()
    assert "PRODID:-//Raul Romao//Running Plan//EN" in en
    assert "X-WR-CALNAME:Running Plan — Raul Romão" in en


def test_fit_en_estrutura_e_crc():
    from datetime import datetime, timezone
    agora = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    fit = gerar_fit_garmin(_TREINO, agora=agora)
    assert fit[8:12] == b".FIT"
    from exportacao_ciclo import _fit_crc
    assert int.from_bytes(fit[-2:], "little") == _fit_crc(fit[14:-2])
    assert b"Week 3" in fit


# --- paridade de dose PT×EN (mesma sessão, números iguais) ------------------

def test_treinos_en_mesma_dose_do_pt():
    ficha = main.FichaAluno(
        codigo_acesso="ENUM", nome="Atleta Teste", distancia="10 km",
        tempo_atual="60:00", tempo_alvo="50:00",
        experiencia="Intermediário", volume_semanal=30,
        data_prova=(date.today() + timedelta(days=112)).isoformat(),
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", idade=35)
    plano = main._montar_dados_plano(ficha, "ENUM")
    pt = main._treinos_do_plano(ficha, plano)
    en = main._treinos_do_plano(ficha, plano, "en")
    assert len(pt) == len(en) and len(pt) >= 40
    for a, b in zip(pt, en):
        assert a.data == b.data and a.duracao_min == b.duracao_min
        assert len(a.passos) == len(b.passos)
        for pa, pb in zip(a.passos, b.passos):
            assert pa.duracao == pb.duracao
            assert pa.intensidade == pb.intensidade
            assert pa.pace_s_km == pb.pace_s_km
            assert pa.repeticoes == pb.repeticoes
        assert _sem_residuo(b.titulo), b.titulo
        assert _sem_residuo(b.descricao), b.descricao[:200]
        for pb in b.passos:
            assert _sem_residuo(pb.nome), pb.nome
