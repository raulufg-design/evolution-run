"""Travas do lote de SEO técnico (prévia, 22/12/2026).

Garante, para sempre:
1. Os JSON-LD da casa (ProfessionalService + Person), da /venda
   (FAQPage) e da /en (Person + FAQPage) são JSON válido e a
   credencial do Person usa a redação aprovada palavra por palavra
   ("Bacharel em Educação Física (CREF 12582-G/GO), quase 10 anos de
   prática") — nunca "licenciado".
2. Cada pergunta/resposta do FAQPage existe, com o mesmo texto, no
   FAQ visível da página (schema não pode prometer o que a página
   não mostra).
3. Toda <img> das páginas públicas tem atributo alt; imagem de
   conteúdo (fora o pixel da Meta e o decorativo com aria-hidden)
   tem alt não vazio.
4. O hub Base científica responde 200 PT×EN, tem o mesmo conjunto de
   referências nos dois idiomas (25), com os DOIs do registro, e o
   bloco discreto de rodapé aponta para ele a partir de /venda, /en
   e da casa.
"""
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(main.app, raise_server_exceptions=False)

PAGINAS = ["vertente.html", "venda.html", "en.html", "gerar.html",
           "comparativo.html", "calculadora.html", "calculadora-en.html",
           "quiz-en.html", "privacidade.html", "privacy-en.html",
           "termos.html", "terms-en.html", "base-cientifica.html",
           "scientific-basis-en.html"]

CREDENCIAL = ("Bacharel em Educação Física (CREF 12582-G/GO), "
              "quase 10 anos de prática")


def _html(nome):
    return (ROOT / nome).read_text(encoding="utf-8")


def _jsonlds(nome):
    brutos = re.findall(r'<script type="application/ld\+json">(.*?)</script>',
                        _html(nome), re.S)
    return [json.loads(b) for b in brutos]  # inválido = exceção = falha


def _tipos(obj):
    achados = []
    if isinstance(obj, dict):
        if obj.get("@type"):
            achados.append(obj["@type"])
        for v in obj.values():
            achados += _tipos(v)
    elif isinstance(obj, list):
        for v in obj:
            achados += _tipos(v)
    return achados


def _no_tipo(obj, tipo):
    if isinstance(obj, dict):
        if obj.get("@type") == tipo:
            return obj
        for v in obj.values():
            r = _no_tipo(v, tipo)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _no_tipo(v, tipo)
            if r is not None:
                return r
    return None


def _texto_visivel(html):
    sem_script = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    sem_tag = re.sub(r"<[^>]+>", " ", sem_script)
    return re.sub(r"\s+", " ", sem_tag)


def _faqpage(nome):
    for doc in _jsonlds(nome):
        faq = _no_tipo(doc, "FAQPage")
        if faq is not None:
            return faq
    return None


# ---------- 1. JSON-LD: validade, tipos e credencial ----------

def test_jsonld_casa_tem_negocio_pessoa_e_faq():
    tipos = [t for doc in _jsonlds("vertente.html") for t in _tipos(doc)]
    assert "Product" in tipos  # o schema que já existia fica
    assert "ProfessionalService" in tipos
    assert "Person" in tipos
    assert "FAQPage" in tipos


def test_jsonld_venda_tem_faqpage():
    assert _faqpage("venda.html") is not None


def test_jsonld_en_tem_pessoa_e_faqpage():
    tipos = [t for doc in _jsonlds("en.html") for t in _tipos(doc)]
    assert "Person" in tipos
    assert "FAQPage" in tipos


def test_person_usa_credencial_aprovada_e_nunca_licenciado():
    for nome in ("vertente.html", "venda.html", "en.html"):
        for doc in _jsonlds(nome):
            assert "licenciado" not in json.dumps(
                doc, ensure_ascii=False).lower()
    pessoa = _no_tipo(_jsonlds("vertente.html"), "Person")
    assert CREDENCIAL in pessoa["description"]
    assert pessoa["hasCredential"]["credentialCategory"] == "CREF 12582-G/GO"


def test_localbusiness_goiania_e_telefone_da_pagina():
    negocio = _no_tipo(_jsonlds("vertente.html"), "ProfessionalService")
    endereco = negocio["address"]
    assert endereco["addressLocality"] == "Goiânia"
    assert endereco["addressRegion"] == "GO"
    # o telefone do schema é o mesmo dos links wa.me da casa
    digitos = re.sub(r"\D", "", negocio["telephone"])
    assert digitos == "5562981045600"
    assert "5562981045600" in _html("vertente.html")


# ---------- 2. FAQPage confere com o FAQ visível ----------

def test_faqpage_confere_com_o_visivel():
    esperado = {"vertente.html": 4, "venda.html": 6, "en.html": 6}
    for nome, n in esperado.items():
        faq = _faqpage(nome)
        assert faq is not None, nome
        itens = faq["mainEntity"]
        assert len(itens) == n, (nome, len(itens))
        visivel = _texto_visivel(_html(nome))
        for item in itens:
            pergunta = re.sub(r"\s+", " ", item["name"]).strip()
            resposta = re.sub(
                r"\s+", " ", item["acceptedAnswer"]["text"]).strip()
            assert pergunta in visivel, (nome, pergunta)
            assert resposta in visivel, (nome, resposta[:60])


# ---------- 3. Alt em todas as imagens públicas ----------

def test_toda_img_publica_tem_alt_e_conteudo_tem_texto():
    for nome in PAGINAS:
        for tag in re.findall(r"<img\b[^>]*>", _html(nome)):
            assert re.search(r"\balt\s*=", tag), (nome, tag[:80])
            if "facebook.com/tr" in tag or 'aria-hidden="true"' in tag:
                continue  # pixel de medição / decorativo declarado
            m = re.search(r'\balt\s*=\s*"([^"]*)"', tag)
            assert m and m.group(1).strip(), (nome, tag[:80])


# ---------- 4. Hub Base científica ----------

def test_hub_responde_200_pt_en():
    assert client.get("/base-cientifica").status_code == 200
    assert client.get("/en/scientific-basis").status_code == 200


def _refs(nome):
    return re.findall(r'<article class="ref" id="(ref-[^"]+)"',
                      _html(nome))


def test_hub_paridade_e_conjunto_de_referencias():
    pt, en = _refs("base-cientifica.html"), _refs("scientific-basis-en.html")
    assert pt == en, "conjuntos PT e EN divergem"
    assert len(pt) == 25


def test_hub_traz_os_dois_do_registro():
    for doi in ("10.1007/s40279-024-02034-z", "10.1007/s40279-023-01978-y",
                "10.1111/sms.70164", "10.3390/app151910814",
                "10.1016/j.jsams.2019.10.013", "10.1136/bjsports-2020-102025",
                "10.2519/jospt.2017.7137"):
        assert f"https://doi.org/{doi}" in _html("base-cientifica.html")
        assert f"https://doi.org/{doi}" in _html("scientific-basis-en.html")


def test_bloco_rodape_aponta_para_o_hub():
    assert 'href="/base-cientifica"' in _html("venda.html")
    assert 'href="/base-cientifica"' in _html("vertente.html")
    assert 'href="/en/scientific-basis"' in _html("en.html")
    for nome in ("venda.html", "vertente.html"):
        assert "Metodologia fundamentada em literatura científica" \
            in _html(nome)
    assert "Methodology grounded in scientific literature" in _html("en.html")
