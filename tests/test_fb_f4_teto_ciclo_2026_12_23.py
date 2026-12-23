"""FB-L03/F-4 (Fase Brutal, 22/12/2026) — trava do teto do ciclo.

O fato do motor é um só: MAX_SEMANAS_EXIBIDAS = 24 — a planilha
cobre até 24 semanas (main.py). /venda, /termos, /en, /en/terms e
o e-book já diziam isso; a CASA (vertente.html) dizia "até 5
meses" — 24 semanas são ~5 meses e meio, então a casa prometia um
teto MENOR que o dos termos do próprio produto, e as vitrines se
contradiziam. Correção de texto na casa (meta description, bloco
de preço e bullet), unificada em "até 24 semanas (~5 meses e
meio)" no corpo e "até 24 semanas" na meta.

A trava lê os arquivos servidos: nenhuma superfície do repo pode
voltar a afirmar um teto de ciclo em meses que contradiga as 24
semanas, e a casa tem que afirmar o teto verdadeiro.
"""
import os

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SUPERFICIES = ("vertente.html", "venda.html", "en.html",
                "termos.html", "terms-en.html", "comparativo.html",
                "gerar.html", "calculadora.html", "calculadora-en.html",
                "quiz-en.html", "privacidade.html", "privacy-en.html",
                "base-cientifica.html", "scientific-basis-en.html")


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


def test_nenhuma_superficie_promete_teto_em_meses():
    for nome in _SUPERFICIES:
        html = _ler(nome)
        assert "até 5 meses" not in html, nome
        assert "up to 5 months" not in html, nome
        assert "up to ~5 months" not in html, nome


def test_casa_afirma_o_teto_verdadeiro():
    casa = _ler("vertente.html")
    assert "ciclo de até 24 semanas" in casa  # meta description
    assert casa.count("até 24 semanas (~5 meses e meio)") == 2


def test_teto_do_motor_e_24_semanas():
    """A âncora factual da trava: se o motor mudar o teto, os
    textos têm que ser revistos junto — esta asserção é o alarme."""
    import main

    assert main.MAX_SEMANAS_EXIBIDAS == 24
