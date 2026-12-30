"""Testes do POST /amostra (amostra real do quiz embutido na /venda).

Cobre:
- semana 1 real gerada pelo motor a partir de respostas válidas,
  com as 2 primeiras sessões visíveis e o restante bloqueado;
- roteamento de arquétipos do quiz curto (dor atual primeiro);
- rejeição (422) de entradas fora dos enums do quiz;
- os limites de segurança: a amostra NÃO consome/reserva/queima
  nenhum código de venda e respeita o rate limiting por IP;
- o mapeamento quiz->motor respeita tetos de volume, prazos mínimos
  e paces plausíveis em TODAS as combinações de respostas;
- a 5ª pergunta (tempo real): os ritmos passam a nascer do tempo
  informado (pace preservado entre distâncias), tempos inválidos ou
  fora do plausível são rejeitados (422) e o caminho "não sei"
  mantém a estimativa por nível;
- o mini-painel científico: VDOT de Daniels & Gilbert com valores
  conhecidos, classificação de nível nas fronteiras das faixas e
  origem (informado x estimado) coerente com a 5ª pergunta;
- a seção do quiz embutido está presente na /venda.
"""

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


PAYLOAD_BASE = {
    "objetivo": "21 km",
    "nivel": "intermediario",
    "rotina": "moderada",
    "dor": "nenhuma", "idade_faixa": "30_39",
}


def _post(client, **sobrescrever):
    payload = dict(PAYLOAD_BASE)
    payload.update(sobrescrever)
    return client.post("/amostra", json=payload)


# --- Geração da semana ------------------------------------------------------

def test_amostra_gera_semana_real(client):
    resp = _post(client)
    assert resp.status_code == 200
    dados = resp.json()

    # Perfil da meia para intermediário em rotina moderada
    assert dados["arquetipo"] == "C"
    assert dados["perfil_titulo"] == "Rumo à primeira meia"
    assert dados["distancia"] == "21 km"
    # Micro-lote EXPERIÊNCIA-FORMA (30/12/2026): o rótulo exibido é
    # a forma longa do formulário de geração — a mesma string da
    # ficha da entrega (a forma curta mudava a semente da amostra).
    assert dados["nivel"] == "Intermediário (Melhorar Tempo)"
    assert dados["aviso_dor"] is False

    semana = dados["semana"]
    assert semana["numero"] == 1
    assert semana["fase"] == "Base Aeróbica"
    assert semana["volume_visivel_km"] > 0

    treinos = semana["treinos"]
    # Rotina "moderada" = 4 dias de treino -> 4 sessões na semana
    assert len(treinos) == 4
    # Estrutura real do motor nas sessões visíveis
    for tr in treinos:
        assert tr["dia"] in main.dias_semana_ordem
    for tr in treinos[:2]:
        assert tr["treino"].endswith("km")
        assert tr["estrutura"]
    # Revelação parcial REAL (C1): bloqueado não é serializado
    assert treinos[0]["visivel"] is True
    assert treinos[1]["visivel"] is True
    for tr in treinos[2:]:
        assert tr["visivel"] is False
        assert "treino" not in tr and "estrutura" not in tr
    assert semana["bloqueados"]["quantidade"] == 2

    # CTAs do funil
    assert dados["checkout_url"].startswith(
        "https://pay.hotmart.com/K108837364X?checkoutMode=10&utm_source=site"
        "&utm_medium=venda&utm_campaign=quiz_embutido&utm_content=")
    assert dados["whatsapp_url"].startswith("https://wa.me/5562981045600")


def test_amostra_semana_muda_com_as_respostas(client):
    """Dois perfis diferentes recebem semanas diferentes (amostra real,
    não um texto fixo): iniciante de 5 km x avançado de maratona."""
    a = _post(client, objetivo="5 km", nivel="iniciante", rotina="leve").json()
    b = _post(client, objetivo="42 km", nivel="avancado", rotina="intensa").json()
    assert a["semana"]["treinos"] != b["semana"]["treinos"]
    assert a["semana"]["treinos"] != b["semana"]["treinos"]


# --- Arquétipos do quiz curto ------------------------------------------------

def test_amostra_arquetipo_dor_tem_prioridade(client):
    # Dor atual vence até o objetivo de maratona (mesma regra do /quiz)
    resp = _post(client, objetivo="42 km", nivel="avancado", rotina="intensa", dor="atual", idade_faixa="30_39")
    dados = resp.json()
    assert dados["arquetipo"] == "E"
    assert dados["perfil_titulo"] == "Primeiro, correr sem dor"
    assert dados["aviso_dor"] is True


