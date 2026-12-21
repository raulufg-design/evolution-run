"""Bloco 5 — Lote da Monotonia (O2+O3, motor 1.5.0).

Trava permanente do estudo de monotonia de 2026-12-20. O motor já
tinha memória anti-monotonia, mas ela guardava a escolha do BANCO
e o aluno lia a forma REESCRITA pela dose: formatos distintos
colapsavam para a mesma forma entregue ("Limiar: Xkm contínuos")
e a memória não enxergava a repetição (camada 1); a chave do
filtro (pré-dose) não casava com a do registro (pós-dose) (camada
2); e 89,4% dos pares de semanas idênticas eram semanas sem
qualidade montada, onde o único sorteio era a variante do texto
leve/longo — com reposição (camada 3).

Correções travadas aqui:
- O2: o pool primário é filtrado pela forma que cada candidato
  ENTREGARIA (pós-teto) contra as 2 últimas formas entregues.
- O3: as variantes da rodagem leve são sorteadas sem reposição
  POR SEMANA entregue — a memória por chamada (v1 do protótipo)
  falhava nas remontagens V2/V3, em que a chamada entregue cai
  sempre na mesma paridade; remontar a mesma semana sobrescreve
  o registro DELA, nunca o da anterior.

Os casos são as fichas literais dissecadas no estudo (sementes
da grade da Bateria Aleatória), geradas com a data congelada em
2026-12-20 — a mesma régua do estudo e da bateria. Nenhuma dose,
volume ou regra é afirmada aqui: o que se trava é a NÃO-repetição
da forma entregue.
"""
import random
import re
from datetime import date

import pytest

import main

_HOJE_CONGELADO = date(2026, 12, 20)


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return _HOJE_CONGELADO


@pytest.fixture(autouse=True)
def _congelar_hoje_no_motor(monkeypatch):
    monkeypatch.setattr(main, "date", _DataCongelada)


