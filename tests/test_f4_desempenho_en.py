"""Lote F4 (21/12/2026) — trava de desempenho da geração EN.

O defeito: _translate_candidato chamava re.sub com um padrão novo
para cada entrada do glossário (~555/chamada, acima do cache de
512 do módulo re) e, desde o casamento em camadas do Bloco 2,
varria o texto com todas as entradas de cada camada — 49,7 ms de
CPU por chamada de translate_text (amostra fixa de 600 frases;
Bateria nº 2, achado N1) e 29–129 s para gerar um plano EN. A
correção pré-compila os padrões na carga do módulo e pula, por
pré-filtro exato sobre o retrato da camada, o sub que não pode
casar. Esta trava impede a regressão por três lados:

1. SAÍDA CONGELADA: o corpus estrutural completo (a enumeração
   do Item 4: banco de estímulos em produto cartesiano, reescrita
   de dose e geradores fixos — 7.664 entradas derivadas das
   funções de produção) é traduzido por _translate_candidato e
   por translate_text, e o sha256 do mapa de saídas tem que ser o
   dourado, medido byte a byte idêntico ao código pré-F4 na
   prévia do lote. Qualquer mudança de comportamento do
   tradutor — inclusive a volta do calque "easy run easy" —
   quebra aqui nomeando o lote que a causou; recongelar o
   dourado é ato deliberado, nunca silencioso.
2. MECANISMO: _translate_candidato não constrói padrão por
   chamada (sem re.sub/re.compile com padrão dinâmico na fonte
   da função) e as tabelas pré-compiladas espelham as listas do
   glossário, padrão a padrão.
3. TETO DE CPU: a mesma amostra fixa de 600 frases tem teto de
   5 ms de CPU por chamada (medido pós-correção: ~0,1 ms; o
   estado quebrado media ~49,7 ms) e um plano EN longo
   (42 km, 20 semanas) tem teto de 10 s de CPU para adaptar +
   montar os treinos (medido pós-correção: ~1–2 s; o estado
   quebrado passava de 90 s). Se a recompilação ou a varredura
   integral voltar, a suíte quebra.
"""
import hashlib
import inspect
import json
import re
import time
from datetime import date, timedelta

import i18n_en
import main

# Recongelado no lote COROS (prévia de 31/12/2026, Achado nº 1
# da bateria final): a correção de _passos_da_estrutura mudou
# NOMES de passo da família contínua — saíram 12 entradas que
# eram fragmentos da faixa ("Rodagem Leve contínua (06",
# "400m Z4 [04", "strides curtos; largue no ritmo-alvo (04"...)
# e entraram 5 nomes limpos ("Rodagem Leve contínua",
# "Soltura Leve Pré-Longo"...). Diff do corpus provado no
# relatório do lote: NENHUMA entrada sobrevivente mudou de
# saída — o tradutor se comporta igual; o que mudou é o nome
# que a folha/FIT mostram, que era o defeito.
_DOOURADO = ("e11799ceacf5309192ce2b15d0a8435e421d7a5dd5bd734bdddee"
             "90f832607ce")

