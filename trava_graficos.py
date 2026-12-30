"""Trava global do pyplot — correção B-1 (30/12/2026).

O matplotlib.pyplot mantém estado global (figura corrente, gerenciador
de figuras) e NÃO é thread-safe. As 3 funções de gráfico do produto —
``main.gerar_grafico_bytes``, ``gerar_pdf_en._chart_png`` e
``gerar_pdf_en._mini_chart_png`` — usam ``plt.subplots`` /
``plt.tight_layout`` / ``plt.savefig`` / ``plt.close`` e são chamadas
de endpoints síncronos, que o FastAPI executa num threadpool: sem
trava, duas gerações simultâneas cruzavam figuras e um comprador podia
receber o gráfico do outro no PDF (provado pelo teste de concorrência
``tests/test_b1_concorrencia_graficos_2026_12_30.py``, vermelho sem a
trava).

A trava é única e compartilhada pelos dois módulos geradores — vive
aqui, e não em ``main``, porque ``gerar_pdf_en`` não pode importar
``main`` (o ``main`` é quem o importa, ainda que tardiamente:
circular). O corpo inteiro de cada função de gráfico roda dentro da
trava; a saída sequencial é byte a byte a mesma de antes.
"""
import threading

TRAVA_PYPLOT = threading.Lock()
