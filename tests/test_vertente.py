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
    social (S8) não renderizada — nenhum depoimento na página;
 6. o F-5 (prévia 27/12/2026, publicada em 28/12/2026): a Corrida
    mensal/trimestral/semestral alinhada à tabela confirmada de
    22/12/2026 com os selos reais (-10%/-15%) e os códigos reais do
    Asaas (os links de sempre, corrigidos no lugar via API e
    conferidos por leitura da API na publicação), e o anual da
    Corrida isolado no bloco CORRIDA_ANUAL_DECISAO_PENDENTE com os
    valores de hoje, à espera da decisão dele.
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


# --- 1) Fonte única: tabela oficial --------------------------------
# (modalidade, ciclo) -> (preço mensal, total do ciclo, economia, código, selo)
# Híbrida/Musculação: desenho §4. Corrida mensal/trimestral/semestral:
# tabela confirmada por Raul em 22/12/2026 (F-5, prévia 27/12/2026,
# publicada em 28/12/2026), com os códigos reais do Asaas — os links
# foram corrigidos no lugar via API em 28/12/2026 (149,00/402,30/
# 759,90, Pix habilitado) e conferidos por leitura da API. Corrida
# anual: PONTO DE DECISÃO — valores de hoje, no bloco isolado
# CORRIDA_ANUAL_DECISAO_PENDENTE, até a palavra dele.
TABELA_DESENHO = {
    ("hibrida", "mensal"): ("R$ 249,90", 249.90, "", "zlhs77tw7whqnxde", ""),
    ("hibrida", "trimestral"): ("R$ 237,40", 712.20, "R$ 37,50", "nd6r76zkofifc7k4", "-5%"),
    ("hibrida", "semestral"): ("R$ 224,90", 1349.40, "R$ 150,00", "w2379rmtopxi1qg0", "-10%"),
    ("hibrida", "anual"): ("R$ 199,90", 2398.80, "R$ 600,00", "1fgg8h5w2w7t1q6s", "-20%"),
    ("corrida", "mensal"): ("R$ 149,00", 149.00, "", "npdch1koiwwqyc7m", ""),
    ("corrida", "trimestral"): ("R$ 134,10", 402.30, "R$ 44,70", "zeitnia2wnou382b", "-10%"),
    ("corrida", "semestral"): ("R$ 126,65", 759.90, "R$ 134,10", "ig6cni9hf8cykxud", "-15%"),
    ("corrida", "anual"): ("R$ 119,90", 1438.80, "R$ 360,00", "hxb47cb0mw12q80t", "-20%"),
    ("musculacao", "mensal"): ("R$ 179,90", 179.90, "", "d92iq9aukz8x7mox", ""),
    ("musculacao", "trimestral"): ("R$ 170,90", 512.70, "R$ 27,00", "obl7x933jc8axdlb", "-5%"),
    ("musculacao", "semestral"): ("R$ 161,90", 971.40, "R$ 108,00", "9ya373ec0zuw87gd", "-10%"),
    ("musculacao", "anual"): ("R$ 143,90", 1726.80, "R$ 432,00", "6exp1az8sjntx42e", "-20%"),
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
        r'\s*asaas: "([^"]+)",\s*selo: "([^"]*)" \}')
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
            m.group(2), float(m.group(4)), economia, m.group(5),
            m.group(6))
    # F-5: o anual da corrida mora no bloco isolado de decisão, fora da
    # tabela — ele entra no mapa com a mesma régua dos demais.
    m = re.search(
        r'const CORRIDA_ANUAL_DECISAO_PENDENTE = \{\s*preco: "([^"]+)",'
        r'\s*detalhe: "[^"]*",\s*economia: "([^"]*)",\s*total: ([0-9.]+),'
        r'\s*asaas: "([^"]+)",\s*selo: "([^"]*)" \}', html)
    if m:
        economia = (re.search(r"(R\$ [0-9.,]+)", m.group(2)).group(1)
                    if m.group(2) else "")
        achados[("corrida", "anual")] = (
            m.group(1), float(m.group(3)), economia, m.group(4),
            m.group(5))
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


# --- 6) F-5: corrida alinhada, códigos reais e anual isolado ---------

def test_f5_corrida_alinhada_a_tabela_confirmada():
    achados = _tabela_da_pagina()
    # tabela confirmada por Raul em 22/12/2026 (valores e totais)
    assert achados[("corrida", "mensal")][:2] == ("R$ 149,00", 149.00)
    assert achados[("corrida", "trimestral")][:2] == ("R$ 134,10", 402.30)
    assert achados[("corrida", "semestral")][:2] == ("R$ 126,65", 759.90)
    # os selos da corrida são os descontos reais da tabela (10% e 15%)
    assert achados[("corrida", "trimestral")][4] == "-10%"
    assert achados[("corrida", "semestral")][4] == "-15%"
    # híbrida e musculação intocadas: sem fonte nova, sem preço inventado
    assert achados[("hibrida", "trimestral")][4] == "-5%"
    assert achados[("hibrida", "semestral")][4] == "-10%"
    assert achados[("musculacao", "semestral")][4] == "-10%"
    assert achados[("musculacao", "anual")][4] == "-20%"


def test_f5_codigos_reais_do_asaas_sem_placeholder():
    """Trava anti-link-falso do lote de publicação do F-5 (28/12/2026):
    os três planos confirmados da corrida apontam pros códigos reais
    do Asaas — os links de sempre, corrigidos no lugar via API
    (149,00/402,30/759,90, Pix habilitado) e conferidos por leitura
    da API no dia da publicação. Nenhum placeholder pode voltar."""
    achados = _tabela_da_pagina()
    esperado = {
        "mensal": "npdch1koiwwqyc7m",
        "trimestral": "zeitnia2wnou382b",
        "semestral": "ig6cni9hf8cykxud",
    }
    for ciclo, codigo in esperado.items():
        assert achados[("corrida", ciclo)][3] == codigo
    for (modalidade, ciclo), linha in achados.items():
        assert not linha[3].startswith("PENDENTE_F5_"), (modalidade, ciclo)


def test_f5_anual_da_corrida_isolado_no_ponto_de_decisao():
    html = _vertente()
    assert "const CORRIDA_ANUAL_DECISAO_PENDENTE" in html
    assert "anual:      CORRIDA_ANUAL_DECISAO_PENDENTE" in html
    # até a decisão, o bloco guarda os valores de hoje (escada antiga)
    achados = _tabela_da_pagina()
    assert achados[("corrida", "anual")][:2] == ("R$ 119,90", 1438.80)
    assert achados[("corrida", "anual")][3] == "hxb47cb0mw12q80t"
