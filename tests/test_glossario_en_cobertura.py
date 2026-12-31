"""Lote Cobertura do Glossário EN (18/12/2026) — trava ampliada.

A governança do fallback (tests/test_governanca_fallback.py) prova
que nenhuma superfície AMOSTRADA emite híbrido PT/EN. Este lote
enumerou o inventário AMPLO que o motor pode emitir (matriz estendida
de 725 planos do harness do Lote 2 + narrativos S1–S4 + casos da
trava da Fase 2 Lote 1 + sondas da família V1) e achou 15 famílias de
frases reais caindo no caminho seguro (PT íntegro no PDF EN) — 541
ocorrências. As frases foram traduzidas no glossário (i18n_en.py);
esta trava impede a regressão e nomeia qualquer frase futura sem
cobertura.

Mecanismo (mesma força da adaptação estrita plano a plano, sem o
custo): translate_text é função pura da string de entrada, então
basta exigir cobertura estrita de cada INPUT DISTINTO que a
adaptação de produção recebe. Os inputs são coletados com um
registrador no lugar de gerar_pdf_en.translate_text (a adaptação roda
sem traduzir) sobre TODO o inventário, sob 3 códigos de comprador
por ficha — a semente de variação do plano é hash(código + ficha) e
códigos diferentes sorteiam formatos de estímulo diferentes para a
mesma ficha (foi assim que a enumeração viu o progressivo
Z3→Limiar que uma coleta de código único não via).

As âncoras de presença das 8 famílias e os pisos de tamanho do
inventário impedem a trava de encolher em silêncio.
"""
import os
from contextlib import contextmanager
from datetime import date, timedelta

import main
import i18n_en
import gerar_pdf_en
import test_fase2_lote1_divida_en as _fase2
from gerar_pdf_en import adaptar_plano_real
from test_fase2_lote1_divida_en import _CASOS_PDF, _PERFIS_AMOSTRA, \
    _ficha, client

# ----------------- relógio de referência (GLOSSÁRIO-DATA) ----------------
# Defeito do TESTE, corrigido em 31/12/2026 (pendência desde
# 27/12): o inventário era montado com data_prova = hoje + N
# semanas, e a data ABSOLUTA entra no hash canônico da ficha
# (main._hash_ficha inclui data_prova), do qual sai a semente de
# variação (main._semente_plano) que sorteia os formatos de
# estímulo de cada plano. A cada dia do calendário a semente de
# TODAS as fichas mudava, o sorteio mudava e o inventário coletado
# mudava junto: em alguns dias um formato ancorado não era
# sorteado por nenhuma ficha (ex.: a "linha solta de Ritmo de
# Limiar", vermelha em 27/12, 30/12 e 31/12) e a trava quebrava
# sem o produto ter mudado. O motor está certo — em produção a
# data da prova É um dado do comprador e a semente tem que
# derivar dela; quem não podia depender do calendário era a
# coleta do teste.
#
# Correção: a coleta inteira (construção das fichas, validador da
# ficha, montagem do plano e caminho de exportação) roda sob um
# relógio de referência FIXO — 23/12/2026, o dia da medição do
# lote (pisos e âncoras calibrados sobre esse inventário: 2.262
# planos, 1.363 inputs distintos). O `date` de main (validador +
# _montar_dados_plano + _treinos_do_plano + endpoint da amostra),
# o do helper da Fase 2 (_ficha dos _CASOS_PDF) e o deste módulo
# (builders) são trocados pela subclasse de referência durante a
# coleta e restaurados no fim — nenhum outro teste enxerga a
# troca, e nenhuma asserção muda: pisos, âncoras e a exigência de
# cobertura estrita seguem idênticos, agora sobre um inventário
# que é o mesmo em qualquer dia.
_HOJE_REFERENCIA = date(2026, 12, 23)


class _DataReferencia(date):
    """date cujo today() é sempre a referência fixa do lote."""

    @classmethod
    def today(cls):
        return cls(_HOJE_REFERENCIA.year, _HOJE_REFERENCIA.month,
                   _HOJE_REFERENCIA.day)


