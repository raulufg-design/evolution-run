"""Verificação como comprador 12/12/2026 — correções do motor.

Propriedades (não exemplos soltos) sobre grade de perfis:
descarga exibida sem colapso e retorno sem salto, taper gradual,
semana 1 = volume declarado, dose experiente com teto absoluto e
recuperações contadas, faixa de pace-alvo estreita, bloco de
pace-prova contado como exposição (só 5+ dias), textos dor/base
certos, sem "0 km Aq", sem "contínuo em blocos", pré-longo só na
véspera, distâncias quiz = geração (3/15 km), defaults neutros e
janela de correção exata na venda.
"""
import random
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from main import (
    _calcular_zonas_pace, calcular_perfil_corredor,
    montar_estrutura_qualidade, montar_tabela_semana_detalhada,
    planejar_semanas,
)

RAIZ = Path(__file__).resolve().parent.parent
DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def ficha(**kw):
    base = dict(
        distancia="21 km", experiencia="Intermediário (Melhorar Tempo)",
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", tempo_atual="1:50:00", tempo_alvo="1:42:00",
        volume_semanal=40, dor_atual=False, idade=35,
        anos_corrida="2a_5a", fortalecimento="1x", lesao_12m="nao",
        maior_distancia="15_21km", regularidade="quase_todas",
        metodologia_escolhida=None, data_prova="2027-03-14")
    base.update(kw)
    return SimpleNamespace(**base)


