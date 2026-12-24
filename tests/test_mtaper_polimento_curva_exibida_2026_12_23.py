"""Lote M-TAPER — Polimento sobre a curva EXIBIDA (Ofensiva de
Auditoria, Rodada 1, achado M-1; 2026-12-23).

O defeito: o Polimento derivava da curva PLANEJADA
(`pico_alcancado` de `planejar_semanas`) enquanto a curva EXIBIDA
da Base/Específica podia desabar na montagem (a remontagem V2 em
espiral, tetos de tempo, capacidade dos dias): o taper "voltava"
ao planejado e subia ACIMA da carga que o atleta vinha exibindo,
com longo recorde dentro do taper — o único plano da Rodada 1 que
o Teste do Treinador Experiente NÃO seguiria.

Trava permanente (a régua que faltava — a checagem de progressão
da bateria excluía transições para o Polimento, e nenhuma régua
comparava o taper com a Específica EXIBIDA):
- em todo plano, o volume exibido de qualquer semana de Polimento
  (fora a da prova) é <= a mediana dos volumes EXIBIDOS da Fase
  Específica;
- o longo de qualquer semana de Polimento é <= o maior longo
  EXIBIDO da Fase Específica (nunca recorde no taper);
- a transição PARA uma semana de Polimento respeita o mesmo teto
  de progressão do resto do ciclo (+14% sobre a semana anterior
  exibida) — o buraco da régua de transições fecha junto.

Os casos literais são as reproduções dissecadas na Rodada 1
(seeds 712266, 711740 e 712420 da bateria de bordas), geradas com
a data congelada em 2026-12-20, a mesma régua da bateria. A
varredura cobre a família da compressão (poucos dias, volume
declarado alto, teto de longo) nas cinco distâncias.
"""
import statistics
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


