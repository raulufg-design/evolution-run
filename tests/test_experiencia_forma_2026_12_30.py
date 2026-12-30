"""Micro-lote EXPERIÊNCIA-FORMA (30/12/2026, aprovado pelo Raul na
fila B-1 → B-2 → B-4 → EXPERIÊNCIA-FORMA) — a fidelidade da amostra
fecha no payload literal do formulário.

O lote Correções do Funil (16e746e) fechou a causa da lesão e
isolou ao vivo, em A/B, a segunda e última causa: a FORMA da string
de experiência. O mapeamento do quiz (servidor) produzia a forma
curta ("Iniciante"); o formulário de geração SEMPRE carrega a
forma longa — no PT é o valor do select e do QUIZ_NIVEL de
gerar.html ("Iniciante (Completar a Prova)"); no EN é a conversão
do servidor (_EN_EXPERIENCE), que produz a forma longa qualquer
que seja o comprador. Como a string entra no _hash_ficha, a
semente de variação da amostra diferia da semente da entrega e as
sessões da Semana 1 sorteadas divergiam (ao vivo, EN iniciante:
amostra com 2×1500 m e 4 strides × PDF entregue com progressivo e
6 strides; volumes, dias, zonas e paces idênticos — nunca foi erro
de prescrição).

Correção (a recomendada do desenho do lote do funil, aprovada):
alinhar o mapeamento do quiz à forma longa dos formulários —
_NIVEL_EXPERIENCIA_QUIZ passa a devolver as mesmas strings que o
formulário de geração e a conversão EN já usam. NENHUM plano da
rota de geração muda (eles já nasciam da forma longa); o que muda
é a amostra: o rótulo de nível exibido (passa a ser o mesmo que o
comprador vê no formulário e na entrega) e a semente dela, que
vira a da entrega — a Semana 1 exibida volta a ser a literal nos
três níveis, PT×EN.

As travas deste arquivo modelam o payload REAL das páginas, como
as do lote do funil — com um cuidado a mais: a ficha da entrega
NÃO herda a experiência do mapeamento; ela a recebe da tabela da
própria página (PT: QUIZ_NIVEL de gerar.html; EN: _EN_EXPERIENCE,
a conversão que o formulário EN alimenta). É esse o desenho que
enxerga a forma: herdando a experiência do mapeamento dos dois
lados, a trava passaria mesmo com o defeito vivo — foi o que
aconteceu com a bateria EN do lote do funil.
"""

import os

import pytest
from fastapi.testclient import TestClient

import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture()
def client():
    return TestClient(main.app)


# A forma longa, como o formulário de geração a carrega: no PT é o
# QUIZ_NIVEL (e o valor do select) de gerar.html; no EN é o valor
# que _EN_EXPERIENCE produz a partir da chave do formulário EN.
_FORMA_LONGA = {
    "iniciante": "Iniciante (Completar a Prova)",
    "intermediario": "Intermediário (Melhorar Tempo)",
    "avancado": "Avançado (Alta Performance)",
}

# Derivação dor->lesão do pré-preenchimento das páginas (a mesma
# tabela travada no lote do funil).
_LESAO_DO_FORM_PT = {"nenhuma": "nao", "passada": "voltou",
                     "atual": "com_dor"}
_LESAO_DO_FORM_EN = {"none": "none", "past": "returned",
                     "current": "current_pain"}
_REG_DO_FORM_EN = {"returning": "returning", "light": "half",
                   "moderate": "almost_all", "strong": "almost_all",
                   "intense": "almost_all", "six": "almost_all",
                   "seven": "almost_all"}
_MAIOR_DO_FORM_EN = {"5k": "up_to_3_11mi", "10k": "6_21mi",
                     "half": "9_32_13_11mi",
                     "marathon": "marathon_plus"}


def _visiveis_da_amostra(amostra):
    return [t for t in amostra["semana"]["treinos"] if t.get("visivel")]


def _comparar(amostra, plano):
    """Diferenças exibido x exibido das sessões visíveis (como no
    F-2 e no lote do funil)."""
    w1 = plano["dados_pdf"][0]
    zonas = plano["zonas"]
    difs = []
    for k, tv in enumerate(_visiveis_da_amostra(amostra)):
        row = w1["treinos"][k]
        blocos_plano = main._blocos_enxutos(
            row["Estrutura"], row["Treino"], zonas["Z2"],
            p_z6=zonas["Z6"], fase=w1["fase"], p_z5=zonas["Z5"])
        if tv["treino"] != row["Treino"] or \
                tv["estrutura"] != "\n".join(blocos_plano):
            difs.append((k + 1, tv["treino"], row["Treino"]))
    return difs


