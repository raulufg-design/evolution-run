"""Travas dos residuos da auditoria (Raul, 16/12/2026 noite).

1) Paradoxo dos dias: 5-7 dias nunca longo menor que 4 dias.
2) Vespara protegida tambem com 4-5 dias.
3) Retorno pos-descarga com teto de salto verificavel.
4) Maratona 3 dias: teto real avisado na ficha.
5) Forte nos 5 km sem encostar no teto de 20%.
6) Abertura rica sem poluir: dados completos + texto antigo
   da forca uma vez abaixo do grafico, zero nas semanas/final.
7) Avisos finais todos numa pagina so, na ultima pagina.
"""
import inspect
from datetime import date, timedelta

import pytest

import main

# Bloco 4 (F6): data de referência CONGELADA nos dois lados — a
# régua do Item 4 (test_fase1_lote3_cirurgico_l7). Antes, _ficha
# ancorava a prova em "hoje + 15 semanas" e o teste
# test_sem_paradoxo_dos_dias_matriz falhava ou passava conforme o
# dia da semana em que a suíte rodava (falha nomeada, sensível a
# data). 2026-12-18 foi uma sexta-feira; a âncora (domingo +
# 15 semanas) cai em 04/04/2027, mesma geometria da original.
_HOJE_CONGELADO = date(2026, 12, 18)


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return cls(_HOJE_CONGELADO.year, _HOJE_CONGELADO.month,
                   _HOJE_CONGELADO.day)


@pytest.fixture(autouse=True)
def _congelar_data(monkeypatch):
    monkeypatch.setattr(main, "date", _DataCongelada)
    yield

DIAS = {
    3: ["Terça", "Quinta", "Domingo"],
    4: ["Terça", "Quinta", "Sábado", "Domingo"],
    5: ["Segunda", "Terça", "Quinta", "Sábado", "Domingo"],
    6: ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
    7: ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"],
}
VOL = {("5 km", "iniciante"): 15, ("5 km", "intermediario"): 30,
       ("5 km", "performance"): 55, ("10 km", "iniciante"): 20,
       ("10 km", "intermediario"): 35, ("10 km", "performance"): 65,
       ("15 km", "iniciante"): 25, ("15 km", "intermediario"): 40,
       ("15 km", "performance"): 70, ("21 km", "iniciante"): 30,
       ("21 km", "intermediario"): 45, ("21 km", "performance"): 75,
       ("42 km", "iniciante"): 40, ("42 km", "intermediario"): 55,
       ("42 km", "performance"): 85}
TEMPOS = {"5 km": ("0:32:00", "0:28:00", "0:24:00", "0:21:00", "0:19:00", "0:17:30"),
          "10 km": ("1:05:00", "0:58:00", "0:50:00", "0:44:00", "0:40:00", "0:36:00"),
          "15 km": ("1:40:00", "1:30:00", "1:18:00", "1:08:00", "1:02:00", "0:56:00"),
          "21 km": ("2:20:00", "2:10:00", "1:55:00", "1:42:00", "1:32:00", "1:24:00"),
          "42 km": ("4:40:00", "4:20:00", "3:50:00", "3:30:00", "3:04:00", "2:58:00")}
PERF = {"iniciante": ("Iniciante", "menos_6m", "nao", "ate_5km", 0),
        "intermediario": ("Intermediário", "2a_5a", "1x", "15_21km", 1),
        "performance": ("Avançado", "mais_5a", "2x_mais", "maratona_mais", 2)}


def _ficha(dist, perfil, dias):
    domingo = _HOJE_CONGELADO + timedelta(
        days=(6 - _HOJE_CONGELADO.weekday()) % 7 + 7 * 15)
    exp, anos, forca, maior, idx = PERF[perfil]
    t = TEMPOS[dist]
    return main.FichaAluno(
        codigo_acesso="TESTE-RESIDUO", nome="Auditoria", distancia=dist,
        tempo_atual=t[idx * 2], tempo_alvo=t[idx * 2 + 1], experiencia=exp,
        volume_semanal=VOL[(dist, perfil)], data_prova=domingo.isoformat(),
        dias_treino=DIAS[dias], dia_longo="Domingo", idade=35,
        anos_corrida=anos, fortalecimento=forca, lesao_12m="nao",
        maior_distancia=maior, regularidade="quase_todas",
        maior_sessao_30d_km=28 if dist == "42 km" and perfil == "performance" else None)


def _dados(dist, perfil, dias):
    return main._montar_dados_plano(_ficha(dist, perfil, dias), "TESTE-RESIDUO")


def test_data_de_referencia_congelada_nos_dois_lados():
    """A trava do congelamento: a ficha nasce da data congelada E
    o relógio do motor (main.date) está congelado durante o teste
    — se um dos lados voltar a depender do relógio real, a matriz
    volta a derivar com o dia da semana."""
    assert main.date.today() == _HOJE_CONGELADO
    ficha = _ficha("21 km", "intermediario", 4)
    assert ficha.data_prova == "2027-04-04"


def _vol(dia_treinos, dia):
    for t in dia_treinos:
        if t["Dia"] == dia:
            return float(t["Treino"].split()[0].replace("km", ""))
    return 0.0


def _longo_max(dados):
    return max(_vol(s["treinos"], "Domingo") for s in dados["dados_pdf"][:-1])


def test_sem_paradoxo_dos_dias_matriz():
    for dist in ("5 km", "10 km", "15 km", "21 km", "42 km"):
        for perfil in ("iniciante", "intermediario", "performance"):
            longos = {n: _longo_max(_dados(dist, perfil, n)) for n in range(3, 8)}
            assert min(longos[5], longos[6], longos[7]) >= longos[4], \
                (dist, perfil, longos)


