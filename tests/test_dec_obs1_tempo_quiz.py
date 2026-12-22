"""DEC-OBS1 (micro-lote, aprovado pelo Raul em 2026-12-21): NENHUMA
superficie servida pode alegar uma duracao para responder o quiz.

O fato: as paginas prometiam "cerca de 1 minuto" (PT) / "about 1
minute" / "under 1 min" (EN) em 9 ocorrencias (venda.html x3, en.html
x3, quiz-en.html x3). A estimativa modelada sobre os textos reais das
9 perguntas deu mediana de ~2 minutos e piso teorico de 80 segundos —
a alegacao era implausivel, nao apenas nao medida. Decisao (a) dele:
remover agora; a frase de tempo so volta quando existir a mediana
MEDIDA EM CAMPO (o evento quiz_concluido + timestamps, publicados em
2026-12-21, destravam essa medicao), arredondada para cima, em
micro-lote proprio.

Esta trava guarda a remocao: se qualquer alegacao de duracao do quiz
voltar a uma superficie servida, a suite quebra aqui. Alegacoes de
tempo de OUTRAS coisas (janela de correcao de 30 minutos, formato de
pace, tempo de treino) nao sao deste lote e nao sao padrao aqui.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Frases exatas encontradas na auditoria (PT x EN).
_FRASES_PROIBIDAS = (
    "cerca de 1 minuto",
    "menos de 1 min",
    "about 1 minute",
    "under 1 min",
)

# Guarda generica: hedge + numero + unidade de minuto, o formato de
# qualquer alegacao de duracao ("leva cerca de 2 minutos", "under 3
# min"...). Aplicada so as tres superficies do quiz, onde nenhuma
# ocorrencia legitima usa esse formato.
_RE_DURACAO = re.compile(
    r"(cerca de|about|under|menos de|less than)\s+\d+\s*(min|minute|minuto)",
    re.IGNORECASE,
)

_SUPERFICIES_QUIZ = ("venda.html", "en.html", "quiz-en.html")


def _htmls_servidos():
    return sorted(ROOT.glob("*.html"))


def test_nenhuma_superficie_contem_frase_de_tempo_do_quiz():
    for caminho in _htmls_servidos():
        texto = caminho.read_text(encoding="utf-8")
        for frase in _FRASES_PROIBIDAS:
            assert frase not in texto, (
                f"{caminho.name} voltou a alegar duracao do quiz: {frase!r} "
                "(DEC-OBS1 — frase de tempo so volta com mediana medida "
                "em campo, em micro-lote proprio)"
            )


def test_superficies_do_quiz_sem_duracao_generica():
    for nome in _SUPERFICIES_QUIZ:
        texto = (ROOT / nome).read_text(encoding="utf-8")
        achado = _RE_DURACAO.search(texto)
        assert achado is None, (
            f"{nome} contem alegacao de duracao no formato generico: "
            f"{achado.group(0)!r} (DEC-OBS1)"
        )


def test_quiz_continua_presente_nas_superficies():
    # Sanidade: a trava acima nao pode "passar" porque o quiz sumiu.
    venda = (ROOT / "venda.html").read_text(encoding="utf-8")
    en = (ROOT / "en.html").read_text(encoding="utf-8")
    quiz_en = (ROOT / "quiz-en.html").read_text(encoding="utf-8")
    assert "Pergunta 1 de 9" in venda
    assert "Question 1 of 9" in en
    assert "Question 1 of 9" in quiz_en
    # A instrumentacao publicada (Item 1) segue de pe nas tres.
    for texto in (venda, en, quiz_en):
        assert "quiz_concluido" in texto
