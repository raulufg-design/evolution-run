"""Travas da correcao de distribuicao (Raul, 16/12/2026).

Longo de maratona progride por marcos ate 32 (1a maratona) /
34 (performance) quando volume/dias/historico sustentam,
aliviando dias comuns e vespera; excedente da trava nao incha
a semana; vespera protegida; sem aq/desaq de enchimento.
"""
from datetime import date, timedelta
from types import SimpleNamespace

import main


def _ficha_sub3(dias):
    domingo = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 + 7 * 15)
    return main.FichaAluno(
        codigo_acesso="TESTE-DIST", nome="Auditoria", distancia="42 km",
        tempo_atual="3:04:00", tempo_alvo="2:58:00", experiencia="Avançado",
        volume_semanal=85, data_prova=domingo.isoformat(), dias_treino=dias,
        dia_longo="Domingo", idade=35, anos_corrida="mais_5a",
        fortalecimento="2x_mais", lesao_12m="nao",
        maior_distancia="maratona_mais", regularidade="quase_todas",
        maior_sessao_30d_km=28)


def _longos(dados):
    out = []
    for s in dados["dados_pdf"]:
        for t in s["treinos"]:
            if t["Dia"] == "Domingo" and "PROVA" not in t["Treino"]:
                out.append(float(t["Treino"].replace("km", "")))
    return out


def test_sub3_6_e_7_dias_longo_chega_a_34_por_marcos():
    for dias in (["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
                 ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]):
        dados = main._montar_dados_plano(_ficha_sub3(dias), "TESTE-DIST")
        longos = _longos(dados)
        assert max(longos) == 34, longos
        # marcos espacados: 28 -> 30 -> 32 -> 34, sem salto >10%
        marcos = [l for l in longos if l >= 28]
        assert 30 in marcos and 32 in marcos
        pico = 28
        for b in longos:
            # salto novo <=10% sobre o maior ja alcancado;
            # retorno pos-descarga ao pico feito nao e salto
            assert b <= pico * 1.11 + 0.01, longos
            pico = max(pico, b)


def test_sub3_vespera_protegida_na_semana_pico():
    dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
    dados = main._montar_dados_plano(_ficha_sub3(dias), "TESTE-DIST")
    pico = max(dados["dados_pdf"][:12], key=lambda s: s["volume"])
    vols = {t["Dia"]: float(t["Treino"].replace("km", "")) for t in pico["treinos"]}
    assert vols["Domingo"] == 34
    assert vols["Sábado"] <= 0.45 * vols["Domingo"] + 1
    assert vols["Sábado"] < min(v for d, v in vols.items()
                                if d not in ("Sábado", "Domingo") and v > 0) + 1


def test_trava_pico_nao_incha_dias_comuns():
    vols = {"Segunda": 7, "Terça": 7, "Quinta": 7, "Sábado": 7, "Domingo": 13}
    novos, info = main.aplicar_trava_pico_sessao(vols, 8)
    assert novos["Domingo"] == 8  # teto 8*1.1=8
    assert novos["Sábado"] == 7 and novos["Segunda"] == 7
    assert info["semana_ponte"] is True


def test_admin_alvo_ciclo_separado_do_teto_semana():
    ficha = SimpleNamespace(distancia="42 km", experiencia="Avançado",
                            volume_semanal=85, dias_treino=["Segunda"] * 6,
                            dia_longo="Domingo", dor_atual=False,
                            lesao_12m=None, idade=35, pausa_recente=None,
                            maior_sessao_30d_km=28)
    a = main.administracao_longao_cerebro(
        ficha, "Fase Específica", 5, False, 316, 32, volume_semana=105)
    assert a["alvo_km"] == 34 and a["piso_km"] == 34
    b = main.administracao_longao_cerebro(
        ficha, "Base Aeróbica", 12, False, 316, 28, volume_semana=85)
    assert b["piso_km"] == 28  # base mantem, nao salta
    c = main.administracao_longao_cerebro(
        ficha, "Fase Específica", 5, False, 316, 32, volume_semana=60)
    assert c["piso_km"] <= 21  # suporte de volume segura


