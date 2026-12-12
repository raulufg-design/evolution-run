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


def test_quiz_responde_200(client):
    resp = client.get("/quiz")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_quiz_conteudo_essencial(client):
    html = client.get("/quiz").text
    # Tela de abertura
    assert "Descubra qual ciclo de treino combina com você" in html
    assert "CREF 12582-G/GO" in html
    # Os 6 arquétipos das telas de resultado
    for nome in (
        "Estreante em construção",
        "Retorno ao jogo",
        "Rumo à primeira meia",
        "Performance",
        "Primeiro, correr sem dor",
        "Base e constância",
    ):
        assert nome in html, nome
    # CTAs do funil: checkout Hotmart e WhatsApp de vendas
    assert "https://pay.hotmart.com/K108837364X" in html
    # O link do WhatsApp é montado via JS ('https://wa.me/' + WHATSAPP_NUMERO)
    assert "wa.me/" in html
    assert "5562981045600" in html
    # Eventos de Pixel: Lead na conclusão e InitiateCheckout no CTA de compra
    assert "'Lead'" in html
    assert "'InitiateCheckout'" in html
    assert "1915602596523769" in html  # dataset Evolution Run


def test_venda_responde_200(client):
    resp = client.get("/venda")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


def test_venda_blocos_da_nova_embalagem(client):
    html = client.get("/venda").text
    # Bloco 0/8 — autoridade real
    assert "2:56:12" in html
    assert "CREF 12582-G/GO" in html
    # Hero neutro por distância + foto (layout aprovado 12/12)
    assert "feita para o" in html and "seu momento" in html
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
    # Funil novo: nenhum LINK direto ao checkout frio da Hotmart na /venda.
    # (O domínio pode aparecer só dentro do script do Meta Pixel, no seletor
    # que liga o InitiateCheckout a cliques em links da Hotmart — herança do
    # bloco de Pixel de produção; link clicável é o que o funil proíbe.)
    assert 'href="https://pay.hotmart.com' not in html
    assert "href='https://pay.hotmart.com" not in html


def test_venda_sem_prova_social_inventada(client):
    visivel = _visivel(client.get("/venda").text)
    # Slots [COLETAR] não podem aparecer no conteúdo visível
    assert "[COLETAR]" not in visivel
    # Nenhum depoimento de aluno renderizado enquanto não for coletado
    assert "depoimento" not in visivel.lower()


def test_gerar_planilha_quatro_etapas(client):
    html = client.get("/").text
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
