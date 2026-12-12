"""Regressão da verificação noturna de 11/12/2026.

1. Garantia de 15 dias visível junto ao CTA pré-checkout (quiz
   completo e amostra da /venda), já que a tela de pagamento da
   Hotmart não exibe a garantia.
2. Quiz completo: "Baixar meu tempo" + prazo nunca cai no perfil
   "Sem prova em vista"; prazo de 2-3/4-5 meses gera frase própria.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
QUIZ = (RAIZ / "quiz.html").read_text(encoding="utf-8")
VENDA = (RAIZ / "venda.html").read_text(encoding="utf-8")
MAIN = (RAIZ / "main.py").read_text(encoding="utf-8")


def test_garantia_visivel_no_cta_pre_checkout():
    assert "Garantia incondicional de 15 dias pela Hotmart" in QUIZ
    assert "Garantia incondicional de 15 dias pela Hotmart" in VENDA


def test_baixar_tempo_e_performance_nao_sem_prova():
    # Roteamento: objetivo "baixar meu tempo" (p1=b) vai para D.
    assert "if (r.p1 === 'b') return 'D';" in QUIZ
    # Texto "Sem prova em vista" só quando a pessoa disse isso
    # (p1=e) ou declarou não ter prazo (p7=d).
    assert "(r.p1 === 'e' || r.p7 === 'd')" in QUIZ


def test_prazo_gera_frase_propria():
    assert "prazo de <strong>2 a 3 meses</strong>" in QUIZ
    assert "prazo de <strong>4 a 5 meses</strong>" in QUIZ


def test_quiz_curto_nao_pressupoe_sem_prova():
    assert "Sem prova em vista" not in MAIN
