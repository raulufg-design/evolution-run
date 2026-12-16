"""Cérebro especialista do motor (16/12/2026), prévia local."""
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_motor_p1_p2_p3_2026_12_16 import ciclo, especificas, ficha

from main import (
    MATRIZ_PRIORIDADES_CEREBRO, _banco_estimulos, _objetivo_por_deficit,
    escolher_estimulos_qualidade,
)


def test_matriz_prioridades_por_distancia():
    m = MATRIZ_PRIORIDADES_CEREBRO
    assert m["5 km"]["vo2"] > m["21 km"]["vo2"]
    assert m["42 km"]["durabilidade"] == max(m["42 km"].values())
    assert m["15 km"]["durabilidade"] > 0
    assert m["10 km"]["limiar"] == max(m["10 km"].values())


def test_banco_etiquetado_com_evidencia():
    primario, secundario = _banco_estimulos(
        "Fase Específica", "21 km", "Intermediário",
        "06:00", "05:30", "05:00", "04:40", "04:20")
    for est in primario + secundario:
        et = est["etiqueta"]
        assert et["objetivo"] == est["objetivo"]
        assert et["risco"] in (1, 2, 3)
        assert et["evidencia"]
        assert et["nivel_minimo"] in ("Iniciante", "Intermediário")


def test_otimizador_deficit_deterministico_e_travas():
    hist = []
    seq = []
    for _ in range(12):
        obj = _objetivo_por_deficit("42 km", hist, "Intermediário")
        seq.append(obj)
        hist.append(obj)
    # Maratona: limiar/ritmo dominam, VO2 é manutenção rara.
    assert Counter(seq)["vo2"] <= 2
    assert Counter(seq)["limiar"] >= Counter(seq)["vo2"]
    # 5 km: VO2 aparece cedo e com frequência.
    hist = []
    seq5 = []
    for _ in range(10):
        obj = _objetivo_por_deficit("5 km", hist, "Intermediário")
        seq5.append(obj)
        hist.append(obj)
    assert Counter(seq5)["vo2"] >= 3
    # Trava do iniciante: VO2 zerado no otimizador.
    hist = []
    for _ in range(8):
        obj = _objetivo_por_deficit("5 km", hist, "Iniciante")
        assert obj != "vo2"
        hist.append(obj)


def test_cerebro_exposicao_e_explicacao_semanal():
    for dist, vol, atual, alvo in [("5 km", 35, "24:00", "22:30"),
                                   ("15 km", 45, "1:15:00", "1:10:00"),
                                   ("42 km", 55, "3:40:00", "3:30:00")]:
        semanas = ciclo(ficha(dist, vol, atual, alvo), semanas=20)
        for info, tabela, total, resumo in semanas:
            assert resumo["explicacao_cerebro"], (dist, info)
            assert resumo["qualidade_pct"] <= 20, (dist, info, resumo)
            assert resumo["exposicoes_qualidade"] <= 1
    # 15 km mantém VO2 + bloco com o otimizador.
    textos = " ".join(t["Estrutura"] for _, tab, _, _ in
                      especificas(ficha("15 km", 45, "1:15:00", "1:10:00"),
                                  semanas=20) for t in tab)
    assert "Tiros 800m (VO2" in textos or "Tiros 1000m (VO2" in textos


def test_cerebro_dor_sem_vo2_forte():
    f = ficha("10 km", 40, "50:00", "47:00", dor=True)
    for info, tabela, total, resumo in ciclo(f, semanas=20):
        textos = " ".join(t["Estrutura"] for t in tabela)
        assert "Tiros 800m (VO2" not in textos
        assert "Tiros 1000m (VO2" not in textos


def test_escolha_reprodutivel_mesma_semente():
    def roda():
        rng = random.Random(99)
        out = []
        for sem in range(1, 13):
            p, s = escolher_estimulos_qualidade(
                sem, "Fase Específica", "21 km", "Intermediário",
                "06:00", "05:30", "05:00", "04:40", "04:20", rng=rng,
                volume_semana=50, perfil="evolucao", unico=True,
                max_dist_parte_primario=6)
            out.append(p["desc_parte"])
        return out
    assert roda() == roda()
