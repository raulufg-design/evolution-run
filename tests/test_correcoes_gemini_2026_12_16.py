"""Correções confirmadas da auditoria Gemini (16/12/2026), prévia local."""
import pathlib
import random
from types import SimpleNamespace

import main
from fastapi.testclient import TestClient

client = TestClient(main.app)
VENDA = pathlib.Path("venda.html").read_text(encoding="utf-8")


def _amostra(**kw):
    base = {"objetivo": "5 km", "nivel": "iniciante", "rotina": "moderada",
            "dor": "atual", "idade_faixa": "30_39", "anos_corrida": "6m_2a",
            "fortalecimento": "1x"}
    base.update(kw)
    r = client.post("/amostra", json=base)
    assert r.status_code == 200, r.text
    return r.json()


def test_dor_sem_progressivo_strides_limiar_qualidade():
    d = _amostra()
    texto = " ".join(b for t in d["semana"]["treinos"] if t.get("visivel")
                     for b in t["blocos"]).lower()
    assert "terminando um pouco mais rápido" not in texto
    assert "strides de" not in texto and "limiar" not in texto
    assert d["semana"]["resumo_8020"]["qualidade_pct"] == 0  # B6: sem km agregado
    assert d["semana"]["resumo_8020"]["leve_pct"] == 100


def test_refazer_preserva_ainda_sem_prova_e_scroll():
    assert "{ v: '10 km', t: 'Ainda sem prova', semProva: true }" in VENDA
    assert "semProvaQE = !!op.semProva" in VENDA
    trecho = VENDA.split("btnRefazer.addEventListener")[1][:500]
    assert "mostrarPerguntaQE(0)" in trecho and "scrollIntoView" in trecho


def test_contraste_alertas_e_copy_humana():
    assert "text-amber-200" not in VENDA
    assert "text-amber-900 bg-amber-50" in VENDA
    assert "Ajuste de segurança" not in VENDA
    assert "sem caminho experiente" not in pathlib.Path("main.py").read_text(encoding="utf-8")
    assert "voltando trotando/caminhando entre eles" not in " ".join(
        main._blocos_enxutos(
            "Rodagem Leve (06:00 a 06:30/km · 9,2–10,0 km/h) + 4x 80m strides leves no final, voltando trotando/caminhando entre eles",
            "5km", "06:00 a 06:30/km · 9,2–10,0 km/h"))


def test_amostra_volume_total_forca_combustivel_raiox():
    d = _amostra(objetivo="21 km", nivel="intermediario", dor="nenhuma", idade_faixa="30_39")
    assert "volume_total_km" not in d["semana"]  # B6: vazamento fechado
    assert d["semana"]["resumo_8020"]["modulo_forca"]["texto"]
    assert d["semana"]["resumo_8020"]["combustivel_longo"]["texto"]
    rx = d["semana"]["raio_x_ciclo"]
    assert rx["semanas_totais"] > 4 and rx["fases"] and rx["volume_pico_km"] >= rx["volume_inicial_km"]
    for trecho in ("modulo_forca", "combustivel_longo",
                   "Raio-X do seu ciclo", "semana completa"):
        assert trecho in VENDA


def test_sete_dias_preselecionados():
    assert "esperado === 7 && sel.length === 0" in VENDA


def test_oferta_24_semanas_fit_ics_coros_cta_direto():
    assert "5 meses" not in VENDA and "24 semanas" in VENDA
    for trecho in ("Garmin", "calendário do celular", "COROS", "Comprar direto"):
        assert trecho in VENDA
    assert VENDA.count("checkoutMode=10") >= 2


def test_sem_evolution_na_vitrine_e_fotos_diferentes():
    assert "Evolution Run" not in VENDA
    assert "Planilha Personalizada Raul Romão" in VENDA
    assert VENDA.count("/admin/foto-corrida.jpg") == 1
    assert VENDA.count("/admin/foto-quem-monta.jpg") == 1
    assert "Começar pela distância" in VENDA  # entrada única, sem duplicação do Passo 1


def test_iniciante_absoluto_strides_adiados_e_pse():
    d = _amostra(objetivo="10 km", dor="nenhuma", idade_faixa="30_39", anos_corrida="comecando",
                 fortalecimento="nao", rotina="leve")
    texto = " ".join(b for t in d["semana"]["treinos"] if t.get("visivel")
                     for b in t["blocos"]).lower()
    assert "strides de" not in texto
    linhas = main._blocos_enxutos(
        "Base inicial: rodagem leve (08:30 a 09:22/km · 6,4–7,1 km/h) + 4x 80m strides leves por esforço (PSE 6/10, aceleração solta e confortável, sem pace-alvo) no final",
        "4km", "08:30 a 09:22/km · 6,4–7,1 km/h")
    junto = " ".join(linhas)
    assert "PSE 6/10" in junto and "Alcançar nos strides" not in junto
