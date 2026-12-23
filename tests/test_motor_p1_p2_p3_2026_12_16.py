"""Correções P1/P2/P3 da auditoria motor x literatura (16/12/2026).

P1: VO2 longo alternado com limiar no estímulo único <=4 dias
(3/5/10 km); bloco de durabilidade alternado <=4 dias (21/42 km).
P2: rotação por objetivo com memória de bloco, pesos por distância,
resumo em três faixas leve/moderado/forte.
P3: strides sistemáticos na base, texto explícito de blocos, taper
mais leve, trava de intensidade do iniciante.
Quiz: entrada /venda pela distância (pergunta 1 visível).
"""
import random
import re
from pathlib import Path
from types import SimpleNamespace

from main import (
    _banco_estimulos, _calcular_zonas_pace, _objetivo_da_semana,
    _reescrever_dose, calcular_perfil_corredor, escolher_estimulos_qualidade,
    montar_tabela_semana_detalhada, planejar_semanas,
)

RAIZ = Path(__file__).resolve().parents[1]


def ficha(distancia, volume, tempo_atual, tempo_alvo, dias=4,
          experiencia="Intermediário", dor=False):
    dias_lista = ["Terça", "Quinta", "Sábado", "Domingo"][:dias] \
        if dias <= 4 else ["Segunda", "Terça", "Quarta", "Quinta",
                           "Sábado", "Domingo"][:dias]
    return SimpleNamespace(
        distancia=distancia, experiencia=experiencia,
        volume_semanal=volume, dias_treino=dias_lista,
        dia_longo=dias_lista[-1], tempo_atual=tempo_atual,
        tempo_alvo=tempo_alvo, data_prova="2027-04-11",
        dor_atual=dor, idade=35, anos_corrida="2a_5a",
        fortalecimento="1x", lesao_12m="nao",
        maior_distancia="15_21km", regularidade="quase_todas",
        metodologia_escolhida=None)


def ciclo(f, semanas=17, semente=42):
    zonas = _calcular_zonas_pace(f.tempo_atual, f.distancia, f.tempo_alvo)
    perfil = calcular_perfil_corredor(f)
    rng = random.Random(semente)
    return [(info, *montar_tabela_semana_detalhada(info, f, zonas, rng=rng))
            for info in planejar_semanas(
                f.volume_semanal, semanas, f.distancia, f.experiencia,
                dor_atual=f.dor_atual, perfil=perfil["perfil"],
                idade=f.idade, n_dias=len(f.dias_treino))]


def especificas(f, **kw):
    return [(i, t, total, r) for i, t, total, r in ciclo(f, **kw)
            if "Específica" in i["fase"] and not i["descarga"]]


# ---------------------------------------------------------------- P1
def test_rotacao_objetivo_por_distancia():
    for dist, esperado in [("3 km", {"vo2", "limiar", "ritmo"}),
                           ("42 km", {"limiar", "ritmo"})]:
        objetivos = {_objetivo_da_semana(sem, "Fase Específica", dist,
                                         "Intermediário", "evolucao")
                     for sem in range(1, 9)}
        assert objetivos == esperado
    # Travas: descarga, conservador, base e iniciante não rotacionam.
    assert _objetivo_da_semana(7, "Fase Específica", "5 km",
                               "Intermediário", "evolucao",
                               descarga=True) is None
    assert _objetivo_da_semana(7, "Fase Específica", "5 km",
                               "Iniciante", "evolucao") is None
    assert _objetivo_da_semana(7, "Base Aeróbica", "5 km",
                               "Intermediário", "evolucao") is None


