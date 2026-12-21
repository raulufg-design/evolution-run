"""Bonus EN no proprio dominio (opcao B, 17/12): lang=en serve o
manual gerado do fonte do repo atras do token assinado, sem
hospedagem externa nem EBOOK_URL_EN. PT segue redirecionando para
EBOOK_URL como antes."""
import entrega_email
import main
from fastapi.testclient import TestClient

client = TestClient(main.app, raise_server_exceptions=False)


def _preparar(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "segredo-de-teste")
    # Bloco 4 (A-SEG1 v3): assinar link de e-book exige o segredo
    # próprio EBOOK_LINK_SECRET — o fallback para o ADMIN_TOKEN
    # foi removido de propósito (a família de segredos fecha).
    # A verificação de tokens legados segue coberta na bateria do
    # Bloco 4 (test_bloco4_bastidor.py).
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-de-teste")
    monkeypatch.delenv("EBOOK_URL_EN", raising=False)
    monkeypatch.delenv("EN_ENABLED", raising=False)


def test_link_assinado_en_sem_url_externa(monkeypatch):
    _preparar(monkeypatch)
    link = main._link_ebook_assinado("en")
    assert link.startswith("https://raulromao.com.br/bonus/ebook?t=")
    assert link.endswith("&lang=en")


def test_bonus_en_token_valido_serve_pdf_do_dominio(monkeypatch):
    _preparar(monkeypatch)
    token = entrega_email.token_ebook()
    r = client.get(f"/bonus/ebook?t={token}&lang=en",
                   follow_redirects=False)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert "The_Runners_Guide_RaulRomao.pdf" in \
        r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF")
    assert len(r.content) > 3000


def test_bonus_en_token_invalido_410_em_ingles(monkeypatch):
    _preparar(monkeypatch)
    r = client.get("/bonus/ebook?t=1.adulterado&lang=en",
                   follow_redirects=False)
    assert r.status_code == 410
    assert "expired or is not valid" in r.text


def test_bonus_en_sem_token_410(monkeypatch):
    _preparar(monkeypatch)
    r = client.get("/bonus/ebook?lang=en", follow_redirects=False)
    assert r.status_code == 410


def test_bonus_pt_segue_redirecionando(monkeypatch):
    _preparar(monkeypatch)
    monkeypatch.setenv(
        "EBOOK_URL", "https://exemplo.invalid/guia-corredor.pdf")
    token = entrega_email.token_ebook()
    r = client.get(f"/bonus/ebook?t={token}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == \
        "https://exemplo.invalid/guia-corredor.pdf"
