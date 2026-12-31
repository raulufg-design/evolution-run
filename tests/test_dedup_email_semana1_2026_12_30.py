# -*- coding: utf-8 -*-
"""Lote DEDUP E-MAIL SEMANA 1 (30/12/2026) — trava de regressão.

O defeito: no e-mail "Seu Desafio Semana 1 chegou", o parágrafo do
aviso da construção da primeira maratona aparecia DUAS vezes, palavra
por palavra — uma no topo (via lista `avisos` do payload, montada por
avisos_do_plano) e outra no Raio-X do ciclo (via
raio_x_ciclo.construcao_primeira_maratona.aviso) — porque o MESMO
aviso entra no payload por dois caminhos e _blocos_email_amostra
imprimia os dois. No Raio-X ainda havia uma terceira versão resumida
da mesma ideia ("o ciclo sobe por marcos graduais até X km...") logo
antes do parágrafo completo.

Desenho aprovado (prévia 30/12/2026): fica UMA ocorrência, a do
Raio-X; a cópia do topo é suprimida na montagem do e-mail e a frase
resumida do Raio-X (ramo não-bloqueado) sai junto. A trava garante:
(1) o aviso da construção aparece exatamente 1x nos corpos texto e
HTML, nas três variantes (limpo, ajustado, bloqueado);
(2) a frase resumida não volta;
(3) nenhum parágrafo longo de bloco se repete no e-mail, na matriz
de perfis (o detector é sobre BLOCOS de parágrafo — linhas de
estrutura repetidas entre sessões distintas são prescrição legítima
e ficam fora);
(4) sem Raio-X no payload, o aviso NÃO some: continua no topo
(a supressão só age quando o Raio-X vai exibir o aviso).
"""
import main

PAR_LIMPO = ("Construção da primeira maratona: este ciclo se "
             "organiza para chegar a 28-30 km de longo")
RESUMIDA = "o ciclo sobe por marcos graduais até"

_DIAS5 = ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"]
_DIAS3 = ["Terça", "Quinta", "Sábado"]

PERFIL_DEFEITO = dict(
    objetivo="42 km", nivel="iniciante", rotina="forte",
    dor="nenhuma", idade_faixa="30_39", dias_treino=_DIAS5,
    tempo_distancia="10 km", tempo_recente="0:55:00")


def _corpos(kw):
    amostra = main.gerar_amostra(main.RespostasQuizCurto(**kw))
    return (main._corpo_email_amostra_lead_texto("Trava", amostra),
            main._corpo_email_amostra_lead_html("Trava", amostra),
            amostra)


def test_aviso_construcao_uma_ocorrencia_no_caso_do_defeito():
    texto, html_, _ = _corpos(PERFIL_DEFEITO)
    for corpo in (texto, html_):
        assert corpo.count(PAR_LIMPO) == 1, corpo.count(PAR_LIMPO)
        assert RESUMIDA not in corpo


def test_aviso_construcao_uma_ocorrencia_nas_variantes():
    variantes = [
        # Ajustado (idade 60+): aviso "Construção ... ajustada (...)"
        (dict(PERFIL_DEFEITO, idade_faixa="60_mais"),
         "Construção da primeira maratona ajustada"),
        # Bloqueado por dor: aviso "Prontidão para a maratona
        # incompleta neste desenho: com dor atual..."
        (dict(PERFIL_DEFEITO, dor="atual"),
         "Prontidão para a maratona incompleta neste desenho"),
        # Bloqueado por volume baixo (rotina leve, 3 dias)
        (dict(objetivo="42 km", nivel="iniciante", rotina="leve",
              dor="nenhuma", idade_faixa="30_39", dias_treino=_DIAS3,
              tempo_distancia="10 km", tempo_recente="0:55:00"),
         "Prontidão para a maratona incompleta neste desenho"),
    ]
    for kw, trecho in variantes:
        texto, html_, _ = _corpos(kw)
        for corpo in (texto, html_):
            assert corpo.count(trecho) == 1, (trecho, corpo.count(trecho))
            assert RESUMIDA not in corpo


def test_nenhum_paragrafo_longo_duplicado_na_matriz():
    matriz = []
    for dist in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
        for nivel in ["iniciante", "intermediario", "avancado"]:
            for rotina, dias in [("leve", _DIAS3), ("forte", _DIAS5)]:
                matriz.append(dict(
                    objetivo=dist, nivel=nivel, rotina=rotina,
                    dor="nenhuma", idade_faixa="30_39",
                    dias_treino=dias, tempo_distancia="10 km",
                    tempo_recente="0:55:00"))
    for kw in matriz:
        amostra = main.gerar_amostra(main.RespostasQuizCurto(**kw))
        vistos = {}
        for bloco in main._blocos_email_amostra(amostra):
            if bloco["tipo"] != "paragrafo":
                continue
            for linha in bloco["linhas"]:
                if len(linha) >= 80:
                    vistos[linha] = vistos.get(linha, 0) + 1
        repetidos = {l: n for l, n in vistos.items() if n > 1}
        assert not repetidos, (kw["objetivo"], kw["nivel"],
                               kw["rotina"], repetidos)


def test_sem_raio_x_o_aviso_da_construcao_fica_no_topo():
    """Guarda da condição da supressão: payload sem raio_x_ciclo
    (o Raio-X não vai exibir o aviso) — o aviso da lista continua
    no e-mail; nada some em silêncio."""
    _, _, amostra = _corpos(PERFIL_DEFEITO)
    sem_rx = dict(amostra)
    sem_rx["semana"] = dict(amostra["semana"])
    sem_rx["semana"].pop("raio_x_ciclo", None)
    texto = main._corpo_email_amostra_lead_texto("Trava", sem_rx)
    assert texto.count(PAR_LIMPO) == 1
