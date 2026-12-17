"""Correções da auditoria de paridade PT x EN (17/12/2026, Raul).

Travas:
1. Bônus EN servido = guia em paridade (34+ páginas), com rollback
   documentado (sem o arquivo, volta o manual enxuto).
2. Resíduo PT zero no PDF EN ampliado para iniciante, subida e dor
   (o teste antigo só cobria intermediário sem dor).
3. Etiqueta QUALITY reconciliada com a contagem 80/20 do cérebro
   (resumo_8020.estimulos_qualidade) nos 8 perfis da auditoria;
   longo com bloco em pace de prova conta como exposição (LONG).
4. E-mail EN sem a redundância "(30 minutes)" e com o mês por
   extenso no assunto do e-mail do PDF.
"""
import os
import re
import shutil
import subprocess
from datetime import date, timedelta

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

import main
from gerar_pdf_en import adaptar_plano_real, _bloco_prova_no_longo
from i18n_en import (build_code_email_en, build_pdf_email_en,
                     translate_text)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ficha(**kw):
    base = dict(
        codigo_acesso="TESTE", nome="Ana Runner", distancia="42 km",
        tempo_atual="4:00:00", tempo_alvo="3:45:00",
        experiencia="Intermediário", volume_semanal=45,
        data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", idade=35, anos_corrida="2a_5a",
        fortalecimento="1x", lesao_12m="nao", maior_distancia="15_21km",
        regularidade="quase_todas", maior_sessao_30d_km=18)
    base.update(kw)
    return main.FichaAluno(**base)


def _perfis():
    return {
        "maratona_iniciante": _ficha(
            experiencia="Iniciante", volume_semanal=25,
            dias_treino=["Terça", "Quinta", "Sábado"],
            dia_longo="Sábado", anos_corrida="6m_2a",
            maior_distancia="10km", maior_sessao_30d_km=10),
        "maratona_intermediario": _ficha(),
        "maratona_avancado": _ficha(
            experiencia="Avançado", volume_semanal=70,
            dias_treino=["Segunda", "Terça", "Quinta", "Sábado",
                         "Domingo"],
            anos_corrida="mais_5a", maior_distancia="maratona_mais",
            maior_sessao_30d_km=25),
        "meia_intermediario": _ficha(
            distancia="21 km", tempo_atual="2:00:00",
            tempo_alvo="1:50:00"),
        "dez_intermediario": _ficha(
            distancia="10 km", tempo_atual="0:50:00",
            tempo_alvo="0:45:00",
            data_prova=(date.today()
                        + timedelta(weeks=12)).isoformat()),
        "cinco_iniciante": _ficha(
            distancia="5 km", tempo_atual="0:35:00",
            tempo_alvo="0:30:00", experiencia="Iniciante",
            volume_semanal=15,
            data_prova=(date.today()
                        + timedelta(weeks=12)).isoformat(),
            dias_treino=["Terça", "Quinta", "Sábado"],
            dia_longo="Sábado", anos_corrida="6m_2a",
            maior_distancia="ate_5km", maior_sessao_30d_km=5),
        "maratona_com_dor": _ficha(dor_atual=True),
        "meia_ciclo_curto": _ficha(
            distancia="21 km", tempo_atual="2:00:00",
            tempo_alvo="1:50:00",
            data_prova=(date.today()
                        + timedelta(weeks=8)).isoformat()),
    }


_RESIDUO = [
    "Aquecimento", "Desaquecimento", "semana", "Semana", "prova",
    "treino", "leve", "longo", "Descanso", "ritmo", "moderado",
    "limiar", "trotando", "caminhando", "parado", "descarga",
    "soltura", "terço", "tiro", "km/h", "min/km", "força", "você",
    "não", "primeiras", "observação", "enquanto", "houver",
    "aumentar", "durante", "subida", "subidas", "descendo",
    "trechos", "precisar", "planilha", "trata", "esforço",
    "rodagem", "descida", "conservadora", "progressão", "avaliação",
    "presencial", "passada", "geração", "acompanha", "então",
    "nasce", "osso", "acorda", "rampa", "voltando",
    "eles", "atual",
]


