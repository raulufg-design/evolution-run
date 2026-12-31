"""Lote Correções do Funil (30/12/2026, aprovado pelo Raul) —
travas das três correções que o Teste do Funil como Comprador do
mesmo dia desenhou (relatorio-funil.md, a prévia aprovada do lote):

(A) FIDELIDADE (brecha B-1, ALTA): a amostra volta a ser a Semana 1
    literal da entrega no caminho REAL do comprador. O quiz não
    pergunta lesão em 12 meses — a ficha da amostra nascia com
    lesao_12m=None; o formulário de geração SEMPRE carrega um valor,
    porque o pré-preenchimento deriva a lesão da dor (gerar.html:
    atual->com_dor, passada->voltou, nenhuma->nao; en.html:
    current->current_pain, past->returned, none->none). Como
    lesao_12m entra no _hash_ficha, a semente de variação mudava e
    as sessões sorteadas da Semana 1 divergiam (provado em A/B/C
    no teste do funil: PT 1 de 2 sessões visíveis; EN as 2).
    Correção: a derivação mora no servidor, em
    mapear_quiz_para_ficha, com a MESMA tabela das páginas — uma
    fonte só, os dois idiomas de uma vez (o EN passa pelo mesmo
    mapeamento); campo explícito continua mandando, como já valia
    para regularidade/maior_distancia. As travas usam os PAYLOADS
    REAIS das páginas: o que o quiz envia (sem lesao_12m) x o que
    o formulário de geração envia depois do pré-preenchimento
    (com lesao_12m derivado da dor pela tabela da própria página),
    PT x EN, sessão a sessão. O modelo de entrega é o do A/B/C do
    teste do funil: a ficha mapeada + as derivações silenciosas do
    formulário (lesão; regularidade/maior já eram do F-2). Campos
    que o comprador vê e digita no formulário (tempos, data da
    prova, idade exata) são a ficha dele, não derivação — fora do
    modelo, como no desenho do F-2. Observação vizinha PROVADA e
    reportada neste lote, NÃO corrigida aqui: a semente também é
    sensível à FORMA da string de experiência (curta no mapeamento
    do quiz x longa nos selects dos formulários PT x EN) — alinhar
    dentro do _hash_ficha mudaria os planos da rota de geração
    (viola a guarda de identidade bit a bit deste lote) e alinhar
    no mapeamento muda o rótulo de nível exibido na amostra
    (travado por test_amostra): é micro-lote próprio, com a
    palavra do Raul.

(B) ORIGEM (brechas B-5 + B-4): (1) a URL do checkout propaga a
    origem REAL capturada na chegada (utm_source/utm_medium/
    utm_campaign das UTMs do funil) em vez de trocar tudo por
    utm_source=site fixo — quem lê Hotmart/Meta passa a enxergar
    a campanha; o utm_content continua sendo o funil_id (a costura
    interna venda<->eventos). Sem origem capturada, a URL é byte a
    byte a de hoje (site/venda/quiz_embutido). (2) A geração EN
    carrega o funil_id: o modelo FichaAlunoEN ganha o campo, a
    conversão _ficha_pt_da_en o carrega validado e a página EN
    envia o funilIdEN() que já guarda — o evento planilha_gerada
    EN nasce ligado ao funil pelo mesmo _finalizar_geracao_pdf do
    PT. O funil NÃO entra no _hash_ficha (desenho C1): os planos
    da rota de geração não mudam um bit com esta correção.

(C) SCHEMA UMA VEZ POR PROCESSO (brecha B-2, MÉDIA): toda escrita
    síncrona da fundação rodava a bateria DDL inteira de
    _garantir_schema antes do DML — ~7,7 s medidos em produção,
    com o visitante esperando ~8 s em "Salvando…" no /leads. Cura
    estrutural (desenhada desde o diagnóstico do deadlock de
    23/12): o schema é garantido UMA vez por processo por banco
    (na subida, via garantir_schema_no_boot no lifespan, e na
    primeira escrita de cada banco); as escritas passam a só
    escrever. A garantia é idempotente e tolerante a corrida
    (DDL todo IF NOT EXISTS + _adicionar_coluna imune a corrida,
    como hoje): dois processos subindo juntos executam a bateria
    como hoje, sem se matarem; boot em banco vazio continua
    criando tudo. O wrapper de retentativa de deadlock
    (40P01/40001) fica — ele protege o DML, não o DDL.
"""