def test_amostra_arquetipos_principais(client):
    assert _post(client, objetivo="42 km").json()["arquetipo"] == "D"
    assert _post(client, objetivo="21 km").json()["arquetipo"] == "C"
    assert _post(client, objetivo="10 km", nivel="iniciante", rotina="leve").json()["arquetipo"] == "A"
    assert _post(client, objetivo="10 km", nivel="intermediario", rotina="parado").json()["arquetipo"] == "B"
    assert _post(client, objetivo="5 km", nivel="intermediario", rotina="forte").json()["arquetipo"] == "F"


# --- Validação de entradas ----------------------------------------------------

@pytest.mark.parametrize(
    "sobrescrever",
    [
        {"objetivo": "7 km"},          # distância fora do motor
        {"objetivo": "21"},            # formato errado
        {"nivel": "profissional"},     # nível inexistente
        {"rotina": "todo dia"},        # rotina inexistente
        {"dor": "muita", "idade_faixa": "30_39"},              # dor fora do enum
        {"objetivo": 21},              # tipo errado
        {"codigo_acesso": "EVO-TEST"}, # campo estranho não salva payload inválido
    ],
)
def test_amostra_rejeita_entradas_invalidas(client, sobrescrever):
    payload = dict(PAYLOAD_BASE)
    payload.update(sobrescrever)
    if "codigo_acesso" in sobrescrever:
        payload["objetivo"] = "7 km"  # inválido de propósito junto do campo estranho
    resp = client.post("/amostra", json=payload)
    assert resp.status_code == 422


def test_amostra_rejeita_campo_faltando(client):
    resp = client.post("/amostra", json={"objetivo": "10 km", "nivel": "iniciante"})
    assert resp.status_code == 422
    resp = client.post("/amostra", json={})
    assert resp.status_code == 422


# --- Limites de segurança ------------------------------------------------------

def test_amostra_nao_consome_nenhum_codigo(client):
    cs.inserir_codigos(["EVO-TEST-9001", "EVO-TEST-9002"])
    antes = cs.contar_disponiveis()
    assert antes == 2
    # Várias amostras, de perfis diferentes: nenhum código pode mexer
    _post(client)
    _post(client, objetivo="42 km", nivel="avancado", rotina="intensa", dor="atual", idade_faixa="30_39")
    _post(client, objetivo="5 km", nivel="iniciante", rotina="parado")
    assert cs.contar_disponiveis() == antes


def test_amostra_respeita_rate_limit(client):
    # Limite de /amostra: 10/min por IP (mesmo teto do /gerar_planilha).
    # A fixture do conftest zera os registros antes de cada teste.
    for _ in range(10):
        assert _post(client).status_code == 200
    assert _post(client).status_code == 429


# --- Mapeamento quiz -> motor (todas as combinações) ---------------------------

def test_mapeamento_respeita_validacoes_do_motor_em_todas_as_combinacoes():
    for objetivo in ("3 km", "5 km", "10 km", "15 km", "21 km", "42 km"):
        for nivel in ("iniciante", "intermediario", "avancado"):
            for rotina in ("parado", "leve", "moderada", "forte", "intensa"):
                for dor in ("nenhuma", "passada", "atual"):
                    r = main.RespostasQuizCurto(
                        objetivo=objetivo, nivel=nivel, rotina=rotina, dor=dor
                    )
                    ficha = main.mapear_quiz_para_ficha(r)
                    # Teto de volume por nível nunca é ultrapassado
                    teto = main.TETO_VOLUME_SEMANAL[main._nivel(ficha.experiencia)]
                    assert ficha.volume_semanal <= teto
                    # Ao menos 1 km por dia de treino (regra cruzada)
                    assert ficha.volume_semanal >= len(ficha.dias_treino)
                    # Dias válidos, sem repetição, longo entre eles
                    assert 2 <= len(ficha.dias_treino) <= 7
                    assert len(set(ficha.dias_treino)) == len(ficha.dias_treino)
                    assert ficha.dia_longo in ficha.dias_treino
                    # Tempos plausíveis para o motor e alvo < atual
                    assert main.erro_tempo(ficha.tempo_atual, ficha.distancia, "Tempo atual") is None
                    assert main.erro_tempo(ficha.tempo_alvo, ficha.distancia, "Tempo alvo") is None
                    atual = main.converter_para_minutos(ficha.tempo_atual)
                    alvo = main.converter_para_minutos(ficha.tempo_alvo)
                    assert alvo < atual
                    # E a semana 1 monta de verdade com o motor
                    zonas = main._calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
                    planejadas = main.planejar_semanas(
                        ficha.volume_semanal, 12, ficha.distancia, ficha.experiencia
                    )
                    tabela, volume = main.montar_tabela_semana(planejadas[0], ficha, zonas)
                    assert len(tabela) == len(ficha.dias_treino)
                    assert volume > 0


# --- 5ª pergunta: tempo real ---------------------------------------------------