@contextmanager
def _relogio_na_referencia():
    originais = (main.date, _fase2.date, globals()["date"])
    main.date = _DataReferencia
    _fase2.date = _DataReferencia
    globals()["date"] = _DataReferencia
    try:
        yield
    finally:
        main.date, _fase2.date, globals()["date"] = originais

# ----------------- inventário (réplica dos builders) ----------------
TEMPOS = {
    "5 km": [("0:32:00", "0:28:00"), ("0:25:00", "0:23:00"),
             ("0:20:00", "0:19:00")],
    "10 km": [("1:08:00", "1:00:00"), ("0:52:00", "0:48:00"),
              ("0:42:00", "0:40:00")],
    "15 km": [("1:45:00", "1:35:00"), ("1:20:00", "1:14:00"),
              ("1:05:00", "1:02:00")],
    "21 km": [("2:30:00", "2:15:00"), ("1:50:00", "1:42:00"),
              ("1:30:00", "1:26:00")],
    "42 km": [("5:20:00", "4:50:00"), ("3:55:00", "3:40:00"),
              ("3:10:00", "3:02:00")],
}
NIVEIS = [
    dict(experiencia="Iniciante", anos_corrida="comecando",
         maior_distancia="ate_5km", volume_semanal=25),
    dict(experiencia="Intermediário", anos_corrida="2a_5a",
         maior_distancia="15_21km", volume_semanal=45),
    dict(experiencia="Avançado", anos_corrida="mais_5a",
         maior_distancia="maratona_mais", volume_semanal=70),
]
SETS_DIAS = [["Terça", "Quinta", "Domingo"],
             ["Segunda", "Terça", "Quinta", "Sexta", "Domingo"]]
TERRENOS = [None, "ondulado", "montanhoso", "esteira"]
TETOS = [None, 30, 45, 60, 90, 150]
DIAS5 = ["Segunda", "Terça", "Quinta", "Sexta", "Domingo"]
DIAS4 = ["Terça", "Quinta", "Sábado", "Domingo"]
CODIGOS_COLETA = ["ENUM", "TRAVA-2", "TRAVA-3"]


def _ficha_l2(dist, idx, dias, terreno, teto, teto_longo=None):
    n = NIVEIS[idx]
    return main.FichaAluno(
        codigo_acesso="HL2", nome="Harness L2", distancia=dist, idade=35,
        data_prova=(date.today() + timedelta(weeks=16)).isoformat(),
        dias_treino=dias, dia_longo=dias[-1], fortalecimento="1x",
        lesao_12m="nao", regularidade="quase_todas",
        tempo_atual=TEMPOS[dist][idx][0], tempo_alvo=TEMPOS[dist][idx][1],
        volume_semanal=n["volume_semanal"], experiencia=n["experiencia"],
        anos_corrida=n["anos_corrida"],
        maior_distancia=n["maior_distancia"], terreno=terreno,
        tempo_max_sessao_min=teto, tempo_max_longo_min=teto_longo)


def _ficha_l3(dist, idx, dias, semanas=16, **kw):
    n = NIVEIS[idx]
    base = dict(
        codigo_acesso="L3CAP", nome="Captura Lote Tres", distancia=dist,
        idade=35,
        data_prova=(date.today() + timedelta(weeks=semanas)).isoformat(),
        dias_treino=dias, dia_longo="Domingo", fortalecimento="1x",
        lesao_12m="nao", regularidade="quase_todas",
        tempo_atual=TEMPOS[dist][idx][0], tempo_alvo=TEMPOS[dist][idx][1],
        volume_semanal=n["volume_semanal"], experiencia=n["experiencia"],
        anos_corrida=n["anos_corrida"],
        maior_distancia=n["maior_distancia"])
    base.update(kw)
    return main.FichaAluno(**base)


