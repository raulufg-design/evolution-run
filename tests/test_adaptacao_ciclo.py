"""Adaptação do ciclo atrás do código de acesso (12/12/2026).

Cobre o módulo adaptacao.py (ICS/FIT/COROS/reteste) e a integração:
downloads só depois de gerar a planilha, com o mesmo código e nome,
sem queimar código novo; amostra grátis sem nenhum download completo;
check-in de reteste nunca aumenta carga com dor/falha.
Usa só códigos de teste (EVO-TEST-*).
"""

import io
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main
from adaptacao import (Checkin, Passo, Treino, avaliar_reteste,
                       eventos_reteste, folha_coros, gerar_fit_garmin,
                       gerar_ics)

AGORA = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
TREINO = Treino(
    data=date(2026, 12, 15), titulo="Intervalado 6x800m, limiar; teste",
    descricao="Aquecer bem.\nNão forçar se houver dor, parar.",
    duracao_min=70,
    passos=[Passo("Aquecimento", ("tempo", 900), "aquecimento"),
            Passo("800m forte", ("distancia", 800), "ativo",
                  pace_s_km=(255, 265), repeticoes=6),
            Passo("Desaquecimento", ("tempo", 600), "desaquecimento")])


# --- módulo ---------------------------------------------------------------

def test_ics_rfc5545():
    ics = gerar_ics([TREINO], agora=AGORA)
    texto = ics.decode("utf-8")
    assert texto.startswith("BEGIN:VCALENDAR\r\n")
    assert "DTSTART:20261215T060000" in texto  # flutuante, sem Z
    assert "DTEND:20261215T071000" in texto
    assert "SUMMARY:Intervalado 6x800m\\, limiar\\; teste" in texto
    assert "TRIGGER:-PT720M" in texto
    assert all(len(l.encode()) <= 75 for l in texto.split("\r\n"))
    assert gerar_ics([TREINO], agora=AGORA) == ics  # UID determinístico


def test_retestes_cada_4_semanas_fora_do_taper():
    ev = eventos_reteste(date(2026, 12, 14), date(2027, 4, 12))
    assert [e.data.isoformat() for e in ev] == [
        "2027-01-10", "2027-02-07", "2027-03-07"]
    assert eventos_reteste(date(2026, 12, 14), date(2027, 1, 11)) == []


def test_fit_estrutura_e_crc():
    fit = gerar_fit_garmin(TREINO, agora=AGORA)
    assert fit[0] == 14 and fit[8:12] == b".FIT"
    tamanho_dados = int.from_bytes(fit[4:8], "little")
    assert len(fit) == 14 + tamanho_dados + 2
    from adaptacao import _fit_crc
    assert int.from_bytes(fit[-2:], "little") == _fit_crc(fit[14:-2])
    assert b"Intervalado 6x800m" in fit
    assert b"800m forte 6/6" in fit  # repetições expandidas


def test_folha_coros_honesta():
    folha = folha_coros(TREINO)
    assert "Biblioteca de Treinos" in folha
    assert "4:15/km a 4:25/km" in folha
    assert "sincronize" in folha


def test_reteste_dor_alta_pausa_qualidade():
    r = avaliar_reteste(Checkin(8, False, 16, 16, 0))
    assert r["decisao"] == "pausar_qualidade" and r["fator_qualidade"] == 0


def test_reteste_falha_e_adesao_reduzem():
    r = avaliar_reteste(Checkin(2, False, 16, 8, 3, 1500, 1450))
    assert r["fator_volume"] <= 0.85 and r["fator_qualidade"] <= 0.7
    assert r["recalibrar_paces"] is True


def test_reteste_bom_progride():
    r = avaliar_reteste(Checkin(1, False, 16, 16, 0, 1400, 1500))
    assert r["decisao"] == "regenerar" and r["fator_volume"] == 1.0


# --- integração atrás do código --------------------------------------------

@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-ADAPT-1", "EVO-TEST-ADAPT-2"])
    return TestClient(main.app)


def _ficha(codigo="EVO-TEST-ADAPT-1", **overrides):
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
    }
    dados.update(overrides)
    return dados


def test_download_antes_de_gerar_nao_libera_e_nao_queima(cliente):
    # Código válido mas ainda não gerado: ciclo completo não sai sem
    # consumir o código (senão ele poderia ser repassado).
    for rota in ("/exportar/calendario.ics", "/exportar/garmin.zip",
                 "/exportar/coros.txt"):
        assert cliente.post(rota, json=_ficha()).status_code == 401
    # E o código continua válido para gerar (nada foi queimado).
    assert cliente.post("/validar_codigo",
                        json={"codigo_acesso": "EVO-TEST-ADAPT-1"}).status_code == 200
    assert cs.contar_disponiveis() == 2


