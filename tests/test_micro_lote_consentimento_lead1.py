"""Micro-lote LEAD-1: a frase VISIVEL da caixinha de consentimento do
quiz (venda.html) tem que ser, palavra por palavra, a redacao aprovada
registrada em main.LEAD1_CONSENTIMENTO_TEXTO. Se alguem editar a frase
no HTML sem atualizar a constante aprovada (ou o contrario), a suite
quebra aqui."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]

_FRASE_ANTIGA = (
    "Autorizo Raul Romão Assessoria Esportiva a usar meu nome, e-mail "
    "e/ou WhatsApp para falar comigo sobre minha amostra e a Planilha "
    "Personalizada. Posso pedir a exclusão dos meus dados a qualquer "
    "momento pelo WhatsApp de suporte."
)


def _frase_visivel():
    html = (ROOT / "venda.html").read_text(encoding="utf-8")
    trechos = re.findall(r"txt\.textContent = '([^']+)'", html)
    frases = [t for t in trechos if t.startswith("Autorizo")]
    assert len(frases) == 1, "caixinha de consentimento nao encontrada"
    return frases[0]


def test_frase_visivel_igual_redacao_aprovada():
    assert _frase_visivel() == main.LEAD1_CONSENTIMENTO_TEXTO


def test_frase_antiga_fora_da_venda():
    html = (ROOT / "venda.html").read_text(encoding="utf-8")
    assert _FRASE_ANTIGA not in html


def test_venda_servida_traz_frase_aprovada():
    client = TestClient(main.app)
    pagina = client.get("/venda").text
    assert main.LEAD1_CONSENTIMENTO_TEXTO in pagina
    assert _FRASE_ANTIGA not in pagina