import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture()
def client():
    return TestClient(main.app)


# =====================================================================
# (A) FIDELIDADE — payload real do quiz x payload real do formulário
# =====================================================================

# A tabela de derivação dor->lesão do PRÉ-PREENCHIMENTO da página de
# geração PT (gerar.html, aplicarRascunhoQuiz). É o comportamento da
# página real — a trava o importa como fato externo e confere que o
# servidor (mapear_quiz_para_ficha) deriva o MESMO valor.
_LESAO_DO_FORM_PT = {"nenhuma": "nao", "passada": "voltou",
                     "atual": "com_dor"}
# Idem EN (en.html, fromQuiz): pain -> gen-injury.
_LESAO_DO_FORM_EN = {"none": "none", "past": "returned",
                     "current": "current_pain"}


def _visiveis_da_amostra(amostra):
    return [t for t in amostra["semana"]["treinos"] if t.get("visivel")]


def _comparar(amostra, plano):
    """Diferenças exibido x exibido das sessões visíveis (como no F-2)."""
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


def _ficha_entrega_pt(respostas):
    """A ficha da ENTREGA como o formulário de geração a monta a
    partir do rascunho do quiz: o mapeamento do servidor com o
    lesao_12m que a PÁGINA deriva da dor no pré-preenchimento."""
    campos = dict(vars(main.mapear_quiz_para_ficha(respostas)))
    campos["lesao_12m"] = _LESAO_DO_FORM_PT[respostas.dor]
    return main.FichaAluno(codigo_acesso="FUNIL-TRAVA",
                           nome="Atleta Trava", **campos)


_PERFIS_PT = [
    # O perfil exato do Par B do teste do funil (divergia na Quarta:
    # 4 x 6 strides), com os dias reais que a página envia.
    (dict(objetivo="42 km", nivel="iniciante", rotina="forte",
          dor="nenhuma", idade_faixa="30_39",
          dias_treino=["Terça", "Quarta", "Quinta", "Sábado",
                       "Domingo"],
          tempo_distancia="10 km", tempo_recente="0:55:00"),
     "42k iniciante forte dor nenhuma (perfil do teste do funil)"),
    (dict(objetivo="42 km", nivel="iniciante", rotina="forte",
          dor="passada", idade_faixa="30_39",
          tempo_distancia="10 km", tempo_recente="0:55:00"),
     "42k iniciante forte dor passada"),
    (dict(objetivo="21 km", nivel="intermediario", rotina="forte",
          dor="passada", idade_faixa="30_39"), "21k dor passada"),
    (dict(objetivo="15 km", nivel="iniciante", rotina="parado",
          dor="atual", idade_faixa="50_59"), "15k retomando com dor"),
    (dict(objetivo="10 km", nivel="avancado", rotina="intensa",
          dor="atual", idade_faixa="18_29",
          tempo_distancia="10 km", tempo_recente="0:45:00"),
     "10k avancado com dor atual"),
    (dict(objetivo="5 km", nivel="iniciante", rotina="leve",
          dor="nenhuma", idade_faixa="40_49"), "5k iniciante leve"),
]


