"""Trava de tokens do design system (Bloco 1, pacote v3 — B-DS1/B-DS2/
B-DS4 + B-DS3; escopo ampliado no Bloco 4 — PV-1).

Escopo: as paginas publicas da vitrine (incl. as paginas legais do
Bloco 4) + os builders dos e-mails do codigo de acesso (PT e EN) +
o PAINEL /admin (desde o Bloco 4: a pele do painel foi unificada
aos tokens e a trava passou a cobri-lo, com registro proprio —
REGISTRO_ADMIN). Se uma cor nova entrar numa superficie deste
escopo sem ser registrada aqui, a trava falha — registrar exige
classificar a cor (token, derivada, neutra de fundo/borda/texto
ou funcional).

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
PAGINAS = ["venda.html", "gerar.html", "vertente.html", "en.html", "quiz-en.html",
           "calculadora.html", "calculadora-en.html", "comparativo.html",
           # Bloco 4: páginas legais PT×EN entram no mesmo registro.
           "privacidade.html", "termos.html", "privacy-en.html",
           "terms-en.html"]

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
    # neutros do DS compartilhados com o painel (Bloco 4: texto,
    # fundo e borda das páginas legais e do admin)
    "#16202b", "#f4f6f8", "#dde3e8",
    # fundos e bordas claros
    "#f6f9fc", "#f4f9fd", "#ffffff", "#e2e8f0", "#e0f2fe", "#d7dee8",
    "#d8e4ee", "#dbe7f1", "#cbd5e1", "#cfe2ef", "#cfe6f5", "#b9cddd",
    "#b9dcf2", "#bae6fd", "#e3edf5", "#e3f2fb", "#e6eef5", "#e6f5fd",
    "#e7f8ee", "#fdecec", "#f3b8b8",
    # acentos sobre o navy e funcionais (estado/marca de terceiro)
    "#7dd3fc", "#9fd8f5", "#9fd8b4", "#25d366",
    "#087a3d", "#9a3412", "#8c1d1d", "#b91c1c", "#dc2626",
}
# Bloco 4 (PV-1): registro do painel /admin. A pele do painel foi
# reescrita nos tokens; o que nao e token esta classificado aqui:
# derivadas do navy (gradientes de login/lateral), neutros do DS,
# tons claros sobre o navy e cores funcionais de estado (alerta,
# ok, erro, meta batida) — as mesmas familias da vitrine.
REGISTRO_ADMIN = {
    # tokens
    "#0b6fa4", "#00b0f8", "#0b2a4a",
    # derivadas: hover da acao + tons do navy (gradiente)
    "#095983", "#06283f", "#0b3d63",
    # neutros do DS (texto, mudo, bordas, fundos)
    "#16202b", "#5b6b7d", "#ffffff", "#f4f6f8", "#dde3e8",
    "#e3e8ec", "#eef2f5", "#eef3f7", "#e8eff5", "#eaf4f9", "#c4ced6",
    # tons claros sobre o navy (texto/realce no escuro)
    "#cfe9f7", "#d8ecf7", "#9fd8f5",
    # funcionais de estado
    "#fff3cd", "#e6c65c", "#fff8e6", "#d9a400",
    "#e7f6ec", "#9fd3ae",
    "#fde8e8", "#f2b8b8", "#8a1f1f",
    "#e3f4ef", "#0a5c4f", "#0e7c6b", "#14a085",
}
FUNCOES_ADMIN = ["_admin_pagina", "_admin_login", "_grafico_barras",
                 "_grafico_funil", "_grafico_duas_series",
                 "_meta_barra", "admin_painel", "admin_plano_detalhe"]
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


def test_admin_so_usa_cores_registradas():
    """Bloco 4 (PV-1): a trava passa a cobrir o painel /admin."""
    for funcao in FUNCOES_ADMIN:
        cores = _cores(_fonte_funcao("main.py", funcao))
        fora = cores - REGISTRO_ADMIN
        assert not fora, f"admin:{funcao}: fora do registro: {fora}"
        assert not (cores & BANIDAS), \
            f"admin:{funcao}: cor banida presente"


def test_admin_inter_reduced_motion_e_login_no_token():
    """Bloco 4 (PV-1 v3): Inter no painel, reduced-motion e o
    botão de login no token de ação (5,49:1; antes 2,53:1)."""
    pagina = _fonte_funcao("main.py", "_admin_pagina")
    assert "<link rel='stylesheet' href='/inter.css'>" in pagina
    assert "prefers-reduced-motion: reduce" in pagina
    assert "background:#00aeef" not in pagina
    assert ".login-form button{width:100%;padding:15px;" \
           "margin-top:16px;background:#0b6fa4" in pagina
    login = _fonte_funcao("main.py", "_admin_login")
    assert "sessão expira sozinha em até 12 horas" in login
    assert "Sair apaga o cookie deste navegador" in login
    assert "a sessão é encerrada neste navegador" not in login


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
                 "venda.html", "gerar.html", "vertente.html", "calculadora.html"]:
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