def test_download_codigo_invalido_401(cliente):
    r = cliente.post("/exportar/calendario.ics",
                     json=_ficha(codigo="EVO-INVALIDO-0000"))
    assert r.status_code == 401


def test_fluxo_comprador_gera_e_baixa_tudo(cliente):
    ficha = _ficha()
    r = cliente.post("/gerar_planilha", json=ficha)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"

    ics = cliente.post("/exportar/calendario.ics", json=ficha)
    assert ics.status_code == 200
    assert "text/calendar" in ics.headers["content-type"]
    texto = ics.text
    assert texto.count("BEGIN:VEVENT") >= 40  # ciclo de 16 semanas
    assert "Reteste" in texto and "TRIGGER:-PT720M" in texto
    assert "Semana 1" in texto and "Semana 16" in texto

    garmin = cliente.post("/exportar/garmin.zip", json=ficha)
    assert garmin.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(garmin.content))
    nomes = z.namelist()
    assert "LEIA-ME-GARMIN.txt" in nomes
    fits = [n for n in nomes if n.endswith(".fit")]
    assert len(fits) >= 40
    assert z.read(fits[0])[8:12] == b".FIT"
    leia = z.read("LEIA-ME-GARMIN.txt").decode()
    assert "GARMIN/NewFiles" in leia and "NÃO importa" in leia

    coros = cliente.post("/exportar/coros.txt", json=ficha)
    assert coros.status_code == 200
    assert "Biblioteca de Treinos" in coros.text
    assert "não importa arquivo de treino planejado" in coros.text
    assert "Semana 1" in coros.text

    # Outro nome com o mesmo código não baixa (plano é do atleta).
    outro = _ficha(nome="Outra Pessoa")
    assert cliente.post("/exportar/calendario.ics", json=outro).status_code == 401
    # Downloads não queimam código novo.
    assert cs.contar_disponiveis() == 1


def test_downloads_descrevem_o_mesmo_ciclo_do_pdf(cliente):
    # Semente reproduzível: baixar duas vezes dá as mesmas sessões
    # (só o DTSTAMP muda), e são as do plano gerado.
    ficha = _ficha()
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    a = cliente.post("/exportar/calendario.ics", json=ficha).text
    b = cliente.post("/exportar/calendario.ics", json=ficha).text
    resumos = lambda t: [l for l in t.splitlines() if l.startswith("SUMMARY")]
    assert resumos(a) == resumos(b) and len(resumos(a)) >= 40


def test_checkin_reteste_atras_do_codigo(cliente):
    ficha = _ficha()
    pedido = {"ficha": ficha, "dor_max": 8, "sessoes_planejadas": 16,
              "sessoes_feitas": 16, "qualidade_falhadas": 0}
    # Antes de gerar: não libera.
    assert cliente.post("/reteste/avaliar", json=pedido).status_code == 401
    assert cliente.post("/gerar_planilha", json=ficha).status_code == 200
    r = cliente.post("/reteste/avaliar", json=pedido)
    assert r.status_code == 200
    dados = r.json()
    assert dados["decisao"] == "pausar_qualidade"
    assert dados["fator_qualidade"] == 0
    assert "avaliação profissional" in dados["orientacao"]

    bom = {"ficha": ficha, "dor_max": 1, "sessoes_planejadas": 16,
           "sessoes_feitas": 16, "qualidade_falhadas": 0,
           "tempo_teste": "23:20", "tempo_teste_anterior": "25:00"}
    dados = cliente.post("/reteste/avaliar", json=bom).json()
    assert dados["decisao"] == "regenerar" and dados["fator_volume"] == 1.0
    assert dados["recalibrar_paces"] is True


def test_amostra_gratis_sem_download_completo(cliente):
    r = cliente.post("/amostra", json={
        "objetivo": "10 km", "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma"})
    assert r.status_code == 200
    texto = r.text.lower()
    for termo in ("exportar", "calendario.ics", "garmin", "coros", ".fit"):
        assert termo not in texto
    # E a amostra não consome código nenhum.
    assert cs.contar_disponiveis() == 2


def test_pagina_pos_compra_tem_downloads_e_reteste(cliente):
    html = cliente.get("/").text
    for trecho in ('id="pos-geracao"', "/exportar/calendario.ics",
                   "/exportar/garmin.zip", "/exportar/coros.txt",
                   "/reteste/avaliar", "GARMIN/NewFiles",
                   "sem gastar outro código", 'id="btn-ja-gerei"'):
        assert trecho in html, trecho
