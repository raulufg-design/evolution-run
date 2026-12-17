"""Prévia 16/12: plausibilidade, variedade e cérebro-software."""
import random
from datetime import date, timedelta

import main
import cerebro_software as cs


def ficha(**kw):
    base = dict(codigo_acesso="TESTE", nome="Atleta Teste", distancia="21 km",
                tempo_atual="1:50:00", tempo_alvo="1:42:00",
                experiencia="Intermediário", volume_semanal=45,
                data_prova=(date.today() + timedelta(weeks=16)).isoformat(),
                dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
                dia_longo="Domingo", idade=35, anos_corrida="2a_5a",
                fortalecimento="1x", lesao_12m="nao",
                maior_distancia="15_21km", regularidade="quase_todas")
    base.update(kw)
    return main.FichaAluno(**base)


def test_dado_coerente_ok_sem_ancora():
    r = main.avaliar_plausibilidade(ficha())
    assert r["nivel"] == "ok" and r["ancora"]["aplicada"] is False
    assert r["ancora"]["fator_volume_inicial"] == 1.0


def test_iniciante_elite_volume_alto_inconsistente_com_ancora():
    r = main.avaliar_plausibilidade(ficha(
        experiencia="Iniciante", anos_corrida="comecando", volume_semanal=100,
        dias_treino=["Terça", "Quinta", "Domingo"], tempo_atual="1:20:00",
        tempo_alvo="1:10:00", maior_distancia="ate_5km",
        regularidade="parado", maior_sessao_30d_km=5))
    codigos = {a["codigo"] for a in r["achados"]}
    assert r["nivel"] == "inconsistente"
    assert {"volume_por_dia", "vdot_experiencia", "meta_prazo"} <= codigos
    assert r["ancora"]["aplicada"] and r["ancora"]["volume_semanal_km"] < 100
    assert r["resumo_conferencia"] and "30 minutos" in r["aviso"]


def test_maior_sessao_maior_que_volume():
    r = main.avaliar_plausibilidade(ficha(volume_semanal=15,
                                          maior_sessao_30d_km=40))
    assert any(a["codigo"] == "maior_sessao_volume" for a in r["achados"])
    assert r["ancora"]["maior_sessao_km"] <= 1.1 * max(3.0, round(
        r["ancora"]["volume_semanal_km"] * 0.34, 1)) + 0.01


def test_plano_inconsistente_parte_da_ancora_e_avisa():
    f = ficha(experiencia="Iniciante", anos_corrida="comecando",
              volume_semanal=100, dias_treino=["Terça", "Quinta", "Domingo"],
              tempo_atual="1:20:00", tempo_alvo="1:10:00",
              maior_distancia="ate_5km", regularidade="parado")
    plano = main._montar_dados_plano(f, "TESTE")
    assert plano["plausibilidade"]["nivel"] == "inconsistente"
    assert any("âncora conservadora" in a for a in plano["avisos"])
    assert plano["dados_pdf"][0]["volume"] <= 60


def test_banco_expandido_todas_fases():
    for fase in ("Base Aeróbica", "Específica", "Polimento (Tapering)"):
        p, s = main._banco_estimulos(fase, "21 km", "Intermediário",
                                     "Z2", "Z3", "Z4", "Z5", "Z6")
        assert len(p) >= 5 and len(s) >= 5
    p, s = main._banco_estimulos("Específica", "42 km", "Intermediário",
                                 "Z2", "Z3", "Z4", "Z5", "Z6")
    assert len(p) == 15 and len(s) == 8


def test_snapshot_versionado_e_invariantes():
    f = ficha()
    plano = main._montar_dados_plano(f, "TESTE")
    assert plano["snapshot"]["versao_motor"] == cs.VERSAO_MOTOR
    assert len(plano["snapshot"]["hash"]) == 64
    assert plano["invariantes_violacoes"] == []
    assert len(plano["trilha_decisao"]) == len(plano["dados_pdf"])
    # determinismo: mesma ficha, mesmo snapshot
    plano2 = main._montar_dados_plano(ficha(), "TESTE")
    assert plano2["snapshot"]["hash"] == plano["snapshot"]["hash"]


def test_errata_nao_reescreve_passado():
    antigo = main._montar_dados_plano(ficha(), "TESTE")
    novo = main._montar_dados_plano(ficha(volume_semanal=50), "TESTE")
    # errata real: passado do plano novo é substituído pelo antigo
    novo["dados_pdf"] = antigo["dados_pdf"][:8] + novo["dados_pdf"][8:]
    d = cs.errata_diff(antigo, novo, semana_corte=9)
    assert d["passado_intacto"] is True
    assert all(m["semana"] >= 9 for m in d["semanas_alteradas"])


def test_evento_observavel_sem_segredo():
    plano = main._montar_dados_plano(ficha(), "TESTE")
    ev = cs.evento_observavel("plano_gerado", plano, plano["plausibilidade"])
    texto = str(ev).lower()
    assert "teste" not in texto and "atleta" not in texto
    assert ev["versao_motor"] == cs.VERSAO_MOTOR


def test_propriedades_matriz_reduzida():
    """Property-based determinístico (sem hypothesis): para uma
    grade de fichas plausíveis, invariantes sempre valem."""
    rng = random.Random(20261216)
    for _ in range(24):
        dist, atual, alvo = rng.choice([
            ("5 km", "25:00", "23:30"), ("10 km", "50:00", "47:00"),
            ("21 km", "1:50:00", "1:42:00"), ("42 km", "3:50:00", "3:35:00")])
        nd = rng.choice([3, 4, 5, 6])
        dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sábado",
                "Domingo"][-nd:] if nd > 3 else ["Terça", "Quinta", "Domingo"]
        f = ficha(distancia=dist, tempo_atual=atual, tempo_alvo=alvo,
                  volume_semanal=rng.choice([25, 35, 45, 55, 65]),
                  dias_treino=dias, dia_longo="Domingo",
                  data_prova=(date.today() + timedelta(
                      weeks=rng.choice([16, 20, 24]))).isoformat())
        plano = main._montar_dados_plano(f, "TESTE")
        assert plano["invariantes_violacoes"] == [], plano["invariantes_violacoes"]


def test_golden_banco_governado():
    """Golden file: mudar o banco exige atualizar o golden de
    propósito, no mesmo commit — nunca por acidente."""
    import json
    from pathlib import Path
    golden = json.loads((Path(__file__).parent / "golden_cerebro.json")
                        .read_text(encoding="utf-8"))
    assert golden["versao_motor"] == cs.VERSAO_MOTOR
    for chave, esperado in golden["banco"].items():
        fase, dist = chave.split("|")
        p, s = main._banco_estimulos(fase, dist, "Intermediário",
                                     "Z2", "Z3", "Z4", "Z5", "Z6")
        assert len(p) == esperado["primario"]
        assert len(s) == esperado["secundario"]
        assert sorted(e["desc_parte"].split(":")[0] for e in p) == \
            esperado["titulos_primario"]
