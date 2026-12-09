"""Testes básicos da prévia NÃO LISTADA do Zero Lesão: GET /zero-lesao.

A rota serve o protótipo interativo do produto (fortalecimento específico
para corrida) só para avaliação do formato: não pode estar linkada em
nenhuma página pública. Os testes garantem a rota, os marcadores do layout
(divulgação progressiva, sessões com nome, MODO TREINO guiado), que nenhum
vídeo com ID morto/inválido voltou ao arquivo (os 5 IDs antigos retornavam
404 no oEmbed do YouTube) e que os vídeos são apresentados por THUMBNAIL
que abre o YouTube — sem iframe embutido (no teste real do Raul, 09/12,
os embeds abriram quadro branco "conteúdo bloqueado").
"""

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def test_zero_lesao_responde_200(client):
    resp = client.get("/zero-lesao")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_zero_lesao_layout_e_nomes(client):
    html = client.get("/zero-lesao").text
    # Posicionamento: fortalecimento específico, NÃO é musculação
    assert "Fortalecimento ESPECÍFICO para corrida" in html
    assert "NÃO é um treino de musculação" in html
    # Divulgação progressiva: próxima sessão em destaque + área "Mais"
    assert "SUA PRÓXIMA SESSÃO" in html
    assert 'id="next-sess"' in html
    assert 'id="mais-body"' in html
    # Sessões com nome que se explica (não só "Sessão 1/2/3")
    for nome in ("Pernas Fortes", "Impulso e Base", "Corpo Inteiro"):
        assert nome in html, nome
    for sub in ("Joelho e quadril", "Panturrilha, Aquiles e pés"):
        assert sub in html, sub
    # Estruturas mantidas: avaliação, semáforo, fases
    assert "Avaliação inicial" in html
    assert "Semáforo da dor" in html
    for fase in ("Fundação", "Força Real", "Blindagem"):
        assert fase in html, fase


def test_zero_lesao_videos_verificados(client):
    html = client.get("/zero-lesao").text
    # IDs mortos removidos (oEmbed 404 / playabilityStatus ERROR)
    for morto in (
        "7eFweoFgFf4",
        "wH1qSqXAm_Y",
        "zJCA7pQ1o7g",
        "pBaKfOroF2w",
        "sJtlwdHtwPo",
    ):
        assert morto not in html, morto
    # Substitutos verificados (oEmbed 200, incorporáveis)
    for ok in (
        "U9M8dsoRYzU",  # E3 Rehab — Single Leg Bridge
        "U7fM_XEC0mM",  # E3 Rehab — Split Squat
        "0m9Xuq4q6W4",  # E3 Rehab — Single Leg Box Squat
        "pGRbtmijGgc",  # E3 Rehab — Hamstring Curl with Ball
        "BZYaCzbP09M",  # E3 Rehab — Dead Bug
        "ZXahSiV_d-M",  # Bulletproof Runners com James Dunne (educativo)
    ):
        assert ok in html, ok


def test_zero_lesao_modo_treino_guiado(client):
    html = client.get("/zero-lesao").text
    # A vista do modo treino existe e a sessão tem o botão grande de início
    assert 'id="view-workout"' in html
    assert 'id="sess-start"' in html
    assert "Começar sessão" in html
    # Fluxo guiado: 1 exercício por vez, Feito avança, Pular existe
    assert "Feito — próximo" in html
    assert "data-wk" in html
    assert "Sessão concluída" in html
    # Cronômetro de descanso simples embutido no modo treino
    assert "rest-btn" in html


def test_zero_lesao_videos_por_thumbnail_sem_iframe(client):
    html = client.get("/zero-lesao").text
    # Apresentação principal do vídeo = capa do YouTube (imagem) + play
    assert "img.youtube.com/vi/" in html
    assert "hqdefault.jpg" in html
    assert "vidcard" in html
    # NADA de player embutido: foi o que quebrou no navegador do Raul
    assert "<iframe" not in html
    assert "youtube-nocookie" not in html
    assert "youtube.com/embed" not in html
    assert "data-embed" not in html


def test_zero_lesao_nao_listada_nas_paginas_publicas(client):
    # A prévia não pode estar linkada em /, /venda ou /quiz.
    for rota in ("/", "/venda", "/quiz"):
        html = client.get(rota).text
        assert "/zero-lesao" not in html, rota
        assert "zero_lesao" not in html, rota
