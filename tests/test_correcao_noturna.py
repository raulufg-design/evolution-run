"""Regressão da verificação noturna de 11/12/2026 + quiz único.

O quiz.html antigo foi removido (auditoria 13/12: arquivo morto em
produção lido por testes gerava falsa confiança); /quiz redireciona
para o quiz embutido da /venda, que é onde a garantia precisa estar.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VENDA = (RAIZ / "venda.html").read_text(encoding="utf-8")
MAIN = (RAIZ / "main.py").read_text(encoding="utf-8")


def test_garantia_visivel_no_cta_pre_checkout():
    assert "Garantia incondicional de 15 dias pela Hotmart" in VENDA


def test_quiz_antigo_removido_e_rota_redireciona():
    assert not (RAIZ / "quiz.html").exists()
    assert 'destino += "#quiz-embutido"' in MAIN


def test_quiz_curto_nao_pressupoe_sem_prova():
    assert "Sem prova em vista" not in MAIN
