"""Harness de matriz/invariantes (porteira do CI).

Antes o passo do CI era `if [ -f harness_matriz.py ]` e o arquivo
não existia: no-op silencioso. Agora o arquivo existe, o CI chama
direto e qualquer violação derruba o build (exit != 0).

Bloco 4 (F6/A6): a grade cresceu de 45 para 312 planos e a data de
referência foi CONGELADA nos dois lados (fichas e `main.date`) —
antes a prova era sempre "hoje + 20 semanas", o artefato testado
mudava a cada domingo e a cobertura era 1,56% da grade ampla da
bateria. Agora: grade principal 5 distâncias × 3 perfis × 5
conjuntos de dias × 2 janelas de prova (12 e 20 semanas) = 150;
a mesma grade com outro eixo de perfil (52 anos, regularidade
"metade", sem fortalecimento) = +150; fatia L6/L7 com terreno
montanhoso + tetos de tempo = +12. Total: 312 planos, sempre os
mesmos, em qualquer dia em que o CI rodar.
"""
import sys
from datetime import date, timedelta

import main

# Data de referência congelada (a mesma régua do Item 4 da suíte):
# 2026-12-18 foi uma sexta-feira; as janelas de 12 e 20 semanas
# caem em domingos válidos a partir dela.
_HOJE_CONGELADO = date(2026, 12, 18)


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return cls(_HOJE_CONGELADO.year, _HOJE_CONGELADO.month,
                   _HOJE_CONGELADO.day)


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
DIAS = [["Terça", "Quinta"],
        ["Terça", "Quinta", "Domingo"],
        ["Terça", "Quinta", "Sábado", "Domingo"],
        ["Segunda", "Quarta", "Sexta", "Domingo"],
        ["Segunda", "Terça", "Quinta", "Sexta", "Domingo"]]
JANELAS_SEMANAS = [12, 20]


def _janelas(distancia):
    """Janelas válidas por distância (F9: 42 km exige >= 13 semanas).

    A janela curta da maratona é 14 — 12 seria recusa honesta do
    validador, não violação; o harness testa planos entregues.
    """
    if distancia == "42 km":
        return [14, 20]
    return JANELAS_SEMANAS


def _rodar(distancia, idx, perfil, dias, semanas, idade=35,
           regularidade="quase_todas", fortalecimento="1x", **extras):
    ficha = main.FichaAluno(
        codigo_acesso="HARNESS", nome="Harness",
        distancia=distancia, idade=idade,
        data_prova=(_HOJE_CONGELADO
                    + timedelta(weeks=semanas)).isoformat(),
        dias_treino=dias, dia_longo=dias[-1],
        fortalecimento=fortalecimento, lesao_12m="nao",
        regularidade=regularidade,
        tempo_atual=TEMPOS[distancia][idx][0],
        tempo_alvo=TEMPOS[distancia][idx][1], **perfil, **extras)
    plano = main._montar_dados_plano(ficha, "HARNESS")
    violacoes = [
        f"{distancia}/{perfil['experiencia']}/{len(dias)}d"
        f"/{semanas}sem{extras}: {v}"
        for v in plano.get("invariantes_violacoes") or []]
    if not (plano.get("snapshot") or {}).get("hash"):
        violacoes.append(f"{distancia}: snapshot sem hash")
    return violacoes


def main_harness():
    # Congela o relógio do motor também: os dois lados da régua —
    # e RESTAURA ao sair (try/finally): quem chama o harness em
    # processo (a suíte) não pode herdar o relógio congelado
    # (causa A do CI vermelho de 22/12: 6 testes contaminados na
    # corrida de processo único do pytest).
    _date_original = main.date
    main.date = _DataCongelada
    try:
        violacoes, planos = [], 0
        for distancia in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
            for idx, perfil in enumerate(PERFIS):
                for dias in DIAS:
                    for semanas in _janelas(distancia):
                        violacoes += _rodar(distancia, idx, perfil,
                                            dias, semanas)
                        planos += 1
        # Mesma grade, outro eixo de perfil: 52 anos, regularidade
        # "metade", sem fortalecimento (+150).
        for distancia in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
            for idx, perfil in enumerate(PERFIS):
                for dias in DIAS:
                    for semanas in _janelas(distancia):
                        violacoes += _rodar(
                            distancia, idx, perfil, dias, semanas,
                            idade=52, regularidade="metade",
                            fortalecimento="nao")
                        planos += 1
        # Fatia L6/L7: terreno montanhoso + tetos de tempo ligados (+12).
        for distancia in ["10 km", "21 km", "42 km"]:
            for idx, perfil in enumerate(PERFIS[:2]):
                for dias in DIAS[:2]:
                    for semanas in _janelas(distancia)[:1]:
                        violacoes += _rodar(
                            distancia, idx, perfil, dias, semanas,
                            terreno="montanhoso",
                            tempo_max_sessao_min=90,
                            tempo_max_longo_min=150)
                        planos += 1
        print(f"harness: {planos} planos, {len(violacoes)} violações")
        for v in violacoes[:20]:
            print("VIOLAÇÃO:", v)
        return 1 if violacoes else 0
    finally:
        main.date = _date_original

if __name__ == "__main__":
    sys.exit(main_harness())
