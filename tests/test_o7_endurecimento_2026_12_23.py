"""Endurecimento do O7 — micro-lote companheiro do F-2 (23/12/2026,
decisão (ii) do Raul).

CAUSA RAIZ (diagnosticada, não presumida): a alternância do O7 era
uma máquina de estados sequencial guardada no rng do plano
("_o7_ultima_sem_generico"/"_o7_ultima_forma") com regra de
ADJACÊNCIA DE CALENDÁRIO: a forma B só saía quando a semana era
exatamente a seguinte à última semana genérica e a última forma
era A. Qualquer semana SEM a forma genérica no meio resetava a
cadeia para A. Na ficha 210377 as semanas de micro-dose são
1, 2, 3, 5, 6, 7 (a 4 não tem moderado genérico): as formas
entregues saíam A, B, A, A, B, A — e como as semanas 5/6/7 têm
DUAS sessões de micro-dose partilhando a forma da semana, a
sequência de sessões entregues continha A, A, A em seguida
(semanas 3, 5 e 5): a mesma sessão colapsada 3 vezes seguidas
para o atleta, que é a monotonia que o O7 existe para quebrar.
O defeito é latente e independe de semente: qualquer troca de
semente (como a do F-2) o expõe; sob a semente antiga o caso só
passava pela sorte do sorteio do código pinado.

CORREÇÃO NA CAUSA: a forma passou a ser FUNÇÃO PURA DA POSIÇÃO
da semana entre as semanas de micro-dose do plano (ímpar = A,
par = B), num registro chaveado pelo número da semana — o mesmo
padrão das variantes de rodagem leve do Bloco 5/O3. Lacuna de
calendário não reseta; remontagem da mesma semana reaplica a
decisão gravada; semana cuja montagem entregue perde a forma
genérica apaga o próprio registro.

Trava: (1) unidade da função pura — lacuna não reseta, remontagem
é idempotente, semana sem forma apaga o registro; (2) o caso
210377 entrega as formas A, B, A, B, A, B nas semanas de
micro-dose, na ordem; (3) o caso 210233 idem nas suas semanas de
micro-dose; (4) volumes dos dois casos intactos (o endurecimento
é redação, como o O7).
"""
import random
import re
from datetime import date

import main

import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    "o7base", os.path.join(os.path.dirname(__file__),
                           "test_o7_microdose_2026_12_22.py"))
_o7base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_o7base)

FICHA_210377 = _o7base.FICHA_210377
FICHA_210233 = _o7base.FICHA_210233
VOLUMES_210377 = _o7base.VOLUMES_210377_PRE_O7
VOLUMES_210233 = _o7base.VOLUMES_210233_PRE_O7

_ESTR_A = ("1km Aq progressivo (08:13 a 08:50/km · 6,8–7,3 km/h) + "
           "Moderado: 1km contínuos em Z3 (06:52 a 07:17/km · "
           "8,2–8,7 km/h) + 1km Desaq (08:13 a 08:50/km)")


def _tabela_micro():
    return [{"Dia": "Segunda", "Treino": "3km", "Estrutura": _ESTR_A}]


def _forma_da(tabela):
    return "B" if "Moderado progressivo" in tabela[0]["Estrutura"] else "A"


def test_endurecimento_lacuna_nao_reseta_a_alternancia():
    rng = random.Random(123)
    t1 = _tabela_micro()
    main._o7_aplicar_semana(t1, 1, rng)
    assert _forma_da(t1) == "A"
    # Semana 2 SEM a forma genérica: não reseta a cadeia.
    main._o7_aplicar_semana(
        [{"Dia": "Segunda", "Treino": "8km",
          "Estrutura": "Rodagem Leve (08:13 a 08:50/km)"}], 2, rng)
    t3 = _tabela_micro()
    main._o7_aplicar_semana(t3, 3, rng)
    assert _forma_da(t3) == "B", (
        "posição 2 entre as semanas de micro-dose = B, mesmo com "
        "lacuna de calendário na semana 2")
    t4 = _tabela_micro()
    main._o7_aplicar_semana(t4, 4, rng)
    assert _forma_da(t4) == "A"


def test_endurecimento_remontagem_idempotente_e_registro_apagado():
    rng = random.Random(7)
    t1 = _tabela_micro()
    main._o7_aplicar_semana(t1, 1, rng)
    t2 = _tabela_micro()
    main._o7_aplicar_semana(t2, 2, rng)
    assert _forma_da(t2) == "B"
    # Remontagem da semana 2 (V2/V3): reaplica B, não avança estado.
    t2b = _tabela_micro()
    main._o7_aplicar_semana(t2b, 2, rng)
    assert _forma_da(t2b) == "B"
    t3 = _tabela_micro()
    main._o7_aplicar_semana(t3, 3, rng)
    assert _forma_da(t3) == "A"
    # Remontagem da semana 3 SEM a forma: apaga o registro dela;
    # a próxima semana de micro-dose assume a posição 3 (= A).
    main._o7_aplicar_semana(
        [{"Dia": "Segunda", "Treino": "8km",
          "Estrutura": "Rodagem Leve (08:13 a 08:50/km)"}], 3, rng)
    t4 = _tabela_micro()
    main._o7_aplicar_semana(t4, 4, rng)
    assert _forma_da(t4) == "A"


def _formas_por_semana_micro(plano):
    formas = []
    for sem in plano["dados_pdf"]:
        fs = {"B" if "Moderado progressivo" in tr["Estrutura"] else "A"
              for tr in sem["treinos"]
              if re.search(r"Moderado( progressivo)?: [\d,]+km "
                           r"(contínuos em|dentro da zona) Z3",
                           tr["Estrutura"])}
        if fs:
            assert len(fs) == 1, "a forma é da semana, não da linha"
            formas.append((sem["semana"], fs.pop()))
    return formas


def test_endurecimento_210377_alterna_por_posicao():
    plano = _o7base._plano(FICHA_210377, "BAT-210377")
    formas = _formas_por_semana_micro(plano)
    assert [s for s, _ in formas] == [1, 2, 3, 5, 6, 7]
    assert [f for _, f in formas] == ["A", "B", "A", "B", "A", "B"], (
        "função pura da posição entre as semanas de micro-dose: "
        "a semana 5 é a 4ª semana de micro-dose = B, apesar da "
        "lacuna da semana 4")
    assert [s["volume"] for s in plano["dados_pdf"]] == VOLUMES_210377


def test_endurecimento_210233_alterna_por_posicao():
    plano = _o7base._plano(FICHA_210233, "BAT-210233")
    formas = _formas_por_semana_micro(plano)
    esperado = ["A" if i % 2 == 0 else "B" for i in range(len(formas))]
    assert [f for _, f in formas] == esperado
    assert [s["volume"] for s in plano["dados_pdf"]] == VOLUMES_210233
