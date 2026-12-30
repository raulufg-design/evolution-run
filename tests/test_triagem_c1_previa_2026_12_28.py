"""Triagem de saúde C1 na geração pós-compra (prévia de 28/12/2026,
revisada em 30/12 e PUBLICADA em 30/12/2026 com as decisões do
Raul: modo "ciencia" e retenção em duas camadas).

Cobre o desenho herdado do Lote 14 (Série 3) adaptado ao produto:
PAR-Q+ (7 perguntas, PT×EN), anamnese de condições tipadas, 8
bandeiras vermelhas nomeadas, classificador em 3 estados, porta
consentimento, triagem, motor, e o comportamento CONFIGURÁVEL por
TRIAGEM_GERACAO_MODO (desligada/aviso/ciencia/bloqueio). O expurgo
no prazo tem arquivo próprio (test_triagem_expurgos_2026_12_30).

Aqui nos testes: códigos EVO-TEST-*, SQLite isolado do conftest, e
o padrão do código sem a variável segue "desligada" (em produção
quem liga é o render.yaml, com valor "ciencia").
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main
import triagem_saude as ts


@pytest.fixture()
def client():
    return TestClient(main.app)


@pytest.fixture()
def modo(monkeypatch):
    """Liga a triagem no modo pedido, só neste teste."""
    def _ligar(m):
        monkeypatch.setenv("TRIAGEM_GERACAO_MODO", m)
    return _ligar


def _respostas(**over):
    base = {
        "consentimento_saude": True,
        "versao_termo": ts.TERMO_TRIAGEM_VERSAO,
        "parq": {q: False for q in
                 ("q1", "q2", "q3", "q4", "q5", "q6", "q7")},
        "condicoes": {},
        "liberacao_medica": False,
        "detalhamentos": {},
        "ciencia_orientacao": False,
        "liberacao_pos_triagem": False,
    }
    for chave, valor in over.items():
        if chave in ("parq", "condicoes", "detalhamentos"):
            base[chave].update(valor)
        else:
            base[chave] = valor
    return ts.RespostasTriagem(**base)


def _ficha(codigo, triagem=None):
    dados = {
        "codigo_acesso": codigo,
        "nome": "Atleta Teste",
        "distancia": "10 km",
        "tempo_atual": "60:00",
        "tempo_alvo": "50:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(days=112)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo",
        "idade": 35,
    }
    if triagem is not None:
        dados["triagem"] = triagem
    return dados


def _triagem_json(**over):
    r = _respostas(**over)
    return r.model_dump()


# --- instrumento: paridade e estrutura --------------------------------

def test_parq_sete_perguntas_pt_en():
    assert [p["id"] for p in ts.PERGUNTAS_PARQ] == [
        "q1", "q2", "q3", "q4", "q5", "q6", "q7"]
    for p in ts.PERGUNTAS_PARQ:
        assert p["pt"] and p["en"] and p["pt"] != p["en"]
    assert [c["id"] for c in ts.CONDICOES] == [
        "cardiaca", "hipertensao", "medicacao_cardiovascular",
        "cirurgia_recente", "gestacao_restricao", "lesao_aguda",
        "diabetes"]
    for c in ts.CONDICOES:
        assert c["pt"] and c["en"] and c["pt"] != c["en"]
    # Rótulos curtos do detalhamento, PT x EN (revisão 30/12).
    for p in ts.PERGUNTAS_PARQ:
        assert p["curto"] and p["short"] and p["curto"] != p["short"]
    for c in ts.CONDICOES:
        assert c["curto"] and c["short"] and c["curto"] != c["short"]


# --- classificador ------------------------------------------------------

def test_apto_limpo(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas())
    assert av["estado"] == "APTO"
    assert av["bandeiras"] == []
    assert av["pode_gerar"] is True


def test_sem_consentimento_nao_coleta(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(consentimento_saude=False))
    assert av["estado"] == "SEM_CONSENTIMENTO"
    # Revisão 30/12: recusar não trava a compra — nada é coletado
    # nem registrado e a geração segue sem a checagem (a prova de
    # "sem registro" está no teste da porta, mais abaixo).
    assert av["pode_gerar"] is True
    av2 = ts.avaliar(_respostas(versao_termo="versao-velha"))
    assert av2["estado"] == "SEM_CONSENTIMENTO"
    assert av2["pode_gerar"] is True


@pytest.mark.parametrize("over,bandeira", [
    ({"parq": {"q2": True}}, "dor_no_peito"),
    ({"parq": {"q3": True}}, "tontura_desmaio"),
    ({"condicoes": {"cardiaca": True}}, "cardiaca_sem_liberacao"),
    ({"condicoes": {"medicacao_cardiovascular": True}},
     "medicacao_cv_sem_liberacao"),
    ({"condicoes": {"hipertensao": True}}, "hipertensao_sem_liberacao"),
    ({"condicoes": {"cirurgia_recente": True}}, "cirurgia_sem_liberacao"),
    ({"condicoes": {"gestacao_restricao": True}}, "gestacao_com_restricao"),
    ({"condicoes": {"lesao_aguda": True}}, "lesao_aguda"),
])
def test_cada_bandeira_bloqueia(modo, over, bandeira):
    modo("ciencia")
    av = ts.avaliar(_respostas(**over))
    assert av["estado"] == "BLOQUEADO_PENDENTE_MEDICO"
    assert bandeira in av["bandeiras"]
    assert av["pode_gerar"] is False


def test_sintoma_atual_liberacao_generica_nao_apaga(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(parq={"q2": True}, liberacao_medica=True))
    assert av["estado"] == "BLOQUEADO_PENDENTE_MEDICO"
    assert av["pode_gerar"] is False


def test_condicao_com_liberacao_vira_detalhamento(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(condicoes={"cardiaca": True},
                               liberacao_medica=True))
    assert av["estado"] == "REQUER_DETALHAMENTO"
    assert av["falta_detalhar"] == ["cardiaca"]
    assert av["pode_gerar"] is False


def test_detalhamento_completo_com_ciencia_libera(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(
        parq={"q4": True},
        detalhamentos={"q4": "Diabetes controlada, acompanho."},
        ciencia_orientacao=True))
    assert av["estado"] == "LIBERADO_COM_CIENCIA"
    assert av["pode_gerar"] is True
    # Detalhamento parcial ou sem ciência não libera.
    av2 = ts.avaliar(_respostas(
        parq={"q4": True, "q5": True},
        detalhamentos={"q4": "Diabetes controlada."},
        ciencia_orientacao=True))
    assert av2["pode_gerar"] is False
    assert av2["falta_detalhar"] == ["q5"]
    av3 = ts.avaliar(_respostas(
        parq={"q4": True},
        detalhamentos={"q4": "Diabetes controlada."}))
    assert av3["pode_gerar"] is False


def test_bloqueado_liberacao_pos_triagem_libera(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(
        parq={"q2": True},
        liberacao_pos_triagem=True, ciencia_orientacao=True))
    assert av["estado"] == "LIBERADO_COM_CIENCIA"
    assert av["pode_gerar"] is True
    av2 = ts.avaliar(_respostas(parq={"q2": True},
                                liberacao_pos_triagem=True))
    assert av2["pode_gerar"] is False  # sem a ciência, não


# --- modos configuráveis -------------------------------------------------

def test_modo_aviso_nunca_segura(modo):
    modo("aviso")
    av = ts.avaliar(_respostas(parq={"q2": True}))
    assert av["estado"] == "BLOQUEADO_PENDENTE_MEDICO"
    assert av["pode_gerar"] is True


def test_modo_desligada_nao_segura(modo):
    modo("desligada")
    av = ts.avaliar(_respostas(parq={"q2": True}))
    assert av["pode_gerar"] is True


def test_modo_bloqueio_exige_liberacao(modo):
    modo("bloqueio")
    av = ts.avaliar(_respostas(
        parq={"q4": True},
        detalhamentos={"q4": "Asma leve."},
        ciencia_orientacao=True))
    assert av["pode_gerar"] is False  # detalhamento não basta
    av2 = ts.avaliar(_respostas(
        parq={"q4": True},
        detalhamentos={"q4": "Asma leve."},
        ciencia_orientacao=True, liberacao_pos_triagem=True))
    assert av2["pode_gerar"] is True


def test_hash_deterministico():
    r = _respostas(parq={"q4": True})
    av = ts.avaliar(r)
    assert ts.hash_triagem("EVO-TEST-X", r, av) == \
        ts.hash_triagem("evo-test-x", r, av)
    r2 = _respostas(parq={"q5": True})
    assert ts.hash_triagem("EVO-TEST-X", r2, ts.avaliar(r2)) != \
        ts.hash_triagem("EVO-TEST-X", r, av)


# --- endpoints de avaliação (PT x EN) ------------------------------------

def test_avaliar_pt_en_mesmo_veredito(client, modo):
    modo("ciencia")
    corpo = {"respostas": _triagem_json(parq={"q2": True})}
    pt = client.post("/triagem/avaliar", json=corpo)
    en = client.post("/en/triage/evaluate", json=corpo)
    assert pt.status_code == en.status_code == 200
    dpt, den = pt.json(), en.json()
    for chave in ("estado", "bandeiras", "pode_gerar", "modo",
                  "falta_detalhar"):
        assert dpt[chave] == den[chave], chave
    assert dpt["orientacao"] != den["orientacao"]
    assert "avaliação médica" in dpt["orientacao"]
    assert "medical evaluation" in den["orientacao"]
    assert len(dpt["perguntas"]) == len(den["perguntas"]) == 7
    assert len(dpt["condicoes"]) == len(den["condicoes"]) == 7


def test_avaliar_sem_consentimento(client, modo):
    modo("ciencia")
    corpo = {"respostas": _triagem_json(consentimento_saude=False)}
    r = client.post("/triagem/avaliar", json=corpo)
    assert r.json()["estado"] == "SEM_CONSENTIMENTO"


# --- persistência mínima ---------------------------------------------------

def test_registro_minimo_e_idempotente():
    r = _respostas(parq={"q4": True},
                   detalhamentos={"q4": "Diabetes controlada."},
                   ciencia_orientacao=True)
    av = ts.avaliar(r)
    rid = ts.registrar_triagem("EVO-TEST-TRI-REG", r, av, "pt")
    rid2 = ts.registrar_triagem("EVO-TEST-TRI-REG", r, av, "pt")
    assert rid == rid2
    reg = ts.buscar_triagem(rid)
    assert reg is not None
    assert reg["codigo"] == "EVO-TEST-TRI-REG"
    assert reg["estado"] == "LIBERADO_COM_CIENCIA"
    assert reg["versao_termo"] == ts.TERMO_TRIAGEM_VERSAO
    # Minimização: o registro não carrega nome nem e-mail.
    bruto = str(reg)
    assert "Atleta Teste" not in bruto and "@" not in reg["codigo"]
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute("SELECT COUNT(*) FROM triagens_saude")
            assert cur.fetchone()[0] == 1


# --- porta de geração --------------------------------------------------------

def test_desligada_gera_sem_triagem_como_sempre(client):
    cs.inserir_codigos(["EVO-TEST-TRI-OFF"])
    r = client.post("/gerar_planilha", json=_ficha("EVO-TEST-TRI-OFF"))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_ciencia_sem_triagem_422_e_codigo_intacto(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-SEM"])
    r = client.post("/gerar_planilha", json=_ficha("EVO-TEST-TRI-SEM"))
    assert r.status_code == 422
    assert "checagem de saúde" in r.json()["detail"]
    # Nada queimou: o código segue válido para gerar.
    assert client.post("/validar_codigo", json={
        "codigo_acesso": "EVO-TEST-TRI-SEM"}).status_code == 200


def test_ciencia_apto_gera_e_registra(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-APTO"])
    tri = _triagem_json()
    r = client.post("/gerar_planilha",
                    json=_ficha("EVO-TEST-TRI-APTO", tri))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    rid = ts.hash_triagem("EVO-TEST-TRI-APTO",
                          ts.RespostasTriagem(**tri), ts.avaliar(
                              ts.RespostasTriagem(**tri)))
    reg = ts.buscar_triagem(rid)
    assert reg is not None and reg["estado"] == "APTO"


def test_ciencia_bloqueado_409_depois_libera(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-BLOQ"])
    tri_bloq = _triagem_json(parq={"q2": True})
    r = client.post("/gerar_planilha",
                    json=_ficha("EVO-TEST-TRI-BLOQ", tri_bloq))
    assert r.status_code == 409
    assert "avaliação médica" in r.json()["detail"]
    # O código não queimou: com a liberação declarada, gera.
    tri_ok = _triagem_json(parq={"q2": True},
                           liberacao_pos_triagem=True,
                           ciencia_orientacao=True)
    r2 = client.post("/gerar_planilha",
                     json=_ficha("EVO-TEST-TRI-BLOQ", tri_ok))
    assert r2.status_code == 200 and r2.content[:5] == b"%PDF-"


def test_aviso_bloqueado_gera(client, modo):
    modo("aviso")
    cs.inserir_codigos(["EVO-TEST-TRI-AVISO"])
    tri = _triagem_json(parq={"q2": True})
    r = client.post("/gerar_planilha",
                    json=_ficha("EVO-TEST-TRI-AVISO", tri))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_en_bloqueado_409_em_ingles(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-EN"])
    payload = {
        "access_code": "EVO-TEST-TRI-EN",
        "name": "Ana Runner",
        "goal": "marathon",
        "race_date": (date.today() + timedelta(weeks=20)).isoformat(),
        "current_time": "4:00:00",
        "goal_time": "3:45:00",
        "experience": "intermediate",
        "weekly_miles": 27.96,
        "training_days": ["Tue", "Thu", "Sat", "Sun"],
        "long_day": "Sun",
        "current_pain": False,
        "age": 35,
        "triage": _triagem_json(parq={"q3": True}),
    }
    r = client.post("/en/generate", json=payload)
    assert r.status_code == 409
    assert "medical evaluation" in r.json()["detail"]


# --- revisão de melhoria 30/12/2026 ---------------------------------------
# (1) em branco não vira "não"; (2) recusar consentimento não trava
# a compra e não registra nada; (3) diabetes detalha, não bloqueia.

def test_incompleta_nao_vira_nao(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(parq={"q3": None}))
    assert av["estado"] == "INCOMPLETA"
    assert av["sem_resposta"] == ["q3"]
    assert av["bandeiras"] == []
    assert av["pode_gerar"] is False
    # No modo aviso, incompleta orienta mas não segura.
    modo("aviso")
    av2 = ts.avaliar(_respostas(parq={"q3": None}))
    assert av2["estado"] == "INCOMPLETA"
    assert av2["pode_gerar"] is True


def test_incompleta_409_na_geracao_e_codigo_intacto(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-INC"])
    tri = _triagem_json(parq={"q5": None})
    r = client.post("/gerar_planilha",
                    json=_ficha("EVO-TEST-TRI-INC", tri))
    assert r.status_code == 409
    assert "deixar em branco" in r.json()["detail"]
    assert client.post("/validar_codigo", json={
        "codigo_acesso": "EVO-TEST-TRI-INC"}).status_code == 200


def test_sem_consentimento_gera_sem_registrar(client, modo):
    modo("ciencia")
    cs.inserir_codigos(["EVO-TEST-TRI-RECUSA"])
    tri = _triagem_json(consentimento_saude=False)
    r = client.post("/gerar_planilha",
                    json=_ficha("EVO-TEST-TRI-RECUSA", tri))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    # Nada coletado: nenhum registro nasce da recusa.
    r_obj = ts.RespostasTriagem(**tri)
    rid = ts.hash_triagem("EVO-TEST-TRI-RECUSA", r_obj,
                          ts.avaliar(r_obj))
    assert ts.buscar_triagem(rid) is None


def test_diabetes_detalha_sem_bandeira(modo):
    modo("ciencia")
    av = ts.avaliar(_respostas(condicoes={"diabetes": True}))
    assert av["estado"] == "REQUER_DETALHAMENTO"
    assert av["bandeiras"] == []
    assert av["falta_detalhar"] == ["diabetes"]
    av2 = ts.avaliar(_respostas(
        condicoes={"diabetes": True},
        detalhamentos={"diabetes": "Tipo 2, metformina, controlada."},
        ciencia_orientacao=True))
    assert av2["estado"] == "LIBERADO_COM_CIENCIA"
    assert av2["pode_gerar"] is True


def test_politica_privacidade_cobre_a_triagem(client):
    pt = client.get("/privacidade").text
    assert "PAR-Q+" in pt and "art. 11" in pt
    assert "detalhamento em texto" in pt
    en = client.get("/en/privacy").text
    assert "PAR-Q+" in en and "art. 11" in en
    assert "free-text detail" in en


# --- páginas -----------------------------------------------------------------

def test_paginas_trazem_a_triagem(client):
    pt = client.get("/gerar").text
    assert 'id="triagem-saude"' in pt and "PAR-Q+" in pt
    assert "Sua saúde, antes de gerar" in pt
    en = client.get("/en").text
    assert 'id="triage-health"' in en and "PAR-Q+" in en
    assert "Your health, before generating" in en
