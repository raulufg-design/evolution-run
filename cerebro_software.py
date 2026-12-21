"""Cérebro como software (nascido como prévia em 16/12; release
1.2.0 na Fase 1, 17/12).

Núcleo puro, sem I/O e sem FastAPI: recebe dicts do plano já
montado e devolve invariantes, snapshot versionado, errata,
trilha de decisão e log observável sem segredo. A borda
(main.py: HTTP, PDF, banco, e-mail) chama isto; isto nunca
chama a borda. É o primeiro corte da separação núcleo x
borda sem reescrever o motor que já vende.
"""
import hashlib
import json
import re

# Versionamento do motor: toda mudança de regra sobe a versão;
# snapshot comprado guarda a versão que o gerou para sempre.
# Changelog de regras:
# - 1.0.0: motor inicial.
# - 1.1.0-previa: cerebro como software (snapshot, invariantes,
#   errata, trilha) em previa, 16/12.
# - 1.2.0 (Fase 1, Lote 1, 17/12): V1 alvo da primeira maratona
#   promulgado ja limitado pela duracao segura (aviso honesto
#   quando < 28 km); V2 trava de progressao (+14%) sobre o volume
#   EXIBIDO; V3 taper calculado sobre o pico EXIBIDO. Release:
#   sai o rotulo "previa" de producao (lacuna L5 da Fase 0).
# - 1.3.0 (Fase 1, Lote 2, 17/12, PUBLICADA em 17/12/2026 no commit a2fad5f): L6
#   terreno predominante (fator de tempo estimado + estimulo de
#   subida textual + orientacao; sem altimetria real, nao altera
#   dose/volume/pace-alvo); L7 tempo maximo por sessao como trava
#   sobre a duracao ESTIMADA do EXIBIDO (padrao V1: reduz/bloqueia
#   com aviso honesto, nunca estoura em silencio). Campos novos
#   opcionais: sem eles, o plano sai identico ao da 1.2.0.
# - 1.4.0 (Fase 1, Lote 3, 18/12, PUBLICADA em 18/12/2026 no commit 0b22632): refino
#   cirurgico da L7 — o teto de tempo corta SOMENTE a sessao que
#   estoura, dentro da propria montagem (passagem unica, sem
#   remontar a semana, sem redistribuir o km cortado e sem
#   consumir rng extra): as demais sessoes do plano saem byte a
#   byte iguais as do plano sem teto. A trava em si (formula da
#   duracao estimada, pisos, bloqueio honesto, avisos) nao muda;
#   sem os campos de teto, o plano sai identico ao da 1.3.0.
# - 1.5.0 (Bloco 5, lote da monotonia): selecao de estimulos e de
#   variantes de texto passa a enxergar a forma ENTREGUE — O2
#   filtra o pool primario pela forma pos-teto contra as 2 ultimas
#   formas entregues (a memoria antiga comparava a escolha do
#   banco e a reescrita de dose colapsava formatos distintos na
#   mesma forma lida pelo aluno); O3 sorteia as variantes da
#   rodagem leve sem reposicao POR SEMANA entregue (a memoria por
#   chamada falhava nas remontagens V2/V3). Nenhuma dose, volume,
#   progressao ou regra muda: mudam qual formato dentre os
#   elegiveis e qual frase dentre as existentes. Medido na grade
#   da Bateria Aleatoria (1.952 planos): semanas consecutivas
#   identicas 260 planos -> 0; rep3 verificado 85 -> 65 (residuo
#   100% micro-dose, correcao de redacao e lote futuro).
VERSAO_MOTOR = "1.5.0"
VERSOES_CONHECIDAS = ("1.0.0", "1.1.0-previa", "1.2.0", "1.3.0",
                      "1.4.0", "1.5.0")


