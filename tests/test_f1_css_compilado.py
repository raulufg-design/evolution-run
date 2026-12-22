"""F1 (Fase 3, 2026-12-19): trava do CSS compilado local da vitrine PT.

Fecha o defeito A1 da reauditoria (Tailwind via CDN + Google Fonts
segurando o LCP mobile da /venda em 3,8 s). A correcao: Tailwind
compilado para /site.css por build_site_css.py e Inter variavel
auto-hospedada em /fonts/. Esta trava impede a regressao:

  1. nenhum host de CDN de estilo/fonte volta a venda.html,
     gerar.html/vertente.html ou a CSP do main.py;
  2. toda classe usada nas duas paginas (atributo class= e literais
     de className no JS inline, com concatenacoes unidas) tem regra
     no site.css compilado ou no <style> proprio da pagina — classe
     sem CSS correspondente = falha (e o que aconteceria se alguem
     editasse a pagina sem rodar o build);
  3. o ?v= dos links /site.css?v=<hash> e o sha256 atual do site.css
     (CSS novo com nome velho, ou vice-versa, = falha);
  4. as rotas novas servem o que devem: /site.css 200 text/css,
     /fonts/<subset> 200 font/woff2 com os bytes do .b64 versionado,
     e nome fora da lista branca = 404.
"""
import base64
import hashlib
import re
from pathlib import Path

from fastapi.testclient import TestClient

import main

RAIZ = Path(__file__).resolve().parent.parent
PAGINAS = ["venda.html", "gerar.html", "vertente.html"]
HOSTS_PROIBIDOS = ["cdn.tailwindcss.com", "fonts.googleapis.com",
                   "fonts.gstatic.com"]

# Classes-gancho: usadas so como seletor de JS, nunca estilizadas
# (o Play CDN tambem nao gerava regra para elas). Lista fechada e
# justificada: qe-distancia = querySelectorAll dos botoes de
# distancia do quiz embutido (venda.html).
GANCHOS_JS = {"qe-distancia"}


def _ler(nome):
    return (RAIZ / nome).read_text(encoding="utf-8")


def _escapar(token):
    return "".join(c if (c.isalnum() or c in "-_") else "\\" + c
                   for c in token)


def _tokens_usados(html):
    toks = set()
    for m in re.finditer(r'class="([^"]*)"', html):
        toks.update(m.group(1).split())
    # className = '...' + (cond ? '...' : '...') — une os literais
    for m in re.finditer(
            r"className\s*=\s*((?:'[^']*'|\"[^\"]*\")"
            r"(?:\s*\+\s*(?:'[^']*'|\"[^\"]*\"|[^\n;]*))*?)"
            r"(?:;|\n)", html):
        for s in re.findall(r"'([^']*)'|\"([^\"]*)\"", m.group(1)):
            toks.update((s[0] or s[1]).split())
    for m in re.finditer(
            r"classList\.(?:add|remove|toggle)\('([^']+)'", html):
        toks.add(m.group(1))
    return toks


def test_sem_cdn_de_estilo_nem_fonte_externa():
    for nome in PAGINAS:
        html = _ler(nome)
        for host in HOSTS_PROIBIDOS:
            assert host not in html, f"{host} voltou a {nome}"
    for host in HOSTS_PROIBIDOS:
        assert host not in main._CSP, f"{host} voltou a CSP"


def test_toda_classe_usada_tem_regra():
    css = _ler("site.css")
    for nome in PAGINAS:
        html = _ler(nome)
        estilos_proprios = " ".join(
            re.findall(r"<style[^>]*>(.*?)</style>", html, re.S))
        faltando = []
        for tok in sorted(_tokens_usados(html)):
            if tok in GANCHOS_JS:
                continue
            sel = "." + _escapar(tok)
            if sel in css or sel in estilos_proprios or \
                    "." + tok in estilos_proprios:
                continue
            faltando.append(tok)
        assert not faltando, (
            f"{nome}: classes sem regra no site.css nem no <style> "
            f"proprio: {faltando}. Rode python3 build_site_css.py.")


def test_hash_do_link_confere_com_o_site_css():
    esperado = hashlib.sha256(
        (RAIZ / "site.css").read_bytes()).hexdigest()[:12]
    for nome in PAGINAS:
        links = re.findall(r'href="/site\.css\?v=([0-9a-f]+)"',
                            _ler(nome))
        assert links == [esperado], (
            f"{nome}: link /site.css?v={links} != hash atual "
            f"{esperado}. Rode python3 build_site_css.py.")


def test_rotas_site_css_e_fontes():
    cliente = TestClient(main.app, base_url="https://testserver")
    r = cliente.get("/site.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")
    assert r.content == (RAIZ / "site.css").read_bytes()

    for nome in ["inter-latin.woff2", "inter-latin-ext.woff2"]:
        esperado = base64.b64decode(
            (RAIZ / "fonts" / (nome + ".b64")).read_text("ascii"))
        r = cliente.get(f"/fonts/{nome}")
        assert r.status_code == 200, nome
        assert r.headers["content-type"].startswith("font/woff2")
        assert r.content == esperado, nome

    r = cliente.get("/fonts/qualquer-outra.woff2")
    assert r.status_code == 404
    r = cliente.get("/fonts/..%2Fmain.py")
    assert r.status_code in (404, 400)