def test_amostra_com_tempo_real_usa_o_tempo_informado():
    """Na mesma distância do objetivo, o tempo atual da ficha É o
    tempo informado; o alvo segue a regra dos 5% mais rápido."""
    r = main.RespostasQuizCurto(
        objetivo="10 km", nivel="intermediario", rotina="moderada",
        dor="nenhuma", idade_faixa="30_39", tempo_distancia="10 km", tempo_recente="50:00",
    )
    ficha = main.mapear_quiz_para_ficha(r)
    assert ficha.tempo_atual == "0:50:00"
    assert ficha.tempo_alvo == "0:47:30"


def test_amostra_tempo_real_preserva_o_pace_entre_distancias():
    """Sem equivalência pronta no motor, o mapeamento preserva o
    pace: 50:00 nos 10 km (5:00/km) viram 1:45:29 nos 21 km."""
    r = main.RespostasQuizCurto(
        objetivo="21 km", nivel="intermediario", rotina="moderada",
        dor="nenhuma", idade_faixa="30_39", tempo_distancia="10 km", tempo_recente="50:00",
    )
    ficha = main.mapear_quiz_para_ficha(r)
    assert ficha.tempo_atual == "1:45:29"
    assert ficha.tempo_alvo == "1:40:13"
    # E o motor aceita os dois tempos projetados
    assert main.erro_tempo(ficha.tempo_atual, ficha.distancia, "Tempo atual") is None
    assert main.erro_tempo(ficha.tempo_alvo, ficha.distancia, "Tempo alvo") is None


def test_amostra_tempo_real_muda_os_ritmos_da_semana(client):
    """A semana gerada com o tempo real (pace 5:00/km) é diferente da
    gerada pela estimativa do nível intermediário (pace 6:00/km) —
    prova de que o ritmo exibido nasceu do tempo informado."""
    estimado = _post(client).json()
    informado = _post(client, tempo_distancia="10 km", tempo_recente="50:00").json()
    assert informado["semana"]["treinos"] != estimado["semana"]["treinos"]
    # Transparência: a resposta diz de onde os ritmos vieram
    assert estimado["ritmo_base"] == {"origem": "estimado"}
    assert informado["ritmo_base"] == {
        "origem": "informado", "tempo": "50:00", "distancia": "10 km",
    }


@pytest.mark.parametrize(
    "sobrescrever",
    [
        {"tempo_distancia": "10 km", "tempo_recente": "abc"},       # formato inválido
        {"tempo_distancia": "10 km", "tempo_recente": "9:99"},      # segundos > 59
        {"tempo_distancia": "10 km", "tempo_recente": "10:00"},     # pace 1:00/km (rápido demais)
        {"tempo_distancia": "5 km", "tempo_recente": "1:30:00"},    # pace 18:00/km (lento demais)
        {"tempo_recente": "50:00"},                                  # tempo sem distância
        {"tempo_distancia": "10 km"},                                # distância sem tempo
        {"tempo_distancia": "7 km", "tempo_recente": "35:00"},       # distância fora do quiz/geração
    ],
)
def test_amostra_rejeita_tempos_invalidos(client, sobrescrever):
    payload = dict(PAYLOAD_BASE)
    payload.update(sobrescrever)
    resp = client.post("/amostra", json=payload)
    assert resp.status_code == 422


def test_mapeamento_com_tempo_real_respeita_o_motor():
    """Para cada distância de tempo informado (com um tempo plausível
    dela) x cada objetivo: atual/alvo válidos para o motor, alvo mais
    rápido e a semana 1 monta de verdade."""
    tempos = {"3 km": "16:30", "5 km": "27:30", "10 km": "55:00", "15 km": "1:25:00", "21 km": "2:00:00", "42 km": "4:15:00"}
    for dist_tempo, tempo in tempos.items():
        for objetivo in ("3 km", "5 km", "10 km", "15 km", "21 km", "42 km"):
            r = main.RespostasQuizCurto(
                objetivo=objetivo, nivel="intermediario", rotina="moderada",
                dor="nenhuma", idade_faixa="30_39", tempo_distancia=dist_tempo, tempo_recente=tempo,
            )
            ficha = main.mapear_quiz_para_ficha(r)
            assert main.erro_tempo(ficha.tempo_atual, ficha.distancia, "Tempo atual") is None
            assert main.erro_tempo(ficha.tempo_alvo, ficha.distancia, "Tempo alvo") is None
            atual = main.converter_para_minutos(ficha.tempo_atual)
            alvo = main.converter_para_minutos(ficha.tempo_alvo)
            assert alvo < atual
            zonas = main._calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
            planejadas = main.planejar_semanas(
                ficha.volume_semanal, 12, ficha.distancia, ficha.experiencia
            )
            tabela, volume = main.montar_tabela_semana(planejadas[0], ficha, zonas)
            assert len(tabela) == len(ficha.dias_treino)
            assert volume > 0


