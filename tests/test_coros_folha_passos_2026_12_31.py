"""Trava do Achado nº 1 da bateria final (30/12/2026) — folha
COROS (e os .FIT, que consomem os mesmos passos) montavam o passo
principal das sessões contínuas com o teto da faixa de velocidade
(km/h) lido como metros: sessão de 4 km virava passo de 8.600 m,
e o nome do passo vazava o fragmento "(06" do pace.

Causa: em _passos_da_estrutura, o ramo do "km no meio do segmento"
buscava "N km" no segmento cru — e o primeiro "N km" de uma
sessão contínua é o teto da velocidade dentro de
"(06:57 a 07:41/km · 7,8–8,6 km/h)". Correção (31/12/2026): a
busca de distância e o nome desse ramo rodam no segmento sem a
faixa de pace/velocidade (_RE_FAIXA_PAREN); a distância de
verdade do bloco vem sempre antes da faixa e casa igual, e a
sessão contínua pura cai no ramo que já existia e usa o volume
escrito na tabela (o mesmo do PDF).

Estes testes travam:
- contínua pura: passo único com a distância da sessão (a do
  PDF), nome limpo, pace da faixa;
- contínua + strides: passo principal = volume da sessão e os
  strides preservados;
- dia da prova: soma dos passos = distância da prova, sem
  passo fantasma nem fragmento;
- sessões estruturadas/intervaladas (Aq + bloco + Desaq, longo
  específico): passos IDÊNTICOS aos de antes da correção — a
  família que já montava certo não muda;
- matriz de planos reais (folha × PDF): nenhum passo maior que
  a sessão — o INVARIANTE F9 (passo ≤ volume da sessão), travado
  como asserção permanente em test_matriz_folha_vezes_pdf e em
  test_folha_en_sem_fragmento_nem_passo_maior —, contínua pura
  sempre com o volume exato, nenhum nome com fragmento "(DD",
  em PT e na folha EN.
"""
import re
from datetime import date, timedelta

import main

FRAG = re.compile(r"\(\d{2}$|\(\d{2}:")


def _dists(passos):
    return [p.duracao[1] for p in passos if p.duracao[0] == "distancia"]


def test_continua_pura_passo_eh_a_sessao():
    passos = main._passos_da_estrutura(
        "Rodagem Leve contínua (06:57 a 07:41/km · 7,8–8,6 km/h)", 4.0)
    assert len(passos) == 1
    p = passos[0]
    assert p.duracao == ("distancia", 4000)
    assert p.nome == "Rodagem Leve contínua"
    assert p.pace_s_km == (417, 461)


def test_continua_longa_nao_subconta():
    # na base o passo saía 8.400 m numa sessão de 12 km (o teto
    # da velocidade era MENOR que a sessão: errava para baixo)
    passos = main._passos_da_estrutura(
        "Endurance: Rodagem Leve contínua "
        "(07:11 a 07:56/km · 7,6–8,4 km/h)", 12.0)
    assert _dists(passos) == [12000]
    assert not FRAG.search(passos[0].nome)
    # nome do passo é o rótulo da sessão, como a folha já
    # mostrava nas sessões com rótulo — nunca palavra cortada
    assert passos[0].nome == "Endurance"
    passos = main._passos_da_estrutura(
        "Endurance: Rodagem Leve progressiva dentro da zona "
        "(07:11 a 07:56/km · 7,6–8,4 km/h), terminando no teto "
        "da Z2", 26.0)
    assert _dists(passos) == [26000]
    assert passos[0].nome == "Endurance"


def test_continua_soltura_nome_limpo():
    passos = main._passos_da_estrutura(
        "Soltura Leve Pré-Longo (06:57 a 07:41/km · 7,8–8,6 km/h)",
        10.0)
    assert _dists(passos) == [10000]
    assert passos[0].nome == "Soltura Leve Pré-Longo"


def test_continua_com_strides_principal_eh_o_volume():
    passos = main._passos_da_estrutura(
        "Base inicial: rodagem leve (06:57 a 07:41/km · 7,8–8,6 km/h) "
        "com trechos de corrida/caminhada se precisar + 4x 80m "
        "strides leves no final, voltando trotando/caminhando entre "
        "eles (sem tiro forte nas primeiras semanas)", 4.0)
    assert passos[0].duracao == ("distancia", 4000)
    assert _dists(passos) == [4000, 80, 80, 80, 80]
    assert not FRAG.search(passos[0].nome)


