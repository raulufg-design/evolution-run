"""Item 3 do pacote v2 (bancada de marketing): hero V6 v2.1 na pagina
de venda PT (/venda) — copy aprovada pelo Raul em 2026-12-21, apos
duas rodadas de confronto na bancada (9/10 no papel). Textos finais:
lote-05-previa-tela.md da bancada de marketing.

Esta trava guarda, palavra por palavra, o que foi aprovado:
- H1-pergunta "Qual prova voce quer correr?" (o H1 antigo e a
  reescrita por ?dist= saem — a previa recomenda nao trocar a
  pergunta por afirmacao no meio do fluxo);
- sub nomeando os temas das 9 perguntas, SEM alegacao de tempo
  (a DEC-OBS1 esta incorporada na candidata);
- faixa de confiança so com fato verificavel (metodo · CREF ·
  garantia), no lugar dos 3 selos;
- linha discreta de preco sob a faixa, SUBSTITUINDO o link direto
  sob o cartao do quiz (nunca os dois — duplicidade de saida);
- entrada do quiz (EP-3): abertura da pergunta 2 com progresso
  real ("faltam 8 respostas rapidas").

O par EN do hero NAO esta neste lote: ele e do Item 5 do pacote,
que herda as decisoes do PT (fronteira declarada na previa).
"""
import re
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parents[1]

_H1_NOVO = "Qual prova você quer correr?"
_H1_ANTIGO = "Veja sua semana 1 de treino"
_SUB_NOVO = (
    # Pacote da Virada, Item 3 (prévia 23/12/2026): a segunda metade
    # do sub foi reescrita para a roupagem do Desafio Semana 1 — a
    # primeira metade (os temas das 9 perguntas) e a regra da
    # DEC-OBS1 (nenhuma alegação de tempo) seguem intactas.
    "<strong>9 perguntas rápidas</strong> sobre sua prova, seu nível, "
    "seus dias de treino e seu ritmo — e você entra no "
    "<strong>Desafio Semana 1</strong>: a primeira semana do seu "
    "ciclo, montada para você, para treinar de verdade."
)
_FAIXA = (
    "Método baseado em literatura científica · Prof. de Educação "
    "Física CREF 12582-G/GO · Plano completo com 15 dias de garantia"
)
_LINHA_PRECO = "Prefere ir direto ao plano completo?"
_PRECO = "R$ 97 ou 12× R$ 10,03"
_LINK_ANTIGO = (
    "Comprar direto — R$ 97 no Pix ou 12x de R$ 10,03 (total R$ 120,36)"
)
_ENTRADA_QUIZ = "Sua prova já está marcada"
_ENTRADA_QUIZ_DESTAQUE = "faltam 8 respostas rápidas"


def _venda():
    return (ROOT / "venda.html").read_text(encoding="utf-8")


def test_h1_pergunta_aprovado_e_sem_reescrita_por_dist():
    html = _venda()
    assert f'id="hero-titulo"' in html
    assert _H1_NOVO in html
    assert _H1_ANTIGO not in html
    # A reescrita do H1 via ?dist= saiu junto (previa, nota 1).
    assert "hero-titulo').innerHTML" not in html
    assert "Headline por distância" not in html


def test_sub_nomeia_temas_sem_tempo():
    html = _venda()
    assert _SUB_NOVO in html
    # A DEC-OBS1 incorporada: nada de alegacao de tempo no hero.
    assert "cerca de 1 minuto" not in html


def test_faixa_de_confianca_no_lugar_dos_selos():
    html = _venda()
    assert html.count(_FAIXA) == 1
    # Os 3 selos antigos sairam (o preco migrou para a linha discreta).
    assert "R$ 97 no Pix ou 12x de R$ 10,03</span>" not in html
    assert ">Garantia de 15 dias</span>" not in html


def test_linha_de_preco_substitui_link_direto_do_hero():
    html = _venda()
    assert html.count(_LINHA_PRECO) == 1
    assert _PRECO in html
    assert "ver o que ele inclui" in html
    # O link direto antigo sob o cartao saiu — nunca os dois.
    assert _LINK_ANTIGO not in html
    # Posicao aprovada: faixa < linha de preco < cartao do quiz.
    i_faixa = html.index(_FAIXA)
    i_linha = html.index(_LINHA_PRECO)
    i_cartao = html.index('id="inicio-quiz"')
    assert i_faixa < i_linha < i_cartao
    # O destino segue sendo o checkout oficial com as UTMs da venda:
    # a ancora que envolve a linha de preco aponta para o checkout.
    i_anchor = html.rindex("<a ", 0, i_linha)
    trecho = html[i_anchor:i_cartao]
    assert "https://pay.hotmart.com/K108837364X?checkoutMode=10" in trecho
    assert "utm_campaign=compra_direta" in trecho


def test_entrada_do_quiz_ep3_na_pergunta_2():
    html = _venda()
    assert _ENTRADA_QUIZ in html
    assert _ENTRADA_QUIZ_DESTAQUE in html
    # Amarrada a abertura da pergunta 2 (indice 1), nao a um texto solto.
    assert re.search(
        r"i === 1[\s\S]{0,400}faltam 8 respostas rápidas", html
    ), "EP-3 precisa nascer na abertura da pergunta 2"


def test_venda_servida_traz_hero_v6():
    client = TestClient(main.app)
    pagina = client.get("/venda").text
    for trecho in (_H1_NOVO, _FAIXA, _LINHA_PRECO, _PRECO):
        assert trecho in pagina
    assert _H1_ANTIGO not in pagina
    assert _LINK_ANTIGO not in pagina