def _casos_narrativos():
    return {
        "S1_longo/livre": lambda: _ficha_l3("21 km", 1, DIAS4),
        "S1_longo/teto": lambda: _ficha_l3(
            "21 km", 1, DIAS4, tempo_max_longo_min=100),
        "S1b_longo_pico/livre": lambda: _ficha_l3("21 km", 1, DIAS4),
        "S1b_longo_pico/teto": lambda: _ficha_l3(
            "21 km", 1, DIAS4, tempo_max_longo_min=120),
        "S2_leve/livre": lambda: _ficha_l3(
            "10 km", 1, DIAS5, lesao_12m="com_dor", dor_atual=True,
            tipo_dor="muscular", dor_escala=4),
        "S2_leve/teto": lambda: _ficha_l3(
            "10 km", 1, DIAS5, lesao_12m="com_dor", dor_atual=True,
            tipo_dor="muscular", dor_escala=4, tempo_max_sessao_min=60,
            tempo_max_longo_min=400),
        "S3_qualidade/livre": lambda: _ficha_l3("10 km", 0, DIAS5),
        "S3_qualidade/teto": lambda: _ficha_l3(
            "10 km", 0, DIAS5, tempo_max_sessao_min=54,
            tempo_max_longo_min=400),
        "S4_narrativo/livre": lambda: _ficha_l3(
            "42 km", 0, DIAS4, semanas=20, volume_semanal=40,
            terreno="montanhoso"),
        "S4_narrativo/teto": lambda: _ficha_l3(
            "42 km", 0, DIAS4, semanas=20, volume_semanal=40,
            terreno="montanhoso", tempo_max_longo_min=90),
    }


def _casos_matriz():
    for dist in TEMPOS:
        for idx in range(3):
            for dias in SETS_DIAS:
                for terreno in TERRENOS:
                    for teto in TETOS:
                        yield _ficha_l2(dist, idx, dias, terreno, teto)
    for dist, idx, tl in [("42 km", 0, 90), ("42 km", 0, 45),
                          ("21 km", 1, 60), ("10 km", 1, 30),
                          ("42 km", 2, 240)]:
        yield _ficha_l2(dist, idx, SETS_DIAS[1], "montanhoso", None,
                        teto_longo=tl)


def _ficha_v1(**kw):
    base = dict(
        codigo_acesso="SONDA", nome="Sonda V1", distancia="42 km",
        idade=35,
        data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
        dias_treino=DIAS4, dia_longo="Domingo", fortalecimento="1x",
        lesao_12m="nao", regularidade="quase_todas",
        tempo_atual="5:20:00", tempo_alvo="4:50:00", volume_semanal=40,
        experiencia="Iniciante", anos_corrida="comecando",
        maior_distancia="ate_5km")
    base.update(kw)
    return main.FichaAluno(**base)


def _sondas_v1():
    yield _ficha_v1(volume_semanal=45)
    yield _ficha_v1(volume_semanal=50, dias_treino=DIAS5)
    yield _ficha_v1(volume_semanal=60, dias_treino=DIAS5)
    yield _ficha_v1(volume_semanal=35,
                    dias_treino=["Terça", "Quinta", "Domingo"])
    yield _ficha_v1(volume_semanal=55, tempo_atual="5:50:00",
                    tempo_alvo="5:20:00")
    yield _ficha_v1(tempo_atual="4:50:00", tempo_alvo="4:25:00",
                    volume_semanal=65, dias_treino=DIAS5)
    yield _ficha_v1(tempo_atual="4:30:00", tempo_alvo="4:10:00",
                    volume_semanal=50)
    yield _ficha_v1(tempo_atual="4:30:00", tempo_alvo="4:10:00",
                    volume_semanal=70, dias_treino=DIAS5)


def _todas_as_fichas():
    fichas = list(_casos_matriz())
    fichas += [fabrica() for fabrica in _casos_narrativos().values()]
    fichas += [_ficha(**kw) for kw in _CASOS_PDF]
    fichas += list(_sondas_v1())
    return fichas


# Famílias achadas pela enumeração do lote: a coleta TEM que
# exercitá-las (âncora contra encolhimento silencioso do inventário).
_FAMILIAS_LOTE = [
    "qualidade concentrada no estímulo principal da semana",
    "sem segundo estímulo enquanto houver dor",
    "começando em Z3 e terminando em Ritmo de Limiar",
    "Maratona em 3 dias/semana: para construir",
    "Maratona em 3 dias/semana tem teto real",
    "Prontidão para a maratona incompleta",
    "Construção da primeira maratona ajustada",
]


