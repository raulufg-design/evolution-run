"""Trava B-1 (30/12/2026) — gráficos pyplot sob concorrência.

Defeito (Avaliação Master Dev, B-1 ALTA): as 3 funções de gráfico —
``main.gerar_grafico_bytes``, ``gerar_pdf_en._chart_png`` e
``gerar_pdf_en._mini_chart_png`` — usam o pyplot global
(``plt.subplots``/``plt.tight_layout``/``plt.savefig``/``plt.close``),
que NÃO é thread-safe, chamadas de endpoints síncronos que o FastAPI
executa num threadpool. Dois compradores gerando ao mesmo tempo podiam
cruzar figura/eixos: o ``plt.savefig`` de uma thread salva a figura
corrente — que pode ser a da outra — e o PDF sai com o gráfico alheio.

Correção: trava global (``trava_graficos.TRAVA_PYPLOT``) em volta do
corpo das 3 funções, serializando o uso do pyplot sem mudar nenhuma
saída (a saída sequencial é byte a byte a mesma — verificado por hash
neste teste e na bateria de perfis do lote).

Desenho do teste: perfis-sentinela distintos por função têm a saída
sequencial tomada como referência (o PNG do matplotlib é
determinístico para a mesma entrada). Depois todas as funções são
disparadas juntas, com largada sincronizada por barreira, várias
rodadas; cada saída concorrente tem que ser byte a byte igual à sua
referência e nenhuma exceção pode escapar. No código sem a trava este
teste fica vermelho (contaminação cruzada); com a trava, verde.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import gerar_pdf_en
import main

# ------------------------------------------------------------ sentinelas

def _dados_pt(semanas, base, passo):
    fases = []
    for i in range(semanas):
        if i < semanas * 0.5:
            fases.append("Base")
        elif i < semanas * 0.85:
            fases.append("Específica")
        else:
            fases.append("Polimento")
    return [{"semana": i + 1, "volume": base + i * passo, "fase": fases[i]}
            for i in range(semanas)]


PERFIS_PT = [
    _dados_pt(8, 25, 2),
    _dados_pt(12, 40, 3),
    _dados_pt(16, 55, -1),
]

PERFIS_EN = [
    ([15.0 + i * 0.8 for i in range(8)],
     ["Base"] * 4 + ["Specific"] * 3 + ["Taper"]),
    ([25.0 + i * 1.7 for i in range(12)],
     ["Base"] * 6 + ["Specific"] * 4 + ["Taper"] * 2),
    ([34.0 - i * 0.9 for i in range(10)],
     ["Base"] * 5 + ["Specific"] * 5),
]

PERFIS_MINI = [
    [0.55, 0.30, 0.15],
    [0.25, 0.25, 0.25, 0.25],
    [0.80, 0.10, 0.05, 0.05],
    [0.40, 0.35, 0.25],
]

RODADAS = 5
TRABALHADORES = 12


def _referencias():
    refs = {}
    for i, dados in enumerate(PERFIS_PT):
        refs[("pt", i)] = main.gerar_grafico_bytes(dados).getvalue()
    for i, (vols, fases) in enumerate(PERFIS_EN):
        refs[("en", i)] = gerar_pdf_en._chart_png(vols, fases)
    for i, fracs in enumerate(PERFIS_MINI):
        refs[("mini", i)] = gerar_pdf_en._mini_chart_png(fracs)
    return refs


def _uma_geracao(chave, refs, barreira, resultados, erros):
    tipo, i = chave
    try:
        barreira.wait(timeout=30)
        if tipo == "pt":
            saida = main.gerar_grafico_bytes(PERFIS_PT[i]).getvalue()
        elif tipo == "en":
            vols, fases = PERFIS_EN[i]
            saida = gerar_pdf_en._chart_png(vols, fases)
        else:
            saida = gerar_pdf_en._mini_chart_png(PERFIS_MINI[i])
        resultados.append((chave, saida == refs[chave]))
    except Exception as exc:  # noqa: BLE001 — o teste quer capturar tudo
        erros.append((chave, repr(exc)))


def test_geracoes_simultaneas_nao_cruzam_graficos():
    refs = _referencias()
    chaves = list(refs.keys())
    for _rodada in range(RODADAS):
        barreira = threading.Barrier(len(chaves))
        resultados, erros = [], []
        with ThreadPoolExecutor(max_workers=TRABALHADORES) as pool:
            futuros = [pool.submit(_uma_geracao, chave, refs, barreira,
                                   resultados, erros)
                       for chave in chaves]
            for futuro in futuros:
                futuro.result(timeout=120)
        assert not erros, f"exceções sob concorrência: {erros[:3]}"
        falhos = [chave for chave, ok in resultados if not ok]
        assert not falhos, (
            f"gráfico contaminado/cruzado sob concorrência: {falhos}")
        assert len(resultados) == len(chaves)


def test_sem_vazamento_de_figuras_apos_rajada():
    refs = _referencias()
    chaves = list(refs.keys())
    barreira = threading.Barrier(len(chaves))
    resultados, erros = [], []
    with ThreadPoolExecutor(max_workers=TRABALHADORES) as pool:
        futuros = [pool.submit(_uma_geracao, chave, refs, barreira,
                               resultados, erros)
                   for chave in chaves]
        for futuro in futuros:
            futuro.result(timeout=120)
    assert not erros
    # A blindagem de memória (try/finally com plt.close) segue valendo:
    # nenhuma figura pode sobrar aberta no pyplot depois da rajada.
    assert plt.get_fignums() == []
