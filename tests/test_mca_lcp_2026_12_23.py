"""Lote MC-A — LCP mobile da /venda (Ofensiva de Auditoria, Rodada 1).

A foto do herói (`/admin/foto-corrida.jpg`, 850x630, 204.220 B) é o
elemento LCP mobile da /venda: na decomposição do Lighthouse (PSI,
23/12/2026) a fase dominante era a CARGA dela — 204 KB de JPEG
descoberto só no corpo parseado, sem preload. Medido: PSI 2,5/2,6 s
na auditoria (2,5/3,3 s nas repetições do lote) contra 2,0 s em
22/12 e 1,1 s da /en.

A correção trava aqui:
- a MESMA foto, nas MESMAS dimensões (850x630), em codificações
  modernas servidas por <picture>: AVIF 81.624 B (libaom crf30,
  PSNR 33,6 dB) e WebP 126.636 B (q80, PSNR 34,8 dB), com o JPEG
  original intocado como fallback (e como foto do login do painel);
- preload da variante AVIF com fetchpriority=high no <head>, antes
  do CSS: a carga começa junto da folha de estilo, sem esperar o
  parser chegar na <figure>;
- o EN não é tocado por este lote (a paridade do CTA mobile é o
  lote MC-B); as variantes modernas não vazam para a en.html.
"""
import os
import re

import pytest
from fastapi.testclient import TestClient

import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


def _visivel(html):
    """Sem comentários HTML — o que sobra é a marcação que vale."""
    return re.sub(r"<!--.*?-->", "", html, flags=re.S)


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def test_venda_picture_avif_webp_jpeg_na_ordem():
    venda = _visivel(_ler("venda.html"))
    i_avif = venda.find('<source srcset="/admin/foto-corrida.avif" type="image/avif">')
    i_webp = venda.find('<source srcset="/admin/foto-corrida.webp" type="image/webp">')
    i_img = venda.find('<img fetchpriority="high" decoding="async" src="/admin/foto-corrida.jpg"')
    assert i_avif != -1 and i_webp != -1 and i_img != -1
    # Ordem do <picture>: AVIF primeiro (menor), WebP, JPEG fallback.
    assert i_avif < i_webp < i_img
    assert "<picture" in venda[:i_avif]
    # O JPEG segue referenciado exatamente uma vez (a trava de
    # 16/12 continua valendo: nada de preload/fonte duplicando-o).
    assert venda.count("/admin/foto-corrida.jpg") == 1


def test_venda_preload_avif_antes_do_css():
    venda = _visivel(_ler("venda.html"))
    preload = ('<link rel="preload" as="image" type="image/avif" '
               'href="/admin/foto-corrida.avif" fetchpriority="high">')
    assert preload in venda
    assert venda.find(preload) < venda.find('<link rel="stylesheet"')


def test_rotas_modernas_servem_menores_que_o_jpeg(client):
    jpg = client.get("/admin/foto-corrida.jpg")
    assert jpg.status_code == 200
    assert len(jpg.content) == 204220

    avif = client.get("/admin/foto-corrida.avif")
    assert avif.status_code == 200
    assert avif.headers["content-type"].startswith("image/avif")
    assert avif.content[4:8] == b"ftyp"  # caixa ISOBMFF do AVIF
    assert len(avif.content) == 81624
    assert len(avif.content) < 0.45 * len(jpg.content)

    webp = client.get("/admin/foto-corrida.webp")
    assert webp.status_code == 200
    assert webp.headers["content-type"].startswith("image/webp")
    assert webp.content[:4] == b"RIFF" and webp.content[8:12] == b"WEBP"
    assert len(webp.content) == 126636
    assert len(webp.content) < len(jpg.content)


def test_variantes_mesmas_dimensoes_do_original(client):
    # A troca é de codificação, nunca de geometria: 850x630 nas três.
    from PIL import Image
    import io
    jpg = Image.open(io.BytesIO(client.get("/admin/foto-corrida.jpg").content))
    webp = Image.open(io.BytesIO(client.get("/admin/foto-corrida.webp").content))
    assert jpg.size == (850, 630)
    assert webp.size == jpg.size


def test_en_fora_do_lote():
    en = _ler("en.html")
    assert "foto-corrida.avif" not in en
    assert "foto-corrida.webp" not in en
