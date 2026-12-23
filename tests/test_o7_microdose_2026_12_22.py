"""O7 — redação da prescrição em micro-dose (Bateria Aleatória nº 4, 22/12/2026).

Problema reproduzido em escala (sementes novas da bateria nº 4):
154/5.209 planos (2,96%) repetem a MESMA sessão de qualidade em 3+
semanas seguidas; 100% dos casos são a forma genérica colapsada
"Moderado: Xkm contínuos em Z3" em micro-dose (sessão total ≤ 5 km;
dose de qualidade 0,5–1,5 km; teto exato de sessão 5,0 km) — num dia
de 2–3 km, Aq+Desaq deixam ≤1,5 km e o conjunto de formas entregáveis
tem tamanho 1, então o filtro anti-repetição do Bloco 5 não tem o que
variar na DOSE. O O7 varia a REDAÇÃO (contínuo × progressivo dentro
da mesma zona), sem tocar em dose, zona ou volume.

Caso canônico: seed 210233 da bateria nº 4 (5 km, Iniciante, 12 km/sem,
5 dias) — semanas 1, 2 e 3 com a estrutura idêntica
"1,5km Aq progressivo (...) + Moderado: 0,5km contínuos em Z3 (...) +
1km Desaq (...)" (sessão de 3,0 km).

Trava: (1) nenhuma corrida de 3+ semanas com a mesma forma genérica
de micro-dose no caso canônico nem no 210377; (2) volumes semanais e
doses de qualidade idênticos aos da geração pré-O7 (só a redação muda);
(3) a forma progressiva mantém zona Z3 e a mesma dose escrita.
"""
import re
from datetime import date

import main

FICHA_210233 = dict(
    nome="Bateria", idade=54, distancia="5 km",
    tempo_atual="0:34:25", tempo_alvo="0:34:10",
    experiencia="Iniciante", volume_semanal=12,
    data_prova="2027-04-04",
    dias_treino=["Segunda", "Terça", "Quarta", "Sábado", "Domingo"],
    dia_longo="Domingo", anos_corrida="comecando",
    fortalecimento="vezes", lesao_12m="voltou",
    maior_distancia="ate_5km", regularidade="quase_todas",
    maior_sessao_30d_km=1.7, calor_prova="ameno", terreno="ondulado",
    tempo_max_longo_min=180, pausa_recente="ate_7d")
