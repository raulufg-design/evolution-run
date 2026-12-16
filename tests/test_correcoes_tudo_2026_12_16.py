"""Correcoes da auditoria completa (Raul 16/12 19:56: corrigir tudo).

1. Dor/pausa reduzem o longo em TODAS as distancias (meia perf com
   dor mantinha 24 km, igual sem dor).
2. Polimento 3 dias leve, mantendo 4 semanas contando a prova.
3. Prazo minimo maratona 13 semanas declarado = validado.
4. Intermediario sem maior distancia entra na construcao 28-30 km.
5. Performance 3d teto 26 explicitado; 4d constroi 32-34 com aviso.
"""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

import main

DIAS = {3: ["Terça", "Quinta", "Domingo"],
        4: ["Terça", "Quinta", "Sábado", "Domingo"],
        5: ["Segunda", "Terça", "Quinta", "Sábado", "Domingo"]}


def ficha(dist, exp, vol, dias, semanas=16, atual="1:32:00",
          alvo="1:24:00", **kw):
    domingo = date.today() + timedelta(
        days=(6 - date.today().weekday()) % 7 + 7 * (semanas - 1))
    base = dict(codigo_acesso="EVO-TEST-0001", nome="Prova",
                distancia=dist, tempo_atual=atual, tempo_alvo=alvo,
                experiencia=exp, volume_semanal=vol,
                data_prova=domingo.isoformat(), dias_treino=DIAS[dias],
                dia_longo="Domingo", idade=35, anos_corrida="mais_5a",
                fortalecimento="2x_mais", lesao_12m="nao",
                maior_distancia="maratona_mais",
                regularidade="quase_todas")
    base.update(kw)
    return main.FichaAluno(**base)


def longos_e_vols(f):
    dados = main._montar_dados_plano(f, "EVO-TEST-0001")
    longos, vols = [], []
    for s in dados["dados_pdf"]:
        v = {t["Dia"]: float(t["Treino"].replace("km", ""))
             for t in s["treinos"] if "PROVA" not in t["Treino"]}
        longos.append(v.get("Domingo", 0))
        vols.append(s["volume"])
    return dados, longos, vols


@pytest.mark.parametrize("dist,atual,alvo,vol", [
    ("5 km", "0:19:00", "0:17:30", 55),
    ("10 km", "0:40:00", "0:36:00", 65),
    ("15 km", "1:02:00", "0:56:00", 70),
    ("21 km", "1:32:00", "1:24:00", 75),
    ("42 km", "3:04:00", "2:58:00", 85),
])
def test_dor_e_pausa_reduzem_longo_todas_distancias(dist, atual, alvo, vol):
    _, sem, _ = longos_e_vols(ficha(dist, "Avançado", vol, 5,
                                    atual=atual, alvo=alvo))
    dados_dor, dor, _ = longos_e_vols(ficha(
        dist, "Avançado", vol, 5, atual=atual, alvo=alvo, dor_atual=True))
    _, pausa, _ = longos_e_vols(ficha(
        dist, "Avançado", vol, 5, atual=atual, alvo=alvo,
        pausa_recente="mais_14d"))
    assert max(dor[:-1]) <= main.TETO_LONGAO_DOR_KM[dist]
    assert max(dor[:-1]) < max(sem[:-1])
    assert max(pausa[:-1]) <= main.TETO_LONGAO_PAUSA_KM[dist]
    assert max(pausa[:-1]) < max(sem[:-1])
    assert any("dor atual" in a and "limitado" in a
               for a in dados_dor["avisos"])


def test_meia_performance_com_dor_nao_mantem_24km():
    _, dor, _ = longos_e_vols(ficha("21 km", "Avançado", 75, 5,
                                    dor_atual=True))
    assert max(dor[:-1]) == 20


def test_polimento_3_dias_leve_mantendo_4_semanas():
    dados, longos, vols = longos_e_vols(ficha(
        "42 km", "Iniciante", 45, 3, atual="4:40:00", alvo="4:20:00",
        anos_corrida="menos_6m", maior_distancia="15_21km"))
    pol = [s for s in dados["dados_pdf"] if "Polimento" in s["fase"]]
    assert len(pol) == 4  # contando a prova (Raul)
    assert max(longos[:-1]) == 30
    # Antes: longos do polimento 21/18/14 e vols 52/44/33.
    assert longos[-4:-1] == [19, 16, 11]
    assert vols[-4:-1] == [47, 38, 26]


def test_prazo_minimo_maratona_13_declarado_e_validado():
    assert main.PRAZO_MINIMO_SEMANAS["42 km"] == 13
    with pytest.raises(ValidationError):
        ficha("42 km", "Intermediário", 55, 5, semanas=12,
              atual="3:50:00", alvo="3:30:00",
              data_prova=(date.today() + timedelta(weeks=12)).isoformat())
    ficha("42 km", "Intermediário", 55, 5, semanas=13,
          atual="3:50:00", alvo="3:30:00",
          data_prova=(date.today() + timedelta(weeks=13)).isoformat())


def test_intermediario_sem_maior_distancia_entra_na_construcao():
    f = ficha("42 km", "Intermediário", 55, 5, atual="3:50:00",
              alvo="3:30:00", maior_distancia=None)
    construcao = main.construcao_primeira_maratona(f, 16)
    assert construcao["aplicavel"] and construcao["alvo_km"] == 30
    _, longos, _ = longos_e_vols(f)
    assert max(longos[:-1]) == 30


def test_performance_3_e_4_dias_limite_explicito():
    dados3, longos3, _ = longos_e_vols(ficha(
        "42 km", "Avançado", 85, 3, atual="3:04:00", alvo="2:58:00",
        maior_sessao_30d_km=28))
    assert max(longos3[:-1]) == 26
    assert any("teto real de durabilidade" in a for a in dados3["avisos"])
    dados4, longos4, vols4 = longos_e_vols(ficha(
        "42 km", "Avançado", 85, 4, atual="3:04:00", alvo="2:58:00",
        maior_sessao_30d_km=28))
    assert max(longos4[:-1]) >= 32
    assert any("4 dias/semana" in a and "32-34" in a
               for a in dados4["avisos"])
    # Qualidade continua <=20% na semana-pico de 4 dias.
    pico = max(dados4["dados_pdf"][:-1], key=lambda s: s["volume"])
    assert pico["resumo_8020"]["qualidade_pct"] <= 20