def test_dia_da_prova_sem_passo_fantasma():
    passos = main._passos_da_estrutura(
        "Dia da prova (5 km): aquecimento leve de 10–15 min "
        "(07:41 a 08:17/km · 7,2–7,8 km/h) + strides curtos; largue "
        "no ritmo-alvo (05:28 a 05:34/km · 10,8–11,0 km/h) sem "
        "forçar o primeiro terço. A distância da prova não entra "
        "no volume de treino da semana.", 5.0)
    assert sum(_dists(passos)) == 5000
    assert all(d <= 5000 for d in _dists(passos))
    assert all(not FRAG.search(p.nome) for p in passos)


def test_estruturada_limiar_identica_a_base():
    # família que já montava certo: NÃO pode mudar um passo
    passos = main._passos_da_estrutura(
        "2,2km Aq progressivo (07:41 a 08:17/km · 7,2–7,8 km/h) + "
        "Ritmo: 0,8km contínuos em Z4 (06:04 a 06:18/km · "
        "9,5–9,9 km/h) + 1km Desaq (07:41 a 08:17/km · "
        "7,2–7,8 km/h)", 4.0)
    assert [(p.nome, p.duracao, p.intensidade) for p in passos] == [
        ("Aq progressivo", ("distancia", 2200), "aquecimento"),
        ("Ritmo", ("distancia", 800), "ativo"),
        ("Desaq", ("distancia", 1000), "desaquecimento")]


def test_estruturada_moderado_identica_a_base():
    passos = main._passos_da_estrutura(
        "3,5km Aq progressivo (07:15 a 07:48/km · 7,7–8,3 km/h) + "
        "Moderado: 1,5km contínuos em Z3 (06:02 a 06:25/km · "
        "9,4–9,9 km/h) + 1km Desaq (07:15 a 07:48/km · "
        "7,7–8,3 km/h)", 6.0)
    assert [(p.nome, p.duracao, p.intensidade) for p in passos] == [
        ("Aq progressivo", ("distancia", 3500), "aquecimento"),
        ("Moderado", ("distancia", 1500), "ativo"),
        ("Desaq", ("distancia", 1000), "desaquecimento")]


def test_longo_especifico_identico_a_base():
    passos = main._passos_da_estrutura(
        "Longo específico: 9km rodagem leve (07:11 a 07:56/km · "
        "7,6–8,4 km/h) + 2km em pace de prova (05:39 a 05:45/km · "
        "10,4–10,6 km/h) + 1km desaquecimento (07:56 a 08:32/km · "
        "7,0–7,6 km/h)", 12.0)
    assert [(p.nome, p.duracao, p.intensidade) for p in passos] == [
        ("Longo específico", ("distancia", 9000), "ativo"),
        ("em pace de prova", ("distancia", 2000), "ativo"),
        ("desaquecimento", ("distancia", 1000), "desaquecimento")]


def _ficha(**kw):
    base = dict(
        codigo_acesso="SONDA", nome="Sonda COROS", distancia="21 km",
        idade=35,
        data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
        dias_treino=["Segunda", "Quarta", "Sexta", "Domingo"],
        dia_longo="Domingo", fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas", tempo_atual="1:52:00",
        tempo_alvo="1:40:00", volume_semanal=40,
        experiencia="Iniciante", anos_corrida="comecando",
        maior_distancia="ate_5km")
    base.update(kw)
    return main.FichaAluno(**base)


_FICHAS_MATRIZ = [
    _ficha(distancia="5 km", volume_semanal=18,
           dias_treino=["Segunda", "Quarta", "Sábado"],
           dia_longo="Sábado",
           tempo_atual="31:00", tempo_alvo="28:00"),
    _ficha(distancia="10 km", volume_semanal=32,
           tempo_atual="49:00", tempo_alvo="44:00"),
    _ficha(distancia="21 km", volume_semanal=45),
    _ficha(distancia="42 km", volume_semanal=55,
           dias_treino=["Segunda", "Terça", "Quinta", "Sábado",
                        "Domingo"],
           tempo_atual="4:30:00", tempo_alvo="4:10:00"),
    _ficha(distancia="42 km", volume_semanal=38,
           tempo_atual="5:20:00", tempo_alvo="4:50:00",
           lesao_12m="com_dor", dor_atual=True, tipo_dor="muscular",
           dor_escala=4),
    _ficha(distancia="15 km", volume_semanal=28,
           dias_treino=["Terça", "Quinta", "Domingo"],
           tempo_atual="1:22:00", tempo_alvo="1:14:00"),
]


