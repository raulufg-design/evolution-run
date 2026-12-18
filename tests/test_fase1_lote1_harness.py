"""Fase 1, Lote 1 (17/12): harness da Fase 0 promovido a teste
permanente (versao reduzida para CI) + regressoes dedicadas de
V1/V2/V3.

- V1: alvo da primeira maratona promulgado ja limitado pela
  duracao segura; aviso honesto quando o viavel e < 28 km.
- V2: progressao (teto +14%) sobre o volume EXIBIDO.
- V3: taper sobre o pico EXIBIDO (1a semana de polimento abre
  abaixo do pico exibido).

Grade reduzida: 5 distancias x 3 niveis x 3 conjuntos de dias x
2 fatores de volume x 2 dor x 2 ciclos = 360 planos, com as
invariantes de seguranca/coerencia do harness da Fase 0. A grade
completa (2.880) roda fora do CI (trabalho_fase1/run_baseline.py
na previa; relatorio da Fase 1).
"""
import re
from datetime import date, timedelta

import main

TEMPOS = {
    "5 km": [("0:32:00", "0:28:00"), ("0:25:00", "0:23:00"), ("0:20:00", "0:19:00")],
    "10 km": [("1:08:00", "1:00:00"), ("0:52:00", "0:48:00"), ("0:42:00", "0:40:00")],
    "15 km": [("1:45:00", "1:35:00"), ("1:20:00", "1:14:00"), ("1:05:00", "1:02:00")],
    "21 km": [("2:30:00", "2:15:00"), ("1:50:00", "1:42:00"), ("1:30:00", "1:26:00")],
    "42 km": [("5:20:00", "4:50:00"), ("3:55:00", "3:40:00"), ("3:10:00", "3:02:00")],
}
NIVEIS = [
    dict(experiencia="Iniciante", anos_corrida="comecando", maior_distancia="ate_5km"),
    dict(experiencia="Intermediário", anos_corrida="2a_5a", maior_distancia="15_21km"),
    dict(experiencia="Avançado", anos_corrida="mais_5a", maior_distancia="maratona_mais"),
]
VOLUMES_BASE = {"Iniciante": 25, "Intermediário": 45, "Avançado": 70}
SETS_DIAS = {
    2: ["Terça", "Domingo"],
    4: ["Terça", "Quinta", "Sábado", "Domingo"],
    7: ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"],
}


def _ficha(dist, idx, n_dias, dias, fator_vol, dor, semanas, sessao30=12.0):
    nivel = NIVEIS[idx]
    vol = max(10, round(VOLUMES_BASE[nivel["experiencia"]] * fator_vol))
    vol = max(vol, n_dias + 2)
    return main.FichaAluno(
        codigo_acesso="FASE1", nome="Fase Um", distancia=dist, idade=35,
        data_prova=(date.today() + timedelta(weeks=semanas)).isoformat(),
        dias_treino=dias, dia_longo="Domingo",
        fortalecimento="1x", lesao_12m="com_dor" if dor else "nao",
        regularidade="quase_todas",
        tempo_atual=TEMPOS[dist][idx][0], tempo_alvo=TEMPOS[dist][idx][1],
        volume_semanal=vol, dor_atual=dor,
        tipo_dor="muscular" if dor else "nenhuma",
        dor_escala=4 if dor else 0,
        maior_sessao_30d_km=sessao30, **nivel)


def _parse_km(treino):
    m = re.match(r"([\d.,]+)\s*km", str(treino))
    return float(m.group(1).replace(",", ".")) if m else None


def _checar_plano(plano, ficha):
    """Invariantes do harness Fase 0; devolve lista de violacoes."""
    viol = []
    n_dias = len(ficha.dias_treino)
    dist = ficha.distancia
    semanas = plano["dados_pdf"]
    if not (plano.get("snapshot") or {}).get("hash"):
        viol.append("sem_hash")
    vols = []
    maior_longo = 0.0
    for sem in semanas:
        eh_prova = sem.get("semana") == plano["semanas_totais"]
        ativos = [t for t in sem["treinos"]
                  if not str(t["Estrutura"]).startswith("Descanso")
                  and "PROVA" not in str(t["Treino"])]
        soma = 0.0
        longo_sem = 0.0
        for tr in ativos:
            km = _parse_km(tr["Treino"])
            if km is None:
                viol.append(f"treino_sem_km sem {sem['semana']}")
                continue
            if km <= 0:
                viol.append(f"treino_nao_positivo sem {sem['semana']}")
            soma += km
            if tr["Dia"] == ficha.dia_longo:
                longo_sem = km
        if abs(soma - sem["volume"]) > max(1.0, 0.06 * sem["volume"]):
            viol.append(f"soma_volume sem {sem['semana']}")
        if not eh_prova and longo_sem > main.TETO_LONGAO_KM[dist] + 0.51:
            viol.append(f"teto_longo sem {sem['semana']}")
        maior_longo = max(maior_longo, longo_sem if not eh_prova else 0)
        r = sem["resumo_8020"]
        if not eh_prova and sem["semana"] < plano["semanas_totais"]:
            if r.get("qualidade_pct", 0) > 25:
                viol.append(f"qualidade_pct sem {sem['semana']}")
            teto_est = 1 if n_dias <= 4 else 2
            if r.get("estimulos_qualidade", 0) > teto_est:
                viol.append(f"estimulos sem {sem['semana']}")
        vols.append((sem["semana"], sem["volume"], sem["fase"]))
    for (n1, v1, f1), (n2, v2, f2) in zip(vols, vols[1:]):
        if "Polimento" in f2 or "Polimento" in f1:
            continue
        if v1 > 0 and v2 > v1 * 1.15 + 1.0:
            viol.append(f"progressao_volume {n1}->{n2}: {v1}->{v2}")
    pol = [(n, v) for n, v, f in vols if "Polimento" in f]
    pre = [v for n, v, f in vols if "Polimento" not in f]
    if pol and pre and pol[0][1] >= max(pre):
        viol.append(f"taper_nao_reduz_inicio: {pol[0][1]} >= {max(pre)}")
    if dist == "42 km" and ficha.experiencia == "Iniciante" and not ficha.dor_atual:
        cons = main.construcao_primeira_maratona(ficha, plano["semanas_totais"])
        if cons["aplicavel"] and not cons["bloqueado"] and maior_longo < 27.5:
            viol.append(f"primeira_maratona_longo: {maior_longo} < 28")
    return viol