# ---------- corpus estrutural (a enumeração do Item 4) ----------
_TEMPOS = {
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
_FASES = ["Base Aeróbica", "Fase Específica", "Polimento (Tapering)"]
_DISTANCIAS = ["3 km", "5 km", "10 km", "15 km", "21 km", "42 km"]
_EXPERIENCIAS = ["Iniciante", "Iniciante (Completar a Prova)",
                 "Intermediário", "Avançado"]
_PERFIS = [None, "base", "evolucao", "experiente"]
_VOLUMES = [2, 5, 9]
_PACES = []
for _dist, _combos in _TEMPOS.items():
    for _atual, _alvo in _combos:
        _PACES.append((_dist, _atual,
                       main._calcular_zonas_pace(_atual, _dist, _alvo)))
_PACES_AMOSTRA = [_PACES[0], _PACES[4], _PACES[7], _PACES[11],
                  _PACES[14]]
_CORPUS = None


def _derivar_corpus():
    global _CORPUS
    if _CORPUS is not None:
        return _CORPUS
    inputs = {}
    templates = {}

    def registrar(texto, origem):
        if isinstance(texto, str) and texto.strip():
            inputs.setdefault(texto, origem)

    def normalizar(desc, zonas):
        out = desc
        for chave in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
            if zonas.get(chave):
                out = out.replace(zonas[chave], "{" + chave + "}")
        return out

    def da_estrutura(estrutura, treino_txt, zonas, fase, origem):
        m_rot = re.search(r"(?:^|\+ )([A-ZÀ-Ú][^:+()]{2,42}):",
                          estrutura)
        if "PROVA" in treino_txt:
            rotulo = "Prova"
        elif m_rot:
            rotulo = m_rot.group(1).strip()
        elif "Longo" in estrutura or "Endurance" in estrutura:
            rotulo = "Longo leve"
        elif "Rodagem" in estrutura or "Soltura" in estrutura:
            rotulo = "Rodagem leve"
        else:
            rotulo = "Treino"
        registrar(rotulo, origem + " [rótulo]")
        registrar(treino_txt, origem + " [treino]")
        registrar(fase, origem + " [fase]")
        for linha in main._blocos_enxutos(
                estrutura, treino_txt, zonas.get("Z2"),
                p_z6=zonas.get("Z6"), fase=fase,
                p_z5=zonas.get("Z5")):
            registrar(str(linha), origem + " [linha enxuta]")
        vol_km = 0.0
        m_vol = re.match(r"([\d.,]+)\s*km", treino_txt)
        if m_vol:
            vol_km = float(m_vol.group(1).replace(",", "."))
        for passo in main._passos_da_estrutura(estrutura, vol_km):
            registrar(passo.nome, origem + " [passo]")

    for fase in _FASES:
        for dist in _DISTANCIAS:
            for exp in _EXPERIENCIAS:
                for perfil in _PERFIS:
                    for _d, _a, zonas in _PACES[:3]:
                        prim, sec = main._banco_estimulos(
                            fase, dist, exp, zonas["Z2"], zonas["Z3"],
                            zonas["Z4"], zonas["Z5"], zonas["Z6"],
                            perfil=perfil)
                        for est in list(prim) + list(sec):
                            chave = normalizar(est["desc_parte"], zonas)
                            templates.setdefault(
                                chave, (est["objetivo"],
                                        est["desc_parte"]))
    for chave in list(templates):
        for _d, _a, zonas in _PACES_AMOSTRA:
            desc = chave
            for zn in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
                desc = desc.replace("{" + zn + "}", zonas[zn])
            for vol in _VOLUMES:
                _v, estr = main.montar_estrutura_qualidade(
                    vol, 1.0, desc, zonas["Z2"], zonas["Z1"],
                    rec_km=0.5)
                da_estrutura(estr, f"{main.fmt_km(vol)}km", zonas,
                             "Fase Específica", f"banco:{chave[:60]}")
    doses = [0.4, 0.6, 0.8, 1.0, 1.3, 1.6, 2.0, 2.5, 3.0, 3.7, 4.4,
             5.2, 6.0, 7.0, 8.0]
    reescritos = {}
    for chave, (obj, _ex) in list(templates.items()):
        for _d, _a, zonas in _PACES_AMOSTRA[:2]:
            desc = chave
            for zn in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
                desc = desc.replace("{" + zn + "}", zonas[zn])
            est = main._estimulo(obj, 4.0, desc)
            for dose in doses:
                try:
                    novo = main._reescrever_dose(
                        est, dose, zonas["Z3"], zonas["Z4"],
                        zonas["Z5"], zonas["Z6"])
                except UnboundLocalError:
                    continue
                chave_nova = normalizar(novo["desc_parte"], zonas)
                if chave_nova != chave:
                    reescritos.setdefault(chave_nova,
                                          novo["desc_parte"])
    for chave in list(reescritos):
        _d, _a, zonas = _PACES_AMOSTRA[1]
        desc = chave
        for zn in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
            desc = desc.replace("{" + zn + "}", zonas[zn])
        for vol in (2, 5):
            _v, estr = main.montar_estrutura_qualidade(
                vol, 1.0, desc, zonas["Z2"], zonas["Z1"], rec_km=0.5)
            da_estrutura(estr, f"{main.fmt_km(vol)}km", zonas,
                         "Fase Específica", f"reescrita:{chave[:60]}")
    z = _PACES_AMOSTRA[1][2]
    fixos = [main._rodagem_leve_texto(z["Z2"], None, longo=False),
             main._rodagem_leve_texto(z["Z2"], None, longo=True)]

    class _Rng:
        def __init__(self, item):
            self.item = item

        def choice(self, seq):
            return self.item

    for i in range(4):
        variantes = [
            f"Rodagem Leve contínua ({z['Z2']})",
            f"Rodagem Leve ({z['Z2']}) + 4x 80m strides leves no final, voltando trotando/caminhando entre eles",
            f"Rodagem Leve progressiva dentro da zona ({z['Z2']}), terminando no teto da Z2",
            f"Rodagem Leve ({z['Z2']}) em terreno variado, sem forçar as subidas",
        ]
        fixos.append(main._rodagem_leve_texto(
            z["Z2"], _Rng(variantes[i]), longo=False))
        fixos.append(main._rodagem_leve_texto(
            z["Z2"], _Rng(variantes[i]), longo=True))
    for motivo in [
            "polimento: uma ativação só na semana, o resto é leve",
            "sem segundo estímulo enquanto houver dor",
            "semana de descarga",
            "o bloco em pace de prova do longo conta como a segunda exposição de qualidade da semana",
            "base inicial protegida",
            "qualidade concentrada no estímulo principal da semana"]:
        fixos.append(f"Rodagem Leve ({z['Z2']}) — {motivo}")
        fixos.append(f"Rodagem Leve ({z['Z2']}) — {motivo}"
                     " + 6x 80m strides leves no final, voltando trotando/caminhando entre eles")
    fixos.append(f"Soltura Leve Pré-Longo ({z['Z1']})")
    fixos.append(f"Rodagem Leve ({z['Z2']}) — semana da prova, sem forçar")
    fixos.append(f"Rodagem Leve ({z['Z2']}) — semana da prova, sem forçar + 4x 80m strides leves no final, voltando trotando/caminhando entre eles")
    fixos.append(f"Longo específico: {main.fmt_km(12)}km rodagem leve ({z['Z2']}) + "
                 f"{main.fmt_km(6)}km em pace de prova ({z['Alvo']}) + "
                 f"{main.fmt_km(2)}km desaquecimento ({z['Z1']})")
    fixos.append("Longo de descarga: rodagem leve "
                 f"({z['Z2']}), sem bloco de prova")
    fixos.append(f"Rodagem Leve ({z['Z2']}) — semana de durabilidade: o bloco em pace de prova do longo é a exposição de qualidade da semana")
    fixos.append(f"Rodagem leve com dor em observação ({z['Z2']}): sem tiro e sem strides enquanto houver dor; se a dor aumentar durante o treino, pare — planilha não trata dor.")
    fixos.append(f"Base inicial: rodagem leve ({z['Z2']}) com trechos de corrida/caminhada se precisar, sem strides nas duas primeiras semanas")
    fixos.append(f"Base inicial: rodagem leve ({z['Z2']}) com trechos de corrida/caminhada se precisar + 4x 80m strides leves por esforço (PSE 6/10, aceleração solta e confortável, sem pace-alvo) no final")
    fixos.append(f"Base inicial: rodagem leve ({z['Z2']}) com trechos de corrida/caminhada se precisar + 4x 80m strides leves no final, voltando trotando/caminhando entre eles (sem tiro forte nas primeiras semanas)")
    fixos.append(f"Rodagem Leve ({z['Z2']})")
    for descanso in ["Descanso — recuperação",
                     "Descanso — polimento: menos dias para chegar inteiro",
                     "Descanso — véspera da prova",
                     "Descanso pós-prova — recuperação"]:
        registrar(descanso, "fixo [descanso]")
        for linha in main._blocos_enxutos(descanso, "0km", z["Z2"]):
            registrar(str(linha), "fixo [descanso enxuto]")
    estr_prova = (f"Dia da prova (21 km): aquecimento leve de "
                  f"10–15 min ({z['Z1']}) + strides curtos; largue "
                  f"no ritmo-alvo ({z['Alvo']}) sem forçar o "
                  "primeiro terço. A distância da prova não entra "
                  "no volume de treino da semana.")
    fixos.append(estr_prova)
    for i, estr in enumerate(fixos):
        da_estrutura(estr, f"{main.fmt_km(8)}km", z,
                     "Fase Específica", f"fixo[{i}]")
    da_estrutura(estr_prova, "21km — PROVA", z,
                 "Polimento (Tapering)", "fixo[prova]")
    for fase in _FASES:
        registrar(fase, "fase")
    _CORPUS = sorted(inputs)
    return _CORPUS


def test_f4_saida_do_tradutor_congelada():
    inputs = _derivar_corpus()
    # Piso anti-encolhimento (medido no lote: 7.664 entradas).
    assert len(inputs) >= 7000, len(inputs)
    saidas = {}
    i18n_en.limpar_registros_cobertura()
    try:
        for texto in inputs:
            saidas[texto] = [i18n_en._translate_candidato(texto),
                             i18n_en.translate_text(texto)]
    finally:
        i18n_en.limpar_registros_cobertura()
    blob = json.dumps(saidas, ensure_ascii=False, sort_keys=True)
    obtido = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    assert obtido == _DOOURADO, (
        "a saída do tradutor EN mudou em relação ao comportamento "
        f"pré-F4 (sha256 {obtido} != dourado {_DOOURADO}); se a "
        "mudança for deliberada e aprovada, recongele o dourado "
        "neste arquivo nomeando o lote — nunca em silêncio")


def test_f4_sem_recompilacao_por_chamada():
    fonte = inspect.getsource(i18n_en._translate_candidato)
    assert "re.sub(" not in fonte, (
        "_translate_candidato voltou a chamar re.sub com padrão "
        "por chamada (a recompilação do F4)")
    assert "re.compile(" not in fonte, (
        "_translate_candidato voltou a compilar padrão por chamada")
    assert len(i18n_en._FRASES_COMPILADAS) == \
        len(i18n_en._FRASES_ORDENADAS)
    assert len(i18n_en._PALAVRAS_COMPILADAS) == \
        len(i18n_en._PALAVRAS_ORDENADAS)
    for padrao, pt, _en in (list(i18n_en._FRASES_COMPILADAS)
                            + list(i18n_en._PALAVRAS_COMPILADAS)):
        assert padrao.pattern == \
            rf"(?<!\w){re.escape(pt)}(?!\w)", pt
    n_ci = sum(len(g) for g in i18n_en._INDICE_CI.values())
    n_ci_comp = sum(len(g)
                    for g in i18n_en._INDICE_CI_COMPILADO.values())
    assert n_ci == n_ci_comp
    for grupo in i18n_en._INDICE_CI_COMPILADO.values():
        for padrao, _en in grupo:
            assert padrao.flags & re.I


def test_f4_teto_cpu_por_chamada():
    amostra = _derivar_corpus()[::12][:600]
    assert len(amostra) == 600
    i18n_en.limpar_registros_cobertura()
    t0 = time.process_time()
    try:
        for texto in amostra:
            i18n_en.translate_text(texto)
    finally:
        i18n_en.limpar_registros_cobertura()
    ms = 1000 * (time.process_time() - t0) / len(amostra)
    assert ms < 5.0, (
        f"translate_text voltou a custar {ms:.2f} ms de CPU por "
        "chamada (teto 5 ms; o estado pré-F4 media ~49,7 ms)")


def test_f4_plano_longo_abaixo_do_teto():
    import gerar_pdf_en
    ficha = main.FichaAluno(
        codigo_acesso="F4TRAVA", nome="Trava F4", distancia="42 km",
        idade=35,
        data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
        dias_treino=["Segunda", "Terça", "Quinta", "Sexta",
                     "Domingo"],
        dia_longo="Domingo", fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas", tempo_atual="3:55:00",
        tempo_alvo="3:40:00", volume_semanal=45,
        experiencia="Intermediário", anos_corrida="2a_5a",
        maior_distancia="15_21km")
    plano = main._montar_dados_plano(ficha, "F4TRAVA")
    t0 = time.process_time()
    adaptado = gerar_pdf_en.adaptar_plano_real(
        plano, ficha, main._blocos_enxutos,
        main._blocos_grafico_treino)
    treinos = main._treinos_do_plano(ficha, plano, "en")
    cpu = time.process_time() - t0
    assert len(adaptado["semanas"]) >= 20
    assert len(treinos) >= 90
    assert cpu < 10.0, (
        f"gerar os treinos EN de um plano longo voltou a custar "
        f"{cpu:.1f} s de CPU (teto 10 s; o estado pré-F4 passava "
        "de 90 s em parede)")