def _tem_reps(estrutura):
    return any(main._RE_REPETICOES.search(s)
               for s in estrutura.split(" + "))


def _eh_continua_pura(estrutura):
    segs = [s for s in estrutura.split(" + ") if s.strip()]
    if len(segs) != 1:
        return False
    seg = segs[0]
    if re.match(r"^\d+(?:[.,]\d+)?\s*km\b", seg):
        return False
    if re.search(r"\d+x\s+\d+(?:[.,]\d+)?\s*(km|m)\b", seg):
        return False
    return True


def test_matriz_folha_vezes_pdf():
    """Folha × PDF na matriz: os passos nascem da mesma estrutura
    que o PDF imprime — nenhum passo pode passar da sessão, a
    contínua pura é exatamente o volume da tabela e nenhum nome
    carrega o fragmento do pace."""
    sessoes = 0
    for ficha in _FICHAS_MATRIZ:
        plano = main._montar_dados_plano(ficha, "SONDA")
        for sem in plano["dados_pdf"]:
            for tr in sem["treinos"]:
                if tr["Treino"].strip().startswith("0km"):
                    continue
                m_vol = re.match(r"([\d.,]+)\s*km", tr["Treino"])
                vol_km = (float(m_vol.group(1).replace(",", "."))
                          if m_vol else 0.0)
                if not vol_km:
                    continue
                sessoes += 1
                passos = main._passos_da_estrutura(
                    tr["Estrutura"], vol_km)
                vol_m = int(round(vol_km * 1000))
                for p in passos:
                    if p.duracao[0] == "distancia":
                        assert p.duracao[1] <= vol_m, (
                            tr["Treino"], tr["Estrutura"], p)
                    # o fragmento "(DD" é o defeito DESTE lote no
                    # ramo contínuo; o ramo de repetições tem uma
                    # truncagem de nome pré-existente e idêntica
                    # antes/depois (fora do escopo — ver relatório)
                    if not _tem_reps(tr["Estrutura"]):
                        assert not FRAG.search(p.nome), (
                            tr["Treino"], tr["Estrutura"], p.nome)
                if _eh_continua_pura(tr["Estrutura"]):
                    assert _dists(passos) == [vol_m], (
                        tr["Treino"], tr["Estrutura"], passos)
    assert sessoes > 200  # a matriz tem que exercitar de verdade


def test_folha_en_sem_fragmento_nem_passo_maior():
    # a folha EN consome os MESMOS passos (o parsing lê o PT e os
    # nomes são traduzidos depois — caminho de _treinos_do_plano)
    from exportacao_ciclo import Treino, folha_coros
    from i18n_en import translate_text
    ficha = _FICHAS_MATRIZ[0]
    plano = main._montar_dados_plano(ficha, "SONDA")
    vistos = 0
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            if tr["Treino"].strip().startswith("0km"):
                continue
            m_vol = re.match(r"([\d.,]+)\s*km", tr["Treino"])
            vol_km = (float(m_vol.group(1).replace(",", "."))
                      if m_vol else 0.0)
            if not vol_km or _tem_reps(tr["Estrutura"]):
                continue
            vistos += 1
            passos = [main.Passo(translate_text(p.nome), p.duracao,
                                 p.intensidade, p.pace_s_km)
                      for p in main._passos_da_estrutura(
                          tr["Estrutura"], vol_km)]
            texto = folha_coros(
                Treino(data=date(2027, 1, 4), titulo="T",
                       passos=passos), "en")
            assert not re.search(r"\(\d{2}:", texto), tr["Estrutura"]
            for p in passos:
                assert not FRAG.search(p.nome), p.nome
                if p.duracao[0] == "distancia":
                    assert p.duracao[1] <= int(round(vol_km * 1000))
    assert vistos > 20