def test_amostra_eh_semana1_com_payload_real_pt():
    for kw, rotulo in _PERFIS_PT:
        # O payload do quiz de verdade NÃO tem lesao_12m.
        assert "lesao_12m" not in kw
        respostas = main.RespostasQuizCurto(**kw)
        amostra = main.gerar_amostra(respostas)
        ficha = _ficha_entrega_pt(respostas)
        plano = main._montar_dados_plano(ficha, "FUNIL-TRAVA")
        difs = _comparar(amostra, plano)
        assert difs == [], f"{rotulo}: {difs}"


def test_derivacao_lesao_no_servidor_espelha_as_paginas():
    # A tabela do servidor é a das páginas, nos três valores de dor,
    # e o campo explícito (quando um cliente o envia) continua
    # mandando — a mesma regra de regularidade/maior_distancia.
    base = dict(objetivo="10 km", nivel="intermediario",
                rotina="moderada", idade_faixa="30_39")
    for dor, esperado in _LESAO_DO_FORM_PT.items():
        ficha = main.mapear_quiz_para_ficha(
            main.RespostasQuizCurto(dor=dor, **base))
        assert ficha.lesao_12m == esperado, dor
    explicita = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(
        dor="nenhuma", lesao_12m="voltou", **base))
    assert explicita.lesao_12m == "voltou"


def test_paginas_derivam_lesao_da_dor_como_o_servidor():
    # Trava estática do outro lado do espelho: se alguém mudar a
    # derivação nas páginas, esta trava quebra junto — servidor e
    # páginas não podem divergir em silêncio.
    gerar = _ler("gerar.html")
    assert "if(q.dor==='atual')" in gerar
    assert "$('lesao_12m').value='com_dor'" in gerar
    assert "else if(q.dor==='passada')" in gerar
    assert "$('lesao_12m').value='voltou'" in gerar
    assert "else if(q.dor==='nenhuma')" in gerar
    assert "$('lesao_12m').value='nao'" in gerar
    en = _ler("en.html")
    assert "if(q.pain==='current')" in en
    assert "d['gen-injury']='current_pain'" in en
    assert "else if(q.pain==='past')" in en
    assert "d['gen-injury']='returned'" in en
    assert "else if(q.pain==='none')" in en
    assert "d['gen-injury']='none'" in en


_PERFIS_EN = [
    # (goal, level, routine, pain, idade_faixa, tempo ou None, rotulo)
    ("marathon", "beginner", "strong", "none", "30_39",
     ("10k", "0:55:00"), "marathon beginner strong pain none (funil)"),
    ("10k", "intermediate", "moderate", "past", "40_49", None,
     "10k intermediate pain past"),
    ("half", "intermediate", "strong", "current", "30_39", None,
     "half intermediate pain current"),
]


def _respostas_en(goal, level, routine, pain, idade_faixa, tempo):
    """As RespostasQuizCurto que o handler /en/sample monta do
    payload real da página EN (que NÃO tem campo de lesão)."""
    kw = dict(
        objetivo=main._EN_GOAL[goal], nivel=main._EN_LEVEL[level],
        rotina=main._EN_ROUTINE[routine], dor=main._EN_PAIN[pain],
        idade_faixa=idade_faixa, idioma="en")
    if tempo is not None:
        kw["tempo_distancia"] = main._EN_GOAL[tempo[0]]
        kw["tempo_recente"] = tempo[1]
    return main.RespostasQuizCurto(**kw)


# As outras duas derivações do pré-preenchimento EN (en.html,
# fromQuiz — a migração do F-2): regularidade vem da rotina e a
# maior distância, da distância do tempo informado. Sem elas, a
# ficha do formulário nasceria com os dois campos vazios, que NÃO
# é o que a página real envia.
_REG_DO_FORM_EN = {"returning": "returning", "light": "half",
                   "moderate": "almost_all", "strong": "almost_all",
                   "intense": "almost_all", "six": "almost_all",
                   "seven": "almost_all"}
_MAIOR_DO_FORM_EN = {"5k": "up_to_3_11mi", "10k": "6_21mi",
                     "half": "9_32_13_11mi",
                     "marathon": "marathon_plus"}


