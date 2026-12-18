"""Item 4, Frente A (E5) — trava da fonte única PT×EN no PDF.

Até este lote o PDF EN renderizava em Helvetica (fonte interna do
fpdf2) enquanto o PT usa DejaVu registrada de fonts/. A troca faz o
gerador EN registrar a MESMA DejaVu pelo mesmo caminho do PT
(fonts/*.b64 -> .ttf). Esta trava impede a regressão silenciosa:
se o EN voltar a embutir Helvetica (ou perder a DejaVu), a suíte
quebra. Também confere que o conteúdo/paginação do caso curto de
referência não se perde com a fonte mais larga.
"""
import shutil
import subprocess

import pytest

import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes

pytestmark = pytest.mark.skipif(
    not shutil.which("pdffonts"),
    reason="pdffonts (poppler) é necessário para inspecionar o PDF")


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


def test_pdf_en_usa_dejavu_sem_helvetica(tmp_path):
    fontes = _fontes(_pdf_en_caso_curto(), tmp_path)
    assert "DejaVuSans" in fontes
    assert "Helvetica" not in fontes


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
