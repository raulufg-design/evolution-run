"""Avaliação Completa 22/12/2026 — frente Painel (prévia isolada).

Travas dos achados corrigidos nesta prévia:
- P-1: rolagem horizontal das tabelas em 1920px (CSS do painel).
- P-2: etapa do funil após etapa zerada ficava silenciosa.
- P-6: Evolução agrupava por dia UTC; Metas e o cabeçalho usam
  Brasília — o mesmo fato tinha dois dias em duas seções.

Cada teste nasce do defeito: no código em 4914b77 eles falham
(vermelho comprovado antes da correção).
"""
import codigos_store as cs
import fundacao_store as fs
import main
from fastapi.testclient import TestClient


def _css_painel():
    client = TestClient(main.app, base_url="https://testserver")
    return client.get("/admin").text


# --- P-1: rolagem horizontal em 1920px --------------------------------

def test_p1_rolagem_limitada_em_todas_as_telas():
    css = _css_painel()
    # A caixa da tabela tem teto de largura fora do recorte mobile.
    assert ".rolagem{overflow-x:auto;max-width:100%;min-width:0}" in css


def test_p1_celula_de_dado_quebra_em_vez_de_empurrar():
    css = _css_painel()
    # Célula de dado NÃO é mais nowrap global: quebra linha e token
    # longo (e-mail/transação) quebra por overflow-wrap.
    assert "td{white-space:normal;overflow-wrap:anywhere}" in css
    assert "th{white-space:nowrap}" in css
    assert ("text-align:left;font-size:14px;vertical-align:top;"
            "white-space:nowrap}") not in css


def test_p1_fonte_da_celula_nao_escala_ate_18px_no_desktop():
    css = _css_painel()
    # O multiplicador do estouro: em >=1024px a célula ia a 18px.
    assert "th,td{font-size:clamp(14px,.95vw,18px)" not in css
    assert "th,td{font-size:clamp(14px,.85vw,16px)" in css


# --- P-2: funil — etapa seguinte a uma zerada --------------------------

def test_p2_etapa_apos_zero_diz_sem_base():
    html = main._grafico_funil([
        ("Quiz iniciado", 0, 0),
        ("Quiz concluído", 5, 5),
        ("Amostra gerada", 3, 3),
    ])
    assert "sem base na etapa anterior (0)" in html
    # E a etapa seguinte volta a ter conversão normal (3/5).
    assert "60% da etapa anterior" in html


def test_p2_zero_no_meio_explica_a_proxima_e_nao_inventa_numero():
    html = main._grafico_funil([
        ("A", 10, 10), ("B", 0, 0), ("C", 4, 4)])
    assert "0% da etapa anterior" in html          # B contra A: 0%
    assert "sem base na etapa anterior (0)" in html  # C contra B=0
    assert "inf" not in html and "nan" not in html.lower()


def test_p2_primeira_etapa_e_fluxo_normal_intactos():
    html = main._grafico_funil([("A", 10, 10), ("B", 5, 5)])
    assert "50% da etapa anterior" in html
    assert "sem base" not in html


# --- P-6: Evolução por dia de Brasília ---------------------------------

def test_p6_serie_agrupa_pelo_dia_de_brasilia():
    # Lead gravado às 01:30 UTC de 22/12 = 22:30 de Brasília de 21/12.
    fs.admin_resumo()  # garante o schema no banco de teste
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                "INSERT INTO leads (criado_em, funil_id, nome, email,"
                f" whatsapp, origem) VALUES ({ph}, {ph}, {ph}, {ph},"
                f" {ph}, {ph})",
                ("2026-12-22 01:30:00+00:00", "funil-p6", "Lead P6",
                 "p6@teste.com", "629999", "quiz"))
    serie = fs.admin_series(30)
    por_dia = {d["dia"]: d["leads"] for d in serie}
    assert por_dia.get("2026-12-21", 0) == 1
    assert por_dia.get("2026-12-22", 0) == 0
