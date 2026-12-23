"""Lote MC-B (Ofensiva de Auditoria, Rodada 1, achado MC-2): paridade do
CTA fixo mobile. A /venda PT tem a barra fixa #cta-fixo-mobile (some com
quiz/preco na tela); a /en nao tinha NENHUM position:fixed — o visitante
EN perdia o caminho persistente pro quiz depois da rolagem. Espelho:
mesmos gatilhos, mesma geometria, texto EN ja aprovado da propria pagina.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
EN = RAIZ.joinpath('en.html').read_text()
PT = RAIZ.joinpath('venda.html').read_text()


def _bloco_cta_en():
    m = re.search(r'<div id="cta-fixo-mobile">(.*?)</div>', EN, re.S)
    assert m, 'div #cta-fixo-mobile ausente no EN'
    return m.group(1)


def test_en_tem_barra_fixa_uma_vez():
    assert EN.count('id="cta-fixo-mobile"') == 1
    assert 'position:fixed' in EN  # era 0 no servido antes do lote


def test_en_barra_aponta_pro_quiz_com_texto_aprovado():
    bloco = _bloco_cta_en()
    assert 'href="#quiz"' in bloco
    # Texto identico ao CTA ja aprovado da pagina (secao da ferramenta).
    assert 'Step 1: see my free Week 1 →' in bloco
    assert EN.count('Step 1: see my free Week 1 →') == 2  # o da secao + o fixo


def test_en_barra_so_no_mobile_desktop_limpo():
    # Fora do media query a barra nao existe (espelho do sm:hidden do PT).
    assert '#cta-fixo-mobile{display:none}' in EN
    assert '@media(max-width:640px)' in EN


def test_en_geometria_espelho_do_pt():
    assert '#cta-fixo-mobile a{' in EN and 'min-height:48px' in EN
    assert 'padding-bottom:calc(84px + env(safe-area-inset-bottom))' in EN
    assert 'padding-bottom:calc(12px + env(safe-area-inset-bottom))' in EN
    assert 'bottom:0' in EN and 'z-index:40' in EN


def test_en_gatilho_espelha_o_pt():
    # PT observa quiz/preco/inicio-quiz com threshold 0.12 e esconde com
    # translateY(110%). No EN quiz e inicio sao o mesmo bloco (#quiz) e o
    # preco ganhou id="price": mesmos gatilhos, mesmos numeros.
    assert "['quiz','price']" in EN
    assert 'threshold: 0.12' in EN
    assert "translateY(110%)" in EN
    assert 'id="price"' in EN


def test_pt_nao_regride():
    assert 'id="cta-fixo-mobile"' in PT
    assert "['quiz-embutido','preco','inicio-quiz']" in PT
    assert 'Passo 1: ver minha semana 1 grátis →' in PT
