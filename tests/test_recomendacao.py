"""Testes de obter_recomendacao_dias (main.py).

Os 9 combos (3 grupos de distância × 3 níveis) com os textos exatos
da calculadora, copiados de main.py::obter_recomendacao_dias.
"""

import pytest

from main import obter_recomendacao_dias


@pytest.mark.parametrize(
    "distancia,experiencia,esperado",
    [
        # Distâncias curtas: 3, 5 e 10 km
        (
            "5 km",
            "Iniciante",
            "3 dias/semana (base sólida e recuperação articular; referência de volume ~20–35 km/sem)",
        ),
        (
            "5 km",
            "Intermediário",
            "3 a 4 dias/semana (bom equilíbrio entre estímulo de velocidade e recuperação; referência ~35–55 km/sem)",
        ),
        (
            "5 km",
            "Avançado",
            "4 a 5 dias/semana (maior frequência para sustentar estímulos de VO2/ritmo sem sobrecarga isolada; referência ~55–80+ km/sem)",
        ),
        # Distâncias médias: 15 e 21 km
        (
            "21 km",
            "Iniciante",
            "3 a 4 dias/semana (foco em concluir com segurança e progressão gradual do longo; referência ~25–45 km/sem)",
        ),
        (
            "21 km",
            "Intermediário",
            "4 a 5 dias/semana (melhor distribuição de limiar e longos; referência ~45–70 km/sem)",
        ),
        (
            "21 km",
            "Avançado",
            "5 a 6 dias/semana (sustentação de volume e ritmo de prova; referência ~70–95+ km/sem)",
        ),
        # Distância longa: 42 km
        (
            "42 km",
            "Iniciante",
            "4 dias/semana (prioridade absoluta em concluir com margem de segurança; referência ~35–55 km/sem)",
        ),
        (
            "42 km",
            "Intermediário",
            "4 a 5 dias/semana (suporte ao volume de longos e blocos de ritmo; referência ~55–80 km/sem)",
        ),
        (
            "42 km",
            "Avançado",
            "5 a 6 dias/semana (essencial para metas de performance alta, como buscar sub-3h com volume elevado; referência ~80–110+ km/sem)",
        ),
    ],
)
def test_recomendacao_nove_combos(distancia, experiencia, esperado):
    assert obter_recomendacao_dias(distancia, experiencia) == esperado


@pytest.mark.parametrize(
    "distancia,experiencia,esperado",
    [
        (
            "3 km",
            "Iniciante",
            "3 dias/semana (base sólida e recuperação articular; referência de volume ~20–35 km/sem)",
        ),
        (
            "10 km",
            "Avançado",
            "4 a 5 dias/semana (maior frequência para sustentar estímulos de VO2/ritmo sem sobrecarga isolada; referência ~55–80+ km/sem)",
        ),
        (
            "15 km",
            "Intermediário",
            "4 a 5 dias/semana (melhor distribuição de limiar e longos; referência ~45–70 km/sem)",
        ),
    ],
)
def test_recomendacao_outras_distancias_do_mesmo_grupo(
    distancia, experiencia, esperado
):
    """As demais distâncias de cada grupo devolvem o mesmo texto."""
    assert obter_recomendacao_dias(distancia, experiencia) == esperado
