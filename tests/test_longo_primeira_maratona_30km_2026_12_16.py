"""Opcao C + refinamento (Raul, 16/12/2026 19:16-19:17).

Primeira maratona se constroi ate 28-30 km: piso-alvo 28, meta
30 cheios, inclusive partindo de 40 km/semana e em 3 dias.
Trava real (dor, pausa, idade, ciclo curto, volume muito baixo)
nao finge prontidao: aviso explicito de bagagem incompleta.
"""
from datetime import date, timedelta

import main

DIAS = {
    3: ["Terça", "Quinta", "Domingo"],
    4: ["Terça", "Quinta", "Sábado", "Domingo"],
    5: ["Segunda", "Terça", "Quinta", "Sábado", "Domingo"],
    6: ["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
    7: ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"],
}


def _ficha(volume, dias, semanas=16, **kw):
    domingo = date.today() + timedelta(
        days=(6 - date.today().weekday()) % 7 + 7 * (semanas - 1))
    base = dict(
        codigo_acesso="TESTE-30KM", nome="Auditoria", distancia="42 km",
        tempo_atual="4:40:00", tempo_alvo="4:20:00", experiencia="Iniciante",
        volume_semanal=volume, data_prova=domingo.isoformat(),
        dias_treino=DIAS[dias], dia_longo="Domingo", idade=35,
        anos_corrida="menos_6m", fortalecimento="nao", lesao_12m="nao",
        maior_distancia="ate_5km", regularidade="quase_todas")
    base.update(kw)
    return main.FichaAluno(**base)


def _semanas(dados):
    out = []
    for s in dados["dados_pdf"][:-1]:
        vols = {t["Dia"]: float(t["Treino"].replace("km", ""))
                for t in s["treinos"]}
        out.append((s, vols))
    return out


def test_grade_iniciante_atinge_30_cheios():
    for volume in (40, 45, 50, 55):
        for dias in range(3, 8):
            dados = main._montar_dados_plano(_ficha(volume, dias), "TESTE-30KM")
            semanas = _semanas(dados)
            longo_max = max(v["Domingo"] for _s, v in semanas)
            assert longo_max == 30, (volume, dias, longo_max)
            # pelo menos uma exposicao >=28 antes do pico de 30
            assert sum(1 for _s, v in semanas if v["Domingo"] >= 28) >= 2
            # fracao da semana-pico honesta: nunca acima de 50%
            for s, v in semanas:
                if s["volume"]:
                    assert v["Domingo"] / s["volume"] <= 0.505, \
                        (volume, dias, s["semana"], v, s["volume"])
            # vespera protegida (<=30% do longo) quando existe
            pico_s, pico_v = max(semanas, key=lambda x: x[1]["Domingo"])
            if "Sábado" in pico_v:
                assert pico_v["Sábado"] <= 0.30 * pico_v["Domingo"] + 0.01
            # qualidade <=20% e retorno pos-descarga sem salto
            for s, _v in semanas:
                forte = (s["resumo_8020"] or {}).get("forte_pct", 0)
                assert forte <= 20.01, (volume, dias, s["semana"], forte)
            vols = [s["volume"] for s, _v in semanas]
            for retorno in (5, 9):
                assert vols[retorno - 1] / vols[retorno - 2] - 1 <= 0.167 + 0.01


def test_marcos_graduais_sem_salto():
    dados = main._montar_dados_plano(_ficha(45, 5), "TESTE-30KM")
    longos = [v["Domingo"] for _s, v in _semanas(dados)]
    maior = longos[0]
    for longo in longos:
        assert longo <= maior + 2.01, longos  # +2 km/exposicao
        maior = max(maior, longo)
    # descarga reduz sem colapsar (>=80% do maior ja feito)
    assert longos[3] >= 0.80 * max(longos[:3])
    assert longos[7] >= 0.80 * max(longos[:7])


def test_intermediario_primeira_maratona_sem_paradoxo():
    longos = {}
    for dias in range(3, 8):
        ficha = _ficha(55, dias, experiencia="Intermediário",
                       tempo_atual="3:50:00", tempo_alvo="3:30:00",
                       anos_corrida="2a_5a", fortalecimento="1x",
                       maior_distancia="15_21km")
        dados = main._montar_dados_plano(ficha, "TESTE-30KM")
        longos[dias] = max(v["Domingo"] for _s, v in _semanas(dados))
    assert min(longos.values()) >= 28, longos
    assert min(longos[5], longos[6], longos[7]) >= longos[4], longos


def test_trava_real_aviso_bagagem_incompleta():
    casos = [
        _ficha(45, 5, dor_atual=True),
        _ficha(45, 5, pausa_recente="mais_14d"),
        _ficha(45, 5, idade=72),
        # ciclo de 13 semanas exibidas = prova a 13 semanas exatas
        # (prazo minimo da maratona, alinhado em 16/12).
        _ficha(40, 5, data_prova=(date.today() + timedelta(weeks=13)).isoformat()),
        _ficha(30, 5),
    ]
    for ficha in casos:
        semanas = 13 if ficha.volume_semanal == 40 else 16
        avisos = main.avisos_do_plano(ficha, semanas)
        assert any("bagagem" in a and "28-30 km" in a for a in avisos), avisos
        dados = main._montar_dados_plano(ficha, "TESTE-30KM")
        longo_max = max(v["Domingo"] for _s, v in _semanas(dados))
        assert longo_max < 28, (ficha, longo_max)


def test_idade_60_meta_28_sem_forcar_30():
    dados = main._montar_dados_plano(_ficha(45, 5, idade=65), "TESTE-30KM")
    longo_max = max(v["Domingo"] for _s, v in _semanas(dados))
    assert 28 <= longo_max <= 30, longo_max


def test_declarado_errado_nao_congela_construcao():
    for declarada in (10, 45):
        ficha = _ficha(45, 5, maior_sessao_30d_km=declarada)
        dados = main._montar_dados_plano(ficha, "TESTE-30KM")
        longos = [v["Domingo"] for _s, v in _semanas(dados)]
        assert max(longos) == 30, (declarada, longos)
        assert longos[0] <= 20, (declarada, longos)  # inflado nao salta


def test_fartlek_descanso_explicito_no_pdf():
    blocos = main._blocos_enxutos(
        "2,9km Aq progressivo (06:27 a 06:58/km · 8,6–9,3 km/h) + "
        "Fartlek Progressivo: 8x 500m em Z3 (05:22 a 05:42/km · "
        "10,5–11,2 km/h), cada trecho um pouco mais firme, "
        "c/ 1' leve entre trechos + 1km Desaq (06:27 a 06:58/km · 8,6–9,3 km/h)",
        "10km", "05:50 a 06:27/km · 9,3–10,3 km/h")
    texto = "\n".join(blocos)
    assert "c/ " not in texto
    assert "descanso de 1 minuto trotando leve" in texto