# =====================================================================
# A CORREÇÃO — o mapeamento devolve a forma longa, e as três fontes
# da forma (mapeamento do quiz, página PT, conversão EN) concordam
# =====================================================================

_BASE_QUIZ = dict(objetivo="10 km", rotina="moderada",
                  dor="nenhuma", idade_faixa="30_39")


def test_mapeamento_do_quiz_usa_a_forma_longa():
    for nivel, forma in _FORMA_LONGA.items():
        ficha = main.mapear_quiz_para_ficha(
            main.RespostasQuizCurto(nivel=nivel, **_BASE_QUIZ))
        assert ficha.experiencia == forma, nivel


def test_as_tres_fontes_da_forma_concordam():
    # Servidor (mapeamento) x servidor (conversão EN): as mesmas
    # três strings, chave a chave.
    for chave_en, chave_quiz in (("beginner", "iniciante"),
                                 ("intermediate", "intermediario"),
                                 ("advanced", "avancado")):
        assert main._EN_EXPERIENCE[chave_en] == \
            main._NIVEL_EXPERIENCIA_QUIZ[chave_quiz]
    # Página PT: o QUIZ_NIVEL de gerar.html (o pré-preenchimento do
    # formulário de geração) carrega as mesmas formas — se alguém
    # mudar um lado, esta trava quebra junto.
    gerar = _ler("gerar.html")
    assert "iniciante:'Iniciante (Completar a Prova)'" in gerar
    assert "intermediario:'Intermediário (Melhorar Tempo)'" in gerar
    assert "avancado:'Avançado (Alta Performance)'" in gerar


def test_rotulo_exibido_na_amostra_eh_o_do_formulario(client):
    # O rótulo de nível da amostra é a string da ficha — com a
    # correção, é a forma longa, a mesma que o comprador vê no
    # select do formulário de geração e na entrega.
    for nivel, forma in _FORMA_LONGA.items():
        resp = client.post("/amostra", json=dict(
            objetivo="10 km", nivel=nivel, rotina="moderada",
            dor="nenhuma", idade_faixa="30_39",
            funil_id=f"forma-rotulo-{nivel}"))
        assert resp.status_code == 200, nivel
        assert resp.json()["nivel"] == forma, nivel


def test_rotulo_exibido_na_amostra_en(client):
    # O EN localiza a forma longa como já localiza a da entrega:
    # rótulo limpo, sem resíduo em português.
    esperado = {"beginner": "Beginner (Complete the Race)",
                "intermediate": "Intermediate (Improve Time)",
                "advanced": "Advanced (High Performance)"}
    for level, rotulo in esperado.items():
        resp = client.post("/en/sample", json={
            "goal": "10k", "level": level, "routine": "moderate",
            "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
            "age": "30_39", "funil_id": f"forma-label-{level}",
        })
        assert resp.status_code == 200, level
        assert resp.json()["nivel"] == rotulo, level


# =====================================================================
# PT — amostra x entrega com o payload real do formulário (a
# experiência vem da tabela da PÁGINA, não do mapeamento)
# =====================================================================

_PERFIS_PT = [
    (dict(objetivo="42 km", nivel="iniciante", rotina="forte",
          dor="nenhuma", idade_faixa="30_39",
          dias_treino=["Terça", "Quarta", "Quinta", "Sábado",
                       "Domingo"],
          tempo_distancia="10 km", tempo_recente="0:55:00"),
     "42k iniciante forte (perfil do teste do funil)"),
    (dict(objetivo="5 km", nivel="iniciante", rotina="leve",
          dor="nenhuma", idade_faixa="40_49"), "5k iniciante leve"),
    (dict(objetivo="21 km", nivel="intermediario", rotina="forte",
          dor="passada", idade_faixa="30_39"),
     "21k intermediario dor passada"),
    (dict(objetivo="10 km", nivel="intermediario", rotina="moderada",
          dor="nenhuma", idade_faixa="40_49"),
     "10k intermediario moderado"),
    (dict(objetivo="10 km", nivel="avancado", rotina="intensa",
          dor="atual", idade_faixa="18_29",
          tempo_distancia="10 km", tempo_recente="0:45:00"),
     "10k avancado com dor atual"),
    (dict(objetivo="42 km", nivel="avancado", rotina="alta7",
          dor="nenhuma", idade_faixa="30_39"), "42k avancado 7 dias"),
]


