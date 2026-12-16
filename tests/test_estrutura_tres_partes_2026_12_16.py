"""Trava Raul 16/12/2026: planilha em exatamente 3 partes.

Aquecimento, parte principal e desaquecimento. Sem sub-bloco leve
interno ("3,2 km leves", "0,1 km leve") dentro da parte principal.
Descanso ativo (trotando leve) mostra pace/velocidade do leve;
descanso passivo vem escrito "parado ou caminhando".
Quadro de avisos simplificado sem perder segurança.
"""
import re

import main

PZ1 = "05:24 a 05:50/km · 10,3–11,1 km/h"
PZ2 = "04:52 a 05:24/km · 11,1–12,3 km/h"
PZ4 = "04:14 a 04:24/km · 13,7–14,2 km/h"


def test_motor_sem_subbloco_leve_excedente_vai_para_aq_desaq():
    for vol_dia, parte in [(17, 8.8), (15, 2), (10, 4), (6, 0.8), (12, 5.6)]:
        vol, estr = main.montar_estrutura_qualidade(
            vol_dia, parte, f"Tiros ({PZ4}) c/ 2' rec", PZ2, PZ1,
            rec_km=0.1)
        assert vol == vol_dia
        assert "Rodagem Leve" not in estr, estr
        assert "Aq progressivo" in estr and "Desaq" in estr, estr
        # soma aq + parte + rec + desaq fecha o dia (display 1 casa)
        aq = float(re.match(r"([\d,]+)km Aq", estr).group(1).replace(",", "."))
        desaq = float(re.search(r"([\d,]+)km Desaq", estr).group(1).replace(",", "."))
        m_rec = re.search(r"recuperações leves somam ([\d,]+)km", estr)
        rec = float(m_rec.group(1).replace(",", ".")) if m_rec else 0.0
        # Distribuicao 16/12: sem enchimento — aq <= 3,5 e
        # desaq <= 2,5; excedente vira recuperacao da parte
        # principal e a soma continua fechando o dia.
        assert aq <= 3.5 and desaq <= 2.5, estr
        assert abs(aq + desaq + parte + rec - vol_dia) <= 0.15, estr


def test_pdf_tres_partes_e_descanso_ativo_com_pace_do_leve():
    linhas = main._blocos_enxutos(
        f"4,6km Aq progressivo ({PZ1}) + 8x 1000m ({PZ4}) c/ 2' rec + "
        f"3,6km Desaq ({PZ1})", "17km", PZ2)
    texto = "\n".join(linhas)
    cabecalhos = [l for l in linhas if l.endswith(":")]
    assert cabecalhos == ["Aquecimento:", "Parte principal:", "Desaquecimento:"]
    assert "descanso de 2 minutos trotando leve" in texto
    assert ("Descanso ativo (leve): Pace 04:52–05:24 min/km · "
            "Velocidade 11,1–12,3 km/h") in texto
    principal = texto.split("Parte principal:")[1].split("Desaquecimento:")[0]
    assert not re.search(r"^\d+,\d+ km leves?\b", principal, re.M)


def test_pdf_plano_antigo_subbloco_leve_some_e_soma_no_desaq():
    # Estrutura salva antiga com "3,2km Rodagem Leve" interno e
    # "0,1km Rodagem Leve": nada disso aparece; km vão ao desaq.
    for solto, desaq_esperado in [("3,2", "5,2"), ("0,1", "2,1")]:
        linhas = main._blocos_enxutos(
            f"3km Aq progressivo ({PZ1}) + 8x 1000m ({PZ4}) c/ 2' rec + "
            f"{solto}km Rodagem Leve ({PZ2}) + 2km Desaq ({PZ1})",
            "17km", PZ2)
        texto = "\n".join(linhas)
        assert f"{solto} km leve" not in texto
        assert f"{desaq_esperado} km desaquecimento leve" in texto
        cabecalhos = [l for l in linhas if l.endswith(":")]
        assert cabecalhos == ["Aquecimento:", "Parte principal:",
                              "Desaquecimento:"]


def test_descanso_passivo_escrito_parado_sem_pace():
    linhas = main._blocos_enxutos(
        f"Rodagem Leve ({PZ2}) + 4x 80m strides leves no final",
        "7km", PZ2, p_z6="03:30 a 03:45/km · 16,0–17,1 km/h")
    texto = "\n".join(linhas)
    assert "parado ou caminhando entre cada stride" in texto
    assert "Descanso ativo" not in texto


def test_avisos_simplificados_mantem_seguranca():
    ficha = main.FichaAluno(
        nome="Teste", idade=40, distancia="42 km", experiencia="Avançado",
        volume_semanal=85, tempo_atual="3:05:00", tempo_alvo="2:55:00",
        data_prova="2027-04-04",
        dias_treino=["Segunda", "Quarta", "Sexta", "Sábado", "Domingo"],
        dia_longo="Domingo", fortalecimento="nao",
        maior_sessao_30d_km=27, codigo_acesso="EVO-TEST-AVISO")
    avisos = main.avisos_do_plano(ficha, 16)
    texto = " ".join(avisos)
    # Seguranca preservada sem fingir precisao personalizada
    # (reavaliacao da trava, Raul 16/12): progressao por marcos
    # dentro do ciclo, pacing da maratona.
    assert "Progressão do longo" in texto and "sem salto brusco" in texto
    assert "primeiros 5 km" in texto and "30 km" in texto
    # Simplificado: nenhum aviso vira parágrafo longo.
    assert all(len(a) <= 220 for a in avisos), avisos


def test_descanso_distancia_entre_blocos_vira_tempo_com_pace():
    estr = main.aplicar_descanso_proporcional(
        f"8x 1000m moderados em Z3 ({PZ4}) c/ 200m leves entre blocos")
    assert "200m leves" not in estr and "rec" in estr
    linhas = main._blocos_enxutos(
        f"8x 1000m moderados em Z3 ({PZ4}) c/ 200m leves entre blocos",
        "17km", PZ2)
    texto = "\n".join(linhas)
    assert "c/" not in texto
    assert "trotando leve" in texto and "Descanso ativo (leve): Pace" in texto