def _canonico(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def snapshot_plano(plano, ficha_resumo):
    """Snapshot imutável do plano vendido: hash canônico do
    conteúdo de treino + versão do motor. Sem nome, sem código,
    sem dado pessoal: só o que define o ciclo."""
    conteudo = {
        "versao_motor": VERSAO_MOTOR,
        "ficha": ficha_resumo,
        "semanas": [
            {"semana": s["semana"], "fase": s["fase"],
             "volume": s["volume"],
             "treinos": [{"dia": t["Dia"], "treino": t["Treino"],
                          "estrutura": t["Estrutura"]}
                         for t in s["treinos"]]}
            for s in plano["dados_pdf"]
        ],
    }
    return {
        "versao_motor": VERSAO_MOTOR,
        "hash": hashlib.sha256(_canonico(conteudo).encode()).hexdigest(),
        "semanas": len(conteudo["semanas"]),
    }


def verificar_invariantes(plano, ficha):
    """Invariantes executáveis do plano montado. Devolve lista
    de violações (vazia = íntegro). Roda no harness antes de
    publicar e pode rodar na geração como trava final."""
    violacoes = []
    n_dias = len(getattr(ficha, "dias_treino", []) or [])
    dist = getattr(ficha, "distancia", "")
    polimento = [s for s in plano["dados_pdf"] if "Polimento" in s["fase"]]
    esperado_pol = 4 if dist in ("21 km", "42 km") else 2
    # B5: ciclo >24 sem e exibido truncado (polimento fora da
    # exibicao); acusar aqui e falso positivo. So cobra polimento
    # quando o plano exibido cobre o ciclo inteiro.
    _truncado = plano.get("aviso_ciclo_longo") or \
        plano["semanas_totais"] > len(plano["dados_pdf"])
    if not _truncado and plano["semanas_totais"] >= 8 and len(polimento) != esperado_pol:
        violacoes.append(
            f"polimento {len(polimento)} semanas, esperado {esperado_pol}")
    for sem in plano["dados_pdf"]:
        r = sem["resumo_8020"]
        if "prova" not in sem["fase"].lower() and \
                sem["semana"] < plano["semanas_totais"]:
            if r.get("qualidade_pct", 0) > 25:
                violacoes.append(
                    f"semana {sem['semana']}: qualidade "
                    f"{r['qualidade_pct']}% acima da faixa 80/20")
            teto_est = 1 if n_dias <= 4 else 2
            if r.get("estimulos_qualidade", 0) > teto_est:
                violacoes.append(
                    f"semana {sem['semana']}: "
                    f"{r['estimulos_qualidade']} estímulos com {n_dias} dias")
        for tr in sem["treinos"]:
            est = tr["Estrutura"]
            if "Evolution Run" in est:
                violacoes.append(f"semana {sem['semana']}: marca antiga no treino")
            if re.search(r"\b0\s?km Aq\b", est):
                violacoes.append(f"semana {sem['semana']}: aquecimento zerado")
    return violacoes


def errata_diff(plano_antigo, plano_novo, semana_corte):
    """Errata sem reescrever o passado: semanas antes do corte
    são congeladas byte a byte; o diff só lista o que muda do
    corte em diante. O comprador aceita ou fica com o snapshot
    original — nunca troca silenciosa."""
    mudancas = []
    antigas = {s["semana"]: s for s in plano_antigo["dados_pdf"]}
    for sem in plano_novo["dados_pdf"]:
        if sem["semana"] < semana_corte:
            continue
        velha = antigas.get(sem["semana"])
        if velha is None or _canonico(velha["treinos"]) != _canonico(sem["treinos"]):
            mudancas.append({"semana": sem["semana"], "fase": sem["fase"],
                             "volume_antigo": velha["volume"] if velha else None,
                             "volume_novo": sem["volume"]})
    passado_intacto = all(
        _canonico(antigas[s["semana"]]["treinos"]) == _canonico(s["treinos"])
        for s in plano_novo["dados_pdf"]
        if s["semana"] < semana_corte and s["semana"] in antigas)
    return {"semana_corte": semana_corte, "passado_intacto": passado_intacto,
            "semanas_alteradas": mudancas}


def trilha_decisao(plano):
    """Trilha de explicação por semana: por que a semana é
    assim, em linguagem de auditoria (não vai para o aluno)."""
    trilha = []
    for sem in plano["dados_pdf"]:
        r = sem["resumo_8020"]
        trilha.append({
            "semana": sem["semana"], "fase": sem["fase"],
            "volume_km": sem["volume"],
            "qualidade_pct": r.get("qualidade_pct"),
            "estimulos": r.get("estimulos_qualidade"),
            "explicacao": r.get("explicacao_cerebro", ""),
        })
    return trilha


_CAMPOS_PROIBIDOS_LOG = ("codigo", "nome", "email", "token", "senha")


def evento_observavel(tipo, plano, plausibilidade=None):
    """Log estruturado sem segredo: só agregados do plano.
    Nunca código, nome, e-mail ou token."""
    evento = {
        "tipo": tipo,
        "versao_motor": VERSAO_MOTOR,
        "semanas": plano.get("semanas_totais"),
        "plausibilidade": (plausibilidade or {}).get("nivel"),
        "snapshot_hash_prefixo": snapshot_plano(
            plano, {})["hash"][:12] if plano.get("dados_pdf") else None,
    }
    return {k: v for k, v in evento.items()
            if not any(c in k for c in _CAMPOS_PROIBIDOS_LOG)}
