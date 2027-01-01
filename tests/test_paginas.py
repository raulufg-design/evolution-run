"""Testes básicos das páginas públicas novas (Fase 0): /venda e /quiz.

Garantem que as rotas respondem 200, que os blocos principais da nova
embalagem estão presentes e que nenhum slot de prova social [COLETAR]
aparece no conteúdo visível (slots só existem como comentário no código,
fora da renderização, até o material real ser coletado).
"""

import re

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def _visivel(html: str) -> str:
    """Remove comentários HTML — o que sobra é o que o visitante vê."""
    return re.sub(r"<!--.*?-->", "", html, flags=re.S)


def test_quiz_redireciona_para_o_quiz_embutido(client):
    # Caminho único (auditoria 12/12): /quiz não é mais um segundo
    # quiz — leva ao quiz embutido da /venda, preservando UTMs.
    resp = client.get("/quiz", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"] == "/venda#quiz-embutido"
    resp = client.get("/quiz?utm_source=instagram&utm_medium=bio",
                      follow_redirects=False)
    assert resp.headers["location"] == (
        "/venda?utm_source=instagram&utm_medium=bio#quiz-embutido")
    # Seguindo o redirect, cai na página com a amostra real.
    resp = client.get("/quiz")
    assert resp.status_code == 200
    assert 'id="quiz-embutido"' in resp.text


def test_venda_responde_200(client):
    resp = client.get("/venda")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_venda_blocos_da_nova_embalagem(client):
    html = client.get("/venda").text
    # Bloco 0/8 — autoridade real (forma aprovada em 01/01/2027:
    # selo sem o tempo de maratona, igual à assinatura dos e-mails)
    assert "Raul Romão, treinador de corrida, já fiz diversas maratonas" in html
    assert "Maratona em 2:56:12 · CREF" not in html
    assert "CREF 12582-G/GO" in html
    # Hero pergunta (Item 3 do pacote v2, 21/12) + foto
    assert "Qual prova você quer correr?" in html
    assert "Qual é a sua prova?" in html
    assert "/admin/foto-corrida.jpg" in html
    # Anti-"planilha genérica" enxuto + caminho em 3 passos
    assert "Por que não é genérica" in html
    assert "Um caminho, três passos" in html
    # Bloco 5/7 — oferta e garantia
    assert "Guia do Corredor" in html
    assert "Garantia incondicional de 15 dias" in html
    # Bloco 9 — FAQ
    assert "Perguntas rápidas" in html


def test_venda_cta_principal_vai_para_o_quiz_nao_para_o_checkout(client):
    html = client.get("/venda").text
    # Caminho único (12/12): um só quiz, o embutido como passo 1;
    # nada de segunda porta para o /quiz completo confundindo.
    assert 'href="/quiz"' not in html
    assert html.count('href="#quiz-embutido"') <= 3
    assert "Passo 1" in html
    # CTA principal continua sendo o quiz; compra direta é só link
    # secundário discreto para quem já decidiu (auditoria Gemini 16/12).
    assert html.count('href="https://pay.hotmart.com') == 2
    assert "Já decidiu? Comprar direto" in html


def test_venda_sem_prova_social_inventada(client):
    visivel = _visivel(client.get("/venda").text)
    # Slots [COLETAR] não podem aparecer no conteúdo visível
    assert "[COLETAR]" not in visivel
    # Nenhum depoimento de aluno renderizado enquanto não for coletado
    assert "depoimento" not in visivel.lower()


def test_gerar_planilha_quatro_etapas(client):
    html = client.get("/gerar").text
    for trecho in ("Etapa 1 de 4", "Seu acesso", "Sua prova", "Seu momento",
                   "Sua semana", "Antes de gerar, confira",
                   "Conferi, gerar minha planilha", "/validar_codigo",
                   "gerar-planilha-rascunho"):
        assert trecho in html, trecho
    # fundo claro aprovado, sem a parede escura antiga
    assert "#09090b" not in html


def test_validar_codigo_invalido_nao_queima(client):
    resp = client.post("/validar_codigo", json={"codigo_acesso": "EVO-INVALIDO-0000"})
    assert resp.status_code == 401
