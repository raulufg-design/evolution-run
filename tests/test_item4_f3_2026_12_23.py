"""Item 4 do Pacote de Marketing v2 — F3: formulário mínimo de contato
+ DEC-OBS2 por (a). Desenho: bancada de marketing, `lote-04-formulario-f3.md`
(textos palavra por palavra) e `lote-05-previa-tela.md` (mapeamento na tela
real). Deliberação do Raul: 2026-12-21 (item 4 APROVADO; DEC-OBS2 por (a)
junto do item 4). Prévia de implementação: 2026-12-23.

O que estas travas guardam:
- O bloco de contato da tela de resultado (blocoLeadQE, venda.html) é o F3:
  título "Não vai levar o ciclo agora?" (a DEC-OBS2(a) aposenta o título
  "Quer que eu te mande os próximos passos?", que prometia mandar um objeto
  que o sistema não manda), seletor de canal em 2 chips, UM campo só
  (e-mail OU WhatsApp), nome fora, microcopy fiel, botão/sucesso/erro do
  desenho.
- O servidor já aceitava 1 canal sem nome — a tela passa a pedir só isso
  (POST /leads: e-mail só, WhatsApp só, sem nome → 200; sem consentimento
  ou sem canal → 422).
- B3 (item 2, publicado) NÃO muda: o Lead da Meta continua nascendo na
  captura confirmada, dentro do bloco, depois do fetch, uma vez só.
- DESVIO Nº 1 (declarado no relatório da prévia): a frase curta de
  consentimento desenhada no F3 ("Pode me chamar sobre a minha amostra e
  a Planilha Personalizada.") NÃO foi aplicada. Ela foi desenhada em
  19/12 sob a premissa (corrigida pelo veredito D3, 22/12) de que nada
  era enviado; hoje o consentimento visível é a redação aprovada do
  LEAD-1 (trava permanente do micro-lote de consentimento, commit
  e0c61ef), que nomeia o envio único da amostra por e-mail — uso real e
  ativo que a frase curta deixaria de declarar, violando a própria
  condição do desenho ("sem acrescentar nem retirar uso"). A caixinha
  segue, palavra por palavra, main.LEAD1_CONSENTIMENTO_TEXTO — que já
  carrega o direito de exclusão dos dados. Trocar pela frase curta é
  decisão do Raul sobre esta prévia, não deste lote.
- EN intocado: o bloco de contato EN é do item 5-B do pacote (o EN nem
  bloco tem); nada de F3 vaza para en.html/quiz-en.html neste item.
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


@pytest.fixture(scope="module")
def venda():
    return _ler("venda.html")


@pytest.fixture(scope="module")
def bloco(venda):
    return _funcao(venda, "blocoLeadQE")


# ------------------------------------------------------------------
# Título e subtítulo (DEC-OBS2 (a) + oferta do desenho)
# ------------------------------------------------------------------

def test_titulo_f3_no_bloco(venda, bloco):
    assert "Não vai levar o ciclo agora?" in bloco
    # DEC-OBS2 (a): o título que prometia "mandar os próximos passos" sai.
    assert "Quer que eu te mande" not in venda


def test_subtitulo_f3(bloco):
    # O "um" vai em negrito no desenho — a asserção cobre a frase com a
    # marcação, palavra por palavra.
    assert ("Deixe <strong>um</strong> contato e eu te chamo para falar "
            "dos próximos passos do seu ciclo.") in bloco
    assert ("Sua Semana 1 já está aí em cima — ela é sua, com ou sem "
            "contato.") in bloco
    # O subtítulo genérico de hoje sai junto.
    assert "receber orientação sobre o seu ciclo" not in bloco


# ------------------------------------------------------------------
# Estrutura: 2 chips, 1 campo, nome fora
# ------------------------------------------------------------------

def test_chips_de_canal(bloco):
    assert "E-mail" in bloco and "WhatsApp" in bloco
    # Os dois canais configuram o campo único (rótulo/placeholder/teclado).
    assert "Seu e-mail" in bloco and "voce@email.com" in bloco
    assert "Seu WhatsApp (com DDD)" in bloco
    assert "(62) 9 9999-9999" in bloco
    assert "inputMode" in bloco  # teclado muda com o canal (propriedade JS)


def test_um_campo_so(bloco):
    # No FONTE do bloco: 1 input de contato + 1 checkbox de consentimento.
    assert bloco.count("createElement('input')") == 2
    assert bloco.count("createElement('button')") >= 2  # chips + enviar


def test_nome_fora_do_formulario(bloco):
    assert "Seu nome" not in bloco
    assert "campos" not in bloco  # some o mapa de 3 campos de hoje
    assert "nome: ''" in bloco    # o POST vai sem nome, como o servidor aceita


def test_microcopy_f3(bloco):
    assert "Só para falar dos próximos passos do seu ciclo. Sem spam." in bloco


# ------------------------------------------------------------------
# Consentimento: DESVIO Nº 1 — segue a redação aprovada do LEAD-1
# ------------------------------------------------------------------

def test_consentimento_visivel_e_a_redacao_aprovada(bloco):
    trechos = re.findall(r"txt\.textContent = '([^']+)'", bloco)
    frases = [t for t in trechos if t.startswith("Autorizo")]
    assert len(frases) == 1
    assert frases[0] == main.LEAD1_CONSENTIMENTO_TEXTO
    # O direito de exclusão segue declarado na própria caixinha.
    assert "exclusão dos meus dados" in frases[0]


def test_frase_curta_do_desenho_nao_aplicada(bloco):
    # Guarda do desvio nº 1: enquanto o Raul não decidir o contrário
    # sobre esta prévia, a frase curta desenhada no F3 (que deixaria de
    # declarar o envio único da amostra) não entra como caixinha.
    assert "Pode me chamar sobre a minha amostra" not in bloco


# ------------------------------------------------------------------
# Botão, sucesso e erro do desenho
# ------------------------------------------------------------------

def test_botao_sucesso_erro_f3(venda, bloco):
    assert "Receber os próximos passos" in bloco
    assert "Salvar meu contato" not in venda
    assert ("Contato salvo ✓ Vou te chamar para falar dos próximos "
            "passos do seu ciclo.") in bloco
    assert ("Não consegui salvar agora. Tenta de novo — sua Semana 1 "
            "continua aqui em cima.") in bloco
    # A confirmação genérica de hoje sai junto.
    assert "Contato salvo. Obrigado!" not in bloco


# ------------------------------------------------------------------
# B3 preservado e posição do bloco preservada
# ------------------------------------------------------------------

def test_b3_lead_na_captura_confirmada(venda, bloco):
    assert venda.count("pixelQE('Lead'") == 1
    assert bloco.index("fetch('/leads'") < bloco.index("pixelQE('Lead'")
    assert "leadDisparadoQE" in bloco


def test_bloco_continua_apendado_no_resultado(venda):
    resultado = _funcao(venda, "montarResultadoQE")
    assert "elResultado.appendChild(blocoLeadQE(d))" in resultado


# ------------------------------------------------------------------
# Servidor: 1 canal, sem nome (o fato que sustenta o F3)
# ------------------------------------------------------------------

@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def _payload(**kw):
    base = {
        "funil_id": "f3-item4", "origem": "quiz_embutido",
        "respostas": {}, "utms": {}, "consentimento": True,
    }
    base.update(kw)
    return base


def test_leads_so_email_sem_nome(client):
    r = client.post("/leads", json=_payload(email="lead.f3@teste.com"))
    assert r.status_code == 200


def test_leads_so_whatsapp_sem_nome(client):
    r = client.post("/leads", json=_payload(whatsapp="62999998888"))
    assert r.status_code == 200


def test_leads_sem_consentimento_422(client):
    r = client.post("/leads", json=_payload(
        email="lead.f3@teste.com", consentimento=False))
    assert r.status_code == 422


def test_leads_sem_canal_422(client):
    r = client.post("/leads", json=_payload())
    assert r.status_code == 422


def test_leads_canal_invalido_422(client):
    assert client.post(
        "/leads", json=_payload(email="nao-e-email")).status_code == 422
    assert client.post(
        "/leads", json=_payload(whatsapp="123")).status_code == 422


# ------------------------------------------------------------------
# Página servida e EN intocado
# ------------------------------------------------------------------

def test_venda_servida_com_f3(client):
    pagina = client.get("/venda").text
    assert "Não vai levar o ciclo agora?" in pagina
    assert "Receber os próximos passos" in pagina


def test_en_sem_bloco_neste_item():
    # Item 5-B (23/12/2026) é ESTE bloco chegando ao EN, como o
    # relatório do Item 4 anunciava ("os textos EN entram com o
    # item 5"): a trava cumpriu o papel dela no Item 4 — nada do
    # F3 vazou para o EN antes da hora — e agora verifica o
    # contrário com o mesmo espírito: o en.html tem o bloco EN do
    # desenho (origem venda_en, textos da fonte) e NENHUM texto PT
    # do F3 vazou para as superfícies EN; o quiz-en.html (legado
    # sem rota desde o C7) segue sem bloco, intocado.
    html = _ler("en.html")
    assert "Não vai levar o ciclo agora" not in html
    assert "Not taking the full cycle right now?" in html
    assert "/leads" in html  # o bloco EN do item 5-B
    html_quiz = _ler("quiz-en.html")
    assert "Não vai levar o ciclo agora" not in html_quiz
    assert "/leads" not in html_quiz