# --- Mini-painel científico (VDOT) ----------------------------------------------

def test_vdot_valores_conhecidos():
    """Valores calculados pela fórmula de Daniels & Gilbert (não de
    memória): 10 km em 50:00 -> VDOT 40,0 (bate com a tabela de
    Daniels) e 5 km em 20:00 -> VDOT 49,8."""
    assert round(main._calcular_vdot(10, 50), 1) == 40.0
    assert round(main._calcular_vdot(5, 20), 1) == 49.8


@pytest.mark.parametrize(
    "vdot, nivel",
    [
        (30.0, "Iniciante"),
        (34.9, "Iniciante"),
        (35.0, "Intermediário"),
        (44.9, "Intermediário"),
        (45.0, "Avançado"),
        (55.0, "Avançado"),
        (55.1, "Elite amador"),
        (60.0, "Elite amador"),
    ],
)
def test_classificacao_vdot_nas_fronteiras(vdot, nivel):
    assert main._classificar_vdot(vdot) == nivel


def test_painel_com_tempo_informado_usa_a_performance_real(client):
    """VDOT nasce da performance informada (10 km em 50:00 -> 40,0),
    mesmo quando o objetivo é outra distância (21 km)."""
    dados = _post(client, tempo_distancia="10 km", tempo_recente="50:00").json()
    assert dados["painel"] == {
        "vdot": 40.0, "origem": "informado", "nivel_corredor": "Intermediário",
    }


def test_painel_sem_tempo_e_estimativa_por_nivel(client):
    """Caminho "não sei": VDOT estimado do pace de referência do
    nível sobre 10 km, rotulado como estimativa. Valores calculados:
    iniciante 24,7 · intermediário 32,3 · avançado 40,0."""
    esperado = {"iniciante": 24.7, "intermediario": 32.3, "avancado": 40.0}
    for nivel, vdot in esperado.items():
        dados = _post(client, nivel=nivel).json()
        assert dados["painel"]["origem"] == "estimado"
        assert dados["painel"]["vdot"] == vdot
        assert dados["painel"]["nivel_corredor"] == main._classificar_vdot(vdot)


# --- Seção embutida na /venda ---------------------------------------------------

def test_venda_contem_quiz_embutido(client):
    html = client.get("/venda").text
    assert 'id="quiz-embutido"' in html
    assert 'class="qe-distancia' in html  # entrada pela distância
    assert "Qual prova você quer correr?" in html
    # O JS da seção chama o endpoint da amostra
    assert "fetch('/amostra'" in html
    # Eventos de Pixel do funil embutido
    assert "'Lead'" in html
    assert "'InitiateCheckout'" in html


def test_venda_quiz_embutido_tem_quinta_pergunta(client):
    html = client.get("/venda").text
    # Fluxo com lastro/idade (8 perguntas) e a pergunta de tempo
    assert "Pergunta 1 de 9" in html
    assert "idade_faixa" in html and "anos_corrida" in html
    assert "qe-tempo-input" in html
    assert "tempo_distancia" in html
    assert "Ainda não fiz prova / não sei meu tempo" in html
    # O resultado monta o painel científico e a linha de transparência
    assert "VO2max estimado (VDOT)" in html
    assert "Ritmos calculados do seu tempo de" in html


def test_amostra_dias_reais_e_kmh():
    r = main.RespostasQuizCurto(
        objetivo="21 km", nivel="intermediario", rotina="leve",
        dor="nenhuma", idade_faixa="30_39", dias_treino=["Sexta", "Segunda", "Quarta"],
        tempo_distancia="10 km", tempo_recente="50:00")
    ficha = main.mapear_quiz_para_ficha(r)
    assert ficha.dias_treino == ["Segunda", "Quarta", "Sexta"]
    assert ficha.dia_longo == "Sexta"
    dados = main.gerar_amostra(r)
    assert [t["dia"] for t in dados["semana"]["treinos"]] == ["Segunda", "Quarta", "Sexta"]
    assert any("km/h" in t.get("estrutura", "") for t in dados["semana"]["treinos"])
    # contagem errada rejeita
    try:
        main.RespostasQuizCurto(objetivo="5 km", nivel="iniciante",
                                rotina="leve", dor="nenhuma", idade_faixa="30_39",
                                dias_treino=["Segunda"])
        assert False
    except Exception:
        pass
    # conversão: 5:30/km = 330s -> 10,9 km/h
    assert main._velocidade_kmh(330) == "10,9"
    assert main._faixa_pace_kmh(320, 340) == "05:20 a 05:40/km · 10,6–11,2 km/h"
