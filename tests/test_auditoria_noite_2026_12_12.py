"""Auditoria completa 12/12/2026 (noite) — correções de código.

1. Defeito "1.2000000000000002km" e varredura de formatação.
2. Amostra/quiz e geração até 7 dias/semana, dias reais, regras
   seguras (qualidade, espaçamento, pré-longo, hierarquia).
3. Qualidade na faixa 75–85/15–25 ou rótulo honesto de adaptação,
   com progressão para a faixa.
4. Perfil "Corredor experiente" alcançável na amostra com lastro
   forte real, travas mantidas.
5. Hierarquia do longo em volume alto (semana 1 e ciclo).
6. Páginas: preço/garantia sob o CTA, quiz único, "ainda não
   comprei" na geração. Sem prova social inventada.
7. Painel: CSRF + no-store, sem expor dado.
"""
import itertools
import random
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from main import (
    _calcular_zonas_pace, calcular_perfil_corredor,
    escolher_dias_qualidade, fmt_km, montar_estrutura_qualidade,
    montar_tabela_semana_detalhada, planejar_semanas,
)

DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
RESIDUO = re.compile(r"\d\.\d{3,}|\d,\d{2,}km")


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def ficha(**kw):
    base = dict(
        distancia="42 km", experiencia="Avançado", volume_semanal=70,
        dias_treino=DIAS[:], dia_longo="Domingo", tempo_atual="2:56:12",
        tempo_alvo="2:50:00", data_prova="2027-04-11", dor_atual=False,
        idade=32, anos_corrida="mais_5a", fortalecimento="2x_mais",
        lesao_12m="nao", maior_distancia="maratona_mais",
        regularidade="quase_todas", metodologia_escolhida=None)
    base.update(kw)
    return SimpleNamespace(**base)


def ciclo(f, semanas=16, semente=7):
    zonas = _calcular_zonas_pace(f.tempo_atual, f.distancia, f.tempo_alvo)
    perfil = calcular_perfil_corredor(f)
    rng = random.Random(semente)
    return [(info, *montar_tabela_semana_detalhada(info, f, zonas, rng=rng))
            for info in planejar_semanas(
                f.volume_semanal, semanas, f.distancia, f.experiencia,
                dor_atual=f.dor_atual, perfil=perfil["perfil"],
                idade=f.idade)]


# ---------------------------------------------------------------- 1
def test_fmt_km_sem_residuo_de_float():
    assert fmt_km(1.2000000000000002) == "1,2"
    assert fmt_km(3) == "3"
    assert fmt_km(2.0) == "2"
    assert fmt_km(0.5) == "0,5"


def test_estrutura_qualidade_caso_do_defeito():
    # O caso literal da auditoria: dia de 6 km, parte de 0,8 km.
    vol, estr = montar_estrutura_qualidade(
        6, 0.8, "Subidas: 4x 200m subida firme", "05:51", "06:29")
    assert vol == 6
    assert "Rodagem Leve" not in estr  # 3 partes (Raul 16/12): excedente vai p/ aq/desaq
    assert not RESIDUO.search(estr)


def test_nenhum_residuo_numerico_em_ciclos_variados():
    perfis = [
        ficha(),
        ficha(volume_semanal=55, dias_treino=DIAS[2:]),
        ficha(distancia="10 km", experiencia="Intermediário",
              volume_semanal=22, dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
              tempo_atual="50:00", tempo_alvo="45:00", anos_corrida="2a_5a",
              fortalecimento="1x", maior_distancia="10km"),
        ficha(distancia="5 km", experiencia="Iniciante", volume_semanal=12,
              dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado", idade=35,
              tempo_atual="35:00", tempo_alvo="30:00", anos_corrida="menos_6m",
              fortalecimento="nao", maior_distancia="ate_5km",
              regularidade="metade"),
    ]
    for f in perfis:
        for semente in range(4):
            for info, tabela, total, resumo in ciclo(f, semente=semente):
                for tr in tabela:
                    assert not RESIDUO.search(tr["Estrutura"]), tr
                    assert not RESIDUO.search(tr["Treino"]), tr
                assert isinstance(resumo["qualidade_km"], float) or \
                    isinstance(resumo["qualidade_km"], int)
                assert resumo["leve_km"] + resumo["qualidade_km"] == \
                    pytest.approx(total, abs=0.11)


