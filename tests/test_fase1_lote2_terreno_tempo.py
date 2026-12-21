"""Fase 1, Lote 2 (17/12, prévia): L6 terreno + L7 tempo máximo
por sessão.

Travas provadas aqui:
- Legado: sem os campos novos (ou terreno="plano"), o conteúdo do
  plano é idêntico ao de terreno ausente; terreno NÃO muda volume.
- L6: aviso de orientação por terreno + estímulo textual de
  subida em sessão leve (dose zero: volumes iguais ao legado).
- L7: nenhuma sessão exibida (fora a PROVA) passa do teto de
  duração estimada; teto incompatível com o longo gera aviso
  honesto (padrão V1) e `limites_sessao` estruturado; progressão
  sobre o exibido (V2) continua valendo com teto ativo.
- Paridade EN: FichaAlunoEN mapeia terreno/tetos 1:1 e os avisos
  novos traduzem sem vazar PT.
"""
import hashlib
import json
from datetime import date, timedelta

import main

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
DIAS4 = ["Terça", "Quinta", "Sábado", "Domingo"]


def _ficha(dist="10 km", idx=1, semanas=16, dias=None, **kw):
    nivel = NIVEIS[idx]
    base = dict(
        codigo_acesso="FASE1L2", nome="Fase Um Lote Dois",
        distancia=dist, idade=35,
        data_prova=(date.today() + timedelta(weeks=semanas)).isoformat(),
        dias_treino=dias or DIAS4, dia_longo="Domingo",
        fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas",
        tempo_atual=TEMPOS[dist][idx][0],
        tempo_alvo=TEMPOS[dist][idx][1],
        volume_semanal=nivel["volume_semanal"],
        experiencia=nivel["experiencia"],
        anos_corrida=nivel["anos_corrida"],
        maior_distancia=nivel["maior_distancia"])
    base.update(kw)
    return main.FichaAluno(**base)


