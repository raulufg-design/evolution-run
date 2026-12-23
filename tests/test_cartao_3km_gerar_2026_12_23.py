"""Alinhamento do cartão de 3 km do /gerar (Fase Brutal, FB-H01).

A promessa pública inteira é 5–42 km (site, quiz, Hotmart, bio):
o quiz não vende 3 km e a amostra não gera 3 km. O gerador, porém,
oferecia o cartão de 3 km na etapa 2 — uma distância entregável
mas não anunciada, ponta solta entre promessa e entrega. Decisão
do Raul (sequência da virada, 23/12/2026): remover o CARTÃO.

É alinhamento de SUPERFÍCIE, não remoção de capacidade: o motor
segue suportando 3 km de ponta a ponta (o Literal do quiz e o
mapeamento continuam aceitando a distância, como estas travas
provam) — se um dia o 3 km for vendido, o cartão volta por
decisão de produto, não por acidente.
"""
import os

import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


def test_gerar_sem_cartao_nem_opcao_3km():
    gerar = _ler("gerar.html")
    assert 'data-dist="3 km"' not in gerar
    assert '<option value="3 km">' not in gerar
    # As cinco distâncias da promessa seguem oferecidas.
    for d in ("5 km", "10 km", "15 km", "21 km", "42 km"):
        assert f'data-dist="{d}"' in gerar, d


def test_motor_segue_capaz_de_3km():
    # A capacidade NÃO foi removida: o quiz (API) ainda mapeia a
    # ficha de 3 km e a amostra de 3 km continua gerável — o que
    # saiu foi só a vitrine do gerador.
    respostas = main.RespostasQuizCurto(
        objetivo="3 km", nivel="iniciante", rotina="leve",
        dor="nenhuma", idade_faixa="30_39")
    ficha = main.mapear_quiz_para_ficha(respostas)
    assert ficha.distancia == "3 km"
    amostra = main.gerar_amostra(respostas)
    assert amostra["semana"]["treinos"], "amostra de 3 km vazia"
