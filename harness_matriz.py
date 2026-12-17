"""Harness de matriz/invariantes (porteira do CI).

Antes o passo do CI era `if [ -f harness_matriz.py ]` e o arquivo
não existia: no-op silencioso. Agora o arquivo existe, o CI chama
direto e qualquer violação derruba o build (exit != 0).
"""
import sys
from datetime import date, timedelta

import main

# tempos por distância (pace plausível p/ cada prova)
TEMPOS = {
    "5 km": [("0:32:00", "0:28:00"), ("0:25:00", "0:23:00"), ("0:20:00", "0:19:00")],
    "10 km": [("1:08:00", "1:00:00"), ("0:52:00", "0:48:00"), ("0:42:00", "0:40:00")],
    "15 km": [("1:45:00", "1:35:00"), ("1:20:00", "1:14:00"), ("1:05:00", "1:02:00")],
    "21 km": [("2:30:00", "2:15:00"), ("1:50:00", "1:42:00"), ("1:30:00", "1:26:00")],
    "42 km": [("5:20:00", "4:50:00"), ("3:55:00", "3:40:00"), ("3:10:00", "3:02:00")],
}
PERFIS = [
    dict(experiencia="Iniciante", volume_semanal=25,
         anos_corrida="comecando", maior_distancia="ate_5km"),
    dict(experiencia="Intermediário", volume_semanal=45,
         anos_corrida="2a_5a", maior_distancia="15_21km"),
    dict(experiencia="Avançado", volume_semanal=70,
         anos_corrida="mais_5a", maior_distancia="maratona_mais"),
]
DIAS = [["Terça", "Quinta", "Domingo"],
        ["Terça", "Quinta", "Sábado", "Domingo"],
        ["Segunda", "Terça", "Quinta", "Sexta", "Domingo"]]


def main_harness():
    violacoes, planos = [], 0
    for distancia in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
        for idx, perfil in enumerate(PERFIS):
            for dias in DIAS:
                ficha = main.FichaAluno(
                    codigo_acesso="HARNESS", nome="Harness",
                    distancia=distancia, idade=35,
                    data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
                    dias_treino=dias, dia_longo=dias[-1],
                    fortalecimento="1x", lesao_12m="nao",
                    regularidade="quase_todas",
                    tempo_atual=TEMPOS[distancia][idx][0],
                    tempo_alvo=TEMPOS[distancia][idx][1], **perfil)
                plano = main._montar_dados_plano(ficha, "HARNESS")
                planos += 1
                for v in plano.get("invariantes_violacoes") or []:
                    violacoes.append(f"{distancia}/{perfil['experiencia']}"
                                     f"/{len(dias)}d: {v}")
                if not (plano.get("snapshot") or {}).get("hash"):
                    violacoes.append(f"{distancia}: snapshot sem hash")
    print(f"harness: {planos} planos, {len(violacoes)} violações")
    for v in violacoes[:20]:
        print("VIOLAÇÃO:", v)
    return 1 if violacoes else 0


if __name__ == "__main__":
    sys.exit(main_harness())
