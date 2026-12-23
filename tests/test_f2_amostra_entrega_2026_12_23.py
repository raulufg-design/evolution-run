"""F-2 — trava de grau: a amostra é a Semana 1 de verdade.

Fase Brutal (22/12/2026) mediu o defeito: comparando exibido x
exibido (a página da amostra x o cartão do PDF), 41 de 112 perfis
(36,6%) viam uma Semana 1 DIFERENTE da entregue — a amostra usava
uma semente própria (respostas + data) e uma montagem avulsa, sem
os ajustes do plano pago (fator de retorno, tetos, remontagens),
enquanto o plano usava outra semente (código + nome + ficha).

O desenho da correção (folha de decisão 23/12/2026):
  (a) a semente do plano deriva SÓ da ficha canônica
      (_hash_ficha) e a amostra nasce do MESMO
      _montar_dados_plano da geração paga — mesma ficha, mesma
      semana 1, por construção;
  (b) o pré-preenchimento do formulário de geração migra também
      regularidade e maior distância, com a MESMA derivação que o
      servidor aplica na amostra (antes os dois campos abriam
      vazios e a ficha da compra nascia diferente).

Esta trava roda uma bateria de perfis PT x EN comparando as 2
sessões visíveis da amostra com a semana 1 do plano montado da
ficha que o quiz mapeia: tipo E texto exibidos têm que ser
idênticos. Sem a correção (a), a bateria nasce vermelha; sem a
(b), as travas estáticas dos mapas de derivação nascem vermelhas.
"""
import os

import main

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(_RAIZ, nome), encoding="utf-8") as fh:
        return fh.read()


def _visiveis_da_amostra(amostra):
    return [t for t in amostra["semana"]["treinos"] if t.get("visivel")]


def _comparar(amostra, plano):
    """Devolve as diferenças exibido x exibido das sessões visíveis."""
    w1 = plano["dados_pdf"][0]
    zonas = plano["zonas"]
    difs = []
    for k, tv in enumerate(_visiveis_da_amostra(amostra)):
        row = w1["treinos"][k]
        blocos_plano = main._blocos_enxutos(
            row["Estrutura"], row["Treino"], zonas["Z2"],
            p_z6=zonas["Z6"], fase=w1["fase"], p_z5=zonas["Z5"])
        if tv["treino"] != row["Treino"] or \
                tv["estrutura"] != "\n".join(blocos_plano):
            difs.append((k + 1, tv["treino"], row["Treino"]))
    return difs


_PERFIS_PT = [
    # (kwargs do quiz, rotulo)
    (dict(objetivo="5 km", nivel="iniciante", rotina="leve",
          dor="nenhuma", idade_faixa="30_39"), "5k iniciante leve"),
    (dict(objetivo="10 km", nivel="intermediario", rotina="moderada",
          dor="nenhuma", idade_faixa="40_49"), "10k intermediario"),
    (dict(objetivo="21 km", nivel="intermediario", rotina="forte",
          dor="passada", idade_faixa="30_39"), "21k dor passada"),
    (dict(objetivo="42 km", nivel="iniciante", rotina="moderada",
          dor="nenhuma", idade_faixa="40_49"), "42k iniciante"),
    (dict(objetivo="42 km", nivel="avancado", rotina="alta7",
          dor="nenhuma", idade_faixa="30_39"), "42k avancado 7d"),
    (dict(objetivo="15 km", nivel="iniciante", rotina="parado",
          dor="atual", idade_faixa="50_59"), "15k retomando com dor"),
    (dict(objetivo="10 km", nivel="avancado", rotina="intensa",
          dor="nenhuma", idade_faixa="18_29",
          tempo_distancia="10 km", tempo_recente="0:45:00"),
     "10k avancado com tempo"),
    (dict(objetivo="21 km", nivel="iniciante", rotina="leve",
          dor="nenhuma", idade_faixa="60_mais"), "21k 60+ leve"),
]


def test_amostra_eh_a_semana1_do_plano_pt():
    for kw, rotulo in _PERFIS_PT:
        respostas = main.RespostasQuizCurto(**kw)
        amostra = main.gerar_amostra(respostas)
        nsm = main.mapear_quiz_para_ficha(respostas)
        ficha = main.FichaAluno(
            codigo_acesso="F2-TRAVA", nome="Atleta Trava",
            **{k: v for k, v in vars(nsm).items()})
        plano = main._montar_dados_plano(ficha, "F2-TRAVA")
        difs = _comparar(amostra, plano)
        assert difs == [], f"{rotulo}: {difs}"


