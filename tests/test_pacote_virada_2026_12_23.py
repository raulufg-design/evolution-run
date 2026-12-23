"""Pacote da Virada (prévia 23/12/2026) — travas dos 3 itens.

Item 1: o anúncio-demo v5 (o produto se demonstrando) entra na
/venda e na /en logo após o hero, atrás de FACHADA com poster: o
HTML servido NÃO contém <video> nenhum — o vídeo só é pedido no
toque e o poster (143.763 bytes) só quando
o bloco aparece na tela. Medição local (Chromium headless, Moto G
Power + Slow 4G + CPU 4x, cache frio, mediana de 3): embed direto
com preload="metadata" degradou o LCP da /venda de 2.592 ms para
3.764 ms; a fachada manteve 2.144 ms e ZERO bytes de vídeo/poster
no carregamento inicial. Estas travas impedem a regressão para o
embed direto e o estouro de peso dos ativos.
"""
import hashlib
import os

import pytest
from fastapi.testclient import TestClient

import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


# ---------- Item 1: fachada do vídeo ----------

def test_demo_presente_depois_do_hero_pt_en():
    venda = _ler("venda.html")
    assert 'id="demo-produto"' in venda
    assert venda.index("</header>") < venda.index('id="demo-produto"') \
        < venda.index('id="quiz-embutido"')
    en = _ler("en.html")
    assert 'id="demo-produto"' in en
    assert en.index("<h1>") < en.index('id="demo-produto"') \
        < en.index("One path, three steps")


def test_html_servido_nao_contem_video_embutido():
    """A regressão proibida: <video> no HTML inicial (embed direto)
    volta a baixar poster+metadados no carregamento e degrada o LCP."""
    for nome in ("venda.html", "en.html"):
        html = _ler(nome)
        assert "<video" not in html, nome
        assert 'class="virada-fachada"' in html, nome
        assert 'data-video-src="/anuncio-demo-v5.mp4"' in html, nome
        assert 'data-poster="/poster-demo-v5.jpg"' in html, nome


def test_rotas_do_demo_servem_os_ativos(client):
    r = client.head("/anuncio-demo-v5.mp4")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("video/mp4")
    # D1 (Raul, 23/12/2026): quem é servido é o encode web 720p.
    assert int(r.headers["content-length"]) == 4450245
    r = client.get("/anuncio-demo-v5.mp4",
                   headers={"Range": "bytes=0-1023"})
    assert r.status_code == 206 and len(r.content) == 1024
    r = client.head("/poster-demo-v5.jpg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/jpeg")


def test_pesos_dos_ativos_do_demo():
    """Decisão D1 do Raul (23/12/2026): o ativo servido é o encode
    web 720p do v5 com trilha (H.264 CRF 26 + AAC 96k, faststart,
    ~1,19 Mbps) — o master aprovado de 22.367.028 bytes travava em
    rede lenta e segue como arquivo-mestre fora do repo. O pino é
    do ENCODE; o poster tem teto de peso para a fachada continuar
    leve."""
    caminho = os.path.join(_RAIZ, "anuncio-demo-v5-web.mp4")
    with open(caminho, "rb") as fh:
        dados = fh.read()
    assert len(dados) == 4450245
    assert hashlib.sha256(dados).hexdigest() == \
        "5baa261a63901d7d1ba75441e7bdc2bd5e32a14d8e0f7534d62e8a62957ece1d"
    poster = os.path.join(_RAIZ, "poster-demo-v5.jpg")
    assert 0 < os.path.getsize(poster) <= 200_000


# ---------- Item 2: bloco anti-objeção (preço fechado) ----------

_LINHA_PT = "R$ 97 fechado: sem mensalidade, sem taxa escondida, sem custo depois."
_RESPOSTA_PT = ("Não. É R$ 97 fechado: pagamento único no Pix ou 12x de "
                "R$ 10,03 no cartão (total parcelado de R$ 120,36, com "
                "juros do parcelamento) — sem taxa escondida, sem nenhum "
                "custo depois, com garantia incondicional de 15 dias.")
_LINHA_EN = "US$39 flat: no subscription, no hidden fees, no cost later."
_RESPOSTA_EN = ("No. US$39 flat (+ applicable taxes): no subscription, "
                "no hidden fees, no cost later — with an unconditional "
                "15-day money-back guarantee.")


