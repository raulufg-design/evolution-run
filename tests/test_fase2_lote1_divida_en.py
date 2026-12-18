"""Fase 2, Lote 1 — trava permanente da dívida EN (17/12/2026).

A dívida: textos livres do motor PT que não tinham frase completa no
glossário caíam no fallback palavra-por-palavra e viravam híbridos
PT/EN no PDF e na amostra EN ("each km", "menos dias for chegar
inteiro", "neste ciclo", "Combustível... mire... carboidrato").
Estes testes varrem as superfícies EN que o comprador recebe — plano
adaptado (fonte do PDF), PDF renderizado, amostra /en/sample de todos
os arquétipos, e-mails EN, guia EN e páginas EN — e falham se voltar
qualquer marcador PT ou acento fora dos nomes próprios permitidos
(Raul Romão, Goiás, Goiânia, Brasília, São Paulo).
"""
import os
import re
import shutil
import subprocess
from datetime import date, timedelta

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

from fastapi.testclient import TestClient

import main
from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes
from i18n_en import build_code_email_en, build_pdf_email_en

client = TestClient(main.app, raise_server_exceptions=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_MARCADORES = [
    "Aquecimento", "Desaquecimento", "Parte principal", "semana",
    "treino", "prova", "leve", "longo", "longos", "longão", "ritmo",
    "moderado", "limiar", "trotando", "caminhando", "parado",
    "descarga", "soltura", "terço", "tiro", "km", "min/km", "km/h",
    "força", "você", "não", "dias", "cada", "neste", "nesta",
    "equivalente", "relógio", "suba", "desça", "buscar", "passos",
    "controlados", "firmes", "respiração", "conversável", "ainda",
    "ativação", "resto", "combustível", "carboidrato", "mire",
    "chegar", "inteiro", "precisa", "intensidade", "progressão",
    "corpo", "acompanhe", "trata", "abaixo", "nasce", "carga",
    "deveria", "machucar", "construção", "estreante", "primeiro",
    "correr", "fizer", "lógica", "distância", "início", "atenção",
    "saúde", "lesão", "objetivo", "planilha", "corrida",
    "aquecimento", "desaquecimento", "descanso", "velocidade",
    "iniciante", "construindo", "também", "está", "depois", "isso",
    "maior", "menor", "começando", "terminando", "qualidade",
    "sentido", "guie", "sessão", "foi", "quem", "pune", "improvisa",
    "verdade", "rampa", "atalho", "volta", "jogo", "rumo", "meia",
    "constância", "diferença", "soltos", "repetem", "começo",
    "definida", "correu", "antes", "hoje", "parou", "onde", "suas",
    "respostas", "registrando", "desconforto", "treinado",
    "tolerado", "subindo",
]
_ACENTO = re.compile(r"[ãõçáéíóúâêôà]")
_PERMITIDOS = ["Raul Romão", "Romão", "Goiás", "Goiânia", "Brasília",
               "São Paulo"]


def _sem_residuo(texto, onde):
    limpo = str(texto)
    for nome in _PERMITIDOS:
        limpo = limpo.replace(nome, "")
    for palavra in dict.fromkeys(_MARCADORES):
        assert not re.search(
            r"(?<!\w)" + re.escape(palavra) + r"(?!\w)", limpo,
            flags=re.I), f"{onde}: marcador PT '{palavra}' em {limpo[:160]!r}"
    assert not _ACENTO.search(limpo), (
        f"{onde}: acento PT fora de nome próprio em {limpo[:160]!r}")


def _valores(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _valores(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _valores(v)


def _ficha(**kw):
    base = {
        "codigo_acesso": "TESTE", "nome": "Ana Runner",
        "distancia": "42 km", "tempo_atual": "4:00:00",
        "tempo_alvo": "3:45:00",
        "experiencia": "Intermediário (Melhorar Tempo)",
        "volume_semanal": 45,
        "data_prova": (date.today() + timedelta(weeks=20)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35, "anos_corrida": "2a_5a",
        "fortalecimento": "1x", "lesao_12m": "nao",
        "maior_distancia": "15_21km", "regularidade": "quase_todas",
        "maior_sessao_30d_km": 18,
    }
    base.update(kw)
    return main.FichaAluno(**base)


_CASOS_PDF = [
    {},
    {"terreno": "montanhoso", "tempo_max_longo_min": 90,
     "tempo_max_sessao_min": 120},
    {"terreno": "ondulado", "distancia": "15 km", "volume_semanal": 35,
     "tempo_atual": "1:12:00", "tempo_alvo": "1:08:00",
     "maior_distancia": "10km"},
    {"distancia": "21 km", "experiencia": "Avançado (Alta Performance)",
     "volume_semanal": 60, "tempo_atual": "1:35:00",
     "tempo_alvo": "1:29:00", "lesao_12m": "voltou",
     "maior_distancia": "maratona_mais",
     "dias_treino": ["Segunda", "Terça", "Quinta", "Sexta", "Sábado",
                     "Domingo"]},
    {"distancia": "10 km",
     "experiencia": "Iniciante (Completar a Prova)",
     "volume_semanal": 20, "tempo_atual": "0:58:00",
     "tempo_alvo": "0:55:00", "maior_distancia": "ate_5km",
     "maior_sessao_30d_km": 8,
     "dias_treino": ["Terça", "Quinta", "Sábado"],
     "dia_longo": "Sábado", "anos_corrida": "comecando"},
    {"calor_prova": "muito_quente"},
    {"calor_prova": "quente"},
    {"distancia": "21 km", "pausa_recente": "mais_14d",
     "dor_atual": True, "tipo_dor": "tendinea", "dor_escala": 4,
     "tempo_atual": "1:50:00", "tempo_alvo": "1:45:00"},
    {"distancia": "21 km", "pausa_recente": "7_14d",
     "tempo_atual": "1:50:00", "tempo_alvo": "1:45:00"},
    {"distancia": "5 km",
     "experiencia": "Iniciante (Completar a Prova)",
     "volume_semanal": 12, "tempo_atual": "0:32:00",
     "tempo_alvo": "0:30:00", "maior_distancia": "ate_5km",
     "maior_sessao_30d_km": 4, "dor_atual": True,
     "tipo_dor": "ossea_focal", "dor_escala": 6,
     "dias_treino": ["Terça", "Sábado"], "dia_longo": "Sábado"},
    {"terreno": "plano", "tempo_max_sessao_min": 45,
     "tempo_max_longo_min": 60, "volume_semanal": 25,
     "dias_treino": ["Terça", "Quinta", "Sábado"],
     "dia_longo": "Sábado"},
]


def test_plano_en_adaptado_sem_residuo_matriz():
    for i, kw in enumerate(_CASOS_PDF):
        ficha = _ficha(**kw)
        plano = main._montar_dados_plano(ficha, "TESTE")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        for valor in _valores(adaptado):
            _sem_residuo(valor, f"plano EN caso {i}")


def test_pdf_en_renderizado_sem_residuo(tmp_path):
    if not shutil.which("pdftotext"):
        return
    for i, kw in enumerate(_CASOS_PDF[:2]):
        ficha = _ficha(**kw)
        plano = main._montar_dados_plano(ficha, "TESTE")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        pdf = tmp_path / f"plan-en-{i}.pdf"
        pdf.write_bytes(gerar_pdf_en_bytes(adaptado))
        out = tmp_path / f"plan-en-{i}.txt"
        subprocess.run(["pdftotext", "-layout", str(pdf), str(out)],
                       check=True, capture_output=True)
        _sem_residuo(
            out.read_text(encoding="utf-8", errors="ignore"),
            f"PDF EN caso {i}")


_PERFIS_AMOSTRA = [
    {"goal": "marathon", "level": "intermediate", "routine": "moderate",
     "days": ["Tue", "Thu", "Sat", "Sun"], "pain": "none",
     "age": "30_39", "years": "2y_5y", "strength": "once",
     "time_distance": "half", "time_recent": "1:55:00"},
    {"goal": "10k", "level": "beginner", "routine": "light",
     "days": ["Tue", "Thu", "Sat"], "pain": "none", "age": "18_29",
     "years": "starting", "strength": "none"},
    {"goal": "half", "level": "advanced", "routine": "six",
     "days": ["Mon", "Tue", "Thu", "Fri", "Sat", "Sun"],
     "pain": "past", "age": "40_49", "years": "over_5y",
     "strength": "twice_plus", "time_distance": "10k",
     "time_recent": "0:44:00"},
    {"goal": "5k", "level": "beginner", "routine": "returning",
     "days": ["Wed", "Fri", "Sun"], "pain": "current", "age": "50_59",
     "years": "under_6m", "strength": "sometimes"},
    {"goal": "10k", "level": "intermediate", "routine": "returning",
     "days": ["Tue", "Thu", "Sat"], "pain": "none", "age": "40_49",
     "years": "6m_2y", "strength": "sometimes"},
    {"goal": "half", "level": "beginner", "routine": "light",
     "days": ["Tue", "Thu", "Sat"], "pain": "none", "age": "30_39",
     "years": "under_6m", "strength": "none"},
]


def test_amostra_en_todos_arquetipos_sem_residuo(monkeypatch):
    monkeypatch.setenv("EN_ENABLED", "1")
    for i, payload in enumerate(_PERFIS_AMOSTRA):
        main._limpar_limites_taxa()
        r = client.post("/en/sample", json=payload)
        assert r.status_code == 200, (i, r.text)
        for valor in _valores(r.json()):
            if isinstance(valor, str):
                _sem_residuo(valor, f"amostra EN perfil {i}")


def test_emails_en_sem_residuo():
    for valor in _valores(build_code_email_en("Ana Runner",
                                              "EN-TEST-0001")):
        _sem_residuo(valor, "e-mail EN de código")
    for valor in _valores(build_pdf_email_en(
            "Ana Runner", 42.195, "12/25/2026")):
        _sem_residuo(valor, "e-mail EN do PDF")


def test_guia_e_paginas_en_sem_residuo():
    guia = open(os.path.join(ROOT, "runners-guide-en.md"),
                encoding="utf-8").read()
    _sem_residuo(guia, "guia EN (md)")
    for pagina in ("en.html", "quiz-en.html", "calculadora-en.html"):
        html = open(os.path.join(ROOT, pagina),
                    encoding="utf-8").read()
        html = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
        html = re.sub(r"<style.*?</style>", " ", html, flags=re.S)
        texto = re.sub(r"<[^>]+>", " ", html)
        _sem_residuo(texto, f"página {pagina} (texto visível)")