# Famílias do caminho de exportação (item 2): a coleta TEM que
# exercitá-las (âncora contra encolhimento silencioso).
_FAMILIAS_EXPORT = [
    "Tiros", "Ativação", "Longo leve", "Longo de descarga",
    "Recuperação leve", "Retorno leve", "Rodagem leve",
    "Blocos de Ritmo", "Cruzeiros", "Fartlek", "Tempo Aeróbico",
    "Sustentação", "PROVA", "Soltura",
]


def _coletar_inputs():
    # Sob o relógio de referência (GLOSSÁRIO-DATA): builders,
    # validador da ficha e montagem do plano enxergam o mesmo
    # "hoje" fixo, e o inventário coletado é idêntico em qualquer
    # dia do calendário.
    with _relogio_na_referencia():
        return _coletar_inputs_sob_referencia()


def _coletar_inputs_sob_referencia():
    inputs = set()
    planos = 0
    original = gerar_pdf_en.translate_text

    def registrador(texto):
        if isinstance(texto, str):
            inputs.add(texto)
        return texto

    gerar_pdf_en.translate_text = registrador
    try:
        for ficha in _todas_as_fichas():
            for codigo in CODIGOS_COLETA:
                plano = main._montar_dados_plano(ficha, codigo)
                adaptar_plano_real(plano, ficha, main._blocos_enxutos,
                                   main._blocos_grafico_treino)
                planos += 1
    finally:
        gerar_pdf_en.translate_text = original
    return inputs, planos


def _fichas_subconjunto_export():
    """Subconjunto diverso do inventário para o caminho de
    exportação (item 2): narrativos + casos do PDF + sondas V1 —
    todas as fichas fora da matriz grande. A superfície nova das
    exportações é título de sessão e nome de passo (a descrição
    exportada é a linha enxuta, já exigida sobre os 2.262 planos
    pela coleta da adaptação): vocabulário finito de moldes,
    exercitado por este subconjunto (dor, tetos, terrenos,
    distâncias e níveis variados). As âncoras _FAMILIAS_EXPORT
    falham alto se o subconjunto encolher e deixar de exercitar
    alguma família."""
    fichas = [fabrica() for fabrica in _casos_narrativos().values()]
    fichas += [_ficha(**kw) for kw in _CASOS_PDF]
    fichas += list(_sondas_v1())
    return fichas


def _coletar_inputs_export():
    # Sob o mesmo relógio de referência da coleta principal
    # (GLOSSÁRIO-DATA).
    with _relogio_na_referencia():
        return _coletar_inputs_export_sob_referencia()


def _coletar_inputs_export_sob_referencia():
    """Coleta própria e leve do caminho de exportação: monta o
    plano cru (como a rota de exportação faz em produção — sem
    adaptação) e roda _treinos_do_plano(idioma="en") com um
    registrador em i18n_en.translate_text, que é de onde o caminho
    importa a tradução na hora da chamada. Delega ao original —
    a localização roda de verdade."""
    inputs_export = set()
    treinos_export = 0
    planos_export = 0
    _translate_original = i18n_en.translate_text

    def registrador_export(texto):
        if isinstance(texto, str):
            inputs_export.add(texto)
        return _translate_original(texto)

    i18n_en.translate_text = registrador_export
    try:
        for ficha in _fichas_subconjunto_export():
            for codigo in CODIGOS_COLETA:
                plano = main._montar_dados_plano(ficha, codigo)
                treinos = main._treinos_do_plano(ficha, plano, "en")
                treinos_export += len(treinos)
                planos_export += 1
    finally:
        i18n_en.translate_text = _translate_original
    return inputs_export, treinos_export, planos_export


