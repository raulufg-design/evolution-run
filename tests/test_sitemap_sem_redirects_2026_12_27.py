"""Trava do sinal "Página com redirecionamento" do Search Console
(diagnóstico de 27/12/2026).

O sitemap listava /quiz e /en/quiz, que respondem 307 canônico por
desenho (superfície única do funil: /quiz -> /venda#quiz-embutido;
/en/quiz -> /en#quiz). URL de sitemap que redireciona é exatamente o
que o Search Console agrupa em "Página com redirecionamento". Os
redirects são intencionais e ficam; o sitemap é que só pode listar
URL canônica que responde 200 direto.

Garante, para sempre:
1. Nenhuma <loc> do sitemap responde redirect: toda URL listada
   serve 200 sem seguir redirect.
2. /quiz e /en/quiz seguem fora do sitemap E seguem redirecionando
   307 para os destinos canônicos (o redirect é desenho, não defeito).
"""
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://raulromao.com.br"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

client = TestClient(main.app, base_url="https://testserver")


def _locs():
    raiz = ET.fromstring((ROOT / "sitemap.xml").read_bytes())
    return [u.find("sm:loc", NS).text for u in raiz.findall("sm:url", NS)]


def test_sitemap_so_lista_url_que_responde_200_direto():
    for loc in _locs():
        caminho = loc[len(BASE):] or "/"
        r = client.get(caminho, follow_redirects=False)
        assert r.status_code == 200, \
            f"{loc}: sitemap lista URL que responde {r.status_code}"


def test_quiz_fora_do_sitemap_mas_redirect_intacto():
    locs = set(_locs())
    assert BASE + "/quiz" not in locs
    assert BASE + "/en/quiz" not in locs
    r = client.get("/quiz", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/venda#quiz-embutido"
    r = client.get("/en/quiz", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/en#quiz"
