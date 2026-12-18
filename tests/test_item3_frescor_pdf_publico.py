"""Item 3 — trava de frescor do PDF público de exemplo (18/12/2026).

O exemplo servido em /exemplo, /exemplo.pdf e /amostra-planilha.pdf
é um arquivo estático (amostra-planilha.pdf.b64) e envelheceu em
silêncio atrás do produto: gerado em 16/12, ficou sem o editorial
9,4 (rodapé de paginação, cartões íntegros) e sem os motores
1.2–1.4, porque o único teste conferia marcadores de texto.

Esta trava regenera o caso canônico (gerar_exemplo_publico.py, data
de referência congelada) pelo gerador ATUAL e compara o conteúdo
semântico — texto normalizado e paginação — com o arquivo
versionado. O binário não entra na comparação (data de criação/IDs
o tornam não-determinístico) e mudança que não afeta o PDF não
gera falso positivo. Quando motor, cérebro, textos ou editorial
mudarem o que o comprador recebe, a trava falha nomeando a
correção: rodar `python gerar_exemplo_publico.py` e commitar os
arquivos regenerados junto com a mudança.
"""
import base64
import os
import shutil

import pytest
from fastapi.testclient import TestClient

import gerar_exemplo_publico as exemplo
import main

pytestmark = pytest.mark.skipif(
    not shutil.which("pdftotext"),
    reason="pdftotext (poppler) é necessário para inspecionar o PDF")

_RAIZ = os.path.dirname(os.path.abspath(main.__file__))
_CORRECAO = ("PDF público de exemplo desatualizado em relação ao "
             "gerador atual. Correção: rodar "
             "`python gerar_exemplo_publico.py` e commitar "
             "amostra-planilha.pdf.b64 + miniatura-pdf.jpg.b64 "
             "regenerados junto com esta mudança.")


def _estatico(nome):
    with open(os.path.join(_RAIZ, nome + ".b64"), "rb") as fh:
        return base64.b64decode(fh.read())


def test_caso_canonico_e_o_mesmo_que_o_publico_via():
    """O caso representado não pode derivar em silêncio: é a
    maratona de 16 semanas que a vitrine sempre mostrou, com os
    volumes do PDF original de 16/12/2026."""
    ficha = exemplo.ficha_exemplo()
    assert (ficha.nome, ficha.distancia, ficha.data_prova) == (
        "Atleta Exemplo", "42 km", "2027-04-04")
    with exemplo.data_congelada():
        plano = main._montar_dados_plano(ficha, ficha.codigo_acesso)
    assert plano["semanas_totais"] == 16
    assert [s["volume"] for s in plano["dados_pdf"]] == [
        45, 47, 50, 45, 51, 53, 56, 50, 56, 60, 63, 57, 52, 44, 33, 10]


def test_pdf_publico_fresco_em_relacao_ao_gerador():
    estatico = _estatico("amostra-planilha.pdf")
    regenerado = exemplo.gerar_pdf_exemplo_bytes()
    texto_estatico = exemplo.texto_normalizado(estatico)
    texto_regenerado = exemplo.texto_normalizado(regenerado)
    assert texto_estatico == texto_regenerado, _CORRECAO
    # Marcadores editoriais do padrão atual, visíveis no público:
    # rodapé de paginação em toda página menos a capa, avisos
    # finais e resumo do ciclo.
    paginas = texto_estatico.split("\n<pagina>\n")
    assert len(paginas) >= 10
    assert "Página 2 de" not in paginas[0]
    for i, pagina in enumerate(paginas[1:], start=2):
        assert f"Página {i} de {len(paginas)}" in pagina, _CORRECAO
    assert "AVISOS FINAIS" in texto_estatico
    assert "RESUMO DO CICLO" in texto_estatico


def test_miniatura_nasceu_do_pdf_publico_atual():
    pdf = _estatico("amostra-planilha.pdf")
    miniatura = _estatico("miniatura-pdf.jpg")
    assert miniatura[:2] == b"\xff\xd8"  # JPEG
    comentario = exemplo.ler_comentario_jpeg(miniatura)
    assert comentario == (
        "exemplo-pdf-texto-sha256:" + exemplo.hash_texto_pdf(pdf)
    ), _CORRECAO


@pytest.mark.parametrize("rota,nome", [
    ("/exemplo.pdf", "amostra-planilha.pdf"),
    ("/amostra-planilha.pdf", "amostra-planilha.pdf"),
    ("/miniatura-pdf.jpg", "miniatura-pdf.jpg"),
])
def test_rota_nao_serve_arquivo_velho_sombreando_o_b64(rota, nome):
    """Um binário velho já materializado em disco não pode vencer o
    .b64 versionado (era assim que a árvore local servia um exemplo
    de 10 km enquanto o repo guardava o de 42 km)."""
    caminho = os.path.join(_RAIZ, nome)
    original = None
    if os.path.exists(caminho):
        with open(caminho, "rb") as fh:
            original = fh.read()
    try:
        with open(caminho, "wb") as fh:
            fh.write(b"arquivo-velho-sombreando")
        resposta = TestClient(main.app).get(rota)
        assert resposta.status_code == 200
        assert resposta.content == _estatico(nome)
    finally:
        if original is None:
            if os.path.exists(caminho):
                os.remove(caminho)
        else:
            with open(caminho, "wb") as fh:
                fh.write(original)