def test_sem_strides_depois_do_longo():
    dados = main._montar_dados_plano(
        _ficha_sub3(["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"]),
        "TESTE-DIST")
    for s in dados["dados_pdf"]:
        for t in s["treinos"]:
            if t["Dia"] == "Domingo" and "PROVA" not in t["Treino"]:
                assert "strides" not in t["Estrutura"]


def test_maior_sessao_errada_nao_congela_ciclo():
    # Compra unica: maior sessao informada baixa/errada (10 km
    # com 85 km/semana) nao pode travar o longo por 16 semanas.
    ficha = _ficha_sub3(["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"])
    ficha.maior_sessao_30d_km = 10
    dados = main._montar_dados_plano(ficha, "TESTE-DIST")
    assert max(_longos(dados)) >= 32


def test_iniciante_sem_salto_perigoso():
    domingo = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 + 7 * 15)
    ficha = main.FichaAluno(
        codigo_acesso="TESTE-DIST", nome="Auditoria", distancia="5 km",
        tempo_atual="0:35:00", tempo_alvo="0:30:00", experiencia="Iniciante",
        volume_semanal=15, data_prova=domingo.isoformat(),
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"], dia_longo="Domingo",
        idade=35, anos_corrida="menos_6m", fortalecimento="nao",
        lesao_12m="nao", maior_distancia="ate_5km",
        regularidade="quase_todas", maior_sessao_30d_km=6)
    dados = main._montar_dados_plano(ficha, "TESTE-DIST")
    longos = _longos(dados)
    assert max(longos) <= 8
    for a, b in zip(longos, longos[1:]):
        assert b <= a + 1.01


def test_semana1_nunca_na_pagina_de_abertura():
    # Trava de layout (Raul 16/12): quebra obrigatoria antes da
    # Semana 1 no gerador do PDF.
    import inspect
    fonte = inspect.getsource(main._gerar_planilha_pdf)
    trecho = fonte[fonte.index("# Listagem dos Treinos"):]
    assert "pdf.add_page()" in trecho.split("for sem_info in dados_pdf")[0]


def test_polimento_21_e_42_quatro_semanas_contando_prova():
    # Raul 16/12: meia/maratona 4 semanas de polimento JA
    # contando a semana da prova; 5/10/15 ficam com 2.
    assert main.semanas_polimento_por_distancia("21 km") == 4
    assert main.semanas_polimento_por_distancia("42 km") == 4
    for d in ("5 km", "10 km", "15 km"):
        assert main.semanas_polimento_por_distancia(d) == 2
    for dist in ("21 km", "42 km", "10 km"):
        semanas = main.planejar_semanas(60, 16, dist, "Intermediário",
                                       n_dias=5)
        pol = [s for s in semanas if "Polimento" in s["fase"]]
        esperado = 4 if dist in ("21 km", "42 km") else 2
        assert len(pol) == esperado, (dist, pol)
        assert pol[-1]["semana_prova"] is True  # prova dentro da conta


def test_ancora_trava_limitada_dado_nao_verificavel():
    # Reavaliacao 16/12: declarado baixo nao congela, declarado
    # inflado nao autoriza salto; ancora fica em 90-110% da
    # estimativa pelo volume/distancia (maratona 85 km -> ~29,8 km;
    # fracao nao cai com mais dias, senao volta o paradoxo).
    dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
    for declarada, teto in ((10, 27), (20, 27), (45, 33), (60, 33)):
        ficha = _ficha_sub3(dias)
        ficha.maior_sessao_30d_km = declarada
        ancora, _ = main.maior_sessao_inicial_estimada(ficha)
        assert ancora <= teto, (declarada, ancora)
        assert ancora >= 26, (declarada, ancora)
    ficha = _ficha_sub3(dias)  # declarado plausivel e respeitado
    assert main.maior_sessao_inicial_estimada(ficha)[0] == 28


def test_declarado_inflado_nao_comeca_no_pico():
    dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
    ficha = _ficha_sub3(dias)
    ficha.maior_sessao_30d_km = 45  # nao verificavel
    dados = main._montar_dados_plano(ficha, "TESTE-DIST")
    longos = _longos(dados)
    assert longos[0] <= 31, longos
    assert max(longos) == 34, longos
