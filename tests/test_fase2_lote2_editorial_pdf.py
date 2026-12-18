"""Fase 2, Lote 2 — travas do polimento editorial do PDF (17/12/2026).

O lote corrigiu defeitos editoriais medidos numa auditoria visual de
51 páginas (4 PDFs: maratona 20 sem. e 10 km 8 sem., PT e EN):

- E1: cartões de dia partidos entre páginas (o corpo do cartão caía
  no quebra automática do fpdf2) e rótulos de seção órfãos no pé da
  página ("Desaquecimento:" sozinho, conteúdo na página seguinte);
- E1b: cabeçalho de semana órfão no pé da página (bloco do cabeçalho
  na página, primeiro cartão inteiro na seguinte) — regressão que a
  primeira versão do E1 introduziu e esta trava também cobre;
- E2: nenhuma página tinha rodapé com paginação, embora o layout
  aprovado previsse "rodapé com página";
- E3/E4/E9 (EN): gráfico genérico sem fases/rótulos, faixa de marca
  repetida na página de dados e avisos finais sem títulos.

Estas travas verificam o que é verificável por máquina sobre o PDF
renderizado (pdftotext página a página). O restante da auditoria
editorial é checklist visual documentado no relatório do lote.
"""
import os
import re
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes

pytestmark = pytest.mark.skipif(
    not shutil.which("pdftotext"),
    reason="pdftotext (poppler) é necessário para inspecionar o PDF")

_CONT = re.compile(
    r"^(Pace |Reach |Equivalent|Active recovery|Cool-down:|"
    r"Desaquecimento:|Parte principal:|Aquecimento:|Main set:|"
    r"Warm-up:|Alcançar|inclua |include |\d+[,\.]?\d* (km|mi) |"
    r"Esforço|Effort|Descanso ativo|strides|tiros|\d+ strides|"
    r"\d+ x )")
_ROTULO = re.compile(
    r"(Desaquecimento:|Parte principal:|Aquecimento:|Cool-down:|"
    r"Main set:|Warm-up:)\s*$")


def _paginas(pdf_bytes, tmp_path, nome):
    arq = tmp_path / nome
    arq.write_bytes(pdf_bytes)
    total = int(subprocess.run(
        ["pdfinfo", str(arq)], capture_output=True, text=True,
        check=True).stdout.split("Pages:")[1].split()[0])
    paginas = []
    for p in range(1, total + 1):
        out = subprocess.run(
            ["pdftotext", "-layout", "-f", str(p), "-l", str(p),
             str(arq), "-"], capture_output=True, text=True,
            check=True).stdout
        paginas.append(out)
    return paginas


def _ficha_pt(**kw):
    base = {
        "codigo_acesso": "EVO-TEST-F2L2-ED",
        "nome": "Ana Runner", "distancia": "42 km",
        "tempo_atual": "4:20:00", "tempo_alvo": "4:00:00",
        "experiencia": "Iniciante (Completar a Prova)",
        "volume_semanal": 35,
        "data_prova": (date.today() + timedelta(weeks=20)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 38,
        "anos_corrida": "comecando", "fortalecimento": "1x",
        "lesao_12m": "nao", "maior_distancia": "15_21km",
        "regularidade": "quase_todas", "maior_sessao_30d_km": 16,
        "terreno": "montanhoso", "tempo_max_sessao_min": 90,
        "tempo_max_longo_min": 120,
    }
    base.update(kw)
    return base


@pytest.fixture(scope="module")
def pdf_pt(tmp_path_factory):
    cs.inserir_codigos(["EVO-TEST-F2L2-ED"])
    cliente = TestClient(main.app, raise_server_exceptions=False)
    r = cliente.post("/gerar_planilha", json=_ficha_pt())
    assert r.status_code == 200, r.text[:300]
    tmp = tmp_path_factory.mktemp("f2l2pt")
    return _paginas(r.content, tmp, "caso-pt.pdf")


@pytest.fixture(scope="module")
def pdf_en(tmp_path_factory):
    ficha = main.FichaAluno(codigo_acesso="TESTE", **{
        k: v for k, v in _ficha_pt().items() if k != "codigo_acesso"})
    plano = main._montar_dados_plano(ficha, "TESTE")
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos, main._blocos_grafico_treino)
    tmp = tmp_path_factory.mktemp("f2l2en")
    return _paginas(gerar_pdf_en_bytes(adaptado), tmp, "caso-en.pdf")


