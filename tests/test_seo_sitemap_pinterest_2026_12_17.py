"""Trava SEO/Pinterest (17/12/2026, autorizado por Raul):
sitemap.xml + robots.txt servidos e meta p:domain_verify nas paginas
publicas (reivindicacao do site no Pinterest Business)."""
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
META = '<meta name="p:domain_verify" content="adee75091bc0eada94bb5f7cdc221477"/>'
PAGINAS = ["gerar.html", "vertente.html", "venda.html", "en.html", "quiz-en.html",
           "calculadora.html", "calculadora-en.html", "comparativo.html"]


def test_sitemap_valido_com_alternates():
    bruto = (ROOT / "sitemap.xml").read_bytes()
    raiz = ET.fromstring(bruto)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
          "xhtml": "http://www.w3.org/1999/xhtml"}
    urls = raiz.findall("sm:url", ns)
    locs = {u.find("sm:loc", ns).text for u in urls}
    assert "https://raulromao.com.br/en" in locs
    assert "https://raulromao.com.br/venda" in locs
    assert "https://raulromao.com.br/en/calculator" in locs
    for u in urls:
        alts = u.findall("xhtml:link", ns)
        assert alts, "url sem alternate hreflang"


def test_robots_declara_sitemap_e_bloqueia_admin():
    s = (ROOT / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://raulromao.com.br/sitemap.xml" in s
    assert "Disallow: /admin" in s
    assert "Disallow: /bonus/" in s


def test_meta_pinterest_nas_paginas_publicas():
    for nome in PAGINAS:
        s = (ROOT / nome).read_text(encoding="utf-8")
        assert META in s, nome


def test_rotas_sitemap_e_robots_no_main():
    s = (ROOT / "main.py").read_text(encoding="utf-8")
    assert '@app.get("/sitemap.xml")' in s
    assert '@app.get("/robots.txt")' in s