VOLUMES_210233_PRE_O7 = [11, 12, 12, 11, 12, 13, 13, 11, 12, 13, 13, 12, 11, 8, 3]
# dose de qualidade (km) do moderado por semana (0 = sem moderado).
# Pino original (pré-O7, semente código+nome+ficha): a semana 5
# sorteava 0,8. Sob a semente de ficha do F-2 (folha de decisão
# 23/12/2026) o sorteio da semana 5 é 0,5 — dose é sorteio do RNG
# e muda com a semente; o invariante estrutural do O7 são os
# VOLUMES (pino acima, inalterado e ainda batendo). Re-medido em
# 23/12/2026 na prévia do F-2.
DOSES_MOD_210233_PRE_O7 = [0.5, 0.5, 0.5, 0.0, 0.5, 0.5, 0.5,
                           0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

FICHA_210377 = dict(
    nome="Bateria", idade=22, distancia="5 km",
    tempo_atual="0:31:10", tempo_alvo="0:30:00",
    experiencia="Iniciante", volume_semanal=21,
    data_prova="2027-04-04",
    dias_treino=["Segunda", "Terça", "Quarta", "Quinta", "Sexta",
                 "Sábado", "Domingo"],
    dia_longo="Domingo", anos_corrida="menos_6m",
    fortalecimento="2x_mais", lesao_12m="nao",
    maior_distancia="10km", regularidade="metade",
    maior_sessao_30d_km=3.6, tempo_max_sessao_min=240)
VOLUMES_210377_PRE_O7 = [21, 21, 21, 21, 22, 23, 23, 23, 25, 25, 24, 23, 25, 15, 3]

_RE_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_RE_MOD = re.compile(r"Moderado[^:]*: ([\d,]+)km")


class _Congelada(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 20)


def _plano(ficha_dict, codigo):
    original = main.date
    main.date = _Congelada
    try:
        ficha = main.FichaAluno(codigo_acesso=codigo, **ficha_dict)
        return main._montar_dados_plano(ficha, codigo)
    finally:
        main.date = original


def _seq_moderado(plano):
    """[(semana, template_mascarado, km_sessao, dose_qualidade, estrutura)]"""
    seq = []
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            estr = tr["Estrutura"]
            if "Moderado" in estr and "Z3" in estr:
                km = float(tr["Treino"].replace("km", "").replace(",", "."))
                m = _RE_MOD.search(estr)
                dose = float(m.group(1).replace(",", ".")) if m else None
                seq.append((sem["semana"], _RE_NUM.sub("#", estr), km, dose, estr))
    return seq


def _maior_corrida_generica(seq):
    """Maior nº de semanas seguidas com (template, km) idênticos na
    forma genérica contínua de micro-dose (sessão ≤ 5 km)."""
    chaves = [(tpl, km) if km <= 5 else None for _, tpl, km, _, _ in seq]
    maior = atual = 1
    ant = None
    for c in chaves:
        if c is not None and c == ant:
            atual += 1
            maior = max(maior, atual)
        else:
            atual = 1
        ant = c
    return maior


def test_o7_caso_210233_sem_rep3_de_microdose():
    plano = _plano(FICHA_210233, "BAT-210233")
    seq = _seq_moderado(plano)
    assert seq, "o caso canônico precisa ter sessões moderadas em Z3"
    assert _maior_corrida_generica(seq) < 3, (
        "O7: a forma genérica de micro-dose não pode se repetir "
        "idêntica em 3+ semanas seguidas")


def test_o7_caso_210377_sem_rep3_de_microdose():
    plano = _plano(FICHA_210377, "BAT-210377")
    seq = _seq_moderado(plano)
    assert seq
    assert _maior_corrida_generica(seq) < 3


def test_o7_so_muda_redacao_dose_e_volume_intactos():
    plano = _plano(FICHA_210233, "BAT-210233")
    assert [s["volume"] for s in plano["dados_pdf"]] == VOLUMES_210233_PRE_O7
    seq = _seq_moderado(plano)
    doses = []
    for n in range(1, 16):
        d = [x[3] for x in seq if x[0] == n]
        doses.append(d[0] if d else 0.0)
    assert doses == DOSES_MOD_210233_PRE_O7, (
        "O7 é redação: dose de qualidade semana a semana não pode mudar")
    plano2 = _plano(FICHA_210377, "BAT-210377")
    assert [s["volume"] for s in plano2["dados_pdf"]] == VOLUMES_210377_PRE_O7


def test_o7_en_sem_residuo_pt_na_variante():
    """Paridade PT×EN: a redação variante tem cobertura total no
    glossário EN — nada de frase PT vazando para a entrega EN
    (a governança rejeita candidata com resíduo 'teto')."""
    import i18n_en
    original = main.date
    main.date = _Congelada
    try:
        ficha = main.FichaAluno(codigo_acesso="BAT-210233", **FICHA_210233)
        plano = main._montar_dados_plano(ficha, "BAT-210233")
        i18n_en.limpar_registros_cobertura()
        treinos = main._treinos_do_plano(ficha, plano, "en")
    finally:
        main.date = original
    textos = " || ".join(t.descricao + t.titulo for t in treinos)
    assert "Moderate progressive" in textos
    for residuo in ("teto", "dentro da zona", "terminando no"):
        assert residuo not in textos
    problemas = [r for r in i18n_en.registros_cobertura()
                 if r.get("candidata_rejeitada") or r.get("marcadores")]
    assert not problemas, f"cobertura EN quebrada: {problemas[:3]}"


def test_o7_variante_mantem_zona_e_dose_escrita():
    plano = _plano(FICHA_210233, "BAT-210233")
    seq = _seq_moderado(plano)
    variantes = [e for _, _, _, _, e in seq if "contínuos em Z3" not in e]
    assert variantes, "esperava ao menos uma redação variante (progressiva)"
    for e in variantes:
        assert "Z3" in e and "progressiv" in e.lower()