def test_inventario_amplo_exige_cobertura_estrita_total():
    inputs, planos = _coletar_inputs()
    # Pisos anti-encolhimento (medidos no lote: 2.262 planos,
    # 1.363 inputs distintos).
    assert planos >= 2200, planos
    assert len(inputs) >= 1200, len(inputs)
    for trecho in _FAMILIAS_LOTE:
        assert any(trecho in i for i in inputs), \
            f"família do lote sumiu do inventário: {trecho}"
    assert any(i.endswith("em Ritmo de Limiar") and "começando" not in i
               for i in inputs), "linha solta de Ritmo de Limiar sumiu"
    i18n_en.limpar_registros_cobertura()
    i18n_en.definir_modo_estrito(True)
    falhas = []
    try:
        for texto in inputs:
            try:
                i18n_en.translate_text(texto)
            except i18n_en.TraducaoSemCobertura as exc:
                falhas.append(exc.frase)
    finally:
        i18n_en.definir_modo_estrito(False)
        i18n_en.limpar_registros_cobertura()
    assert not falhas, (
        "frases sem cobertura EN no inventário amplo: "
        + " | ".join(sorted(falhas)[:10]))


def test_exportacoes_en_exigem_cobertura_estrita():
    # Item 2 (18/12/2026): a trava passa a enxergar o caminho das
    # exportações do ciclo (calendário/Garmin/COROS). Os inputs são
    # os textos que _treinos_do_plano(idioma="en") manda para
    # translate_text — título/partes, linhas enxutas da descrição e
    # nomes de passo — coletados pela coleta própria do caminho
    # (_coletar_inputs_export) sobre o subconjunto diverso, sob os
    # mesmos 3 códigos da coleta da adaptação; as linhas enxutas,
    # que são a descrição exportada, já são exigidas sobre os
    # 2.262 planos pelo teste acima. Frase futura sem cobertura
    # quebra aqui nomeando a frase, antes de chegar ao comprador.
    inputs_export, treinos_export, _planos_export = \
        _coletar_inputs_export()
    # Pisos anti-encolhimento (medidos no lote do item 2:
    # 87 planos do subconjunto, 6.561 sessões, 1.533 inputs
    # distintos — pisos a ~85% da medição).
    # RE-MEDIÇÃO F-2 (prévia 23/12/2026): com a semente de ficha,
    # os 3 códigos da coleta sorteiam os MESMOS estímulos por
    # ficha (a semente não varia mais por código — é o desenho do
    # F-2), e os inputs distintos caem para 1.206; a cobertura
    # estrita em si não muda (toda frase coletada segue exigindo
    # tradução). Piso re-calibrado a ~85% da nova medição.
    assert treinos_export >= 5500, treinos_export
    assert len(inputs_export) >= 1025, len(inputs_export)
    for trecho in _FAMILIAS_EXPORT:
        assert any(trecho in i for i in inputs_export), \
            f"família das exportações sumiu do inventário: {trecho}"
    i18n_en.limpar_registros_cobertura()
    i18n_en.definir_modo_estrito(True)
    falhas = []
    try:
        for texto in inputs_export:
            try:
                i18n_en.translate_text(texto)
            except i18n_en.TraducaoSemCobertura as exc:
                falhas.append(exc.frase)
    finally:
        i18n_en.definir_modo_estrito(False)
        i18n_en.limpar_registros_cobertura()
    assert not falhas, (
        "frases sem cobertura EN nas exportações: "
        + " | ".join(sorted(falhas)[:10]))


# Famílias do item 4 (19/12/2026): linhas estruturais que a
# enumeração do banco achou sem cobertura — literais, sem pace,
# exigidas uma a uma (âncora contra encolhimento silencioso).
_FAMILIAS_ESTRUTURAIS_ITEM4 = [
    "Strides de Coordenação",
    "6x 200m subida firme com descanso descendo leve caminhando ou trotando entre cada subida (força específica sem impacto de tiro)",
    "10x 250m subida forte com descanso descendo leve caminhando ou trotando entre cada subida (mesmo esforço dos tiros, sem impacto)",
    "8x 100m subida, cada repetição um pouco mais firme, descida leve",
    "4 strides de 80 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando entre cada stride por esforço (PSE 6/10, aceleração solta e confortável, sem pace-alvo) no final",
    "    Nos strides: aceleração solta e confortável (PSE 6/10), sem pace-alvo e sem sprint máximo",
]