def test_unico_4dias_curta_tem_vo2_longo_e_limiar():
    for dist, vol, atual, alvo in [("3 km", 30, "13:30", "12:45"),
                                   ("5 km", 35, "24:00", "22:30"),
                                   ("10 km", 40, "50:00", "47:00")]:
        semanas = especificas(ficha(dist, vol, atual, alvo))
        textos = " ".join(tr["Estrutura"] for _, t, _, _ in semanas
                          for tr in t)
        assert re.search(r"Tiros (800|1000)m \(VO2|Sustentação", textos), dist
        assert "Limiar" in textos, dist
        for info, tabela, total, resumo in semanas:
            assert resumo["exposicoes_qualidade"] <= 1, (dist, info)
            assert resumo["qualidade_pct"] <= 20, (dist, info, resumo)
            assert resumo["forte_km"] + resumo["moderado_km"] == \
                resumo["qualidade_km"] or abs(
                    resumo["forte_km"] + resumo["moderado_km"]
                    - resumo["qualidade_km"]) <= 0.11


def test_durabilidade_4dias_meia_e_maratona_alterna():
    for dist, vol, atual, alvo in [("21 km", 45, "1:50:00", "1:44:00"),
                                   ("42 km", 55, "3:40:00", "3:30:00")]:
        semanas = especificas(ficha(dist, vol, atual, alvo))
        blocos = [r for _, _, _, r in semanas
                  if r["bloco_pace_prova_km"] > 0]
        assert len(blocos) >= 2, (dist, [r["bloco_pace_prova_km"]
                                         for _, _, _, r in semanas])
        for info, tabela, total, resumo in semanas:
            assert resumo["exposicoes_qualidade"] <= 1, (dist, info)
            assert resumo["qualidade_pct"] <= 20
        # Semana de bloco: dia forte vira leve (exposição única).
        for info, tabela, total, resumo in semanas:
            if resumo["bloco_pace_prova_km"] > 0:
                textos = [tr["Estrutura"] for tr in tabela]
                assert any("Longo específico" in t for t in textos)
                assert any("semana de durabilidade" in t for t in textos)


# ---------------------------------------------------------------- P2
def test_resumo_tres_faixas_base_piramidal():
    f = ficha("10 km", 40, "50:00", "47:00")
    bases = [(i, r) for i, _, _, r in ciclo(f)
             if "Base" in i["fase"] and not i["descarga"]]
    assert bases
    for info, resumo in bases:
        assert resumo["leve_pct"] + resumo["moderado_pct"] \
            + resumo["forte_pct"] == 100
        assert "moderado" in resumo["distribuicao_texto"]
    assert any("Base piramidal" in r["rotulo"] for _, r in bases)


def test_pesos_por_distancia_favorecem_identidade():
    # Com a mesma semente, maratona sorteia menos VO2 que 5 km no
    # secundário complementar ao longo de muitas semanas simuladas.
    def conta_vo2(dist):
        rng = random.Random(7)
        total = 0
        for sem in range(1, 81):
            p, s = escolher_estimulos_qualidade(
                sem, "Fase Específica", dist, "Intermediário",
                "06:00", "05:30", "05:00", "04:40", "04:20", rng=rng,
                volume_semana=50, perfil="evolucao")
            total += (p["objetivo"] == "vo2") + (s["objetivo"] == "vo2")
        return total
    assert conta_vo2("42 km") < conta_vo2("5 km")


# ---------------------------------------------------------------- P3
def test_strides_sistematicos_na_base_com_lastro():
    f = ficha("21 km", 45, "1:50:00", "1:44:00", dias=5)
    bases = [(i, t) for i, t, _, _ in ciclo(f)
             if "Base" in i["fase"] and not i["descarga"]]
    assert bases
    for info, tabela in bases:
        com_strides = [tr for tr in tabela if "strides" in tr["Estrutura"]]
        assert com_strides, (info, tabela)


def test_texto_blocos_explicito():
    est = {"objetivo": "ritmo", "dist_parte": 4.5,
           "desc_parte": "Blocos de Ritmo: 4,5km em blocos de ritmo Z4",
           "rec_km": 0.0}
    novo = _reescrever_dose(est, 5.7, "05:30", "05:00", "04:40", "04:20")
    assert re.search(r"\d+x \d+m em Z4", novo["desc_parte"])
    assert "em blocos de ritmo" not in novo["desc_parte"]


