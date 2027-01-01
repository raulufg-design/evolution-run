"""Item 4, Frente A (E5) — trava da fonte única PT×EN no PDF.

Até este lote o PDF EN renderizava em Helvetica (fonte interna do
fpdf2) enquanto o PT usa fonte registrada de fonts/. A troca faz o
gerador EN registrar a MESMA fonte pelo mesmo caminho do PT
(fonts/*.b64 -> .ttf). Esta trava impede a regressão silenciosa:
se o EN voltar a embutir Helvetica (ou perder a fonte registrada),
a suíte quebra. Também confere que o conteúdo/paginação do caso
curto de referência não se perde com a fonte mais larga.

Troca de sistema (01/01/2027, rodada do esqueleto aprovada pelo
Raul): os dois geradores aposentaram a DejaVu e adotaram o sistema
Archivo (títulos) + Inter (corpo) — os mesmos arquivos de fonts/,
registrados pelo mesmo caminho. A trava passa a exigir Inter e
Archivo embutidas e a ausência de Helvetica e de DejaVuSans; o
propósito (paridade PT×EN de fonte) é o mesmo.

Correção 01/01/2027 (auditoria pré-anúncios, item 5): o caso curto
tem data de prova FIXA (12/02/2027), mas _montar_dados_plano deriva
o número de semanas de date.today() — a cada virada de dia o ciclo
encurtava e a paginação esperada (8) virava 7 (a suíte amanheceu
vermelha em 01/01 sem nenhuma mudança de código). Defeito do TESTE,
não do produto: em produção a data da prova é dado do comprador e o
ciclo tem que depender dela e de hoje. Aqui, como no lote
GLOSSÁRIO-DATA, a montagem do caso roda sob um relógio de
referência fixo — 23/12/2026, o dia da calibração do glossário —
trocando main.date só durante a construção e restaurando ao fim.
Nenhuma asserção muda: fontes, conteúdo e as 8 páginas seguem
exigidos, agora sobre um caso que é o mesmo em qualquer dia.
"""
from contextlib import contextmanager
from datetime import date
import shutil
import subprocess

import pytest

import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes

pytestmark = pytest.mark.skipif(
    not shutil.which("pdffonts"),
    reason="pdffonts (poppler) é necessário para inspecionar o PDF")


_HOJE_REFERENCIA = date(2026, 12, 23)


class _DataReferencia(date):
    """date cujo today() é sempre a referência fixa do caso."""

    @classmethod
    def today(cls):
        return cls(_HOJE_REFERENCIA.year, _HOJE_REFERENCIA.month,
                   _HOJE_REFERENCIA.day)


@contextmanager
def _relogio_na_referencia():
    original = main.date
    main.date = _DataReferencia
    try:
        yield
    finally:
        main.date = original


def _pdf_en_caso_curto():
    ficha = main.FichaAluno(
        codigo_acesso="TESTE", nome="Ana Runner", distancia="10 km",
        tempo_atual="0:58:00", tempo_alvo="0:55:00",
        experiencia="Iniciante (Completar a Prova)", volume_semanal=20,
        data_prova="2027-02-12",
        dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado",
        idade=30, anos_corrida="comecando", fortalecimento="1x",
        lesao_12m="nao", maior_distancia="ate_5km",
        regularidade="quase_todas", maior_sessao_30d_km=8)
    with _relogio_na_referencia():
        plano = main._montar_dados_plano(ficha, "TESTE")
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos, main._blocos_grafico_treino)
    return gerar_pdf_en_bytes(adaptado)


def _fontes(pdf_bytes, tmp_path):
    arq = tmp_path / "caso-en.pdf"
    arq.write_bytes(pdf_bytes)
    out = subprocess.run(["pdffonts", str(arq)], capture_output=True,
                         text=True, check=True).stdout
    return out


def test_pdf_en_usa_sistema_archivo_inter_sem_helvetica(tmp_path):
    fontes = _fontes(_pdf_en_caso_curto(), tmp_path)
    assert "Inter" in fontes
    assert "Archivo" in fontes
    assert "Helvetica" not in fontes
    assert "DejaVuSans" not in fontes


def test_pdf_en_conteudo_e_paginacao_preservados(tmp_path):
    pdf_bytes = _pdf_en_caso_curto()
    arq = tmp_path / "caso-en.pdf"
    arq.write_bytes(pdf_bytes)
    info = subprocess.run(["pdfinfo", str(arq)], capture_output=True,
                          text=True, check=True).stdout
    paginas = int(info.split("Pages:")[1].split()[0])
    assert paginas == 8  # caso curto de referência (10 km, 8 semanas)
    texto = subprocess.run(["pdftotext", str(arq), "-"],
                           capture_output=True, text=True,
                           check=True).stdout
    assert "Page 8 of 8" in texto
    assert "FINAL NOTICES" in texto
    assert "YOUR PACES" in texto
