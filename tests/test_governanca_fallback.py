"""Governança do fallback EN — fecha a porta na origem (17/12/2026).

A Fase 2 Lote 1 zerou a dívida completando o glossário e criou a
trava que detecta resíduo PT nas superfícies amostradas. Faltava o
mecanismo: frase sem cobertura continuava capaz de sair híbrida
PT/EN em silêncio em produção. Estes testes travam o comportamento
novo de i18n_en.translate_text:

- frase sem cobertura NÃO sai híbrida: volta a frase PT íntegra
  (defeito visível e honesto) e a ocorrência fica registrada de
  forma estruturada e inspecionável (registros_cobertura + log);
- em modo estrito (CI), a mesma frase levanta TraducaoSemCobertura
  nomeando a frase — a suíte passa a exigir cobertura;
- o inventário de textos que o motor emite (matriz da trava da
  Fase 2 Lote 1: 11 casos de plano adaptado + PDF renderizado +
  6 arquétipos da amostra) exercitado com a governança ativa tem
  ZERO frases inseguras;
- traduções conhecidas não mudam (âncoras literais).
"""
import logging
import os

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

import pytest
from fastapi.testclient import TestClient

import i18n_en
import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes
from test_fase2_lote1_divida_en import _CASOS_PDF, _PERFIS_AMOSTRA, _ficha, _valores

client = TestClient(main.app, raise_server_exceptions=False)

_FRASES_NOVAS = [
    "Treino de tiros curtos na pista com vento forte contra",
    "Semana de polimento com banho de gelo depois do longo",
    "Alongamento dinamico antes de sair e mobilidade do quadril",
]


@pytest.fixture(autouse=True)
def _governanca_limpa():
    i18n_en.limpar_registros_cobertura()
    i18n_en.definir_modo_estrito(False)
    yield
    i18n_en.definir_modo_estrito(False)
    i18n_en.limpar_registros_cobertura()


def test_caso_sintetico_caminho_seguro_e_registro(caplog):
    with caplog.at_level(logging.WARNING, logger="i18n_en.cobertura"):
        for frase in _FRASES_NOVAS:
            # Produção nunca quebra e nunca devolve híbrido:
            # a frase volta íntegra em PT.
            assert i18n_en.translate_text(frase) == frase
    registros = {r["frase_pt"]: r for r in i18n_en.registros_cobertura()}
    assert set(registros) == set(_FRASES_NOVAS)
    for frase in _FRASES_NOVAS:
        assert registros[frase]["ocorrencias"] == 1
        assert registros[frase]["marcadores"], frase
        # A candidata híbrida rejeitada fica guardada p/ inspeção.
        assert registros[frase]["candidata_rejeitada"] != frase
        assert frase in caplog.text


def test_caso_sintetico_modo_estrito_levanta_nomeando():
    i18n_en.definir_modo_estrito(True)
    with pytest.raises(i18n_en.TraducaoSemCobertura) as exc:
        i18n_en.translate_text(_FRASES_NOVAS[0])
    assert exc.value.frase == _FRASES_NOVAS[0]
    assert _FRASES_NOVAS[0] in str(exc.value)
    assert exc.value.marcadores


def test_traducoes_conhecidas_nao_mudam():
    # Âncoras do comportamento pré-governança (glossário + unidades).
    assert i18n_en.translate_text("Aquecimento") == "Warm-up"
    assert i18n_en.translate_text("Desaquecimento") == "Cool-down"
    assert i18n_en.translate_text("Semana de limiar") == "Threshold week"
    assert i18n_en.translate_text("10 km") == "6.21 mi"
    assert i18n_en.translate_text(
        "Pace 6:00 min/km · Velocidade 10,0 km/h"
    ) == "Pace 9:39/mi · Speed 6.2 mph"
    # Nada disso pode ter gerado registro de falta de cobertura.
    assert i18n_en.registros_cobertura() == []


def test_inventario_cobertura_zero_inseguras(monkeypatch):
    """Exercita o inventário enumerável com a governança ativa.

    Superfícies de chamada direta (plano adaptado + PDF) rodam em
    modo estrito: qualquer frase insegura levanta nomeando a frase.
    A amostra passa pela fronteira HTTP, então roda em modo normal
    e a exigência é o coletor vazio ao fim, listando as frases.
    """
    monkeypatch.setenv("EN_ENABLED", "1")
    distintas = set()
    i18n_en.definir_modo_estrito(True)
    try:
        for i, kw in enumerate(_CASOS_PDF):
            ficha = _ficha(**kw)
            plano = main._montar_dados_plano(ficha, "TESTE")
            adaptado = adaptar_plano_real(
                plano, ficha, main._blocos_enxutos,
                main._blocos_grafico_treino)
            distintas.update(_valores(adaptado))
            if i < 2:
                assert gerar_pdf_en_bytes(adaptado)
    finally:
        i18n_en.definir_modo_estrito(False)
    assert i18n_en.registros_cobertura() == []

    for i, payload in enumerate(_PERFIS_AMOSTRA):
        main._limpar_limites_taxa()
        r = client.post("/en/sample", json=payload)
        assert r.status_code == 200, (i, r.text)
        distintas.update(
            v for v in _valores(r.json()) if isinstance(v, str))
    registros = i18n_en.registros_cobertura()
    assert registros == [], (
        "frases inseguras no inventário: "
        + "; ".join(r["frase_pt"] for r in registros))
    # Tamanho do inventário exercitado (declarado no relatório).
    print(f"\nINVENTARIO_COBERTURA strings distintas={len(distintas)}")
    assert len(distintas) > 500
