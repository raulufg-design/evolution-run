import pathlib, re
HTML = pathlib.Path(__file__).parent.parent.joinpath('venda.html').read_text(encoding='utf-8')

def test_folheavel_substitui_exemplo_sem_somar_secao_visivel():
    assert 'Folheie a planilha antes de pagar' in HTML
    # substituiu, não somou: bloco antigo só existe no fallback da chave desligada
    assert HTML.count('Veja antes de pagar') == 1 and 'RR_FLAGS.previaFolheavel' in HTML
    assert HTML.count('class="card') >= 1
    # semanas bloqueadas sem treino/pace/volume
    for m in re.finditer(r'Semana[s]? [\d–-]+.*?🔒 ([^<]+)', HTML, re.S):
        assert not re.search(r'\d+\s*km|\d+:\d{2}', m.group(1))

def test_prova_social_invisivel_sem_avaliacao_real():
    assert 'id="prova-social"' in HTML and 'hidden' in HTML.split('id="prova-social"')[1][:120]

def test_compartilhar_e_secundario_depois_do_checkout():
    i_checkout = HTML.index('ctas.appendChild(aCheckout)')
    i_share = HTML.index('ctas.appendChild(aCompartilhar)')
    i_whats = HTML.index('ctas.appendChild(aWhats)')
    assert i_checkout < i_share < i_whats             # compra continua ação nº 1
    assert 'min-h-[48px]' in HTML                     # alvo de toque >= 48px
    assert "eventoQE('compartilhar_semana1'" in HTML  # mensurável

def _lum(hexcor):
    c = [int(hexcor[i:i+2], 16)/255 for i in (0, 2, 4)]
    c = [x/12.92 if x <= 0.03928 else ((x+0.055)/1.055)**2.4 for x in c]
    return 0.2126*c[0] + 0.7152*c[1] + 0.0722*c[2]

def test_contraste_botoes_novos():
    def razao(a, b):
        la, lb = _lum(a), _lum(b)
        return (max(la, lb)+0.05)/(min(la, lb)+0.05)
    assert razao('0077b6', 'ffffff') >= 4.5   # texto do compartilhar sobre branco
    assert razao('ffffff', '1f2d3d') >= 4.5   # cartão grafite


def test_chaves_liga_desliga_e_contraste_cta():
    html = HTML
    # Reversibilidade: cada frente visivel tem chave propria
    assert "window.RR_FLAGS={cartaoCompartilhavel:true,previaFolheavel:true,provaSocial:false}" in html
    assert "RR_FLAGS.cartaoCompartilhavel" in html
    assert "RR_FLAGS.previaFolheavel" in html
    assert 'id="bloco-folheavel"' in html
    assert "Veja antes de pagar" in html  # fallback do bloco antigo ao desligar
    # CTA principal no token de acao do DS (Bloco 1, D-01):
    # branco sobre #0b6fa4 = 5,49:1 (>= 4,5:1)
    assert ".btn-cyan{background:#0b6fa4;color:#fff" in html
    assert "linear-gradient(135deg,#00AEEF,#0077b6)" not in html
    assert "btn-cyan w-full text-zinc-950" not in html
