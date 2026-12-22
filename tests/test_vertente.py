"""Trava da Vertente de Serviços — site principal (prévia de
implementação, 21/12/2026; desenho-vertente-implementacao.md).

Fecha, para sempre:
 1. a integridade da fonte única de preços/links: as 12 combinações
    do configurador (preço mensal, total, economia e código Asaas)
    conferem com a tabela §4 do desenho aprovado — divergência
    quebra aqui, nunca no ar;
 2. a marca por contexto (Emenda 1 do desenho): "Evolution Run" só
    aparece no contexto da corrida (objetivo Corrida, descrição da
    modalidade Corrida, bloco do aluno/SisRUN, bio e FAQ de acesso)
    — nunca na Planilha, no presencial ou na musculação; a palavra
    "licenciado" é proibida (regra permanente) e a credencial
    aprovada aparece palavra por palavra;
 3. o P8 (alternativa A): a raiz serve a casa, o gerador mora em
    /gerar com o mesmo comportamento, _URL_GERADOR aponta para
    /gerar e os ativos novos servem os bytes dos .b64 versionados;
 4. a mensuração própria: os 4 eventos servicos_* são aceitos por
    /eventos (e nome fora da lista segue 422), sem tocar nos
    eventos do funil da Planilha;
 5. o presencial sem preço inventado (P2 aberto): marcador
    PRECO_PRESENCIAL vazio e nenhum "R$" no bloco; e a prova
    social (S8) não renderizada — nenhum depoimento na página.
"""
import base64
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


# --- 1) Fonte única: tabela oficial do desenho §4 ------------------
# (modalidade, ciclo) -> (preço mensal, total do ciclo, economia, código)
TABELA_DESENHO = {
    ("hibrida", "mensal"): ("R$ 249,90", 249.90, "", "zlhs77tw7whqnxde"),
    ("hibrida", "trimestral"): ("R$ 237,40", 712.20, "R$ 37,50", "nd6r76zkofifc7k4"),
    ("hibrida", "semestral"): ("R$ 224,90", 1349.40, "R$ 150,00", "w2379rmtopxi1qg0"),
    ("hibrida", "anual"): ("R$ 199,90", 2398.80, "R$ 600,00", "1fgg8h5w2w7t1q6s"),
    ("corrida", "mensal"): ("R$ 149,90", 149.90, "", "npdch1koiwwqyc7m"),
    ("corrida", "trimestral"): ("R$ 142,40", 427.20, "R$ 22,50", "zeitnia2wnou382b"),
    ("corrida", "semestral"): ("R$ 134,90", 809.40, "R$ 90,00", "ig6cni9hf8cykxud"),
    ("corrida", "anual"): ("R$ 119,90", 1438.80, "R$ 360,00", "hxb47cb0mw12q80t"),
    ("musculacao", "mensal"): ("R$ 179,90", 179.90, "", "d92iq9aukz8x7mox"),
    ("musculacao", "trimestral"): ("R$ 170,90", 512.70, "R$ 27,00", "obl7x933jc8axdlb"),
    ("musculacao", "semestral"): ("R$ 161,90", 971.40, "R$ 108,00", "9ya373ec0zuw87gd"),
    ("musculacao", "anual"): ("R$ 143,90", 1726.80, "R$ 432,00", "6exp1az8sjntx42e"),
}


def _tabela_da_pagina():
    """Extrai a fonte única (const MODALIDADES) da vertente."""
    html = _vertente()
    ini = html.index("const MODALIDADES = {")
    fim = html.index("const CICLOS = [")
    bloco = html[ini:fim]
    achados = {}
    padrao = re.compile(
        r'(mensal|trimestral|semestral|anual):\s*\{\s*preco: "([^"]+)",'
        r'\s*detalhe: "[^"]*",\s*economia: "([^"]*)",\s*total: ([0-9.]+),'
        r'\s*asaas: "([^"]+)" \}')
    # modalidades na ordem em que aparecem no objeto
    cortes = [(m.start(), m.group(1)) for m in re.finditer(
        r'\n  (hibrida|corrida|musculacao): \{', bloco)]
    for m in padrao.finditer(bloco):
        dono = max((c for c in cortes if c[0] < m.start()),
                   key=lambda c: c[0])[1]
        economia_txt = m.group(3)
        economia = (re.search(r"(R\$ [0-9.,]+)", economia_txt).group(1)
                    if economia_txt else "")
        achados[(dono, m.group(1))] = (
            m.group(2), float(m.group(4)), economia, m.group(5))
    return achados


def test_fonte_unica_confere_com_o_desenho():
    achados = _tabela_da_pagina()
    assert achados == TABELA_DESENHO, (
        "fonte única da vertente diverge da tabela §4 do desenho: "
        f"{ {k: (achados.get(k), v) for k, v in TABELA_DESENHO.items() if achados.get(k) != v} }")


def test_configurador_abre_no_padrao_do_site_antigo():
    html = _vertente()
    # padrão de abertura: Híbrida Trimestral (como no site antigo)
    assert 'let modalidadeAtual = "hibrida";' in html
    assert 'let cicloAtual = "trimestral";' in html
    assert 'href="https://www.asaas.com/000/c/nd6r76zkofifc7k4"' in html


