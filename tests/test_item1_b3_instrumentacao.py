"""Travas da Instrumentação — Item 1 + Item 2/B3 (prévia 21/12/2026).

Item 1 (canal próprio): a conclusão do quiz passa a emitir
`quiz_concluido` pelo POST /eventos — o servidor já aceitava o evento
(está em _EVENTOS_FUNIL); faltava a chamada no cliente.

B3 (Meta): o `Lead` sai da conclusão do quiz e nasce na captura de
contato CONFIRMADA (sucesso do POST /leads em blocoLeadQE); a
conclusão ganha o evento próprio `QuizConcluido` (trackCustom), no
mesmo momento e com a mesma guarda do canal próprio — um fato, dois
canais, um disparo por canal por conclusão.

As travas de cliente são estáticas sobre o HTML servido (o padrão da
casa para comportamento de página); as de servidor são comportamentais
via TestClient. As de cliente nascem vermelhas no estado anterior
(sem registrarConclusaoQE/EN) — provado por desenho com git stash.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store as fs
import main

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client():
    return TestClient(main.app)


def _html(nome):
    with open(f"{RAIZ}/{nome}", encoding="utf-8") as f:
        return f.read()


def _funcao(html, nome):
    """Extrai o corpo de `function nome(...) { ... }` por chaves."""
    ini = html.index(f"function {nome}(")
    abre = html.index("{", ini)
    prof = 0
    for i in range(abre, len(html)):
        if html[i] == "{":
            prof += 1
        elif html[i] == "}":
            prof -= 1
            if prof == 0:
                return html[abre:i + 1]
    raise AssertionError(f"função {nome} não fechou")


# ------------------------------------------------------------------
# Servidor (Item 1): o canal já estava pronto — trava o comportamento
# ------------------------------------------------------------------

def test_servidor_aceita_e_registra_quiz_concluido(client):
    resp = client.post("/eventos", json={
        "funil_id": "funil-item1-1", "evento": "quiz_concluido",
        "origem": "quiz_embutido", "dados": {"arquetipo": "C"},
        "utms": {"utm_source": "instagram"}})
    assert resp.status_code == 200
    eventos = fs.listar_eventos("funil-item1-1")
    assert [e["evento"] for e in eventos] == ["quiz_concluido"]
    assert eventos[0]["origem"] == "quiz_embutido"


def test_servidor_recusa_evento_fora_da_lista(client):
    resp = client.post("/eventos", json={
        "funil_id": "funil-item1-2", "evento": "quiz_terminado"})
    assert resp.status_code == 422
    assert fs.listar_eventos("funil-item1-2") == []


def test_falha_do_canal_nao_quebra_evento_nem_amostra(client, monkeypatch):
    def _explode(*args, **kwargs):
        raise RuntimeError("banco fora do ar (simulado)")

    monkeypatch.setattr(fs, "registrar_evento", _explode)
    resp = client.post("/eventos", json={
        "funil_id": "funil-item1-3", "evento": "quiz_concluido",
        "origem": "quiz_embutido"})
    assert resp.status_code == 200  # _fundacao_segura engole a falha
    resp = client.post("/amostra", json={
        "objetivo": "21 km", "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma",
        "idade_faixa": "30_39", "funil_id": "funil-item1-3"})
    assert resp.status_code == 200  # a amostra nasce igual


# ------------------------------------------------------------------
# Cliente PT (venda.html): Item 1 + B3
# ------------------------------------------------------------------

def test_pt_conclusao_emite_quiz_concluido_uma_vez_por_conclusao():
    html = _html("venda.html")
    assert html.count("'quiz_concluido'") == 1
    corpo = _funcao(html, "registrarConclusaoQE")
    # Um fato, dois canais, dentro da mesma função guardada
    assert "eventoQE('quiz_concluido'" in corpo
    assert "if (concluidoQE) return;" in corpo
    assert "concluidoQE = true;" in corpo
    # Chamada no sucesso da amostra, DEPOIS de montar o resultado,
    # e a guarda rearma no início de cada geração (refazer = novo fato)
    gerar = _funcao(html, "gerarAmostraQE")
    assert "concluidoQE = false;" in gerar
    assert gerar.index("montarResultadoQE(dados)") < gerar.index(
        "registrarConclusaoQE(dados)")


def test_pt_quizconcluido_meta_no_mesmo_momento_sem_duplicar():
    html = _html("venda.html")
    assert html.count("pixelQE('QuizConcluido'") == 1
    corpo = _funcao(html, "registrarConclusaoQE")
    assert "pixelQE('QuizConcluido'" in corpo
    assert "}, true)" in corpo  # trackCustom, como o QuizStart
    resultado = _funcao(html, "montarResultadoQE")
    assert "QuizConcluido" not in resultado


def test_pt_lead_so_na_captura_confirmada():
    html = _html("venda.html")
    assert html.count("pixelQE('Lead'") == 1
    bloco = _funcao(html, "blocoLeadQE")
    assert "pixelQE('Lead'" in bloco
    # Depois do POST /leads — no ramo de sucesso, não no clique
    assert bloco.index("fetch('/leads'") < bloco.index("pixelQE('Lead'")
    assert "leadDisparadoQE" in bloco  # guarda local da captura
    resultado = _funcao(html, "montarResultadoQE")
    assert "'Lead'" not in resultado  # a conclusão NÃO dispara mais Lead


def test_pt_initiatecheckout_nao_mudou_de_ponto():
    html = _html("venda.html")
    resultado = _funcao(html, "montarResultadoQE")
    assert "pixelQE('InitiateCheckout'" in resultado
    assert "value: 97.00, currency: 'BRL'" in resultado
    assert "fbq('track', 'InitiateCheckout', {value: 97.00" in html


# ------------------------------------------------------------------
# Cliente EN (en.html + quiz-en.html): paridade do fato, sem Lead
# ------------------------------------------------------------------

@pytest.mark.parametrize("arquivo,origem", [
    ("en.html", "venda_en"),
    ("quiz-en.html", "quiz_en"),
])
def test_en_conclusao_dois_canais_uma_vez(arquivo, origem):
    html = _html(arquivo)
    assert html.count("'quiz_concluido'") == 1
    assert html.count("fbq('trackCustom','QuizConcluido'") == 1
    corpo = _funcao(html, "registrarConclusaoEN")
    assert "evento:'quiz_concluido'" in corpo
    assert f"origem:'{origem}'" in corpo
    assert "trackCustom','QuizConcluido'" in corpo
    assert "if(concluidoEN)return;concluidoEN=true;" in corpo
    submit = _funcao(html, "submit")
    assert "concluidoEN=false;" in submit  # rearma a cada submissão
    assert submit.index("renderResult(data)") < submit.index(
        "registrarConclusaoEN(data)")


def test_en_sem_lead_e_initiatecheckout_usd_intacto():
    # quiz-en.html (legado sem rota desde o Item 5/C7): segue sem
    # captura e sem Lead, intocado.
    html = _html("quiz-en.html")
    assert "'Lead'" not in html
    assert "InitiateCheckout" in html
    assert "39.00" in html and "USD" in html


def test_en_lead_so_na_captura_do_bloco_item5():
    # Item 5-B (23/12/2026): o EN GANHA captura de contato (o bloco
    # F3 EN) — e o Lead nasce exatamente onde o B3 manda: na captura
    # confirmada, dentro da função do bloco, uma única vez; nunca
    # na conclusão do quiz. A trava antiga ("sem Lead no EN")
    # guardava um EN sem captura; o fato mudou pelo desenho do
    # item 5 e a trava muda junto, sem afrouxar a semântica.
    html = _html("en.html")
    assert html.count("fbq('track','Lead'") == 1
    bloco = _funcao(html, "ligarBlocoLeadEN")
    assert "fbq('track','Lead'" in bloco
    conclusao = _funcao(html, "registrarConclusaoEN")
    assert "'Lead'" not in conclusao
    assert "InitiateCheckout" in html
    assert "39.00" in html and "USD" in html


# ------------------------------------------------------------------
# Paridade do fato PT x EN
# ------------------------------------------------------------------

def test_paridade_eventos_de_conclusao_pt_en():
    pt = _funcao(_html("venda.html"), "registrarConclusaoQE")
    for arquivo in ("en.html", "quiz-en.html"):
        en = _funcao(_html(arquivo), "registrarConclusaoEN")
        for canal in ("quiz_concluido", "QuizConcluido"):
            assert canal in pt and canal in en