PERFIS = {
    "iniciante": ficha(
        distancia="10 km", experiencia="Iniciante (Completar a Prova)",
        volume_semanal=15, tempo_atual="1:05:00", tempo_alvo="58:00",
        anos_corrida="menos_6m", fortalecimento="nao",
        maior_distancia="10km", regularidade="metade",
        dias_treino=["Terça", "Quinta", "Domingo"]),
    "intermediario": ficha(),
    "experiente6": ficha(
        distancia="42 km", experiencia="Avançado (Alta Performance)",
        volume_semanal=65, tempo_atual="3:10:00", tempo_alvo="2:59:00",
        anos_corrida="mais_5a", fortalecimento="2x_mais",
        maior_distancia="maratona_mais",
        dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Domingo"]),
    "experiente7": ficha(
        distancia="42 km", experiencia="Avançado (Alta Performance)",
        volume_semanal=75, tempo_atual="2:56:12", tempo_alvo="2:50:00",
        anos_corrida="mais_5a", fortalecimento="2x_mais",
        maior_distancia="maratona_mais", dias_treino=DIAS[:],
        data_prova="2027-04-11"),
    "dor": ficha(dor_atual=True, lesao_12m="com_dor"),
    "base_sem_dor": ficha(
        distancia="5 km", experiencia="Iniciante (Completar a Prova)",
        volume_semanal=12, tempo_atual="32:00", tempo_alvo="29:00",
        anos_corrida="comecando", fortalecimento="nao",
        maior_distancia="ate_5km", regularidade="metade",
        dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado", idade=35),
}


def ciclo(f, semanas=16, semente=42):
    zonas = _calcular_zonas_pace(f.tempo_atual, f.distancia, f.tempo_alvo)
    perfil = calcular_perfil_corredor(f)
    rng = random.Random(semente)
    return [(info, *montar_tabela_semana_detalhada(info, f, zonas, rng=rng))
            for info in planejar_semanas(
                f.volume_semanal, semanas, f.distancia, f.experiencia,
                dor_atual=f.dor_atual, perfil=perfil["perfil"],
                idade=f.idade, n_dias=len(f.dias_treino),
                pace_longo_seg_km=(main.converter_para_minutos(f.tempo_atual) * 60
                                   / main.distancias[f.distancia] * 1.15))]


# ---------------------------------------------------------- volume
@pytest.mark.parametrize("nome", list(PERFIS))
def test_semana1_igual_volume_declarado(nome):
    f = PERFIS[nome]
    info, _tab, vol, _res = ciclo(f)[0]
    assert info["volume"] == f.volume_semanal
    assert vol == f.volume_semanal, (nome, vol, f.volume_semanal)


@pytest.mark.parametrize("nome", list(PERFIS))
def test_exibido_fecha_planejado_sem_colapso(nome):
    for info, _tab, vol, _res in ciclo(PERFIS[nome]):
        if info["semana_prova"]:
            # Treino da semana da prova (prova fora da soma) também
            # não colapsa: pelo menos 70% do planejado.
            assert vol >= 0.70 * info["volume"], (nome, info, vol)
        else:
            assert vol >= 0.92 * info["volume"], (nome, info, vol)


@pytest.mark.parametrize("nome", list(PERFIS))
def test_descarga_descarrega_e_retorno_sem_salto(nome):
    semanas = ciclo(PERFIS[nome])
    for i, (info, _t, vol, res) in enumerate(semanas):
        if not info["descarga"]:
            continue
        anterior = semanas[i - 1][2]
        assert vol < anterior, (nome, info, vol, anterior)
        assert vol >= 0.72 * anterior, (nome, info, vol, anterior)
        # Dose da descarga cortada de verdade.
        assert res["qualidade_km"] <= 6.5, (nome, info, res)
        assert res["qualidade_pct"] <= 10, (nome, info, res)
        if i + 1 < len(semanas) and "Polimento" not in semanas[i + 1][0]["fase"]:
            retorno = semanas[i + 1][2]
            assert retorno <= vol * 1.25, (nome, info, vol, retorno)


@pytest.mark.parametrize("nome", list(PERFIS))
def test_taper_gradual_sem_colapso(nome):
    semanas = ciclo(PERFIS[nome])
    construcao = [vol for info, _t, vol, _r in semanas
                  if "Polimento" not in info["fase"]]
    pico = max(construcao)
    taper = [(info, vol) for info, _t, vol, _r in semanas
             if "Polimento" in info["fase"]]
    assert taper[0][1] >= 0.45 * pico  # Raul 13/12: polimento com menos dias/volume, (nome, taper, pico)
    for (info_a, vol_a), (info_b, vol_b) in zip(taper, taper[1:]):
        if info_b["semana_prova"]:
            # Semana da prova: treino + distância da prova fecha
            # perto da semana anterior, sem despencar.
            dist = main.distancias[PERFIS[nome].distancia]
            assert vol_b >= 0.20 * vol_a, (nome, taper)
            assert vol_b + dist >= 0.45 * vol_a, (nome, taper)
        else:
            assert vol_b >= 0.65 * vol_a, (nome, taper)
            assert vol_b < vol_a, (nome, taper)


def test_pico_relativo_contido():
    for nome, f in PERFIS.items():
        pico = max(info["volume"] for info, _t, _v, _r in ciclo(f)
                   if "Polimento" not in info["fase"])
        assert pico <= round(f.volume_semanal * 1.55) + 1, (nome, pico)
    # O caso da auditoria: experiente 65 km não vai a 110 (+69%).
    pico = max(info["volume"] for info, _t, _v, _r in ciclo(PERFIS["experiente6"]))
    assert pico <= 98


# ------------------------------------------------- qualidade/dose
@pytest.mark.parametrize("nome", list(PERFIS))
def test_exposicoes_contadas_e_bloco_so_5_mais_dias(nome):
    f = PERFIS[nome]
    teto_exp = 1 if len(f.dias_treino) <= 4 else 2
    for info, tab, _vol, res in ciclo(f):
        assert res["exposicoes_qualidade"] <= teto_exp, (nome, info, res)
        assert res["estimulos_qualidade"] == res["exposicoes_qualidade"]
        if res["bloco_pace_prova_km"] > 0:
            # Bloco entra no contador: 5+ dias estímulo+bloco=2;
            # <=4 dias (21/42 km, P1) bloco é a exposição única.
            if len(f.dias_treino) >= 5:
                assert res["exposicoes_qualidade"] == 2, (nome, info, res)
            else:
                assert f.distancia in ("21 km", "42 km"), (nome, info)
                assert res["exposicoes_qualidade"] == 1, (nome, info, res)
            assert any("pace de prova" in t["Estrutura"] for t in tab)
        assert res["qualidade_pct"] <= 20, (nome, info, res)


@pytest.mark.parametrize("nome", list(PERFIS))
def test_dose_sem_extremo_e_recuperacao_contada(nome):
    for info, tab, _vol, _res in ciclo(PERFIS[nome]):
        for t in tab:
            estr = t["Estrutura"]
            # Nenhum limiar contínuo/fracionado acima de 9 km.
            for m in re.finditer(r"(\d+(?:,\d+)?)km contínuos em Ritmo de Limiar", estr):
                assert float(m.group(1).replace(",", ".")) <= 8.0, estr
            for m in re.finditer(r"(\d+)x (\d+)m .*Limiar", estr):
                assert int(m.group(1)) * int(m.group(2)) <= 9000, estr
            # Tiros de 400 m: no máximo 15 repetições (6 km de VO2).
            for m in re.finditer(r"(\d+)x 400m", estr):
                assert int(m.group(1)) <= 15, estr
            # Recuperação entre repetições é contada no dia.
            if "leves entre repetições" in estr or "leves entre trechos" in estr:
                assert "já contadas" in estr, estr


def test_estrutura_soma_com_recuperacao_e_sem_aq_zero():
    vol, estr = montar_estrutura_qualidade(
        12, 5.6, "Tiros: 14x 400m (04:00/km) c/ 200m leves entre repetições",
        "05:30/km", "06:00/km", rec_km=2.6)
    assert vol == 12
    assert "já contadas nos 12km do dia" in estr
    assert "0km Aq" not in estr and "0 km Aq" not in estr


@pytest.mark.parametrize("nome", list(PERFIS))
def test_textos_sem_contradicao(nome):
    f = PERFIS[nome]
    for info, tab, _vol, _res in ciclo(f):
        for t in tab:
            estr = t["Estrutura"]
            assert "0km Aq" not in estr and "0 km Aq" not in estr, estr
            # "Contínuo" nunca descrito "em blocos".
            assert not re.search(r"Contínuo[^+]*em blocos", estr), estr
            # Pré-longo só na véspera do longo no calendário.
            if "Pré-Longo" in estr:
                assert (main.dias_semana_ordem[f.dia_longo]
                        - main.dias_semana_ordem[t["Dia"]]) % 7 == 1, (t, f.dia_longo)


def test_texto_dor_e_base_certos():
    textos_dor = " ".join(
        t["Estrutura"] + " " + res["rotulo"]
        for _i, tab, _v, res in ciclo(PERFIS["dor"]) for t in tab)
    assert "enquanto houver dor" in textos_dor
    # Com dor, nenhum dia promete strides (só "sem strides").
    for _i, tab, _v, _r in ciclo(PERFIS["dor"]):
        for t in tab:
            assert "80m strides" not in t["Estrutura"], t
            assert "Base inicial" not in t["Estrutura"], t
    textos_base = " ".join(
        t["Estrutura"] + " " + res["rotulo"]
        for _i, tab, _v, res in ciclo(PERFIS["base_sem_dor"]) for t in tab)
    assert "Base inicial" in textos_base
    assert "enquanto houver dor" not in textos_base


def test_faixa_pace_alvo_estreita():
    for tempo, dist, alvo in [("3:10:00", "42 km", "2:59:00"),
                              ("1:50:00", "21 km", "1:42:00"),
                              ("25:00", "5 km", "23:30")]:
        faixa = _calcular_zonas_pace(tempo, dist, alvo)["Alvo"]
        paces = re.findall(r"(\d+):(\d\d) a (\d+):(\d\d)/km", faixa)
        assert paces, faixa
        a, b, c, d = map(int, paces[0])
        assert (c * 60 + d) - (a * 60 + b) <= 6, faixa


# ------------------------------------------------ quiz/venda/geração
@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


@pytest.mark.parametrize("objetivo,tempo_dist,tempo", [
    ("3 km", "3 km", "15:00"), ("15 km", "15 km", "1:20:00"),
    ("3 km", "15 km", "1:20:00"), ("15 km", "3 km", "15:00"),
])
def test_quiz_aceita_3_e_15_km(client, objetivo, tempo_dist, tempo):
    resp = client.post("/amostra", json={
        "objetivo": objetivo, "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma", "idade_faixa": "30_39",
        "tempo_distancia": tempo_dist, "tempo_recente": tempo})
    assert resp.status_code == 200, resp.text
    assert resp.json()["distancia"] == objetivo


def test_paginas_distancias_janela_e_defaults():
    venda = (RAIZ / "venda.html").read_text(encoding="utf-8")
    for dist in ("3 km", "5 km", "10 km", "15 km", "21 km", "42 km"):
        assert f"'{dist}'" in venda, dist
    assert "Janela de correção de 30 minutos" in venda
    assert "O mesmo código gera de novo por 30 minutos, sem custo" in venda

    index = (RAIZ / "gerar.html").read_text(encoding="utf-8")
    # Nenhum default empurrando perfil: selected só em placeholder
    # vazio, nenhum dia pré-marcado, volume sem valor pronto.
    for m in re.finditer(r'<option value="([^"]*)" selected>', index):
        assert m.group(1) == "", m.group(0)
    assert not re.search(r'id="d-\w+" value="[^"]+" checked', index)
    assert 'id="volume_semanal" required min="5" max="200" value=' not in index
    assert "Selecione seu nível" in index