def _secao_semanas(paginas, padrao_ini, padrao_fim):
    ini = next(i for i, t in enumerate(paginas)
               if re.search(padrao_ini, t))
    fim = next(i for i, t in enumerate(paginas)
               if re.search(padrao_fim, t))
    return ini, fim


def _checa_ritmo(paginas, ini, fim, rodape_re):
    """Nenhuma página da seção de semanas abre no meio de um cartão,
    nenhuma termina com rótulo de seção órfão nem com o bloco do
    cabeçalho de semana sozinho (E1/E1b)."""
    for i in range(ini, fim):
        linhas = [l.strip() for l in paginas[i].splitlines() if l.strip()]
        corpo = [l for l in linhas if not rodape_re.match(l)]
        assert corpo, f"página {i + 1} vazia"
        if i > ini:
            assert not _CONT.match(corpo[0]), (
                f"página {i + 1} abre no meio de um cartão: "
                f"{corpo[0][:60]!r}")
        assert not _ROTULO.search(corpo[-1]), (
            f"página {i + 1} termina com rótulo órfão: "
            f"{corpo[-1][:60]!r}")
        assert not re.search(
            r"(Distribuição da semana|Week distribution)",
            corpo[-1]), (
            f"página {i + 1} termina com o cabeçalho da semana "
            f"sozinho (órfão): {corpo[-1][:60]!r}")
        assert not re.match(r"^(SEMANA \d+|WEEK \d+)\b", corpo[-1]), (
            f"página {i + 1} termina com cabeçalho de semana órfão")


def _checa_rodape(paginas, formato):
    total = len(paginas)
    for i, texto in enumerate(paginas):
        if i == 0:
            continue  # capa não tem rodapé
        esperado = formato.format(n=i + 1, total=total)
        assert esperado in texto, (
            f"página {i + 1} sem rodapé {esperado!r}")


def test_pdf_pt_rodape_paginacao(pdf_pt):
    _checa_rodape(pdf_pt, "Página {n} de {total}")


def test_pdf_en_rodape_paginacao(pdf_en):
    _checa_rodape(pdf_en, "Page {n} of {total}")


def test_pdf_pt_sem_cartao_partido(pdf_pt):
    ini, fim = _secao_semanas(pdf_pt, r"SEMANA 1", r"RESUMO DO CICLO")
    _checa_ritmo(pdf_pt, ini, fim, re.compile(r"^Página \d+"))


def test_pdf_en_sem_cartao_partido(pdf_en):
    ini, fim = _secao_semanas(pdf_en, r"WEEK 1", r"CYCLE SUMMARY")
    _checa_ritmo(pdf_en, ini, fim, re.compile(r"^Page \d+"))


def test_pdf_pt_estrutura_protegida(pdf_pt):
    tudo = "\n".join(pdf_pt)
    for n in range(1, 21):
        assert f"SEMANA {n} " in tudo or f"SEMANA {n} —" in tudo
    assert "FORÇA NA SEMANA:" in tudo
    assert "RESUMO DO CICLO" in tudo
    assert "AVISOS FINAIS" in tudo
    # Pace e Velocidade sempre em par rotulados (estrutura protegida)
    assert "Pace " in tudo and "Velocidade " in tudo


def test_pdf_en_estrutura_e_paridade_editorial(pdf_en):
    tudo = "\n".join(pdf_en)
    for n in range(1, 21):
        assert f"WEEK {n} " in tudo or f"WEEK {n} -" in tudo
    assert "STRENGTH IN THE WEEK:" in tudo
    assert "CYCLE SUMMARY" in tudo
    assert "FINAL NOTICES" in tudo
    assert "Pace " in tudo and "Speed " in tudo
    # E4: a marca aparece UMA vez (capa) — nada de faixa repetida
    # na página de dados, como no PT.
    assert tudo.count("RAUL ROMAO RUNNING COACHING") == 1
    # E9: avisos finais com títulos próprios, como o PT
    for titulo in ("Take this cycle to your calendar and watch:",
                   "Race strategy, sleep and contingency:",
                   "Safety guidance and warning signs:",
                   "Weekly readiness checklist:"):
        assert re.search(r"(?m)^" + re.escape(titulo) + r"\s*$",
                         tudo), f"título de aviso ausente: {titulo}"


def test_grafico_en_fases():
    from gerar_pdf_en import _fase_en
    assert _fase_en("Base Aeróbica") == "Base"
    assert _fase_en("Fase Específica") == "Specific"
    assert _fase_en("Specific Phase") == "Specific"
    assert _fase_en("Polimento (Tapering)") == "Taper"
    assert _fase_en("Taper") == "Taper"