# ---------------------------------------------------------------- 2
def test_amostra_aceita_6_e_7_dias_nos_dias_reais(client):
    for rotina, dias in [
        ("alta6", ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"]),
        ("alta7", DIAS[:]),
    ]:
        resp = client.post("/amostra", json={
            "objetivo": "42 km", "nivel": "avancado", "rotina": rotina,
            "dor": "nenhuma", "idade_faixa": "30_39", "dias_treino": dias, "idade_faixa": "30_39",
            "anos_corrida": "mais_5a", "fortalecimento": "2x_mais",
            "tempo_distancia": "42 km", "tempo_recente": "2:56:12",
        })
        assert resp.status_code == 200, resp.text
        dados = resp.json()
        assert [t["dia"] for t in dados["semana"]["treinos"]] == dias
        assert dados["semana"]["volume_visivel_km"] > 0
        assert "volume_km" not in dados["semana"]
        assert dados["perfil_corredor"]["perfil"] == "experiente"
        resumo = dados["semana"]["resumo_8020"]
        assert "estimulos_qualidade" not in resumo  # B6: agregado minimo
        assert 15 <= resumo["qualidade_pct"] <= 20
        for tr in dados["semana"]["treinos"]:
            assert not RESIDUO.search(tr.get("estrutura", ""))


def test_amostra_6_dias_dias_incomuns_e_contagem_errada(client):
    resp = client.post("/amostra", json={
        "objetivo": "21 km", "nivel": "avancado", "rotina": "alta6",
        "dor": "nenhuma", "idade_faixa": "30_39",
        "dias_treino": ["Segunda", "Terça", "Quinta", "Sexta", "Sábado", "Domingo"],
    })
    assert resp.status_code == 200
    assert resp.json()["semana"]["treinos"][-1]["dia"] == "Domingo"
    resp = client.post("/amostra", json={
        "objetivo": "42 km", "nivel": "avancado", "rotina": "alta7",
        "dor": "nenhuma", "idade_faixa": "30_39", "dias_treino": DIAS[:6],
    })
    assert resp.status_code == 422


def test_regras_dias_qualidade_todas_as_combinacoes():
    for n in range(2, 8):
        for dias in itertools.combinations(DIAS, n):
            for longo in dias:
                forte, q2 = escolher_dias_qualidade(list(dias), longo)
                if n <= 4:
                    assert q2 is None  # até 4 dias = 1 qualidade
                if forte and q2:
                    # 5+ dias = 2, nunca consecutivas nem coladas no longo
                    assert main._distancia_circular_semana(forte, q2) >= 2
                    assert main._distancia_circular_semana(forte, longo) >= 2
                    assert main._distancia_circular_semana(q2, longo) >= 2


def test_geracao_aceita_7_dias_e_campos_de_lastro(client):
    html = client.get("/gerar").text
    for trecho in ("Ainda não comprei", "/venda#quiz-embutido",
                   'id="maior_distancia"', 'id="regularidade"',
                   "5 a 7 dias/semana"):
        assert trecho in html, trecho
    # Ficha de 7 dias valida no motor (código é conferido à parte).
    from datetime import date, timedelta
    f = main.FichaAluno(
        codigo_acesso="EVO-TEST-0000", nome="Atleta Teste",
        distancia="42 km", tempo_atual="2:56:12", tempo_alvo="2:50:00",
        experiencia="Avançado (Alta Performance)", volume_semanal=75,
        data_prova=(date.today() + timedelta(weeks=16)).isoformat(),
        dias_treino=DIAS[:], dia_longo="Domingo", idade=32,
        anos_corrida="mais_5a", fortalecimento="2x_mais",
        lesao_12m="nao", maior_distancia="maratona_mais",
        regularidade="quase_todas")
    assert calcular_perfil_corredor(f)["perfil"] == "experiente"


# ---------------------------------------------------------------- 3
def test_qualidade_na_faixa_ou_rotulo_honesto_e_progressao():
    casos = {
        "experiente7": ficha(volume_semanal=75),
        "experiente6": ficha(dias_treino=DIAS[:4] + DIAS[5:]),
        "experiente5": ficha(volume_semanal=55, dias_treino=DIAS[2:]),
        "evolucao4": ficha(
            distancia="10 km", experiencia="Intermediário",
            volume_semanal=22, dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
            tempo_atual="50:00", tempo_alvo="45:00", anos_corrida="2a_5a",
            fortalecimento="1x", maior_distancia="10km"),
        "iniciante3": ficha(
            distancia="5 km", experiencia="Iniciante", volume_semanal=12,
            dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado", idade=35,
            tempo_atual="35:00", tempo_alvo="30:00", anos_corrida="menos_6m",
            fortalecimento="nao", maior_distancia="ate_5km",
            regularidade="metade"),
    }
    for nome, f in casos.items():
        semanas = ciclo(f)
        construcao = [(i, r) for i, _, _, r in semanas
                      if not i["descarga"] and "Polimento" not in i["fase"]]
        for info, resumo in construcao:
            assert resumo["qualidade_pct"] <= 20, (nome, info, resumo)
            assert resumo["rotulo"] and resumo["rotulo_curto"]
            if resumo["qualidade_pct"] < 15:
                # Fora da faixa só com rótulo que explica o porquê.
                assert resumo["rotulo_curto"] in (
                    "adaptação", "conservador", "progressão"), (nome, resumo)
        if nome.startswith("experiente"):
            # Semana 1 já na faixa e específico na faixa.
            assert 15 <= semanas[0][3]["qualidade_pct"] <= 20, nome
            especificas = [r for i, r in construcao
                           if i["fase"] == "Fase Específica"]
            assert especificas and all(
                15 <= r["qualidade_pct"] <= 20 for r in especificas), nome
        if nome == "evolucao4":
            # Semana 1 adaptação rotulada; específico alcança a faixa.
            assert semanas[0][3]["rotulo_curto"] == "adaptação"
            especificas = [r for i, r in construcao
                           if i["fase"] == "Fase Específica"]
            assert any(r["qualidade_pct"] >= 15 for r in especificas)
        if nome == "iniciante3":
            assert semanas[0][3]["estimulos_qualidade"] == 0
            assert semanas[0][3]["rotulo_curto"] == "adaptação"
            assert all(r["qualidade_pct"] <= 15 for _, r in construcao)


def test_descarga_e_polimento_rotulados_e_menores():
    for info, tabela, total, resumo in ciclo(ficha()):
        if info["descarga"]:
            assert resumo["rotulo_curto"] == "descarga"
            assert resumo["estimulos_qualidade"] <= 1
            assert resumo["qualidade_pct"] <= 12
        if "Polimento" in info["fase"]:
            assert resumo["rotulo_curto"] == "polimento"


# ---------------------------------------------------------------- 4
def test_perfil_experiente_alcancavel_na_amostra_sem_tempo():
    r = main.RespostasQuizCurto(
        objetivo="42 km", nivel="avancado", rotina="alta6", dor="nenhuma",
        idade_faixa="30_39", anos_corrida="mais_5a",
        fortalecimento="2x_mais")
    f = main.mapear_quiz_para_ficha(r)
    assert calcular_perfil_corredor(f)["perfil"] == "experiente"


def test_travas_do_experiente_continuam_valendo():
    base = dict(objetivo="42 km", nivel="avancado", rotina="alta7",
                idade_faixa="30_39", anos_corrida="mais_5a",
                fortalecimento="2x_mais", tempo_distancia="42 km",
                tempo_recente="2:56:12")
    # Dor atual derruba para base.
    f = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(dor="atual", **base))
    assert calcular_perfil_corredor(f)["perfil"] == "base"
    # 60+ limita a evolução.
    f = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(
        dor="nenhuma", **{**base, "idade_faixa": "60_mais"}))
    assert calcular_perfil_corredor(f)["perfil"] == "evolucao"
    # Pouco tempo de corrida limita a evolução.
    f = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(
        dor="nenhuma", **{**base, "anos_corrida": "menos_6m"}))
    assert calcular_perfil_corredor(f)["perfil"] == "evolucao"
    # Iniciante declarado nunca é experiente, mesmo marcando 7 dias.
    f = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(
        dor="nenhuma", **{**base, "nivel": "iniciante"}))
    perfil = calcular_perfil_corredor(f)
    assert perfil["perfil"] != "experiente"
    assert f.volume_semanal <= 55  # 16/12: maratona iniciante representa 40-55 km/sem