def _assert_sem_residuo(texto):
    for palavra in _RESIDUO:
        assert not re.search(
            r"(?<!\w)" + re.escape(palavra) + r"(?!\w)", texto,
            flags=re.I), palavra


def _texto_adaptado(adaptado):
    partes = list(adaptado["avisos_topo"])
    partes.append(adaptado["forca_texto"])
    for sem in adaptado["semanas"]:
        partes.append(sem["sugestao"])
        partes.append(sem["distribuicao_texto"])
        for tr in sem["treinos"]:
            partes.extend(tr["linhas"])
    return "\n".join(partes)


def test_residuo_zero_perfis_iniciante_subida_dor():
    for nome, ficha in _perfis().items():
        plano = main._montar_dados_plano(ficha, "TESTE")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        _assert_sem_residuo(_texto_adaptado(adaptado))


def test_tres_familias_traduzidas():
    strides = translate_text(
        "(sem tiro forte nas primeiras semanas)")
    assert strides == "(no hard intervals in the first weeks)"
    subida = translate_text(
        "com descanso descendo leve caminhando ou trotando "
        "entre cada subida")
    assert "between each climb" in subida
    _assert_sem_residuo(subida)
    dor = translate_text(
        "Rodagem leve com dor em observação: sem tiro e sem "
        "strides enquanto houver dor; se a dor aumentar durante "
        "o treino, pare — planilha não trata dor.")
    assert "while there is pain" in dor
    assert "does not treat pain" in dor
    _assert_sem_residuo(dor)


def test_etiqueta_quality_reconcilia_com_cerebro_8_perfis():
    for nome, ficha in _perfis().items():
        plano = main._montar_dados_plano(ficha, "TESTE")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        for sem_ad, sem_pt in zip(adaptado["semanas"],
                                  plano["dados_pdf"]):
            esperado = int(
                (sem_pt.get("resumo_8020") or {}).get(
                    "estimulos_qualidade") or 0)
            exposicoes = 0
            for tr_ad, tr_pt in zip(sem_ad["treinos"],
                                    sem_pt["treinos"]):
                if tr_ad["etiqueta"] == "QUALITY":
                    exposicoes += 1
                elif tr_ad["etiqueta"] == "LONG" and \
                        _bloco_prova_no_longo(
                            str(tr_pt.get("Estrutura", ""))):
                    exposicoes += 1
            assert exposicoes == esperado, (
                f"{nome} S{sem_ad['numero']}: etiquetas somam "
                f"{exposicoes}, cérebro conta {esperado}")


def test_email_en_sem_redundancia_e_mes_por_extenso():
    codigo = build_code_email_en("Ana Runner", "ABC123")
    assert "(30 minutes)" not in codigo["text"]
    assert "30-minute window" not in codigo["text"]
    assert "you have 30 minutes after" in codigo["text"]
    assert "raul.ufg@gmail.com" in codigo["text"]  # fallback novo
    pdf = build_pdf_email_en("Ana", 42.195, "04/11/2027")
    assert "26.22 mi by Apr 11, 2027" in pdf["subject"]
    assert "race on Apr 11, 2027" in pdf["text"]
    assert "04/11/2027" not in pdf["subject"]


def test_bonus_en_servido_eh_o_guia_paridade(tmp_path):
    caminho = os.path.join(ROOT, "runners-guide-en-parity.pdf")
    assert os.path.isfile(caminho), "PDF paridade ausente no repo"
    servido = main._manual_en_pdf()
    with open(caminho, "rb") as fh:
        assert servido == fh.read()
    assert servido[:4] == b"%PDF"
    if shutil.which("pdfinfo"):
        out = subprocess.run(
            ["pdfinfo", caminho], check=True,
            capture_output=True, text=True).stdout
        paginas = int(re.search(r"Pages:\s+(\d+)", out).group(1))
        assert paginas >= 30, paginas