# Reproduções exatas do achado M-1 (bateria da Rodada 1).
FICHAS_M1 = {
    # Específica exibida a 6 km/sem (longo 3 km, S14-S21) e taper
    # 22/19/13 com longo de 17 km DENTRO do taper.
    712266: {"nome": "Bateria", "idade": 48, "distancia": "42 km",
             "tempo_atual": "4:20:35", "tempo_alvo": "4:00:10",
             "experiencia": "Avançado", "volume_semanal": 54,
             "data_prova": "2027-06-13",
             "dias_treino": ["Terça", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "2a_5a",
             "fortalecimento": "vezes", "lesao_12m": "nao",
             "maior_distancia": "15_21km", "regularidade": "metade",
             "calor_prova": "quente"},
    # Específica inteira a 6 km/sem (longo 3 km); Polimento
    # 14/13/10 com o maior longo do ciclo (9 km) nascendo no taper.
    711740: {"nome": "Bateria", "idade": 30, "distancia": "21 km",
             "tempo_atual": "1:58:00", "tempo_alvo": "1:53:30",
             "experiencia": "Iniciante", "volume_semanal": 20,
             "data_prova": "2027-05-30",
             "dias_treino": ["Quinta", "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "6m_2a",
             "fortalecimento": "vezes", "lesao_12m": "nao",
             "maior_distancia": "10km",
             "regularidade": "quase_todas"},
    # Específica exibida mediana 21 km; Polimento exibido até 49 km.
    712420: {"nome": "Bateria", "idade": 46, "distancia": "42 km",
             "tempo_atual": "4:15:35", "tempo_alvo": "3:55:40",
             "experiencia": "Intermediário", "volume_semanal": 137,
             "data_prova": "2027-03-21",
             "dias_treino": ["Segunda", "Quarta", "Sábado",
                             "Domingo"],
             "dia_longo": "Domingo", "anos_corrida": "menos_6m",
             "fortalecimento": "nao", "lesao_12m": "nao",
             "maior_distancia": "15_21km", "regularidade": "metade",
             "maior_sessao_30d_km": 5.8, "calor_prova": "quente",
             "terreno": "esteira", "tempo_max_longo_min": 60},
}

# Varredura da família da compressão: poucos dias x volume
# declarado alto x teto, nas cinco distâncias e três níveis.
_VARREDURA = []
for _dist, _tempo, _alvo in (
        ("5 km", "0:32:00", "0:30:00"), ("10 km", "1:05:00", "1:01:00"),
        ("15 km", "1:38:00", "1:32:00"), ("21 km", "2:10:00", "2:02:00"),
        ("42 km", "4:30:00", "4:12:00")):
    for _nivel, _vol in (("Iniciante", 18), ("Intermediário", 45),
                         ("Avançado", 80)):
        _VARREDURA.append({
            "nome": "Bateria", "idade": 40, "distancia": _dist,
            "tempo_atual": _tempo, "tempo_alvo": _alvo,
            "experiencia": _nivel, "volume_semanal": _vol,
            "data_prova": "2027-05-16",
            "dias_treino": ["Terça", "Domingo"],
            "dia_longo": "Domingo", "anos_corrida": "2a_5a",
            "fortalecimento": "vezes", "lesao_12m": "nao",
            "maior_distancia": "15_21km", "regularidade": "metade"})
        _VARREDURA.append({
            "nome": "Bateria", "idade": 52, "distancia": _dist,
            "tempo_atual": _tempo, "tempo_alvo": _alvo,
            "experiencia": _nivel, "volume_semanal": _vol,
            "data_prova": "2027-06-20",
            "dias_treino": ["Segunda", "Quarta", "Sexta", "Domingo"],
            "dia_longo": "Domingo", "anos_corrida": "mais_5a",
            "fortalecimento": "2x_mais", "lesao_12m": "nao",
            "maior_distancia": "15_21km",
            "regularidade": "quase_todas", "tempo_max_longo_min": 75})


def _semanas(plano, ficha):
    """(fase, volume exibido, longo exibido, eh_prova) por semana."""
    saida = []
    for sem in plano["dados_pdf"]:
        longo = 0.0
        for tr in sem["treinos"]:
            if tr["Dia"] == ficha.dia_longo:
                longo = max(longo, main._parse_km_treino(tr) or 0)
        saida.append({
            "fase": sem["fase"], "volume": sem["volume"],
            "longo": longo,
            "prova": any("PROVA" in str(tr["Treino"]).upper()
                         for tr in sem["treinos"]),
        })
    return saida


def _assert_taper_sobre_curva_exibida(plano, ficha, rotulo):
    semanas = _semanas(plano, ficha)
    esp = [s for s in semanas if "Específica" in s["fase"]]
    pol = [s for s in semanas
           if "Polimento" in s["fase"] and not s["prova"]]
    if not esp or not pol:
        return
    mediana_esp = statistics.median([s["volume"] for s in esp])
    longo_max_esp = max(s["longo"] for s in esp)
    anterior = None
    for s in semanas:
        if "Polimento" in s["fase"] and not s["prova"]:
            assert s["volume"] <= mediana_esp, (
                f"{rotulo}: semana de Polimento com {s['volume']} km "
                f"acima da mediana exibida da Específica "
                f"({mediana_esp} km) — taper invertido")
            assert s["longo"] <= longo_max_esp, (
                f"{rotulo}: longo de {s['longo']} km no Polimento "
                f"acima do maior longo exibido da Específica "
                f"({longo_max_esp} km) — recorde no taper")
            if anterior and int(anterior * 1.14) >= 3:
                teto_transicao = int(anterior * 1.14)
                assert s["volume"] <= teto_transicao, (
                    f"{rotulo}: transição para o Polimento de "
                    f"{anterior} para {s['volume']} km "
                    f"(+{100 * (s['volume'] - anterior) / anterior:.0f}%) "
                    f"fura o teto de +14% da régua de progressão")
        anterior = s["volume"]


def _gerar(ficha_dict, codigo):
    ficha = main.FichaAluno(codigo_acesso=codigo, **ficha_dict)
    return ficha, main._montar_dados_plano(ficha, codigo)


@pytest.mark.parametrize("seed", sorted(FICHAS_M1))
def test_m1_reproducoes_taper_sobre_curva_exibida(seed):
    ficha, plano = _gerar(FICHAS_M1[seed], f"BAT-{seed}")
    _assert_taper_sobre_curva_exibida(plano, ficha, f"seed {seed}")


def test_m1_seed_712266_sem_longo_recorde_no_taper():
    ficha, plano = _gerar(FICHAS_M1[712266], "BAT-712266")
    semanas = _semanas(plano, ficha)
    pol = [s for s in semanas
           if "Polimento" in s["fase"] and not s["prova"]]
    # Antes da correção: taper 22/19/13, longo de 17 km no taper
    # após 8 semanas de longo de 3 km.
    assert max(s["longo"] for s in pol) <= 5
    assert max(s["volume"] for s in pol) <= 6


def test_m1_seed_711740_maior_longo_do_ciclo_nao_nasce_no_taper():
    ficha, plano = _gerar(FICHAS_M1[711740], "BAT-711740")
    semanas = _semanas(plano, ficha)
    pol = [s for s in semanas
           if "Polimento" in s["fase"] and not s["prova"]]
    # Antes da correção: maior longo do ciclo (9 km) nascia no
    # taper, com a Específica inteira em longos de 3 km.
    assert max(s["longo"] for s in pol) <= 3


def test_varredura_familia_compressao():
    for i, ficha_dict in enumerate(_VARREDURA):
        ficha, plano = _gerar(ficha_dict, f"BAT-V{i}")
        _assert_taper_sobre_curva_exibida(
            plano, ficha,
            f"varredura[{i}] {ficha_dict['distancia']} "
            f"{ficha_dict['experiencia']} vol "
            f"{ficha_dict['volume_semanal']}")