def _hash_conteudo(plano):
    conteudo = [
        {"semana": s["semana"], "fase": s["fase"],
         "volume": s["volume"],
         "treinos": [{"dia": t["Dia"], "treino": t["Treino"],
                      "estrutura": t["Estrutura"]}
                     for t in s["treinos"]]}
        for s in plano["dados_pdf"]]
    return hashlib.sha256(json.dumps(
        conteudo, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def _acima_do_teto(plano, ficha):
    """Sessões exibidas (sem a PROVA) acima do teto aplicável."""
    teto_geral = ficha.tempo_max_sessao_min
    teto_longo = ficha.tempo_max_longo_min or teto_geral
    ruins = []
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            teto = teto_longo if tr["Dia"] == ficha.dia_longo \
                else teto_geral
            if not teto:
                continue
            est = main._duracao_estimada_sessao_min(tr, ficha)
            if est > teto and "PROVA" not in str(tr["Treino"]):
                ruins.append((sem["semana"], tr["Dia"], est, teto))
    return ruins


def test_legado_sem_campos_e_terreno_plano_identicos():
    p_sem = main._montar_dados_plano(_ficha(), "FASE1L2")
    p_plano = main._montar_dados_plano(_ficha(terreno="plano"),
                                       "FASE1L2")
    assert _hash_conteudo(p_sem) == _hash_conteudo(p_plano)
    assert p_sem["snapshot"]["versao_motor"] == "1.5.0"


def test_terreno_ondulado_aviso_estimulo_e_volumes_iguais():
    legado = main._montar_dados_plano(_ficha(), "FASE1L2")
    ond = main._montar_dados_plano(_ficha(terreno="ondulado"),
                                   "FASE1L2")
    assert [s["volume"] for s in ond["dados_pdf"]] == \
        [s["volume"] for s in legado["dados_pdf"]]
    assert any("Terreno ondulado considerado" in a
               for a in ond["avisos"])
    assert ond["limites_sessao"]["estimulo_subida_semanas"] >= 8
    textos = [t["Estrutura"] for s in ond["dados_pdf"]
              for t in s["treinos"]]
    assert any("Subidas no percurso" in t for t in textos)


def test_terreno_esteira_aviso_sem_efeito_numerico():
    legado = main._montar_dados_plano(_ficha(), "FASE1L2")
    est = main._montar_dados_plano(_ficha(terreno="esteira"),
                                   "FASE1L2")
    assert _hash_conteudo(legado) == _hash_conteudo(est)
    assert any("esteira" in a for a in est["avisos"])


def test_teto_tempo_nenhuma_sessao_acima_grade():
    falhas = []
    for dist in ["5 km", "10 km", "21 km", "42 km"]:
        for idx in (0, 1):
            for teto in (60, 90, 150):
                ficha = _ficha(dist, idx, semanas=16,
                               tempo_max_sessao_min=teto)
                plano = main._montar_dados_plano(ficha, "FASE1L2")
                if plano["limites_sessao"]["bloqueado"]:
                    continue  # piso mínimo: exceção sinalizada
                for ruim in _acima_do_teto(plano, ficha):
                    falhas.append(f"{dist}/{idx}/teto{teto}: {ruim}")
    assert falhas == [], "\n".join(falhas[:10])


def test_teto_longo_incompativel_maratona_aviso_honesto():
    ficha = _ficha("42 km", 0, semanas=20, volume_semanal=40,
                   tempo_max_longo_min=90)
    plano = main._montar_dados_plano(ficha, "FASE1L2")
    lim = plano["limites_sessao"]
    assert lim["longo_limitado"] is True
    assert lim["sessoes_acima_teto"] == 0
    assert any("Tempo máximo por sessão aplicado" in a
               for a in plano["avisos"])
    assert _acima_do_teto(plano, ficha) == []


def test_teto_mantem_progressao_sobre_exibido():
    ficha = _ficha("15 km", 0, semanas=16, volume_semanal=35,
                   tempo_max_sessao_min=75)
    plano = main._montar_dados_plano(ficha, "FASE1L2")
    vols = [(s["semana"], s["volume"], s["fase"])
            for s in plano["dados_pdf"]]
    for (n1, v1, f1), (n2, v2, f2) in zip(vols, vols[1:]):
        if "Polimento" in f1 or "Polimento" in f2:
            continue
        assert v2 <= v1 * 1.14 + 1.0, f"sem {n1}->{n2}: {v1}->{v2}"


def test_grade_estendida_terreno_x_teto_sem_violacao():
    """Terreno x teto x distância x nível: 0 sessão acima do teto
    (ou exceção bloqueada sinalizada) e hash sempre presente."""
    falhas = []
    n = 0
    for dist in ["5 km", "10 km", "15 km", "21 km", "42 km"]:
        for idx in (0, 2):
            for terreno in (None, "ondulado", "montanhoso"):
                for teto in (None, 45, 120):
                    ficha = _ficha(
                        dist, idx, semanas=16, terreno=terreno,
                        tempo_max_sessao_min=teto)
                    plano = main._montar_dados_plano(ficha, "FASE1L2")
                    n += 1
                    if not (plano.get("snapshot") or {}).get("hash"):
                        falhas.append(f"{dist}: snapshot sem hash")
                    if teto and not plano["limites_sessao"]["bloqueado"]:
                        for ruim in _acima_do_teto(plano, ficha):
                            falhas.append(
                                f"{dist}/{idx}/{terreno}/teto{teto}: "
                                f"{ruim}")
    assert n == 90
    assert falhas == [], "\n".join(falhas[:10])


def test_en_mapeia_terreno_e_tetos_e_traduz_avisos():
    from datetime import date as _date
    en = main.FichaAlunoEN(
        access_code="L2", name="Test Runner", goal="marathon",
        race_date=(_date.today() + timedelta(weeks=20)).isoformat(),
        current_time="5:20:00", goal_time="4:50:00",
        experience="beginner", weekly_miles=25,
        training_days=["Tue", "Thu", "Sat", "Sun"], long_day="Sun",
        age=35, terrain="hilly", max_session_minutes=120,
        max_long_minutes=90)
    ficha = main._ficha_pt_da_en(en)
    assert ficha.terreno == "montanhoso"
    assert ficha.tempo_max_sessao_min == 120
    assert ficha.tempo_max_longo_min == 90
    plano = main._montar_dados_plano(ficha, "L2")
    import i18n_en
    avisos_en = [i18n_en.translate_text(a) for a in plano["avisos"]
                 if "Terreno" in a or "Tempo máximo" in a]
    assert avisos_en, "avisos novos nao encontrados"
    for a in avisos_en:
        assert "Terreno" not in a and "Tempo máximo" not in a, a
    assert any("Hilly terrain" in a for a in avisos_en)