def test_grade_reduzida_sem_violacoes():
    falhas = []
    n = 0
    for dist in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
        for idx in range(3):
            for n_dias, dias in SETS_DIAS.items():
                for fator_vol in (0.7, 1.4):
                    for dor in (False, True):
                        for semanas in (16, 24):
                            ficha = _ficha(dist, idx, n_dias, dias,
                                           fator_vol, dor, semanas)
                            plano = main._montar_dados_plano(ficha, "FASE1")
                            n += 1
                            for v in _checar_plano(plano, ficha):
                                falhas.append(
                                    f"{dist}/{ficha.experiencia}/{n_dias}d/"
                                    f"vol{ficha.volume_semanal}/dor={dor}/"
                                    f"{semanas}sem: {v}")
    assert n == 360
    assert falhas == [], "\n".join(falhas[:20])


def test_v1_iniciante_lento_bloqueado_com_aviso_honesto():
    ficha = _ficha("42 km", 0, 3, ["Terça", "Quinta", "Domingo"],
                   1.4, False, 16)
    ficha.volume_semanal = 35
    cons = main.construcao_primeira_maratona(ficha, 16)
    assert cons["aplicavel"] and cons["bloqueado"] is True
    # alvo promulgado = viavel por duracao (3h50 no pace leve)
    assert cons["alvo_km"] == 26
    assert "28-30 km" in cons["aviso"]
    assert "em torno de 26 km" in cons["aviso"]


def test_v1_iniciante_com_ritmo_para_28_30_entrega_pico():
    ficha = main.FichaAluno(
        codigo_acesso="FASE1", nome="Fase Um", distancia="42 km", idade=35,
        data_prova=(date.today() + timedelta(weeks=24)).isoformat(),
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas", tempo_atual="4:30:00",
        tempo_alvo="4:10:00", volume_semanal=45, dor_atual=False,
        tipo_dor="nenhuma", dor_escala=0, maior_sessao_30d_km=16.0,
        experiencia="Iniciante", anos_corrida="comecando",
        maior_distancia="ate_5km")
    cons = main.construcao_primeira_maratona(ficha, 24)
    assert cons["aplicavel"] and cons["bloqueado"] is False
    assert cons["alvo_km"] == 30
    plano = main._montar_dados_plano(ficha, "FASE1")
    maior = 0.0
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            if tr["Dia"] == "Domingo":
                km = _parse_km(tr["Treino"])
                if km:
                    maior = max(maior, km)
    assert maior >= 27.5, f"pico de longo exibido {maior} < 28 prometido"


def test_v2_progressao_sobre_volume_exibido():
    # Caso medido na Fase 0: 15 km/Iniciante/2d/vol35/16sem saltava
    # +19-21% no volume exibido em semanas isoladas.
    ficha = _ficha("15 km", 0, 2, SETS_DIAS[2], 1.4, False, 16)
    ficha.volume_semanal = 35
    plano = main._montar_dados_plano(ficha, "FASE1")
    vols = [(s["semana"], s["volume"], s["fase"])
            for s in plano["dados_pdf"]]
    for (n1, v1, f1), (n2, v2, f2) in zip(vols, vols[1:]):
        if "Polimento" in f1 or "Polimento" in f2:
            continue
        assert v2 <= v1 * 1.14 + 1.0, \
            f"sem {n1}->{n2}: {v1} -> {v2} exibidos"


def test_v3_taper_sobre_pico_exibido():
    # Caso medido na Fase 0: 42 km/Intermediario/4d/vol63/24sem --
    # polimento comecava com o mesmo volume exibido do pico (74).
    ficha = _ficha("42 km", 1, 4, SETS_DIAS[4], 1.4, False, 24)
    ficha.volume_semanal = 63
    plano = main._montar_dados_plano(ficha, "FASE1")
    vols = [(s["semana"], s["volume"], s["fase"])
            for s in plano["dados_pdf"]]
    pol = [(n, v) for n, v, f in vols if "Polimento" in f]
    pre = [v for n, v, f in vols if "Polimento" not in f]
    assert pol and pre
    assert pol[0][1] < max(pre), \
        f"polimento comeca {pol[0][1]} >= pico exibido {max(pre)}"
