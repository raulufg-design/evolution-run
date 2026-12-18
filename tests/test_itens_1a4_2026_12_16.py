"""Itens 1-4 (16/12): quiz representa 40-55, raio-X mostra longo-alvo,
venda/geracao contam a regra 28-30 km."""
import pathlib
import main

RAIZ = pathlib.Path(main.__file__).parent

def _resp(rotina, objetivo="42 km", nivel="iniciante"):
    return main.RespostasQuizCurto(objetivo=objetivo, nivel=nivel,
                                  rotina=rotina, dor="nenhuma", idade_faixa="30_39")

def test_quiz_iniciante_maratona_nao_limitado_a_30():
    assert main.mapear_quiz_para_ficha(_resp("forte")).volume_semanal == 40
    assert main.mapear_quiz_para_ficha(_resp("intensa")).volume_semanal == 55
    assert main.mapear_quiz_para_ficha(_resp("alta6")).volume_semanal == 55

def test_quiz_iniciante_fora_maratona_mantem_teto():
    f = main.mapear_quiz_para_ficha(_resp("forte", objetivo="10 km"))
    assert f.volume_semanal == 30

def test_amostra_maratona_mostra_longo_alvo_30():
    # Fase 1, V1 (auditoria Fase 0, 17/12): este caso codificava o
    # defeito -- o raio-X promulgava alvo de 30 km para um perfil
    # cujo ritmo leve so cabe ~26 km na duracao maxima segura de
    # 3h50. Corrigido: o alvo promulgado e o viavel por duracao e a
    # construcao nasce bloqueada com o aviso honesto (nunca
    # prometer o que o plano nao entrega).
    d = main.gerar_amostra(_resp("forte"))
    rx = d["semana"]["raio_x_ciclo"]
    assert rx["volume_inicial_km"] == 40
    assert rx["longo_alvo_km"] == 26
    assert rx["construcao_primeira_maratona"]["bloqueado"] is True
    # nao vaza semana paga: bloqueadas so com dia
    for tr in d["semana"]["treinos"]:
        if not tr["visivel"]:
            assert set(tr) == {"dia", "visivel"}

def test_venda_conta_regra_28_30():
    venda = (RAIZ / "venda.html").read_text(encoding="utf-8")
    for trecho in ("28–30 km", "pelo menos 13 semanas", "volume ainda baixo",
                   "ciclo curto", "reduz a meta por segurança", "R$ 97",
                   "12x de R$ 10,03", "Garantia incondicional de 15 dias"):
        assert trecho in venda, trecho

def test_geracao_conta_regra_28_30():
    index = (RAIZ / "index.html").read_text(encoding="utf-8")
    assert "28–30 km de longo" in index
    assert "abaixo de 35 km/semana" in index

def test_distribuicao_volume_baixo_sem_dia_maior_que_longo():
    vols = main.distribuir_volumes_proporcionais(
        10, ["Terça", "Quinta", "Domingo"], "Domingo", "Quinta", None,
        "Sábado", "Iniciante", "Base Aeróbica", dist_nome="5 km",
        fator_longao=0.8)
    assert max(vols.values()) == vols["Domingo"]
    assert sum(vols.values()) == 10

def test_retorno_pos_descarga_sem_salto():
    semanas = main.planejar_semanas(20, 24, "10 km", "Iniciante",
                                   perfil="base", idade=35, n_dias=5)
    vols = [s["volume"] for s in semanas]
    for i in (4, 8, 12):
        assert vols[i] / vols[i - 1] - 1 <= 0.177
