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
_CORRECAO_EN = ("EN public example PDF missing or stale relative to "
                "the current generator. Fix: run "
                "`python gerar_exemplo_publico.py` and commit the "
                "regenerated sample-plan-en.pdf.b64 + "
                "miniatura-pdf-en.jpg.b64 together with this change.")


def _estatico(nome):
    with open(os.path.join(_RAIZ, nome + ".b64"), "rb") as fh:
        return base64.b64decode(fh.read())


def test_caso_canonico_e_o_mesmo_que_o_publico_via():
    """O caso representado não pode derivar em silêncio: é a
    maratona de 16 semanas que a vitrine sempre mostrou, com os
    volumes do PDF original de 16/12/2026. A data da prova é a da
    troca deliberada do item 5 da nova fila (19/12/2026):
    04/04/2027 → 07/11/2027, só calendário — qualquer outra data
    aqui é deriva não aprovada e esta trava tem que falhar."""
    ficha = exemplo.ficha_exemplo()
    assert (ficha.nome, ficha.distancia, ficha.data_prova) == (
        "Atleta Exemplo", "42 km", "2027-11-07")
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


def _estatico_en(nome):
    """Estático EN com a correção nomeada quando o arquivo falta:
    sem ele a vitrine EN volta a não ter exemplo, e a falha precisa
    dizer como corrigir, não só estourar FileNotFoundError."""
    caminho = os.path.join(_RAIZ, nome + ".b64")
    assert os.path.exists(caminho), _CORRECAO_EN
    with open(caminho, "rb") as fh:
        return base64.b64decode(fh.read())


def test_pdf_publico_en_fresco_em_relacao_ao_gerador():
    """Item 3 da nova fila (18/12/2026): a vitrine EN não tinha
    exemplo público nenhum. O estático EN (sample-plan-en.pdf.b64)
    nasce do MESMO caso canônico pelo caminho real do comprador EN
    e esta trava o compara, regenerado, com o mesmo rigor semântico
    do PT — sem o arquivo, a falha nomeia a correção."""
    estatico = _estatico_en("sample-plan-en.pdf")
    regenerado = exemplo.gerar_pdf_exemplo_en_bytes()
    texto_estatico = exemplo.texto_normalizado(estatico)
    texto_regenerado = exemplo.texto_normalizado(regenerado)
    assert texto_estatico == texto_regenerado, _CORRECAO_EN
    paginas = texto_estatico.split("\n<pagina>\n")
    # Paridade de paginação com o exemplo PT do mesmo caso.
    paginas_pt = exemplo.texto_normalizado(
        _estatico("amostra-planilha.pdf")).split("\n<pagina>\n")
    assert len(paginas) == len(paginas_pt)
    assert len(paginas) >= 10
    assert "Page 2 of" not in paginas[0]
    for i, pagina in enumerate(paginas[1:], start=2):
        assert f"Page {i} of {len(paginas)}" in pagina, _CORRECAO_EN
    assert "FINAL NOTICES" in texto_estatico
    assert "CYCLE SUMMARY" in texto_estatico
    # O exemplo EN é o produto EN: milhas, sem resíduo do PT.
    assert " mi" in texto_estatico
    assert "Página" not in texto_estatico
    assert "AVISOS FINAIS" not in texto_estatico


def test_miniatura_en_nasceu_do_pdf_publico_en():
    pdf = _estatico_en("sample-plan-en.pdf")
    miniatura = _estatico_en("miniatura-pdf-en.jpg")
    assert miniatura[:2] == b"\xff\xd8"  # JPEG
    comentario = exemplo.ler_comentario_jpeg(miniatura)
    assert comentario == (
        "exemplo-pdf-texto-sha256:" + exemplo.hash_texto_pdf(pdf)
    ), _CORRECAO_EN


def test_vitrine_dentro_da_validade_declarada():
    """Item 5 da nova fila (19/12/2026): a vitrine tem validade
    declarada e esta trava é o mecanismo que impede o envelhecimento
    silencioso que motivou a troca. A troca seguinte é devida até a
    segunda-feira da semana 9 do ciclo (DATA_REFERENCIA + 8 semanas)
    e obrigatória antes da prova; passado o limite, a suíte falha
    nomeando a correção em vez de a vitrine apodrecer calada."""
    from datetime import date, timedelta

    limite = exemplo.DATA_REFERENCIA + timedelta(weeks=8)
    hoje = date.today()
    assert hoje <= limite, (
        f"Vitrine do exemplo fora da validade declarada: o ciclo "
        f"do caso canônico começou em {exemplo.DATA_REFERENCIA} e "
        f"a troca de caso era devida até {limite} (segunda da "
        f"semana 9). Correção: repetir o procedimento do item 5 — "
        f"novo CASO_EXEMPLO/DATA_REFERENCIA em "
        f"gerar_exemplo_publico.py, rodar "
        f"`python gerar_exemplo_publico.py`, atualizar a "
        f"expectativa da trava anti-deriva e republicar.")


@pytest.mark.parametrize("rota,nome", [
    ("/exemplo.pdf", "amostra-planilha.pdf"),
    ("/amostra-planilha.pdf", "amostra-planilha.pdf"),
    ("/miniatura-pdf.jpg", "miniatura-pdf.jpg"),
    ("/en/example.pdf", "sample-plan-en.pdf"),
    ("/sample-plan-en.pdf", "sample-plan-en.pdf"),
    ("/miniatura-pdf-en.jpg", "miniatura-pdf-en.jpg"),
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
