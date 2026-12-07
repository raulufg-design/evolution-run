"""Testes de gerar_lote_deterministico (gerar_codigos.py).

Usa um seed INVENTADO só para os testes — nunca o seed real de
produção (CODIGOS_SEED). Por isso a lista gerada aqui não pode
coincidir com nenhum código real de venda.
"""

import os
import re

from gerar_codigos import gerar_lote_deterministico

# Seed inventado para os testes. Não é o seed real e não deve ser usado
# para gerar códigos de venda.
SEED_TESTE = "evo-teste-suite-2026-12-06"

FORMATO = re.compile(r"^EVO-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")


def test_mesmo_seed_gera_a_mesma_lista():
    primeira = gerar_lote_deterministico(SEED_TESTE)
    segunda = gerar_lote_deterministico(SEED_TESTE)
    assert primeira == segunda


def test_lista_tem_1000_codigos_unicos_no_formato():
    lote = gerar_lote_deterministico(SEED_TESTE)
    assert len(lote) == 1000
    assert len(set(lote)) == 1000
    assert all(FORMATO.match(codigo) for codigo in lote)


def test_lista_ordenada():
    lote = gerar_lote_deterministico(SEED_TESTE)
    assert lote == sorted(lote)


def test_seeds_diferentes_dao_listas_diferentes():
    lote_a = gerar_lote_deterministico(SEED_TESTE)
    lote_b = gerar_lote_deterministico("evo-teste-suite-outro-seed")
    assert lote_a != lote_b
    # Listas de seeds distintos praticamente não se sobrepõem.
    assert len(set(lote_a) & set(lote_b)) == 0


def test_seed_de_teste_nao_e_o_seed_real(monkeypatch):
    # O seed de teste é inventado: nunca pode ser o segredo de produção.
    seed_real = os.environ.get("CODIGOS_SEED", "")
    assert SEED_TESTE != seed_real
    assert "teste" in SEED_TESTE
    # E a geração não depende do segredo real estar (ou não) no ambiente.
    monkeypatch.delenv("CODIGOS_SEED", raising=False)
    assert gerar_lote_deterministico(SEED_TESTE) == gerar_lote_deterministico(
        SEED_TESTE
    )


def test_quantidade_menor_respeitada():
    lote = gerar_lote_deterministico(SEED_TESTE, quantidade=10)
    assert len(lote) == 10
    assert len(set(lote)) == 10
    assert all(FORMATO.match(codigo) for codigo in lote)