def test_bloco_antiobjecao_na_secao_de_preco_pt_en():
    venda = _ler("venda.html")
    trecho = venda[venda.index('id="preco"'):venda.index("Perguntas rápidas")]
    assert _LINHA_PT in trecho
    assert "Garantia incondicional de 15 dias pela Hotmart" in trecho
    en = _ler("en.html")
    trecho_en = en[en.index("One payment. No subscription."):en.index("Quick questions")]
    assert _LINHA_EN in trecho_en
    assert "unconditional 15-day money-back guarantee through Hotmart" in trecho_en


def test_faq_enriquecido_sem_duplicar_e_jsonld_espelhado():
    """Nenhuma pergunta nova: a resposta existente de mensalidade
    absorve o preço fechado, e o JSON-LD espelha a resposta visível
    (a trava do lote de SEO compara os dois)."""
    venda = _ler("venda.html")
    assert venda.count("Tem mensalidade?") == 2  # visível + JSON-LD
    assert venda.count(_RESPOSTA_PT) == 2
    en = _ler("en.html")
    assert en.count("Is there a subscription?") == 2
    assert en.count(_RESPOSTA_EN) == 2


def test_bloco_antiobjecao_na_casa():
    casa = _ler("vertente.html")
    assert ("R$ 97 fechado</b>: pagamento único, sem mensalidade, sem "
            "taxa escondida, sem custo depois") in casa
    assert "com garantia incondicional de 15 dias" in casa


def test_bloco_nao_cita_concorrente():
    for nome in ("venda.html", "en.html", "vertente.html"):
        html = _ler(nome).lower()
        assert "ion periodization" not in html, nome
        assert "thiago" not in html, nome
        assert "lasevicius" not in html, nome


# ---------- Item 3: Desafio Semana 1 (só identidade e copy) ----------

def test_desafio_nomeia_as_superficies_pt_en():
    venda = _ler("venda.html")
    assert "Desafio Semana 1" in venda  # hero + cartão do quiz + resultado
    assert venda.count("Desafio Semana 1") >= 3
    en = _ler("en.html")
    assert "Week 1 Challenge" in en
    assert en.count("Week 1 Challenge") >= 4  # header, hero, resultado


def test_desafio_declara_que_nao_ha_acompanhamento():
    """A roupagem de desafio NÃO pode prometer o que a Planilha não
    tem: toda superfície do desafio carrega a linha de honestidade
    (sem grupo, sem check-in, sem acompanhamento)."""
    assert "Sem grupo, sem check-in e sem acompanhamento" in _ler("venda.html")
    assert "no group, no check-ins, no coaching" in _ler("en.html")
    # Item 6 (23/12/2026): os corpos do e-mail nascem de UMA fonte de
    # blocos (_blocos_email_amostra) — a contagem da frase no código
    # virou 1 por desenho, e a garantia migrou para o comportamento:
    # a linha de honestidade tem que estar nos DOIS corpos renderizados.
    import main as _main
    amostra = {"perfil_titulo": "Estreante em construção",
               "distancia": "10 km", "semana": {"treinos": []}}
    for corpo in (_main._corpo_email_amostra_lead_texto("Ana", amostra),
                  _main._corpo_email_amostra_lead_html("Ana", amostra)):
        assert "sem grupo, sem check-in e sem acompanhamento" in corpo


def test_email_do_desafio_assunto_e_corpos():
    import main as _main
    assert _main.LEAD1_ASSUNTO == \
        "Seu Desafio Semana 1 chegou — Planilha Personalizada de Corrida"
    amostra = {"perfil_titulo": "Estreante em construção",
               "distancia": "10 km", "semana": {"treinos": []}}
    texto = _main._corpo_email_amostra_lead_texto("Ana", amostra)
    html = _main._corpo_email_amostra_lead_html("Ana", amostra)
    for corpo in (texto, html):
        assert "Desafio Semana 1" in corpo
        assert "sem grupo" in corpo and "sem acompanhamento" in corpo


def test_consentimento_do_lead_intocado():
    """NÃO-MUDANÇA deliberada: o texto do consentimento (a frase que
    a pessoa aceita) continua nomeando 'a minha amostra da semana 1'
    — o Desafio é o nome de vitrine da MESMA entrega, e consentimento
    não se reescreve por copy."""
    assert ("Autorizo Raul Romão Assessoria Esportiva a me enviar, uma "
            "única vez, a minha amostra da semana 1") in _ler("venda.html")