def _ficha_entrega_en(respostas, goal, level, routine, pain, tempo):
    """A ficha da ENTREGA EN: o formulário de geração EN depois do
    pré-preenchimento do rascunho do quiz — injury_12m derivado da
    dor pela tabela da página EN, convertido por _ficha_pt_da_en."""
    nsm = main.mapear_quiz_para_ficha(respostas)
    dia_inv = {v: k for k, v in main._EN_DAY.items()}
    fen = main.FichaAlunoEN(
        access_code="FUNIL-TRAVA", name="Lock Athlete",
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
    return main._ficha_pt_da_en(fen), nsm


def test_amostra_eh_semana1_com_payload_real_en():
    for goal, level, routine, pain, idade, tempo, rotulo in _PERFIS_EN:
        respostas = _respostas_en(goal, level, routine, pain,
                                  idade, tempo)
        amostra = main.gerar_amostra(respostas)
        ficha_conv, nsm = _ficha_entrega_en(respostas, goal, level,
                                            routine, pain, tempo)
        # A identidade de lesão é a correção deste lote: a ficha da
        # entrega EN (lesão derivada pela página, convertida por
        # _ficha_pt_da_en) e a ficha da amostra (lesão derivada
        # pelo servidor no mesmo mapeamento) carregam o MESMO
        # valor — e o volume convertido mi->km destes perfis fecha
        # exato com o volume mapeado.
        assert nsm.lesao_12m is not None, rotulo
        assert ficha_conv.lesao_12m == nsm.lesao_12m, rotulo
        assert ficha_conv.lesao_12m == \
            main._EN_INJURY[_LESAO_DO_FORM_EN[pain]], rotulo
        assert ficha_conv.volume_semanal == nsm.volume_semanal, rotulo
        # Sessão a sessão, no mesmo modelo do PT (e do A/B/C do
        # teste do funil): a ficha da entrega no espaço PT é a
        # mapeada com a lesão que o formulário de verdade deriva.
        campos = dict(vars(nsm))
        campos["lesao_12m"] = ficha_conv.lesao_12m
        ficha = main.FichaAluno(codigo_acesso="FUNIL-TRAVA",
                                nome="Lock Athlete", **campos)
        plano = main._montar_dados_plano(ficha, "FUNIL-TRAVA")
        difs = _comparar(amostra, plano)
        assert difs == [], f"{rotulo}: {difs}"


# =====================================================================
# (B1) ORIGEM — a URL do checkout propaga a origem real capturada
# =====================================================================

_BASE_AMOSTRA = dict(objetivo="10 km", nivel="intermediario",
                     rotina="moderada", dor="nenhuma",
                     idade_faixa="30_39")


def test_checkout_sem_origem_mantem_a_url_de_hoje():
    # Sem UTM capturada, a URL é byte a byte a de hoje — nenhum
    # relatório histórico muda de leitura.
    r = main.RespostasQuizCurto(
        funil_id="funil-trava-b1", **_BASE_AMOSTRA)
    dados = main.gerar_amostra(r)
    assert dados["checkout_url"] == (
        "https://pay.hotmart.com/K108837364X?checkoutMode=10"
        "&utm_source=site&utm_medium=venda&utm_campaign=quiz_embutido"
        "&utm_content=funil-trava-b1")


def test_checkout_propaga_origem_real_pt():
    utms = {"utm_source": "instagram", "utm_medium": "social",
            "utm_campaign": "lancamento_jan"}
    r = main.RespostasQuizCurto(
        funil_id="funil-trava-b1", utms=utms, **_BASE_AMOSTRA)
    esperado = (
        "https://pay.hotmart.com/K108837364X?checkoutMode=10"
        "&utm_source=instagram&utm_medium=social"
        "&utm_campaign=lancamento_jan&utm_content=funil-trava-b1")
    # Na resposta fresca E na servida do cache da amostra (a URL é
    # remontada por requisição nos dois caminhos).
    assert main.gerar_amostra(r)["checkout_url"] == esperado
    assert main.gerar_amostra(r)["checkout_url"] == esperado


def test_checkout_origem_parcial_cai_nos_defaults_por_campo():
    r = main.RespostasQuizCurto(
        funil_id="funil-trava-b1", utms={"utm_source": "pinterest"},
        **_BASE_AMOSTRA)
    url = main.gerar_amostra(r)["checkout_url"]
    assert "utm_source=pinterest" in url
    assert "utm_medium=venda" in url
    assert "utm_campaign=quiz_embutido" in url
    assert "utm_content=funil-trava-b1" in url


def test_checkout_propaga_origem_real_en(client):
    resp = client.post("/en/sample", json={
        "goal": "10k", "level": "intermediate", "routine": "moderate",
        "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
        "age": "30_39", "funil_id": "en-funil-trava-b1",
        "utms": {"utm_source": "instagram", "utm_medium": "social",
                 "utm_campaign": "lancamento_jan"},
    })
    assert resp.status_code == 200
    url = resp.json()["checkout_url"]
    assert url.startswith("https://pay.hotmart.com/D109028906H")
    assert "utm_source=instagram" in url
    assert "utm_medium=social" in url
    assert "utm_campaign=lancamento_jan" in url
    assert "utm_content=en-funil-trava-b1" in url
    assert "utm_source=site" not in url


def test_checkout_en_sem_origem_mantem_defaults(client):
    resp = client.post("/en/sample", json={
        "goal": "10k", "level": "intermediate", "routine": "moderate",
        "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
        "age": "30_39", "funil_id": "en-funil-trava-b1",
    })
    assert resp.status_code == 200
    url = resp.json()["checkout_url"]
    assert "utm_source=site&utm_medium=venda" in url
    assert "utm_campaign=quiz_embutido" in url


# =====================================================================
# (B2) ORIGEM — a geração EN carrega o funil_id
# =====================================================================

def test_modelo_en_carrega_funil_id_na_conversao():
    fen = main.FichaAlunoEN(
        access_code="EVO-TEST-FUNIL", name="Lock Athlete",
        goal="10k",
        race_date=(date.today() + timedelta(weeks=16)).isoformat(),
        current_time="55:00", goal_time="52:00",
        experience="intermediate", weekly_miles=18.6,
        training_days=["Tue", "Thu", "Sat", "Sun"], long_day="Sun",
        age=35, funil_id="en-funil-trava-20261230")
    ficha = main._ficha_pt_da_en(fen)
    assert ficha.funil_id == "en-funil-trava-20261230"


def test_funil_nao_entra_no_hash_da_ficha():
    # Desenho C1: o funil é ligação de medição, não prescrição —
    # carregar o funil_id na geração EN não muda um bit do plano.
    base = dict(codigo_acesso="EVO-TEST-FUNIL", nome="Atleta",
                distancia="10 km", tempo_atual="55:00",
                tempo_alvo="52:00", experiencia="Intermediário",
                volume_semanal=30,
                data_prova=(date.today()
                            + timedelta(weeks=16)).isoformat(),
                dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
                dia_longo="Domingo", idade=35)
    sem = main.FichaAluno(**base)
    com = main.FichaAluno(funil_id="en-funil-trava-20261230", **base)
    assert main._hash_ficha(sem) == main._hash_ficha(com)
    assert main._semente_plano("X", sem) == main._semente_plano("X", com)


def test_geracao_en_liga_evento_e_plano_ao_funil(client):
    cs.inserir_codigos(["EVO-TEST-FUNIL-EN"])
    resp = client.post("/en/generate", json={
        "access_code": "EVO-TEST-FUNIL-EN", "name": "Lock Athlete",
        "goal": "10k",
        "race_date": (date.today() + timedelta(weeks=16)).isoformat(),
        "current_time": "55:00", "goal_time": "52:00",
        "experience": "intermediate", "weekly_miles": 18.6,
        "training_days": ["Tue", "Thu", "Sat", "Sun"],
        "long_day": "Sun", "current_pain": False, "age": 35,
        "injury_12m": "none",
        "funil_id": "en-funil-trava-20261230",
    })
    assert resp.status_code == 200
    assert resp.content[:4] == b"%PDF"
    eventos = fs.listar_eventos("en-funil-trava-20261230")
    assert [e["evento"] for e in eventos] == ["planilha_gerada"]
    planos = fs.listar_planos_gerados()
    assert planos and planos[0]["funil_id"] == "en-funil-trava-20261230"


def test_pagina_en_envia_funil_id_na_geracao():
    en = _ler("en.html")
    # Só o payload() do formulário de geração conta (o funilIdEN já
    # aparece nos eventos/lead da página — a trava é sobre o corpo
    # que o /en/generate recebe).
    inicio = en.index("function payload(){")
    trecho = en[inicio:en.index("$('gen-check')", inicio)]
    assert "funil_id:funilIdEN()" in trecho


# =====================================================================
# (C) SCHEMA UMA VEZ POR PROCESSO
# =====================================================================

def _contar_ddl(monkeypatch):
    chamadas = {"n": 0}
    original = fs._garantir_schema_ddl

    def contando(conn):
        chamadas["n"] += 1
        return original(conn)

    monkeypatch.setattr(fs, "_garantir_schema_ddl", contando)
    fs._SCHEMA_GARANTIDO.clear()
    return chamadas


def test_schema_roda_uma_vez_por_banco_no_processo(monkeypatch):
    chamadas = _contar_ddl(monkeypatch)
    fs.registrar_evento("funil-c1", "quiz_iniciado",
                        "quiz_embutido", {}, {})
    fs.salvar_lead("Nome Teste", "nome@teste.com", "", "quiz", {},
                   {}, True, "texto de consentimento", "funil-c1")
    fs.salvar_plano_gerado({"nome": "Nome Teste"}, {"semanas": []},
                           "funil-c1")
    fs.registrar_evento("funil-c1", "quiz_concluido",
                        "quiz_embutido", {}, {})
    assert len(fs.listar_eventos("funil-c1")) == 2
    assert len(fs.listar_leads()) == 1
    # Quatro escritas + leituras no mesmo banco: a bateria DDL
    # rodou UMA vez (na primeira operação); o resto só escreveu.
    assert chamadas["n"] == 1


@pytest.mark.sqlite  # troca de alvo via DB_PATH (mecanismo do arquivo)
def test_schema_regarante_ao_trocar_de_banco(monkeypatch, tmp_path):
    chamadas = _contar_ddl(monkeypatch)
    fs.registrar_evento("funil-c1", "quiz_iniciado",
                        "quiz_embutido", {}, {})
    assert chamadas["n"] == 1
    # Outro banco no mesmo processo (o desenho dos testes e de um
    # processo que troca de alvo): a garantia roda de novo, uma
    # vez, e a escrita funciona no banco novo e vazio.
    monkeypatch.setattr(cs, "DB_PATH", str(tmp_path / "outro.db"))
    fs.registrar_evento("funil-c2", "quiz_iniciado",
                        "quiz_embutido", {}, {})
    assert chamadas["n"] == 2
    assert len(fs.listar_eventos("funil-c2")) == 1


def test_boot_em_banco_vazio_cria_tudo():
    # Banco vazio do teste: a garantia de subida cria todas as
    # tabelas e devolve True; as leituras funcionam em seguida.
    assert fs.garantir_schema_no_boot() is True
    assert fs.listar_eventos() == []
    assert fs.listar_leads() == []
    assert fs.listar_planos_gerados() == []
    # E a subida repetida é inócua (idempotente).
    assert fs.garantir_schema_no_boot() is True
