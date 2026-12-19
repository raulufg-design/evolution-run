"""Fase 1, Lote 3 (18/12, prévia): refino cirúrgico da L7.

Até o Lote 2, quando UMA sessão estourava o teto de tempo, o
ajuste remontava a SEMANA INTEIRA (o volume planejado caía e todas
as sessões mudavam). O Lote 3 corta SOMENTE a sessão que estoura,
dentro da própria montagem: as demais sessões do plano saem byte a
byte iguais às do plano sem teto.

Travas provadas aqui:
- Cirurgia: nos casos desenhados, as sessões alteradas pelo teto
  são exatamente as que estouravam no plano sem teto (longo de
  pico) ou um subconjunto delas (qualidade) — nenhuma sessão
  dentro do teto muda.
- Teto respeitado: plano entregue (não bloqueado) tem 0 sessões
  acima do teto pelo estimador oficial.
- Estrutura preservada: a sessão cortada mantém
  aquecimento/principal/desaquecimento.
- Sem teto / teto folgado: conteúdo idêntico ao plano sem teto.
- Teto incompatível com o mínimo estrutural (bloco de prova do
  longo + leve + desaquecimento): bloqueio honesto com aviso —
  nunca exceção silenciosa nem plano destroçado até o piso.
"""
import hashlib
import json
from datetime import date, timedelta

import pytest

import main

# Item 4 (19/12/2026): DATA DE REFERÊNCIA CONGELADA deste módulo.
# As fichas nasciam de date.today() + 16 semanas — e a data da prova
# entra na semente de variação do plano e no alinhamento do ciclo,
# então o cenário desenhado mudava a cada dia: o teste do bloqueio
# honesto passava em 18/12 e falhava em 19/12 sem nenhuma mudança de
# código (provado na base intacta durante a publicação do item 3).
# Agora a ficha nasce de uma data fixa e o motor enxerga essa mesma
# data como "hoje" durante cada teste (fixture abaixo): o cenário
# verificado é EXATAMENTE o desenhado, em qualquer dia do calendário.
_HOJE_CONGELADO = date(2026, 12, 18)


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return _HOJE_CONGELADO


@pytest.fixture(autouse=True)
def _congelar_hoje_no_motor(monkeypatch):
    """O motor (main) enxerga a data congelada como hoje: sem isto,
    _montar_dados_plano mediria o ciclo contra o hoje real e o
    número de semanas derivaria com o calendário."""
    monkeypatch.setattr(main, "date", _DataCongelada)

TEMPOS = {
    "10 km": [("1:08:00", "1:00:00"), ("0:52:00", "0:48:00"),
              ("0:42:00", "0:40:00")],
    "15 km": [("1:45:00", "1:35:00"), ("1:20:00", "1:14:00"),
              ("1:05:00", "1:02:00")],
    "21 km": [("2:30:00", "2:15:00"), ("1:50:00", "1:42:00"),
              ("1:30:00", "1:26:00")],
}
NIVEIS = [
    dict(experiencia="Iniciante", anos_corrida="comecando",
         maior_distancia="ate_5km", volume_semanal=25),
    dict(experiencia="Intermediário", anos_corrida="2a_5a",
         maior_distancia="15_21km", volume_semanal=45),
    dict(experiencia="Avançado", anos_corrida="mais_5a",
         maior_distancia="maratona_mais", volume_semanal=70),
]
DIAS5 = ["Segunda", "Terça", "Quinta", "Sexta", "Domingo"]
DIAS4 = ["Terça", "Quinta", "Sábado", "Domingo"]


def _ficha(dist, idx, dias, semanas=16, **kw):
    nivel = NIVEIS[idx]
    base = dict(
        codigo_acesso="FASE1L3", nome="Fase Um Lote Tres",
        distancia=dist, idade=35,
        data_prova=(_HOJE_CONGELADO + timedelta(weeks=semanas)).isoformat(),
        dias_treino=dias, dia_longo="Domingo", fortalecimento="1x",
        lesao_12m="nao", regularidade="quase_todas",
        tempo_atual=TEMPOS[dist][idx][0],
        tempo_alvo=TEMPOS[dist][idx][1],
        volume_semanal=nivel["volume_semanal"],
        experiencia=nivel["experiencia"],
        anos_corrida=nivel["anos_corrida"],
        maior_distancia=nivel["maior_distancia"])
    base.update(kw)
    return main.FichaAluno(**base)


def _conteudo(plano):
    return [
        {"semana": s["semana"], "fase": s["fase"],
         "volume": s["volume"],
         "treinos": [{"dia": t["Dia"], "treino": t["Treino"],
                      "estrutura": t["Estrutura"]}
                     for t in s["treinos"]]}
        for s in plano["dados_pdf"]]