# Fichas dissecadas no estudo (grade da Bateria Aleatória 20/12).
FICHAS = {
    # Camada 1: semanas 12/13/14 escolhiam formatos distintos do
    # banco e entregavam "Limiar contínuo" 3x.
    100449: {"nome": "Bateria", "idade": 44, "distancia": "10 km",
             "tempo_atual": "1:09:15", "tempo_alvo": "1:07:30",
             "experiencia": "Iniciante", "volume_semanal": 21,
             "data_prova": "2027-04-25",
             "dias_treino": ["Quinta", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "6m_2a",
             "fortalecimento": "nao", "lesao_12m": "voltou",
             "maior_distancia": "ate_5km",
             "regularidade": "quase_todas", "tempo_max_sessao_min": 90},
    # Camada 2: "Moderado em Terços" nas semanas 2 e 3 seguidas,
    # com a memória ativa (a chave não casava).
    100301: {"nome": "Bateria", "idade": 76, "distancia": "5 km",
             "tempo_atual": "0:30:05", "tempo_alvo": "0:27:50",
             "experiencia": "Iniciante", "volume_semanal": 27,
             "data_prova": "2027-04-11",
             "dias_treino": ["Segunda", "Terça", "Quarta", "Sexta",
                             "Sábado", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "comecando",
             "fortalecimento": "vezes", "lesao_12m": "nao",
             "maior_distancia": "10km", "regularidade": "quase_todas",
             "tempo_max_sessao_min": 180, "pausa_recente": "7_14d"},
    # Camada 3: longo das semanas 2 e 3 com a mesma variante
    # ("contínua") e semanas byte a byte idênticas.
    100021: {"nome": "Bateria", "idade": 30, "distancia": "5 km",
             "tempo_atual": "0:37:55", "tempo_alvo": "0:34:50",
             "experiencia": "Iniciante", "volume_semanal": 14,
             "data_prova": "2027-06-06",
             "dias_treino": ["Segunda", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "comecando",
             "fortalecimento": "vezes", "lesao_12m": "nao",
             "maior_distancia": "10km", "regularidade": "quase_todas",
             "maior_sessao_30d_km": 2.2, "terreno": "esteira"},
    # Camada 3 (dor): pares de semanas idênticas em 10/11, 14/15,
    # 19 e 23 na régua da bateria.
    100982: {"nome": "Bateria", "idade": 27, "distancia": "15 km",
             "tempo_atual": "1:25:55", "tempo_alvo": "1:24:40",
             "experiencia": "Intermediário", "volume_semanal": 72,
             "data_prova": "2027-07-25",
             "dias_treino": ["Quarta", "Sexta", "Sábado"],
             "dia_longo": "Sábado", "anos_corrida": "menos_6m",
             "fortalecimento": "2x_mais", "lesao_12m": "com_dor",
             "maior_distancia": "15_21km",
             "regularidade": "quase_todas", "calor_prova": "quente",
             "tempo_max_longo_min": 60,
             "metodologia_escolhida": "evolucao"},
    # Camada 3 (dor): o longo alterna entre semanas consecutivas.
    100941: {"nome": "Bateria", "idade": 74, "distancia": "15 km",
             "tempo_atual": "1:39:45", "tempo_alvo": "1:33:00",
             "experiencia": "Iniciante", "volume_semanal": 21,
             "data_prova": "2027-02-14",
             "dias_treino": ["Sexta", "Sábado", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "6m_2a",
             "fortalecimento": "nao", "lesao_12m": "com_dor",
             "maior_distancia": "ate_5km",
             "regularidade": "quase_todas", "calor_prova": "ameno",
             "tempo_max_longo_min": 90, "pausa_recente": "7_14d"},
    # Camada 3 (dor, janela curta): pares idênticos em 2 e 3.
    100005: {"nome": "Bateria", "idade": 34, "distancia": "5 km",
             "tempo_atual": "0:31:10", "tempo_alvo": "0:29:15",
             "experiencia": "Iniciante", "volume_semanal": 28,
             "data_prova": "2027-01-24",
             "dias_treino": ["Segunda", "Sábado"],
             "dia_longo": "Sábado", "anos_corrida": "menos_6m",
             "fortalecimento": "vezes", "lesao_12m": "nao",
             "maior_distancia": "ate_5km",
             "regularidade": "quase_todas", "dor_atual": True,
             "tipo_dor": "ossea_focal", "dor_escala": 7,
             "maior_sessao_30d_km": 4.4,
             "metodologia_escolhida": "experiente"},
}

_RE_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_RE_KM = re.compile(r"([\d]+(?:[.,][\d]+)?)\s*km")


def _gerar(seed):
    ficha = main.FichaAluno(codigo_acesso=f"BAT-{seed}",
                            **FICHAS[seed])
    plano = main._montar_dados_plano(ficha, f"BAT-{seed}")
    return plano["dados_pdf"]


def _km_de(texto):
    m = _RE_KM.search(texto or "")
    return float(m.group(1).replace(",", ".")) if m else 0.0


def _assinatura_semana(sem):
    """Régua da bateria: (tipo, estrutura, km) por sessão."""
    return [(main._tipo_curto_dia(t["Estrutura"]), t["Estrutura"],
             _km_de(t["Treino"])) for t in sem["treinos"]]


def _forma_principal(sem):
    """Forma entregue da parte principal do dia forte, com os
    números normalizados (a régua de forma da bateria): é a forma
    que o aluno lê, não a escolha do banco."""
    for t in sem["treinos"]:
        estr = t["Estrutura"]
        if " Aq " not in f" {estr} " and "Aq progressivo" not in estr \
                and "Aq:" not in estr:
            continue
        partes = [p.strip() for p in estr.split(" + ")]
        principais = [p for p in partes
                      if "Aq" not in p and "Desaq" not in p
                      and not p.startswith("recuperações")]
        if principais:
            return _RE_NUM.sub("#", principais[0])
    return None


def _semana(dados, n):
    return next(s for s in dados if s["semana"] == n)


# --- Guarda estrutural: nenhuma semana repetida --------------------

@pytest.mark.parametrize("seed", sorted(FICHAS))
def test_nenhuma_semana_consecutiva_identica(seed):
    dados = _gerar(seed)
    for a, b in zip(dados, dados[1:]):
        assert _assinatura_semana(a) != _assinatura_semana(b), (
            f"seed {seed}: semanas {a['semana']} e {b['semana']} "
            "byte a byte idênticas na régua da bateria")


# --- Camada 1 (O2): a forma entregue gira --------------------------

def test_100449_forma_entregue_gira_na_especifica():
    dados = _gerar(100449)
    formas = [_forma_principal(_semana(dados, n)) for n in (12, 13, 14)]
    assert all(formas), formas
    # Antes: as três eram "Limiar: #km contínuos..." — a escolha do
    # banco girava, a forma entregue não.
    assert len(set(formas)) == 3, formas


# --- Camada 2 (O2): filtro e registro na mesma chave ---------------

def test_100301_forma_entregue_nao_repete_em_semanas_seguidas():
    dados = _gerar(100301)
    f2 = _forma_principal(_semana(dados, 2))
    f3 = _forma_principal(_semana(dados, 3))
    assert f2 and f3
    assert f2 != f3, (f2, f3)


# --- Camada 3 (O3): a variante do longo alterna --------------------

def test_100021_variante_do_longo_alterna():
    dados = _gerar(100021)
    longo = FICHAS[100021]["dia_longo"]

    def texto_longo(n):
        sem = _semana(dados, n)
        return next(t["Estrutura"] for t in sem["treinos"]
                    if t["Dia"] == longo)

    assert texto_longo(2) != texto_longo(3)


# --- Armadilha da remontagem: memória POR SEMANA -------------------

def test_memoria_de_variantes_e_por_semana_sob_remontagem():
    """As travas V2/V3 REMONTAM a semana com o mesmo rng. Com
    memória por chamada (v1 do protótipo), a remontagem quebrava
    a alternância; com memória por semana, remontar a semana N
    sobrescreve só o registro de N e a semana N+1 continua sem
    repetir a variante entregue de N."""
    ficha = main.FichaAluno(codigo_acesso="B5-ARMADILHA",
                            **FICHAS[100021])
    zonas = main._calcular_zonas_pace(ficha.tempo_atual,
                                      ficha.distancia,
                                      ficha.tempo_alvo)
    rng = random.Random(20261220)

    def info(sem):
        return {"semana": sem, "fase": "Base", "volume": 14,
                "semanas_faltando": 24 - sem, "semanas_totais": 24}

    def texto_longo(tabela):
        return next(t["Estrutura"] for t in tabela
                    if t["Dia"] == ficha.dia_longo)

    # Semana 6 montada DUAS vezes (remontagem tipo V2/V3) e a
    # semana 7 uma vez, todas com o mesmo rng do plano.
    main.montar_tabela_semana_detalhada(info(6), ficha, zonas, rng=rng)
    tab6, _, _ = main.montar_tabela_semana_detalhada(
        info(6), ficha, zonas, rng=rng)
    tab7, _, _ = main.montar_tabela_semana_detalhada(
        info(7), ficha, zonas, rng=rng)

    registro = getattr(rng, "_var_longo_semana", {})
    # O registro é por semana: a remontagem não criou chave nova
    # nem tocou em semana alheia.
    assert set(registro) == {6, 7}, registro
    # E a alternância sobreviveu à remontagem.
    assert registro[6] != registro[7], registro
    assert texto_longo(tab6) != texto_longo(tab7)


# --- Guarda de mecanismo (estilo F4) -------------------------------

def test_mecanismo_o2_o3_presente_no_motor():
    import inspect
    fonte_escolha = inspect.getsource(main.escolher_estimulos_qualidade)
    assert "_historico_entregue_prim" in fonte_escolha
    assert "_chave_entregue" in fonte_escolha
    fonte_montagem = inspect.getsource(
        main.montar_tabela_semana_detalhada)
    assert "_semana_atual" in fonte_montagem
    fonte_rodagem = inspect.getsource(main._rodagem_leve_texto)
    assert "_var_leve_semana" in fonte_rodagem
    assert "_var_longo_semana" in fonte_rodagem
