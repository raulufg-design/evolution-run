"""Micro-lote deadlock (23/12/2026) — retry nos 4 escritores da fundação.

Diagnóstico (your_files/diagnostico-leads-503-2026-12-23): toda escrita
da fundação roda a bateria de DDL de `_garantir_schema` (Share locks em
todas as tabelas) antes do DML; duas escritas concorrentes invertem a
ordem e o Postgres mata uma com DeadlockDetected (sqlstate 40P01).
Em 23/12 16:46:14 o `salvar_lead` foi a vítima no aceite do Item 6:
sem retentativa, o deadlock transitório virou HTTP 503 e o lead se
perdeu. `registrar_evento`, `salvar_plano_gerado` e
`registrar_desfecho` perdiam em silêncio pelo mesmo mecanismo.

Correção travada aqui: retentativa curta e específica — só sqlstate
40P01/40001, 3 tentativas no total, espera ~150 ms → ~400 ms com
jitter; qualquer outro erro sobe na hora, sem máscara nem retry.

Os dublês substituem a tentativa interna (`_…_uma_vez`) por uma função
que levanta a exceção com sqlstate na primeira chamada e chama a real
na segunda — o mesmo desenho do diagnóstico.
"""

import fundacao_store as fs
import pytest


class _ErroDeadlock(Exception):
    """Imita o DeadlockDetected do psycopg (expõe .sqlstate)."""

    sqlstate = "40P01"


class _ErroSerializacao(Exception):
    """Imita o SerializationFailure do psycopg (sqlstate 40001)."""

    sqlstate = "40001"


@pytest.fixture(autouse=True)
def _sem_espera(monkeypatch):
    """Zera as esperas do retry: o teste mede tentativas, não relógio."""
    monkeypatch.setattr(fs, "_ATRASOS_DEADLOCK", (0.0, 0.0))


def _duble_uma_vez(monkeypatch, nome_interno, real, excecao, contador):
    """1ª chamada levanta `excecao`; as seguintes chamam a real."""

    def duble(*args, **kwargs):
        contador["n"] += 1
        if contador["n"] == 1:
            raise excecao
        return real(*args, **kwargs)

    monkeypatch.setattr(fs, nome_interno, duble)


def _duble_sempre(monkeypatch, nome_interno, excecao, contador):
    def duble(*args, **kwargs):
        contador["n"] += 1
        raise excecao

    monkeypatch.setattr(fs, nome_interno, duble)


# --- salvar_lead -----------------------------------------------------------

_ARGS_LEAD = dict(
    nome="Atleta Teste", email="atleta@example.com", whatsapp="",
    origem="quiz", respostas={}, utms={}, consentimento=True,
    consentimento_texto="Autorizo o contato", funil_id="funil-deadlock-1",
)


def test_salvar_lead_deadlock_uma_vez_salva_na_segunda(monkeypatch):
    contador = {"n": 0}
    _duble_uma_vez(monkeypatch, "_salvar_lead_uma_vez",
                   fs._salvar_lead_uma_vez, _ErroDeadlock(), contador)
    lead_id = fs.salvar_lead(**_ARGS_LEAD)
    assert lead_id is not None
    assert contador["n"] == 2
    leads = [l for l in fs.listar_leads()
             if l["funil_id"] == "funil-deadlock-1"]
    assert len(leads) == 1  # idempotente: uma linha só


def test_salvar_lead_erro_comum_nao_retenta(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_salvar_lead_uma_vez",
                  ValueError("erro de verdade"), contador)
    with pytest.raises(ValueError):
        fs.salvar_lead(**_ARGS_LEAD)
    assert contador["n"] == 1  # sem máscara, sem retry


def test_salvar_lead_deadlock_persistente_esgota_3(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_salvar_lead_uma_vez",
                  _ErroDeadlock(), contador)
    with pytest.raises(_ErroDeadlock):
        fs.salvar_lead(**_ARGS_LEAD)
    assert contador["n"] == 3  # a rota mantém o 503 de hoje


def test_salvar_lead_sem_consentimento_nao_tenta(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_salvar_lead_uma_vez",
                  _ErroDeadlock(), contador)
    args = dict(_ARGS_LEAD, consentimento=False)
    assert fs.salvar_lead(**args) is None
    assert contador["n"] == 0  # LGPD: nada é tentado sem consentimento


# --- registrar_evento ------------------------------------------------------

def test_registrar_evento_deadlock_uma_vez_registra_na_segunda(monkeypatch):
    contador = {"n": 0}
    _duble_uma_vez(monkeypatch, "_registrar_evento_uma_vez",
                   fs._registrar_evento_uma_vez, _ErroDeadlock(), contador)
    assert fs.registrar_evento("funil-deadlock-1", "quiz_iniciado") is True
    assert contador["n"] == 2
    eventos = [e for e in fs.listar_eventos("funil-deadlock-1")
               if e["evento"] == "quiz_iniciado"]
    assert len(eventos) == 1


def test_registrar_evento_erro_comum_nao_retenta(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_registrar_evento_uma_vez",
                  ValueError("erro de verdade"), contador)
    with pytest.raises(ValueError):
        fs.registrar_evento("funil-deadlock-1", "quiz_iniciado")
    assert contador["n"] == 1


# --- salvar_plano_gerado ---------------------------------------------------

def test_salvar_plano_deadlock_uma_vez_salva_na_segunda(monkeypatch):
    contador = {"n": 0}
    _duble_uma_vez(monkeypatch, "_salvar_plano_gerado_uma_vez",
                   fs._salvar_plano_gerado_uma_vez,
                   _ErroSerializacao(), contador)  # cobre o 40001 também
    plano_id = fs.salvar_plano_gerado(
        {"nome": "Atleta Teste", "distancia": "10 km"},
        {"semanas": []}, funil_id="funil-deadlock-1")
    assert plano_id is not None
    assert contador["n"] == 2
    planos = [p for p in fs.listar_planos_gerados()
              if p["funil_id"] == "funil-deadlock-1"]
    assert len(planos) == 1


def test_salvar_plano_deadlock_persistente_esgota_3(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_salvar_plano_gerado_uma_vez",
                  _ErroDeadlock(), contador)
    with pytest.raises(_ErroDeadlock):
        fs.salvar_plano_gerado({"nome": "Atleta"}, {"semanas": []})
    assert contador["n"] == 3


# --- registrar_desfecho ----------------------------------------------------

def test_registrar_desfecho_deadlock_uma_vez_registra_na_segunda(monkeypatch):
    contador = {"n": 0}
    _duble_uma_vez(monkeypatch, "_registrar_desfecho_uma_vez",
                   fs._registrar_desfecho_uma_vez, _ErroDeadlock(), contador)
    inseriu = fs.registrar_desfecho(
        "hotmart", "TX-DEADLOCK-1", "PURCHASE_APPROVED", status="approved")
    assert inseriu is True
    assert contador["n"] == 2
    desfechos = [d for d in fs.listar_desfechos()
                 if d["transacao"] == "TX-DEADLOCK-1"]
    assert len(desfechos) == 1


def test_registrar_desfecho_sem_transacao_nao_tenta(monkeypatch):
    contador = {"n": 0}
    _duble_sempre(monkeypatch, "_registrar_desfecho_uma_vez",
                  _ErroDeadlock(), contador)
    assert fs.registrar_desfecho("hotmart", "", "PURCHASE_APPROVED") is False
    assert contador["n"] == 0  # validação barata fica fora do retry
