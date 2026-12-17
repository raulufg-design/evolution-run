"""Previa desktop largura total 16/12: grade ampla so >=1024px, mobile intacto."""
import pathlib, re
ROOT = pathlib.Path(__file__).resolve().parents[1]
VENDA = (ROOT / "venda.html").read_text(encoding="utf-8")
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

def bloco_desktop(html):
    m = re.search(r"@media\(min-width:1024px\)\{(.*?)\n\}", html, re.S)
    assert m, "bloco desktop >=1024px ausente"
    return m.group(1)

def test_venda_desktop_preenche_tela():
    css = bloco_desktop(VENDA)
    assert ".rr-shell{max-width:none;width:100%" in css
    assert ".rr-main{max-width:none;width:100%" in css
    assert "clamp(24px,3.5vw,72px)" in css  # respiro lateral proporcional

def test_hero_duas_colunas_e_folheavel_maior():
    css = bloco_desktop(VENDA)
    assert ".rr-hero{grid-template-columns:" in css
    assert "max-width:11ch" in css and "max-width:62ch" in css  # leitura por coluna
    assert ".pagina-folha{flex-basis:23.5%" in css  # 4 paginas visiveis

def test_regras_rr_so_existem_no_desktop():
    # nenhuma regra .rr- fora do bloco >=1024px => mobile/tablet sem estilo novo
    fora = VENDA.replace(bloco_desktop(VENDA), "")
    assert ".rr-" not in fora.split("</style>")[0].split("<style>")[-1]
    fora_i = INDEX.replace(bloco_desktop(INDEX), "")
    assert ".rr-" not in fora_i.split("</style>")[0].split("<style>")[-1]

def test_mobile_preservado():
    assert 'class="rr-main max-w-6xl mx-auto px-4 py-6' in VENDA
    assert "@media(max-width:640px){body{padding-bottom:calc(84px" in VENDA
    assert ".pagina-folha{flex:0 0 78%" in VENDA  # folheavel mobile igual
    assert 'id="cta-fixo-mobile"' in VENDA

def test_geracao_desktop_ampla():
    css = bloco_desktop(INDEX)
    assert ".rr-main{max-width:none;width:100%" in css
    assert "grid-template-columns:minmax(0,1fr) 420px" in css
