"""Trava entrada EN + SEO bilíngue (prévia 17/12/2026)."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PAGES = {
 "gerar.html": ("/gerar", "/gerar", "/en"),
 "venda.html": ("/venda", "/venda", "/en"),
 "en.html": ("/en", "/venda", "/en"),
 "quiz-en.html": ("/en/quiz", "/venda", "/en/quiz"),
 "calculadora.html": ("/calculadora", "/calculadora", "/en/calculator"),
 "calculadora-en.html": ("/en/calculator", "/calculadora", "/en/calculator"),
}
def html(name): return (ROOT/name).read_text(encoding="utf-8")

def test_banner_so_navegador_ingles_sem_redirect_forcado():
    for name in ("gerar.html", "venda.html", "calculadora.html"):
        s = html(name)
        assert 'id="en-banner"' in s and "English version available" in s
        assert "navigator.languages" in s and 'first.indexOf("en")===0' in s
        assert "en-banner-dismissed" in s
        assert "location.replace" not in s and "location.href" not in s

def test_seletor_pt_en_equivalente_e_atual():
    for name, (canon, pt, en) in PAGES.items():
        s = html(name)
        assert 'class="lang-switch"' in s, name
        assert f'href="{pt}" hreflang="pt-BR"' in s, name
        assert f'href="{en}" hreflang="en"' in s, name
        assert s.count('aria-current="true"') >= 1, name

# Bloco 1 (A3/F3): os alternates do <head> seguem os clusters do
# sitemap — a raiz e singleton (o gerador EN vive em /en, cluster da
# vitrine) e o par do quiz EN e /quiz (nao /venda). O seletor de
# idioma (PAGES acima) continua apontando para as paginas-irma.
PAGES_SEO = {
 "gerar.html": ("/gerar", "/gerar", None),
 "venda.html": ("/venda", "/venda", "/en"),
 "en.html": ("/en", "/venda", "/en"),
 "quiz-en.html": ("/en/quiz", "/quiz", "/en/quiz"),
 "calculadora.html": ("/calculadora", "/calculadora", "/en/calculator"),
 "calculadora-en.html": ("/en/calculator", "/calculadora", "/en/calculator"),
}

def test_seo_canonico_hreflang_og_por_rota():
    for name, (canon, pt, en) in PAGES_SEO.items():
        s = html(name); base = "https://raulromao.com.br"
        assert f'rel="canonical" href="{base}{canon}"' in s, name
        assert f'hreflang="pt-BR" href="{base}{pt}"' in s, name
        if en is None:
            # sem alternate en no <head> (o hreflang="en" do seletor
            # de idioma no cabecalho e outra coisa e continua)
            assert '<link rel="alternate" hreflang="en"' not in s, name
        else:
            assert f'hreflang="en" href="{base}{en}"' in s, name
        assert 'hreflang="x-default"' in s, name
        assert f'property="og:url" content="{base}{canon}"' in s, name
        img = "/og-en.jpg" if name.endswith("-en.html") or name == "en.html" else "/og-venda.jpg"
        assert f'property="og:image" content="{base}{img}"' in s, name
        assert 'og:image:width" content="1200"' in s
        assert 'og:image:height" content="630"' in s
        assert 'twitter:card" content="summary_large_image"' in s

def test_og_en_rota_e_arquivo():
    assert (ROOT/"og-en.jpg").exists() and (ROOT/"og-en.jpg.b64").exists()
    assert '@app.get("/og-en.jpg")' in html("main.py")
