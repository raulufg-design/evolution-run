"""Trava de SEO tecnico (Bloco 1, pacote v3 — A3/F3).

Garante, para sempre:
1. Toda rota publica de pagina/exemplo esta no sitemap, e o sitemap
   nao lista nada fora desse conjunto (rota publica nova sem sitemap
   falha aqui — atualizar ROTAS_PUBLICAS junto com a rota).
2. Os clusters hreflang do sitemap sao reciprocamente consistentes:
   quem declara o par recebe a mesma declaracao de volta, e o
   x-default de cada cluster e unico.
3. Os <link rel="alternate"> do <head> de cada pagina conferem com o
   cluster que o sitemap declara para ela.
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://raulromao.com.br"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
      "xhtml": "http://www.w3.org/1999/xhtml"}

ROTAS_PUBLICAS = {"/", "/venda", "/en",
                  # /quiz e /en/quiz SAÍRAM do conjunto (27/12/2026):
                  # são 307 canônicos por desenho (superfície única)
                  # e sitemap só lista URL que responde 200 — era
                  # isso o sinal "Página com redirecionamento" do
                  # Search Console. Trava dedicada:
                  # test_sitemap_sem_redirects_2026_12_27.py.
                  "/calculadora", "/en/calculator", "/comparativo",
                  "/exemplo", "/en/example",
                  # Bloco 4: páginas legais PT×EN entram no conjunto
                  # público — sitemap e heads atualizados juntos.
                  "/privacidade", "/en/privacy", "/termos",
                  "/en/terms",
                  # Lote SEO técnico (22/12/2026): hub Base científica
                  # PT×EN entra no conjunto público, idem.
                  "/base-cientifica", "/en/scientific-basis"}

# pagina servida -> arquivo (para conferir o <head>)
PAGINA_ARQUIVO = {"/": "vertente.html", "/venda": "venda.html",
                  "/en": "en.html",
                  # "/en/quiz": "quiz-en.html" saiu junto (27/12/2026):
                  # a rota é 307 e o arquivo não é mais servido
                  # (legado sem rota, dívida registrada no Item 5).
                  "/calculadora": "calculadora.html",
                  "/en/calculator": "calculadora-en.html",
                  "/privacidade": "privacidade.html",
                  "/en/privacy": "privacy-en.html",
                  "/termos": "termos.html",
                  "/en/terms": "terms-en.html",
                  "/base-cientifica": "base-cientifica.html",
                  "/en/scientific-basis": "scientific-basis-en.html"}


def _sitemap():
    raiz = ET.fromstring((ROOT / "sitemap.xml").read_bytes())
    mapa = {}
    for u in raiz.findall("sm:url", NS):
        loc = u.find("sm:loc", NS).text
        alts = {a.get("hreflang"): a.get("href")
                for a in u.findall("xhtml:link", NS)}
        mapa[loc] = alts
    return mapa


def test_sitemap_cobre_exatamente_as_rotas_publicas():
    mapa = _sitemap()
    assert set(mapa) == {BASE + r for r in ROTAS_PUBLICAS}


def test_clusters_hreflang_reciprocos():
    mapa = _sitemap()
    for loc, alts in mapa.items():
        # x-default aponta para um membro do proprio cluster
        assert alts.get("x-default") in set(alts.values()), loc
        for href in alts.values():
            assert href in mapa, f"{loc}: alternate fora do sitemap"
            assert mapa[href] == alts, \
                f"cluster inconsistente entre {loc} e {href}"


def test_head_das_paginas_confere_com_o_sitemap():
    mapa = _sitemap()
    for rota, arquivo in PAGINA_ARQUIVO.items():
        s = (ROOT / arquivo).read_text(encoding="utf-8")
        head = dict(re.findall(
            r'<link rel="alternate" hreflang="([^"]+)" '
            r'href="([^"]+)"', s))
        esperado = mapa[BASE + rota]
        assert head == esperado, \
            f"{arquivo}: head {head} != sitemap {esperado}"


def test_en_example_listado_como_par_do_exemplo():
    mapa = _sitemap()
    assert mapa[BASE + "/en/example"]["pt-BR"] == BASE + "/exemplo"
    assert mapa[BASE + "/exemplo"]["en"] == BASE + "/en/example"
