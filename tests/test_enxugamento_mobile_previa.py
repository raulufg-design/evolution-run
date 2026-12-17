from pathlib import Path
HTML = Path(__file__).resolve().parents[1].joinpath('venda.html').read_text()

def test_entrada_unica_quiz():
    assert HTML.count('class="qe-distancia') == 6
    assert 'id="inicio-quiz"' in HTML
    assert 'id="qe-inicial"' in HTML and 'Começar pela distância' in HTML

def test_acordeoes_acessiveis():
    assert HTML.count('details class="acordeao"') == 3
    assert 'aria-label="Calculadora grátis' in HTML
    assert 'min-height:48px' in HTML and ':focus-visible' in HTML

def test_nao_cortou_confianca():
    for t in ['R$ 97','12x de R$ 10,03','Garantia de 15 dias','CREF 12582-G/GO',
              'Folheie a planilha antes de pagar','/exemplo','E se eu sentir dor?',
              'LGPD','maiores de 18 anos','não readapta','28–30 km','2:56:12']:
        assert t in HTML, t

def test_cta_inteligente_e_imagens_mobile():
    assert "['quiz-embutido','preco','inicio-quiz']" in HTML
    assert 'safe-area-inset-bottom' in HTML
    assert 'h-64 sm:h-[420px]' in HTML and 'h-56 sm:h-80' in HTML
    assert 'Evolution Run' not in HTML
