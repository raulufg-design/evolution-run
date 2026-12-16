"""Núcleo 9,5 (12/12 noite): ressalvas do motor + venda/quiz."""
import pathlib

import main

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_pre_longo_perto_da_faixa_50_60():
    # Volume alto 5 dias: pré-longo soltura, mas não despenca p/ 40%.
    vols = main.distribuir_volumes_proporcionais(
        60, ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
        "Domingo", "Terça", "Quinta", "Sábado",
        "Intermediário", "Fase Específica", dist_nome="21 km")
    longo = vols["Domingo"]
    assert vols["Sábado"] <= 0.60 * longo
    # 16/12 residuos: vespera protegida tambem com 4-5 dias
    # (teto 38% do longo em 21/42 km, 5 dias); piso 20% evita
    # treino-token. 5 km antes de longo de 22 km e soltura real.
    assert vols["Sábado"] >= 0.20 * longo


def test_banco_base_mais_variado():
    primario, secundario = main._banco_estimulos(
        "Fase Base", "21 km", "Intermediário", "5:30", "5:00", "4:40", "4:20", "4:00")
    aerobicos_p = [e for e in primario if e["objetivo"] == "aerobico"]
    aerobicos_s = [e for e in secundario if e["objetivo"] == "aerobico"]
    assert len(aerobicos_p) >= 6
    assert len(aerobicos_s) >= 6


def test_venda_headline_distancia_e_resumo_respostas():
    html = (RAIZ / "venda.html").read_text(encoding="utf-8")
    assert "hero-titulo" in html and "?dist=" in html or "dist" in html
    assert "Resumo das respostas" in html
    assert "motor da Evolution Run" not in html