def _hash_conteudo(plano):
    return hashlib.sha256(json.dumps(
        _conteudo(plano), ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _acima_do_teto(plano, ficha):
    """{(semana, dia)} exibidos acima do teto aplicável."""
    tg = ficha.tempo_max_sessao_min
    tl = ficha.tempo_max_longo_min or tg
    ruins = set()
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            if "PROVA" in str(tr["Treino"]) or \
                    str(tr["Estrutura"]).startswith("Descanso"):
                continue
            teto = tl if tr["Dia"] == ficha.dia_longo else tg
            if not teto:
                continue
            if main._duracao_estimada_sessao_min(tr, ficha) > teto:
                ruins.add((sem["semana"], tr["Dia"]))
    return ruins


def _alteradas(ref, plano):
    """{(semana, dia)} cujo (treino, estrutura) difere da referência."""
    mapa = {}
    for sem in ref["dados_pdf"]:
        for t in sem["treinos"]:
            mapa[(sem["semana"], t["Dia"])] = (t["Treino"],
                                               t["Estrutura"])
    dif = set()
    for sem in plano["dados_pdf"]:
        for t in sem["treinos"]:
            k = (sem["semana"], t["Dia"])
            if mapa.get(k) != (t["Treino"], t["Estrutura"]):
                dif.add(k)
    return dif


def test_cirurgico_longo_de_pico_so_os_longos_que_estouram_mudam():
    """Teto de longo que morde só os 2 longos do pico (21 km
    intermediário, 120 min): as únicas sessões alteradas são
    exatamente as que estouravam — cirurgia perfeita."""
    f_livre = _ficha("21 km", 1, DIAS4)
    f_teto = _ficha("21 km", 1, DIAS4, tempo_max_longo_min=120)
    p_livre = main._montar_dados_plano(f_livre, "FASE1L3")
    p_teto = main._montar_dados_plano(f_teto, "FASE1L3")
    viol = _acima_do_teto(p_livre, f_teto)
    assert len(viol) == 2  # desenho do caso: só os longos do pico
    assert _alteradas(p_livre, p_teto) == viol
    assert not p_teto["limites_sessao"]["bloqueado"]
    assert _acima_do_teto(p_teto, f_teto) == set()


def test_cirurgico_qualidade_nenhuma_sessao_dentro_do_teto_muda():
    """Teto geral apertado (10 km iniciante, 54 min): toda sessão
    alterada é uma que estourava no plano sem teto; o plano sai
    entregue, sem bloqueio e sem sessão acima do teto."""
    f_livre = _ficha("10 km", 0, DIAS5)
    f_teto = _ficha("10 km", 0, DIAS5, tempo_max_sessao_min=54,
                    tempo_max_longo_min=400)
    p_livre = main._montar_dados_plano(f_livre, "FASE1L3")
    p_teto = main._montar_dados_plano(f_teto, "FASE1L3")
    viol = _acima_do_teto(p_livre, f_teto)
    assert viol  # o teto morde de verdade neste desenho
    alteradas = _alteradas(p_livre, p_teto)
    assert alteradas and alteradas <= viol
    assert not p_teto["limites_sessao"]["bloqueado"]
    assert _acima_do_teto(p_teto, f_teto) == set()


def test_cirurgico_preserva_estrutura_da_sessao_cortada():
    """A sessão cortada encolhe em km, mas continua com
    aquecimento e desaquecimento impressos (estrutura de 3 partes
    da planilha enxuta não é destruída pelo corte)."""
    f_livre = _ficha("10 km", 0, DIAS5)
    f_teto = _ficha("10 km", 0, DIAS5, tempo_max_sessao_min=54,
                    tempo_max_longo_min=400)
    p_livre = main._montar_dados_plano(f_livre, "FASE1L3")
    p_teto = main._montar_dados_plano(f_teto, "FASE1L3")
    alteradas = _alteradas(p_livre, p_teto)
    assert alteradas
    mapa_livre = {(s["semana"], t["Dia"]): t
                  for s in p_livre["dados_pdf"] for t in s["treinos"]}
    mapa_teto = {(s["semana"], t["Dia"]): t
                 for s in p_teto["dados_pdf"] for t in s["treinos"]}
    for k in alteradas:
        antes, depois = mapa_livre[k], mapa_teto[k]
        km_antes = float(str(antes["Treino"]).replace("km", "")
                         .replace(",", "."))
        km_depois = float(str(depois["Treino"]).replace("km", "")
                          .replace(",", "."))
        assert km_depois < km_antes
        assert "Aq" in depois["Estrutura"]
        assert "Desaq" in depois["Estrutura"]


def test_sem_teto_e_teto_folgado_identicos():
    """Teto que nunca morde (300/400 min) não pode mudar uma
    vírgula do plano sem teto."""
    p_sem = main._montar_dados_plano(_ficha("10 km", 0, DIAS5),
                                     "FASE1L3")
    p_folgado = main._montar_dados_plano(
        _ficha("10 km", 0, DIAS5, tempo_max_sessao_min=300,
               tempo_max_longo_min=400), "FASE1L3")
    assert _hash_conteudo(p_sem) == _hash_conteudo(p_folgado)


def test_data_de_referencia_congelada_nos_dois_lados():
    """Trava do congelamento (item 4): a ficha nasce da data fixa e
    o motor enxerga a mesma data como hoje — se alguém devolver
    date.today() a qualquer um dos lados, esta trava quebra em
    qualquer dia que não seja 18/12/2026."""
    assert main.date.today() == _HOJE_CONGELADO
    f = _ficha("15 km", 1, DIAS5, tempo_max_sessao_min=30)
    assert f.data_prova == "2027-04-09"  # 2026-12-18 + 16 semanas
    p = main._montar_dados_plano(f, "FASE1L3")
    assert p["semanas_totais"] == 16


def test_teto_incompativel_com_minimo_estrutural_bloqueia_honesto():
    """15 km intermediário com teto de 30 min: o longo específico
    no mínimo estrutural (bloco de prova + leve + desaquecimento)
    não cabe — o plano bloqueia com aviso honesto em vez de
    entregar sessão acima do teto ou destroçar a semana ao piso."""
    f = _ficha("15 km", 1, DIAS5, tempo_max_sessao_min=30)
    p = main._montar_dados_plano(f, "FASE1L3")
    lim = p["limites_sessao"]
    assert lim["bloqueado"] is True
    assert lim["sessoes_acima_teto"] >= 1
    assert any("Tempo máximo por sessão" in str(a)
               for a in p["avisos"])
    # E o resíduo é o longo no mínimo estrutural, não um leve
    # qualquer: toda sessão acima do teto é o dia do longo.
    assert all(dia == "Domingo" for _s, dia in _acima_do_teto(p, f))