# --- 2) Marca por contexto ------------------------------------------
_MARCADORES = [
    ("heroi", '<section class="heroi">'),
    ("objetivo", '<section id="objetivo">'),
    ("ciclo", '<section id="planilha">'),
    ("comparativo", 'Ciclo Completo, planilha genérica ou assessoria?'),
    ("passos", 'Como funciona na prática?'),
    ("configurador", '<section id="configurador">'),
    ("presencial", '<div class="bloco" id="presencial">'),
    ("aluno", '<div class="bloco" id="aluno">'),
    ("bio", 'Quem vai guiar a sua evolução'),
    ("faq", 'Perguntas frequentes'),
    ("rodape", '<footer>'),
    ("script", '// Fonte única de preços e links da vertente'),
]
_REGIOES_EVOLUTION = {"objetivo", "aluno", "bio", "faq", "script-corrida"}


def _regiao(html, pos):
    nome = "pre"
    for rotulo, marca in _MARCADORES:
        i = html.find(marca)
        if i != -1 and i <= pos:
            nome = rotulo
    if nome == "script":
        trecho = html[:pos]
        for sub in ("musculacao", "corrida", "hibrida"):
            if trecho.rfind(f"\n  {sub}: {{") != -1:
                if max(trecho.rfind(f"\n  {s}: {{")
                       for s in ("hibrida", "corrida", "musculacao")) \
                        == trecho.rfind(f"\n  {sub}: {{"):
                    return f"script-{sub}"
    return nome


def test_evolution_run_so_no_contexto_da_corrida():
    html = _vertente()
    posicoes = [m.start() for m in re.finditer(r"Evolution Run", html)]
    assert posicoes, "a vertente deveria citar a Evolution Run na corrida"
    for pos in posicoes:
        regiao = _regiao(html, pos)
        assert regiao in _REGIOES_EVOLUTION, (
            f'"Evolution Run" fora do contexto da corrida (região: {regiao})')


def test_credencial_exata_e_nunca_licenciado():
    html = _vertente()
    assert "licenciado" not in html.lower()
    assert "Bacharel em Educação Física (CREF 12582-G/GO), " \
           "quase 10 anos de prática" in html
    assert "CREF 12582-G/GO" in html and "2:56:12" in html


# --- 3) P8: casa na raiz, gerador em /gerar --------------------------

def test_raiz_serve_a_casa_sem_o_gerador(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Ciclo Completo de Treinamento" in r.text
    assert "Prefere acompanhamento contínuo comigo?" in r.text
    # o formulário de geração NÃO mora mais na raiz
    assert "Etapa 1 de 4" not in r.text
    assert "/validar_codigo" not in r.text
    # mitigação dos e-mails antigos: o acesso ao gerador está na casa
    assert 'href="/gerar"' in r.text
    assert "Já comprei — gerar minha planilha" in r.text


def test_gerador_mora_em_gerar_com_o_mesmo_comportamento(client):
    r = client.get("/gerar")
    assert r.status_code == 200
    for trecho in ("Etapa 1 de 4", "Seu acesso", "Sua prova",
                   "Conferi, gerar minha planilha", "/validar_codigo"):
        assert trecho in r.text, trecho


def test_url_gerador_aponta_para_gerar():
    assert main._URL_GERADOR == "https://raulromao.com.br/gerar"


def test_ativos_da_vertente_servem_os_bytes_versionados(client):
    for rota, nome, tipo in (
            ("/logo-vertente.png", "logo-vertente.png", "image/png"),
            ("/foto-heroi.jpg", "foto-heroi.jpg", "image/jpeg"),
            ("/foto-bio.jpg", "foto-bio.jpg", "image/jpeg")):
        esperado = base64.b64decode(
            (ROOT / (nome + ".b64")).read_text("ascii"))
        r = client.get(rota)
        assert r.status_code == 200, rota
        assert r.headers["content-type"].startswith(tipo), rota
        assert r.content == esperado, rota


def test_gerar_fora_do_sitemap_e_fora_do_indice():
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    assert "raulromao.com.br/gerar" not in sitemap
    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
    assert "Disallow: /gerar" in robots


# --- 4) Mensuração própria -------------------------------------------

def test_eventos_da_vertente_aceitos_e_lista_fechada(client):
    for evento in ("servicos_quiz_clique", "servicos_venda_clique",
                   "servicos_objetivo", "servicos_configurador",
                   "checkout_clicado", "whatsapp_clicado"):
        r = client.post("/eventos", json={
            "funil_id": "teste-vertente-1", "evento": evento,
            "origem": "servicos", "dados": {}, "utms": {}})
        assert r.status_code == 200, evento
    r = client.post("/eventos", json={
        "funil_id": "teste-vertente-1", "evento": "servicos_inventado",
        "origem": "servicos", "dados": {}, "utms": {}})
    assert r.status_code == 422


def test_pagina_liga_a_mensuracao_desenhada():
    html = _vertente()
    assert "fbq('init', '1915602596523769')" in html  # mesmo pixel
    assert "origem: 'servicos'" in html
    for evento in ("servicos_quiz_clique", "servicos_venda_clique",
                   "servicos_objetivo", "servicos_configurador",
                   "checkout_clicado", "whatsapp_clicado"):
        assert evento in html, evento
    assert "InitiateCheckout" in html and "currency: 'BRL'" in html
    # os eventos do funil da Planilha não nascem na casa
    assert "quiz_iniciado" not in html and "lead_capturado" not in html


# --- 5) Presencial sem preço (P2) e prova social vazia (S8) ----------

def test_presencial_sem_preco_e_com_marcador():
    html = _vertente()
    ini = html.index('<div class="bloco" id="presencial">')
    fim = html.index('<div class="bloco" id="aluno">')
    bloco = html[ini:fim]
    assert "PRECO_PRESENCIAL" in bloco
    assert "R$" not in bloco  # nenhum preço inventado (P2 aberto)


def test_prova_social_nao_renderizada(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "depoimento" not in r.text.lower()