def test_banco_estimulos_cobertura_estrutural():
    """Item 4 (19/12/2026): a coleta por sorteio (semente/data)
    deixou o estímulo de coordenação passar — ele só foi desenhado
    quando o calendário virou para 19/12. Esta coleta é ESTRUTURAL:
    enumera o banco de estímulos pelo produto cartesiano das suas
    entradas (fases x distâncias x experiências x perfis), compõe a
    Estrutura de cada template pela função de produção e exige
    cobertura estrita de cada rótulo (pela regex de produção), das
    variantes de nome de passo "rótulo i/N" e das linhas
    estruturais do item 4. Não depende de semente nem de data:
    estímulo que existe no banco é exigido, sorteado ou não."""
    import re as _re

    zonas = main._calcular_zonas_pace("1:20:00", "15 km", "1:14:00")
    fases = ["Base Aeróbica", "Fase Específica", "Polimento (Tapering)"]
    distancias = ["3 km", "5 km", "10 km", "15 km", "21 km", "42 km"]
    experiencias = ["Iniciante", "Iniciante (Completar a Prova)",
                    "Intermediário", "Avançado"]
    perfis = [None, "base", "evolucao", "experiente"]
    templates = {}
    for fase in fases:
        for dist in distancias:
            for exp in experiencias:
                for perfil in perfis:
                    prim, sec = main._banco_estimulos(
                        fase, dist, exp, zonas["Z2"], zonas["Z3"],
                        zonas["Z4"], zonas["Z5"], zonas["Z6"],
                        perfil=perfil)
                    for est in list(prim) + list(sec):
                        desc = est["desc_parte"]
                        for chave in ("Z1", "Z2", "Z3", "Z4", "Z5",
                                      "Z6", "Alvo"):
                            desc = desc.replace(zonas[chave],
                                                "{" + chave + "}")
                        templates.setdefault(desc, est["desc_parte"])
    # Piso anti-encolhimento (medido no item 4: 106 templates).
    assert len(templates) >= 100, len(templates)
    rotulos = set()
    for desc_real in templates.values():
        _v, estr = main.montar_estrutura_qualidade(
            5, 1.0, desc_real, zonas["Z2"], zonas["Z1"], rec_km=0.5)
        m = _re.search(r"(?:^|\+ )([A-ZÀ-Ú][^:+()]{2,42}):", estr)
        if m:
            rotulos.add(m.group(1).strip())
    # Âncora nomeada: o estímulo que motivou o item 4 TEM que estar
    # no repertório enumerado — se o banco mudar e ele sumir, a
    # trava quebra nomeando a ausência, não em silêncio.
    assert "Strides de Coordenação" in rotulos, sorted(rotulos)
    exigir = list(rotulos)
    for rotulo in rotulos:
        exigir += [f"{rotulo} 1/8", f"{rotulo} 3/8"]
    exigir += list(_FAMILIAS_ESTRUTURAIS_ITEM4)
    exigir += fases
    i18n_en.limpar_registros_cobertura()
    i18n_en.definir_modo_estrito(True)
    falhas = []
    try:
        for texto in exigir:
            try:
                i18n_en.translate_text(texto)
            except i18n_en.TraducaoSemCobertura as exc:
                falhas.append(exc.frase)
    finally:
        i18n_en.definir_modo_estrito(False)
        i18n_en.limpar_registros_cobertura()
    assert not falhas, (
        "frases sem cobertura EN na enumeração estrutural do banco: "
        + " | ".join(sorted(falhas)[:10]))


def test_amostras_en_sem_registro_no_inventario_do_lote():
    # A amostra passa pela fronteira HTTP (modo normal + coletor),
    # como na trava da governança; cache limpo p/ forçar geração real.
    os.environ["EN_ENABLED"] = "1"
    main._CACHE_AMOSTRA.clear()
    i18n_en.limpar_registros_cobertura()
    # O endpoint da amostra deriva a data da prova do relógio de
    # main — sob a referência fixa (GLOSSÁRIO-DATA) as amostras
    # coletadas são as mesmas em qualquer dia.
    with _relogio_na_referencia():
        for payload in _PERFIS_AMOSTRA:
            main._limpar_limites_taxa()
            r = client.post("/en/sample", json=payload)
            assert r.status_code == 200, r.text
    registros = i18n_en.registros_cobertura()
    i18n_en.limpar_registros_cobertura()
    assert registros == [], registros
