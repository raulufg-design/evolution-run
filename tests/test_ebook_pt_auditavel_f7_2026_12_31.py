"""F7 (Auditoria Técnica 31/12/2026): e-book PT auditável sem mudar
a entrega. O canônico PT passa a ser versionado no repo (como o EN)
e a checagem de conteúdo compara o servido atrás da EBOOK_URL com
ele (sha256 + páginas). A rota pública PT segue EXATAMENTE como
estava: link assinado de 30 dias -> /bonus/ebook -> 302 para a
EBOOK_URL (provado aqui de novo, sem rede)."""
import hashlib
import os

import entrega_email
import main
from fastapi.testclient import TestClient

client = TestClient(main.app, raise_server_exceptions=False)
URL_TESTE = "https://exemplo.invalid/guia-corredor.pdf"


def test_canonico_pt_versionado_integro():
    dados = entrega_email.conteudo_ebook_pt_canonico()
    assert dados is not None
    assert dados.startswith(b"%PDF")
    assert hashlib.sha256(dados).hexdigest() == \
        entrega_email.EBOOK_PT_SHA256_ESPERADO
    assert entrega_email._paginas_pdf(dados) == \
        entrega_email.EBOOK_PT_PAGINAS_ESPERADAS == 34
    # Canônico vigente desde 31/12/2026: a edição servida ao comprador
    # atrás da EBOOK_URL, promovida com a palavra do Raul (a estreia da
    # forma B versionou o candidato de 16/12, 641.888 bytes, que a
    # primeira checagem real provou ser uma edição mais antiga).
    # Passada de credibilidade de 01/01/2027: 34 págs, 643.511 bytes
    # (C-01 a C-04 + sumário com páginas/links e fim da página órfã).
    # Publicação final do lote 2 (01/01/2027): 34 págs, 652.276 bytes
    # (reflow + pacote de melhorias; ver entrega_email).
    # Rodada do esqueleto (01/01/2027): 34 págs, 587694 bytes
    # (Archivo+Inter, capa B, tabelas híbridas; ver entrega_email).
    assert len(dados) == 587694


def test_paginas_pdf_confere_com_o_en_do_repo():
    # Controle do contador: o manual EN do repo tem 33 páginas
    # (34 na auditoria F7; a passada de credibilidade de 01/01/2027
    # matou a página órfã do capítulo 9A) — o contador não é palpite.
    caminho = os.path.join(os.path.dirname(main.__file__),
                           "runners-guide-en-parity.pdf")
    if not os.path.isfile(caminho):
        caminho += ".b64"
        import base64
        dados = base64.b64decode(open(caminho).read())
    else:
        dados = open(caminho, "rb").read()
    assert entrega_email._paginas_pdf(dados) == 33


def test_checagem_ok_quando_servido_e_o_canonico(monkeypatch):
    monkeypatch.setenv("EBOOK_URL", URL_TESTE)
    canonico = entrega_email.conteudo_ebook_pt_canonico()
    ok, motivo, d = entrega_email.verificar_conteudo_ebook_pt(
        buscar_conteudo=lambda u: canonico)
    assert ok, motivo
    assert d["servido_sha256"] == d["esperado_sha256"]
    assert d["servido_paginas"] == 34


def test_checagem_falha_com_conteudo_divergente(monkeypatch):
    monkeypatch.setenv("EBOOK_URL", URL_TESTE)
    # Mesmo invólucro de PDF, conteúdo diverso do canônico:
    # a checagem de alcance (HEAD) passaria; a de conteúdo, não.
    outro = entrega_email.conteudo_ebook_pt_canonico() + b"\n% troca"
    ok, motivo, d = entrega_email.verificar_conteudo_ebook_pt(
        buscar_conteudo=lambda u: outro)
    assert not ok
    assert "diverge" in motivo
    assert URL_TESTE not in motivo  # a URL nunca vaza em log/alerta


def test_checagem_falha_sem_url_e_sem_alcance(monkeypatch):
    monkeypatch.delenv("EBOOK_URL", raising=False)
    ok, motivo, _ = entrega_email.verificar_conteudo_ebook_pt(
        buscar_conteudo=lambda u: b"%PDF")
    assert not ok and "nao configurada" in motivo

    def _boom(u):
        raise ConnectionError("teste")
    monkeypatch.setenv("EBOOK_URL", URL_TESTE)
    ok, motivo, _ = entrega_email.verificar_conteudo_ebook_pt(
        buscar_conteudo=_boom)
    assert not ok and "falha ao baixar" in motivo


def test_checagem_falha_se_canonico_ausente(tmp_path, monkeypatch):
    monkeypatch.setenv("EBOOK_URL", URL_TESTE)
    ok, motivo, _ = entrega_email.verificar_conteudo_ebook_pt(
        buscar_conteudo=lambda u: b"%PDF", pasta=str(tmp_path))
    assert not ok and "ausente no repo" in motivo


def test_entrega_pt_inalterada_redirect_302(monkeypatch):
    # A correção NÃO muda a entrega visível: token válido -> 302
    # para a EBOOK_URL; token inválido -> 410, como antes de F7.
    monkeypatch.setenv("ADMIN_TOKEN", "segredo-de-teste")
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-de-teste")
    monkeypatch.setenv("EBOOK_URL", URL_TESTE)
    token = entrega_email.token_ebook()
    assert token is not None
    r = client.get(f"/bonus/ebook?t={token}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == URL_TESTE
    r = client.get("/bonus/ebook?t=1.adulterado",
                   follow_redirects=False)
    assert r.status_code == 410
