"""Trava de tokens do design system (Bloco 1, pacote v3 — B-DS1/B-DS2/
B-DS4 + B-DS3).

Escopo: as 7 paginas publicas da vitrine + os builders dos e-mails do
codigo de acesso (PT e EN). O painel /admin fica fora DE PROPOSITO: a
unificacao dele e o PV-1 do Bloco 4; o grafico de volume do PDF e o
Bloco 2. Se uma cor nova entrar numa superficie deste escopo sem ser
registrada aqui, a trava falha — registrar exige classificar a cor
(token, derivada, neutra de fundo/borda/texto ou funcional).

Regua: acao = #0B6FA4 (decisao D-01, branco sobre ela = 5,49:1);
marca = #00B0F8 (acento, nunca acao/foco); navy = #0B2A4A;
hover da acao = #095983 (derivado registrado). Os cianos antigos
(#0077B6, #00A3E0, #00AEEF) e o navy errado dos e-mails (#112036)
estao BANIDOS deste escopo.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGINAS = ["venda.html", "index.html", "en.html", "quiz-en.html",
           "calculadora.html", "calculadora-en.html", "comparativo.html"]

TOKEN_ACAO = "#0b6fa4"
TOKEN_MARCA = "#00b0f8"
TOKEN_NAVY = "#0b2a4a"
BANIDAS = {"#0077b6", "#00a3e0", "#00aeef", "#112036"}

# Registro: tudo que a vitrine usa hoje, classificado. Cor fora daqui
# = decisao de design nova, que entra pelo registro (com revisao).
REGISTRO_PAGINAS = {
    # tokens e derivados
    "#0b6fa4", "#095983", "#0b2a4a",
    # neutros de texto
    "#0f172a", "#12263a", "#1f2d3d", "#14532d", "#475569", "#47617a",
    "#5b6b7d", "#5b748c", "#3d5a73", "#09090b",
    # fundos e bordas claros
    "#f6f9fc", "#f4f9fd", "#ffffff", "#e2e8f0", "#e0f2fe", "#d7dee8",
    "#d8e4ee", "#dbe7f1", "#cbd5e1", "#cfe2ef", "#cfe6f5", "#b9cddd",
    "#b9dcf2", "#bae6fd", "#e3edf5", "#e3f2fb", "#e6eef5", "#e6f5fd",
    "#e7f8ee", "#fdecec", "#f3b8b8",
    # acentos sobre o navy e funcionais (estado/marca de terceiro)
    "#7dd3fc", "#9fd8f5", "#9fd8b4", "#25d366",
    "#087a3d", "#9a3412", "#8c1d1d", "#b91c1c", "#dc2626",
}
REGISTRO_EMAILS = {
    "#0b6fa4", "#00b0f8", "#0b2a4a", "#f7f8fa", "#ffffff",
    "#222233", "#777788",
}


def _cores(texto):
    out = set()
    for m in re.finditer(r"#([0-9a-fA-F]{6})\b|#([0-9a-fA-F]{3})\b",
                         texto):
        h = (m.group(1)
             or "".join(c * 2 for c in m.group(2))).lower()
        out.add("#" + h)
    return out


def _fonte_funcao(arquivo, nome):
    fonte = (ROOT / arquivo).read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    linhas = fonte.splitlines()
    for no in ast.walk(arvore):
        if isinstance(no, ast.FunctionDef) and no.name == nome:
            return "\n".join(linhas[no.lineno - 1:no.end_lineno])
    raise AssertionError(f"funcao {nome} nao encontrada em {arquivo}")


BUILDERS_EMAIL = [("main.py", "_corpo_email_html"),
                  ("main.py", "_corpo_email_texto"),
                  ("main.py", "_corpo_email_amostra_lead_html"),
                  ("main.py", "_corpo_email_amostra_lead_texto"),
                  ("i18n_en.py", "build_code_email_en"),
                  ("i18n_en.py", "build_pdf_email_en")]


def test_paginas_so_usam_cores_registradas():
    for nome in PAGINAS:
        cores = _cores((ROOT / nome).read_text(encoding="utf-8"))
        fora = cores - REGISTRO_PAGINAS
        assert not fora, f"{nome}: cores fora do registro: {fora}"
        assert not (cores & BANIDAS), f"{nome}: cor banida presente"


def test_emails_so_usam_cores_registradas():
    for arquivo, funcao in BUILDERS_EMAIL:
        cores = _cores(_fonte_funcao(arquivo, funcao))
        fora = cores - REGISTRO_EMAILS
        assert not fora, f"{arquivo}:{funcao}: fora do registro: {fora}"
        assert not (cores & BANIDAS), \
            f"{arquivo}:{funcao}: cor banida presente"


def test_ctas_e_focos_no_token_de_acao():
    venda = (ROOT / "venda.html").read_text(encoding="utf-8")
    assert ".btn-cyan{background:#0b6fa4" in venda
    en = (ROOT / "en.html").read_text(encoding="utf-8")
    assert "background:#0b6fa4;color:#fff" in en  # .cta EN
    for nome in ["en.html", "quiz-en.html", "calculadora-en.html",
                 "venda.html", "index.html", "calculadora.html"]:
        s = (ROOT / nome).read_text(encoding="utf-8")
        assert "outline:3px solid #00b0f8" not in s, \
            f"{nome}: foco ainda na marca (2,45:1)"
        assert "outline:3px solid #0b6fa4" in s, \
            f"{nome}: foco fora do token de acao"
    pt = _fonte_funcao("main.py", "_corpo_email_html")
    en_mail = _fonte_funcao("i18n_en.py", "build_code_email_en")
    assert "background:#0b6fa4;color:#fff" in pt
    assert "background:#0b6fa4;color:#fff" in en_mail
    assert "background:#0b2a4a;color:#fff" in pt
    assert "background:#0b2a4a;color:#fff" in en_mail


def test_inter_css_espelha_os_faces_do_site_src():
    src = (ROOT / "site.src.css").read_text(encoding="utf-8")
    faces_src = src[src.index("\n@font-face {"):src.index("@tailwind base;")]
    inter = (ROOT / "inter.css").read_text(encoding="utf-8")
    faces_inter = inter[inter.index("\n@font-face {"):]
    assert faces_src.strip() == faces_inter.strip()


def test_paginas_simples_carregam_inter():
    for nome in ["en.html", "quiz-en.html", "calculadora.html",
                 "calculadora-en.html", "comparativo.html"]:
        s = (ROOT / nome).read_text(encoding="utf-8")
        assert '<link rel="stylesheet" href="/inter.css">' in s, nome
        assert "font-family:'Inter'" in s, nome
