"""Trava do menu responsivo da casa — correção de 22/12/2026.

Fecha, para sempre, o defeito que o Raul viu com o próprio olho: em
telas estreitas (≤760px) o <nav> do cabeçalho da casa era uma faixa de
rolagem horizontal sem hambúrguer e sem barra de rolagem visível —
"Acompanhamento online" cortado na borda e "Presencial em Goiânia"
fora da tela inicial (medido: nav com scrollWidth 718px numa viewport
de 390px). A correção aprovada (aval do Raul, 22/12/2026, variante B da
análise de navegação mobile):

 1. o menu de rolagem horizontal NÃO volta: nenhuma regra de
    `header nav` pode declarar `overflow-x:auto` (nem `overflow:auto`)
    na casa, e a media query de ≤760px esconde o nav do cabeçalho
    (`display:none`) em vez de rolá-lo;
 2. no lugar, a barra flutuante inferior (.dock-nav) — mesmo padrão da
    navegação do app aprovada pelo Raul — mora no fim do <body>, com
    os 5 destinos (Ciclo, Objetivos, Quiz em destaque, Online,
    Presencial), `display:none` fora da media query (desktop intacto)
    e `display:flex` + `position:fixed` dentro dela;
 3. nada fica coberto pela barra: o botão do WhatsApp (.zap) sobe
    (bottom ≥ 90px) e o rodapé ganha respiro (padding-bottom ≥ 100px)
    na mesma media query;
 4. o desktop não muda: os 4 links do cabeçalho seguem no HTML, na
    mesma ordem e com os mesmos destinos.
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client():
    return TestClient(main.app)


def _vertente():
    return (ROOT / "vertente.html").read_text(encoding="utf-8")


def _blocos_media_760(html):
    """Conteúdos de TODAS as media queries (max-width:760px) da casa
    (há mais de uma; o casamento de chaves é feito por profundidade)."""
    blocos = []
    for m in re.finditer(r"@media\(max-width:760px\)\{", html):
        prof, i = 1, m.end()
        while prof and i < len(html):
            if html[i] == "{":
                prof += 1
            elif html[i] == "}":
                prof -= 1
            i += 1
        blocos.append(html[m.end():i - 1])
    assert blocos, "media query de 760px da casa não encontrada"
    return blocos


def _media_760(html):
    return "\n".join(_blocos_media_760(html))


def _fora_da_media_760(html):
    fora = html
    for bloco in _blocos_media_760(html):
        fora = fora.replace("{" + bloco + "}", "", 1)
    return fora


def test_nav_do_cabecalho_sem_rolagem_horizontal():
    html = _vertente()
    for regra in re.findall(r"header nav[^{]*\{([^}]*)\}", html):
        assert "overflow-x:auto" not in regra.replace(" ", ""), \
            "header nav voltou a rolar horizontalmente"
        assert "overflow:auto" not in regra.replace(" ", ""), \
            "header nav voltou a rolar horizontalmente"


def test_media_760_esconde_nav_do_cabecalho():
    media = _media_760(_vertente())
    assert "headernav{display:none}" in media.replace(" ", ""), \
        "na tela estreita o nav do cabeçalho deve sair de cena, não rolar"


def test_dock_nav_no_html_com_os_5_destinos():
    html = _vertente()
    m = re.search(r'<nav class="dock-nav"[^>]*>(.*?)</nav>', html, re.S)
    assert m, "barra flutuante inferior (.dock-nav) não encontrada"
    destinos = re.findall(r'href="([^"]+)"', m.group(1))
    assert destinos == ["#planilha", "#objetivo", "/quiz",
                        "#configurador", "#presencial"], destinos
    assert 'class="dock-quiz" href="/quiz"' in m.group(1), \
        "o Quiz é o destaque da barra (funil da Planilha)"


def test_dock_nav_so_aparece_na_tela_estreita():
    html = _vertente()
    fora = _fora_da_media_760(html)
    assert ".dock-nav{display:none}" in fora.replace(" ", ""), \
        "fora da media query a barra fica escondida (desktop intacto)"
    media = _media_760(html)
    assert ".dock-nav{display:flex" in media, \
        "na tela estreita a barra aparece"
    assert "position:fixed" in media, "a barra flutua sobre a rolagem"


def test_nada_coberto_pela_barra():
    media = _media_760(_vertente()).replace(" ", "")
    m = re.search(r"\.zap\{[^}]*bottom:calc\((\d+)px", media)
    assert m and int(m.group(1)) >= 90, \
        "o WhatsApp precisa subir para não ficar atrás da barra"
    m = re.search(r"footer\{padding-bottom:(\d+)px", media)
    assert m and int(m.group(1)) >= 100, \
        "o rodapé precisa de respiro para o fim da página não ficar coberto"


def test_desktop_intacto_4_links_na_ordem():
    html = _vertente()
    m = re.search(r'<nav aria-label="Navegação principal">(.*?)</nav>',
                  html, re.S)
    assert m, "nav principal do cabeçalho sumiu do HTML"
    destinos = re.findall(r'href="([^"]+)"', m.group(1))
    assert destinos == ["#planilha", "#objetivo", "#configurador",
                        "#presencial"], destinos


def test_raiz_servida_traz_a_barra(client):
    r = client.get("/")
    assert r.status_code == 200
    assert 'class="dock-nav"' in r.text
    assert "overflow-x:auto;max-width:100%" not in r.text