def test_taper_ativacao_no_maximo_6_repeticoes():
    est = {"objetivo": "ativacao", "dist_parte": 2.0,
           "desc_parte": "Ativação Curta: 6x 200m em ritmo de prova",
           "rec_km": 1.0}
    novo = _reescrever_dose(est, 1.6, "05:30", "05:00", "04:40", "04:20")
    reps = int(re.search(r"(\d+)x", novo["desc_parte"]).group(1))
    assert reps <= 6


def test_iniciante_sem_z5_z6_no_especifico():
    # Paces sentinela: Z4=05:00, Z5=04:40, Z6=04:20.
    for dist in ("5 km", "42 km"):
        primario, secundario = _banco_estimulos(
            "Fase Específica", dist, "Iniciante",
            "06:00", "05:30", "05:00", "04:40", "04:20")
        textos = " ".join(e["desc_parte"] for e in primario + secundario)
        assert "04:20" not in textos, dist  # nada em Z6
        for e in primario + secundario:
            if e["objetivo"] in ("vo2", "ritmo"):
                assert "04:40" not in e["desc_parte"], (dist, e)
    rng = random.Random(3)
    for sem in range(1, 21):
        p, s = escolher_estimulos_qualidade(
            sem, "Fase Específica", "5 km", "Iniciante",
            "06:00", "05:30", "05:00", "04:40", "04:20", rng=rng,
            volume_semana=25, perfil="evolucao", unico=True)
        assert p["objetivo"] != "velocidade"
        assert "04:40" not in p["desc_parte"] or \
            p["objetivo"] == "velocidade"


# ---------------------------------------------------------------- Quiz
def test_entrada_quiz_pela_distancia():
    html = (RAIZ / "venda.html").read_text(encoding="utf-8")
    assert "Semana 1 grátis · sem cadastro · sem cartão" in html
    assert "Qual prova você quer correr?" in html
    # Pacote da Virada, Item 3 (prévia 23/12/2026): o sub do hero
    # passou a nomear o Desafio Semana 1 (a semana segue "montada
    # para você" na mesma frase).
    assert "9 perguntas rápidas" in html and "Desafio Semana 1" in html
    assert "Qual é a sua prova?" in html
    assert "Ainda sem prova" in html
    assert 'id="qe-comecar"' not in html
    for dist in ("5 km", "10 km", "15 km", "21 km", "42 km"):
        assert f'data-objetivo="{dist}"' in html
    # Tocar mapeia para objetivo e avança para a pergunta 2.
    assert "respostasQE.objetivo = btn.getAttribute('data-objetivo')" in html
    assert "mostrarPerguntaQE(1)" in html
    assert "QuizStart" in html
    # Preço/garantia/checkout continuam na página (bloco de compra).
    assert "R$ 97" in html and "15 dias" in html
    assert "pay.hotmart.com" in html


def test_sem_prova_nao_mostra_chip_10km_no_resultado():
    html = (RAIZ / "venda.html").read_text(encoding="utf-8")
    # Referência interna continua 10 km, mas o chip de objetivo é
    # omitido para quem escolheu "Ainda sem prova".
    assert 'data-objetivo="10 km" data-sem-prova="1"' in html
    assert "var semProvaQE = false;" in html
    assert "semProvaQE = btn.getAttribute('data-sem-prova') === '1';" in html
    assert "if (p.id === 'objetivo' && semProvaQE) return;" in html
    # Voltar/refazer e escolher distância de verdade restaura o chip;
    # "Ainda sem prova" também existe na pergunta refeita (16/12).
    assert "semProvaQE = !!op.semProva" in html
    assert "{ v: '10 km', t: 'Ainda sem prova', semProva: true }" in html
