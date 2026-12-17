"""Previa desktop v2: fontes proporcionais com teto e fotos reenquadradas; mobile intacto."""
import pathlib, re
ROOT = pathlib.Path(__file__).resolve().parents[1]
VENDA = (ROOT / "venda.html").read_text(encoding="utf-8")
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

def bloco_desktop(html):
    m = re.search(r"@media\(min-width:1024px\)\{(.*)\n\}\n</style>", html, re.S)
    assert m, "bloco desktop >=1024px ausente"
    return m.group(1)

def test_fontes_desktop_proporcionais_com_teto():
    css = bloco_desktop(VENDA)
    for regra in [
        "font-size:clamp(3.375rem,4.2vw,4.75rem)",   # h1: 54px -> teto 76px
        "font-size:clamp(2.125rem,2.4vw,2.75rem)",   # h2: 34px -> teto 44px
        "font-size:clamp(1rem,.95vw,1.125rem)",      # corpo: 16px -> teto 18px
        ".rr-selos>span{font-size:clamp(.875rem,.85vw,1rem)",
        "#inicio-quiz .qe-distancia{font-size:clamp(1rem,1vw,1.1875rem);min-height:60px}",
    ]:
        assert regra in css, regra

def test_fotos_reenquadradas_sem_distorcer():
    css = bloco_desktop(VENDA)
    assert ".rr-foto-hero{" in css and "object-fit:cover;object-position:42% 38%" in css
    assert "max-width:920px" in css  # teto de ampliacao da foto 850x630
    assert ".rr-foto-quem{" in css and "object-fit:cover;object-position:50% 30%" in css
    assert "max-width:780px" in css  # teto da foto 610x505, bracos preservados
    assert "object-fit:fill" not in css and "object-fit:stretch" not in css

def test_regras_v2_so_no_desktop_e_mobile_intacto():
    for html in (VENDA, INDEX):
        fora = html.replace(bloco_desktop(html), "")
        estilo = fora.split("</style>")[0].split("<style>")[-1]
        assert ".rr-" not in estilo
    assert 'class="rr-foto-hero w-full h-64 sm:h-[420px] object-cover object-top' in VENDA
    assert 'class="rr-foto-quem w-full h-56 sm:h-80 object-cover object-top' in VENDA
    assert ".pagina-folha{flex:0 0 78%" in VENDA
    assert 'id="cta-fixo-mobile"' in VENDA

def test_geracao_fontes_com_teto():
    css = bloco_desktop(INDEX)
    assert "font-size:clamp(2.5rem,3.2vw,3.5rem)" in css
    assert ".rr-main button{min-height:52px}" in css

def test_desktop_mais_informacao_mobile_compacto():
    # 9 detalhes abrem so no desktop: maratona, comparativo, calculadora e 6 FAQ
    assert VENDA.count('data-rr-abrir-desktop>') == 9
    assert "matchMedia('(min-width:1024px)')" in VENDA
    assert "d.dataset.rrAuto" in VENDA  # ao voltar ao mobile, recolhe o que abriu sozinho
    # preco/garantia/limite fora de acordeao, visiveis nos dois formatos
    assert "R$ 97 no Pix ou 12x de R$ 10,03" in VENDA
    assert "Garantia de 15 dias" in VENDA
    assert "não readapta sozinha nem tem acompanhamento semanal" in VENDA