# ---------------------------------------------------------------- 5
def test_hierarquia_longo_volume_alto_semana1_e_ciclo():
    for f in (ficha(volume_semanal=55, dias_treino=DIAS[2:]),
              ficha(dias_treino=DIAS[:4] + DIAS[5:]),
              ficha(volume_semanal=75)):
        for info, tabela, total, resumo in ciclo(f):
            if info["semana_prova"] or "Polimento" in info["fase"]:
                continue
            vols = {t["Dia"]: int(t["Treino"].replace("km", ""))
                    for t in tabela}
            longo = vols[f.dia_longo]
            assert all(v <= longo for v in vols.values()), (info, vols)
            if total >= 35 and longo >= 10:
                # Sem empate: o longo é o maior dia, sozinho.
                assert all(v < longo for d, v in vols.items()
                           if d != f.dia_longo), (info, vols)
            # Pré-longo: soltura de verdade (<= 60% do longo e nunca
            # maior que o menor dia leve comum).
            pre = main.encontrar_dia_pre_longo(
                sorted(f.dias_treino, key=lambda d: main.dias_semana_ordem[d]),
                f.dia_longo)
            if pre and pre in vols and longo >= 10:
                assert vols[pre] <= 0.60 * longo + 0.01, (info, vols)


def test_volume_como_teto_quando_nao_cabe():
    # Volume declarado alto demais para os dias: a soma fica abaixo
    # do teto em vez de inventar um segundo longão.
    f = ficha(volume_semanal=110, dias_treino=DIAS[2:])
    info, tabela, total, resumo = ciclo(f)[0]
    assert total <= 110
    vols = [int(t["Treino"].replace("km", "")) for t in tabela]
    assert max(vols) == vols[-1]


# ---------------------------------------------------------------- 6
def test_venda_preco_garantia_sob_cta_e_quiz_7_dias(client):
    # Entrada aprovada 16/12: hero pede a distância (grátis) antes
    # do preço; preço/garantia seguem no bloco de compra/resultado.
    html = client.get("/venda").text
    assert "Semana 1 grátis · sem cadastro · sem cartão" in html
    assert "Qual é a sua prova?" in html
    assert "R$ 97" in html
    assert "12x de R$ 10,03" in html
    assert "15 dias" in html
    assert "alta6" in html and "alta7" in html
    assert "6 dias por semana" in html and "7 dias por semana" in html
    assert "resumo_8020" in html  # linha honesta no resultado
    # Nenhuma prova social inventada: sem depoimento renderizado.
    visivel = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    assert "depoimento" not in visivel.lower()


# ---------------------------------------------------------------- 7
def test_painel_sem_login_nao_expoe_e_tem_no_store(client):
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert "Metas e projeções" not in resp.text
    assert "name='csrf'" not in resp.text  # token só logado