def test_vespera_protegida_4_e_5_dias():
    for dias, teto_frac in ((4, 0.43), (5, 0.39)):
        dados = _dados("42 km", "performance", dias)
        pico = max(dados["dados_pdf"][:-1], key=lambda s: s["volume"])
        longo = _vol(pico["treinos"], "Domingo")
        vespera = _vol(pico["treinos"], "Sábado")
        assert vespera <= teto_frac * longo + 0.01, (dias, longo, vespera)
        assert vespera < 14, (dias, vespera)  # antes: 16 (4d) e 13 (5d)


def test_retorno_pos_descarga_teto_de_salto():
    for dist in ("5 km", "10 km", "15 km", "21 km", "42 km"):
        for perfil in ("iniciante", "intermediario", "performance"):
            for dias in range(3, 8):
                vols = [s["volume"] for s in _dados(dist, perfil, dias)["dados_pdf"]]
                # semanas 5 e 9 = retorno das descargas 4 e 8
                for retorno in (5, 9):
                    salto = vols[retorno - 1] / vols[retorno - 2] - 1
                    assert salto <= 0.20, (dist, perfil, dias, vols)


def test_maratona_3_dias_teto_avisado():
    avisos = main.avisos_do_plano(_ficha("42 km", "performance", 3), 16)
    assert any("teto real de durabilidade" in a and "26 km" in a
               for a in avisos), avisos
    assert _longo_max(_dados("42 km", "performance", 3)) <= 26


def test_forte_5km_sem_encostar_no_teto():
    for perfil in ("iniciante", "intermediario", "performance"):
        for dias in range(3, 8):
            dados = _dados("5 km", perfil, dias)
            forte = max((s["resumo_8020"] or {}).get("forte_pct", 0)
                        for s in dados["dados_pdf"][:-1])
            assert forte <= 18, (perfil, dias, forte)


def test_abertura_rica_forca_uma_vez_abaixo_do_grafico():
    fonte = inspect.getsource(main._gerar_planilha_pdf)
    # dados completos do atleta na abertura
    for trecho in ("Nome:", "Prova/objetivo:", "Nível:", "Volume atual:",
                   "Ciclo:", "força atual:"):
        assert trecho in fonte, trecho
    # forca uma unica vez, depois do grafico e antes da
    # listagem das semanas; sem bloco duplicado no final
    assert fonte.count("FORÇA NA SEMANA:") == 1
    assert fonte.index("gerar_grafico_bytes") < \
        fonte.index("FORÇA NA SEMANA:") < \
        fonte.index("# Listagem dos Treinos")
    assert "RECOMENDAÇÃO GERAL DE APOIO" not in fonte
    # Raul 16/12 19:04: TEXTO ANTIGO de umas tres versoes
    # atras (commit 9c7c893), nessa cor e nessa posicao, nao
    # o texto novo da recomendacao geral. O texto antigo e
    # dinamico pela frequencia declarada + modulo_forca.
    assert "OBSERVAÇÃO — TREINAMENTO RESISTIDO" not in fonte
    assert "O produto vendido é a planilha de corrida" not in fonte
    for trecho_antigo in (
            "Você declarou força 2x/semana ou mais: mantenha, longe do dia de qualidade",
            "Você declarou força 1x/semana: mantenha esse dia e, se sobrar energia na base",
            "some a segunda sessão do módulo.",
            'modulo_forca_cerebro(ficha)',
            '" Dor articular não é meta."'):
        assert trecho_antigo in fonte, trecho_antigo
    # Padrao antigo branquinho/transparente (titulo
    # azul-marinho sem fundo, texto cinza em caixa branca de
    # borda fina), SEM amarelo neste bloco. Trava no trecho.
    trecho = fonte[fonte.index("# Forca por frequencia declarada"):
                   fonte.index("# Listagem dos Treinos")]
    assert "11, 42, 74" in trecho  # titulo azul-marinho antigo
    assert "50, 50, 50" in trecho  # texto cinza antigo
    assert "border=1" in trecho  # caixa branca de borda fina
    assert "fill=True" not in trecho  # sem fundo colorido
    assert "254, 249, 195" not in trecho  # sem amarelinho
    assert "217, 119, 6" not in trecho  # sem borda ambar


def test_avisos_finais_todos_na_ultima_pagina():
    fonte = inspect.getsource(main._gerar_planilha_pdf)
    # Raul 16/12 19:04: avisos nao comecam colados no fim da
    # ultima semana nem se espalham; resumo do ciclo vem antes
    # e entrega/estrategia/seguranca/checklist fecham juntos,
    # numa pagina so, a ultima do PDF.
    ordem = ["# Resumo do ciclo em grade", "AVISOS FINAIS",
             "LEVE ESTE CICLO PARA O CALENDÁRIO E O RELÓGIO:",
             "ESTRATÉGIA DE PROVA, SONO E CONTINGÊNCIA:",
             "ORIENTAÇÕES DE SEGURANÇA E SINAIS DE ALERTA",
             "CHECKLIST SEMANAL DE PRONTIDÃO:",
             "# Converte o PDF"]
    posicoes = [fonte.index(t) for t in ordem]
    assert posicoes == sorted(posicoes), ordem
    assert fonte.count("AVISOS FINAIS") == 1
    # quebra obrigatoria imediatamente antes da pagina final
    trecho = fonte[fonte.index("# Avisos finais TODOS"):
                   fonte.index("# Entrega do ciclo:")]
    assert "pdf.add_page()" in trecho
    # nenhum bloco de aviso abre pagina propria depois disso
    final = fonte[fonte.index("# Avisos finais TODOS"):
                  fonte.index("# Converte o PDF")]
    assert final.count("pdf.add_page()") == 1