def _ficha_entrega_pt_forma(respostas):
    """A ficha da ENTREGA como o formulário de geração a monta do
    rascunho do quiz: lesão derivada da dor pela tabela da página e
    experiência na FORMA LONGA da página (QUIZ_NIVEL) — os dois
    campos vêm das tabelas das páginas, não do mapeamento."""
    campos = dict(vars(main.mapear_quiz_para_ficha(respostas)))
    campos["lesao_12m"] = _LESAO_DO_FORM_PT[respostas.dor]
    campos["experiencia"] = _FORMA_LONGA[respostas.nivel]
    return main.FichaAluno(codigo_acesso="FORMA-TRAVA",
                           nome="Atleta Trava", **campos)


def test_amostra_eh_semana1_com_a_forma_do_formulario_pt():
    for kw, rotulo in _PERFIS_PT:
        respostas = main.RespostasQuizCurto(**kw)
        amostra = main.gerar_amostra(respostas)
        ficha = _ficha_entrega_pt_forma(respostas)
        plano = main._montar_dados_plano(ficha, "FORMA-TRAVA")
        difs = _comparar(amostra, plano)
        assert difs == [], f"{rotulo}: {difs}"


# =====================================================================
# EN — idem, com a entrega montada pela conversão oficial
# (_ficha_pt_da_en), que produz a forma longa sempre
# =====================================================================

_PERFIS_EN = [
    # O caso provado ao vivo no lote do funil (divergia: 2×1500 m
    # e 4 strides na amostra x progressivo e 6 strides no PDF).
    ("marathon", "beginner", "strong", "none", "30_39",
     ("10k", "0:55:00"), "marathon beginner strong (caso do funil)"),
    ("10k", "intermediate", "moderate", "past", "40_49", None,
     "10k intermediate pain past"),
    ("half", "advanced", "intense", "none", "30_39", None,
     "half advanced intense"),
]


def _respostas_en(goal, level, routine, pain, idade_faixa, tempo):
    kw = dict(
        objetivo=main._EN_GOAL[goal], nivel=main._EN_LEVEL[level],
        rotina=main._EN_ROUTINE[routine], dor=main._EN_PAIN[pain],
        idade_faixa=idade_faixa, idioma="en")
    if tempo is not None:
        kw["tempo_distancia"] = main._EN_GOAL[tempo[0]]
        kw["tempo_recente"] = tempo[1]
    return main.RespostasQuizCurto(**kw)


def _ficha_entrega_en_forma(respostas, goal, level, routine, pain,
                            tempo):
    """A ficha da ENTREGA EN pelo caminho real: o formulário EN
    depois do pré-preenchimento, convertido por _ficha_pt_da_en —
    a experiência convertida é a forma longa, e é ELA (não a do
    mapeamento) que entra na ficha comparada."""
    nsm = main.mapear_quiz_para_ficha(respostas)
    dia_inv = {v: k for k, v in main._EN_DAY.items()}
    fen = main.FichaAlunoEN(
        access_code="FORMA-TRAVA", name="Lock Athlete",
        goal=goal, race_date=nsm.data_prova,
        current_time=nsm.tempo_atual, goal_time=nsm.tempo_alvo,
        experience=level,
        weekly_miles=round(nsm.volume_semanal / 1.60934, 1),
        training_days=[dia_inv[d] for d in nsm.dias_treino],
        long_day=dia_inv[nsm.dia_longo],
        current_pain=nsm.dor_atual,
        age={"18_29": 25, "30_39": 35, "40_49": 45,
             "50_59": 55, "60_mais": 65}[respostas.idade_faixa],
        injury_12m=_LESAO_DO_FORM_EN[pain],
        regularity=_REG_DO_FORM_EN[routine],
        longest_distance=(_MAIOR_DO_FORM_EN[tempo[0]]
                          if tempo is not None else None))
    ficha_conv = main._ficha_pt_da_en(fen)
    # A conversão produz a forma longa — é o fato externo que a
    # amostra tem que espelhar.
    assert ficha_conv.experiencia == main._EN_EXPERIENCE[level]
    campos = dict(vars(nsm))
    campos["lesao_12m"] = ficha_conv.lesao_12m
    campos["experiencia"] = ficha_conv.experiencia
    ficha = main.FichaAluno(codigo_acesso="FORMA-TRAVA",
                            nome="Lock Athlete", **campos)
    return ficha, nsm


def test_amostra_eh_semana1_com_a_forma_do_formulario_en():
    for goal, level, routine, pain, idade, tempo, rotulo in _PERFIS_EN:
        respostas = _respostas_en(goal, level, routine, pain,
                                  idade, tempo)
        amostra = main.gerar_amostra(respostas)
        ficha, _nsm = _ficha_entrega_en_forma(
            respostas, goal, level, routine, pain, tempo)
        plano = main._montar_dados_plano(ficha, "FORMA-TRAVA")
        difs = _comparar(amostra, plano)
        assert difs == [], f"{rotulo}: {difs}"
