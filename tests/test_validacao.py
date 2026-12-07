"""Testes de validação da FichaAluno (main.py)."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from main import FichaAluno


def _ficha_valida(**overrides):
    dados = {
        "codigo_acesso": "EVO-TEST-0001",
        "nome": "Atleta Teste",
        "distancia": "10 km",
        "tempo_atual": "55:00",
        "tempo_alvo": "50:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(days=90)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado"],
        "dia_longo": "Sábado",
    }
    dados.update(overrides)
    return FichaAluno(**dados)


def test_ficha_valida_passa():
    ficha = _ficha_valida()
    assert ficha.distancia == "10 km"
    assert ficha.dia_longo == "Sábado"
    assert ficha.volume_semanal == 30


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"distancia": "7 km"}, id="distancia-inexistente"),
        pytest.param({"distancia": "100 km"}, id="distancia-100km"),
        pytest.param({"tempo_atual": "abc"}, id="tempo-atual-abc"),
        pytest.param({"tempo_alvo": "abc"}, id="tempo-alvo-abc"),
        pytest.param({"tempo_atual": "02:00"}, id="tempo-2-min"),
        pytest.param({"tempo_alvo": "02:00"}, id="tempo-alvo-2-min"),
        pytest.param({"tempo_atual": "700:00"}, id="tempo-700-min"),
        pytest.param({"tempo_alvo": "700:00"}, id="tempo-alvo-700-min"),
        pytest.param({"volume_semanal": 3}, id="volume-3"),
        pytest.param({"volume_semanal": 250}, id="volume-250"),
        pytest.param({"experiencia": "Expert"}, id="experiencia-expert"),
        pytest.param(
            {"dias_treino": ["Terça"], "dia_longo": "Terça"},
            id="apenas-1-dia",
        ),
        pytest.param(
            {"dias_treino": ["Terça", "Quinta", "Sábado"], "dia_longo": "Domingo"},
            id="dia-longo-fora-dos-dias",
        ),
        pytest.param(
            {"data_prova": (date.today() - timedelta(days=1)).isoformat()},
            id="data-ontem",
        ),
        pytest.param(
            {"data_prova": (date.today() + timedelta(days=3)).isoformat()},
            id="data-daqui-3-dias",
        ),
        pytest.param({"nome": "A"}, id="nome-1-caractere"),
        pytest.param({"nome": " "}, id="nome-em-branco"),
        pytest.param({"codigo_acesso": ""}, id="codigo-vazio"),
        pytest.param({"codigo_acesso": "   "}, id="codigo-so-espacos"),
        pytest.param({"data_prova": "07/03/2027"}, id="data-formato-br"),
        pytest.param(
            {"dias_treino": ["Terça", "Terça", "Sábado"], "dia_longo": "Sábado"},
            id="dias-repetidos",
        ),
        pytest.param(
            {"dias_treino": ["Terça", "Feriado", "Sábado"], "dia_longo": "Sábado"},
            id="dia-invalido",
        ),
    ],
)
def test_ficha_invalida_levanta_validation_error(overrides):
    with pytest.raises(ValidationError):
        _ficha_valida(**overrides)


def test_data_limite_7_dias_passa():
    _ficha_valida(data_prova=(date.today() + timedelta(days=7)).isoformat())


def test_data_6_dias_falha():
    with pytest.raises(ValidationError):
        _ficha_valida(data_prova=(date.today() + timedelta(days=6)).isoformat())


def test_limites_validos_passam():
    # Bordas aceitas: tempo 3 e 600 min, volume 5 e 200, 2 e 7 dias.
    _ficha_valida(tempo_atual="03:00", tempo_alvo="600:00")
    _ficha_valida(volume_semanal=5)
    _ficha_valida(volume_semanal=200)
    _ficha_valida(
        dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"],
        dia_longo="Domingo",
    )