def test_amostra_eh_a_semana1_do_plano_en():
    # O caminho EN monta a ficha pela conversão oficial
    # (_ficha_pt_da_en); a amostra EN é a mesma gerar_amostra com
    # idioma=en — a identidade vale por construção nos dois.
    casos = [
        ("10k", "intermediate", "moderate", "none", "30_39", 10),
        ("marathon", "beginner", "moderate", "none", "40_49", 42),
    ]
    for goal, level, routine, pain, age, dist_km in casos:
        respostas = main.RespostasQuizCurto(
            objetivo=main._EN_GOAL[goal], nivel=main._EN_LEVEL[level],
            rotina=main._EN_ROUTINE[routine], dor=main._EN_PAIN[pain],
            idade_faixa=age, idioma="en")
        amostra = main.gerar_amostra(respostas)
        nsm = main.mapear_quiz_para_ficha(respostas)
        fen = main.FichaAlunoEN(
            access_code="F2-TRAVA", name="Lock Athlete",
            goal=goal, race_date=nsm.data_prova,
            current_time=nsm.tempo_atual, goal_time=nsm.tempo_alvo,
            experience=level,
            weekly_miles=round(nsm.volume_semanal / 1.60934, 1),
            training_days=[main._EN_DAY_INV[d] if hasattr(main, "_EN_DAY_INV")
                           else {v: k for k, v in main._EN_DAY.items()}[d]
                           for d in nsm.dias_treino],
            long_day={v: k for k, v in main._EN_DAY.items()}[nsm.dia_longo],
            current_pain=nsm.dor_atual,
            age={"18_29": 25, "30_39": 35, "40_49": 45}[age])
        ficha = main._ficha_pt_da_en(fen)
        ficha.codigo_acesso = "F2-TRAVA"
        plano = main._montar_dados_plano(ficha, "F2-TRAVA")
        # No EN a ficha de geração nasce da declaração em milhas do
        # comprador; a trava compara a amostra com o plano da ficha
        # CONVERTIDA — volumes podem diferir pelo arredondamento
        # mi->km, então a identidade exigida é a da ficha PT
        # equivalente (a mesma que a amostra mapeou).
        ficha_pt = main.FichaAluno(
            codigo_acesso="F2-TRAVA", nome="Atleta Trava",
            **{k: v for k, v in vars(nsm).items()})
        plano_pt = main._montar_dados_plano(ficha_pt, "F2-TRAVA")
        assert _comparar(amostra, plano_pt) == [], goal
        assert plano["zonas"] == plano_pt["zonas"], goal


def test_semente_ignora_codigo_e_nome():
    # Dois compradores com a mesma ficha (códigos e nomes
    # diferentes) sorteiam os mesmos estímulos: é o preço
    # declarado do desenho — e é o que torna a amostra fiel.
    kw = dict(objetivo="10 km", nivel="intermediario",
              rotina="moderada", dor="nenhuma", idade_faixa="30_39")
    nsm = main.mapear_quiz_para_ficha(main.RespostasQuizCurto(**kw))
    base = {k: v for k, v in vars(nsm).items()}
    f1 = main.FichaAluno(codigo_acesso="AAA111", nome="Um Nome", **base)
    f2 = main.FichaAluno(codigo_acesso="ZZZ999", nome="Outro Nome", **base)
    assert main._semente_plano("AAA111", f1) == \
        main._semente_plano("ZZZ999", f2)


def test_prepreenchimento_migra_regularidade_e_maior_pt():
    gerar = _ler("gerar.html")
    assert "QUIZ_REGULARIDADE" in gerar
    assert "QUIZ_MAIOR" in gerar
    # A derivação do navegador é a do servidor
    # (mapear_quiz_para_ficha): parado->parado, leve->metade,
    # moderada->quase_todas; tempo 21 km->15_21km etc.
    assert "leve:'metade'" in gerar
    assert "'21 km':'15_21km'" in gerar


def test_prepreenchimento_migra_regularidade_e_maior_en():
    en = _ler("en.html")
    assert "REG_FROM_ROUTINE" in en
    assert "LONGEST_FROM_TIME" in en
    assert "gen-regularity" in en and "gen-longest-distance" in en
