"""Fase 1, Lote 2 — publicação (17/12): campos L6/L7 ligados
SOMENTE no formulário de geração pós-compra (PT index.html e
EN en.html), quiz/amostra sem os campos, submissão chega ao
motor e submissão sem campos = legado idêntico.
"""
import hashlib
import json
import os
from datetime import date, timedelta

import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(nome):
    with open(os.path.join(ROOT, nome), encoding="utf-8") as f:
        return f.read()


def test_formulario_pos_compra_pt_expoe_campos_lote2():
    html = _ler("index.html")
    for marcador in ('id="terreno"', 'id="tempo_max_sessao_min"',
                     'id="tempo_max_longo_min"',
                     "terreno:$('terreno')",
                     "tempo_max_sessao_min:parseInt",
                     "tempo_max_longo_min:parseInt",
                     'value="ondulado"', 'value="montanhoso"',
                     'value="esteira"'):
        assert marcador in html, marcador


def test_formulario_pos_compra_en_expoe_campos_lote2():
    html = _ler("en.html")
    for marcador in ('id="gen-terrain"', 'id="gen-max-session"',
                     'id="gen-max-long"',
                     "terrain:$('gen-terrain')",
                     "max_session_minutes:parseInt",
                     "max_long_minutes:parseInt",
                     'value="rolling"', 'value="hilly"',
                     'value="treadmill"'):
        assert marcador in html, marcador


def test_quiz_nao_expoe_campos_lote2():
    # Quiz/amostra PT vive em venda.html; quiz EN em quiz-en.html.
    venda = _ler("venda.html")
    quiz_en = _ler("quiz-en.html")
    for html in (venda, quiz_en):
        assert 'id="terreno"' not in html
        assert "tempo_max_sessao_min" not in html
        assert "tempo_max_longo_min" not in html
        assert 'id="gen-terrain"' not in html
        assert "max_session_minutes" not in html
        assert "max_long_minutes" not in html


def _ficha(**kw):
    base = dict(
        codigo_acesso="L2PUB", nome="Publicacao Lote Dois",
        distancia="42 km", idade=35,
        data_prova=(date.today() + timedelta(weeks=20)).isoformat(),
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", fortalecimento="1x", lesao_12m="nao",
        regularidade="quase_todas", tempo_atual="5:20:00",
        tempo_alvo="4:50:00", volume_semanal=40,
        experiencia="Iniciante", anos_corrida="comecando",
        maior_distancia="ate_5km")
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


def test_submissao_com_campos_chega_ao_motor():
    ficha = _ficha(terreno="montanhoso", tempo_max_longo_min=90)
    plano = main._montar_dados_plano(ficha, "L2PUB")
    lim = plano["limites_sessao"]
    assert lim["terreno"] == "montanhoso"
    assert lim["tempo_max_longo_min"] == 90
    assert lim["longo_limitado"] is True
    assert any("Tempo máximo por sessão aplicado" in a
               for a in plano["avisos"])


def test_submissao_en_com_campos_chega_ao_motor():
    en = main.FichaAlunoEN(
        access_code="L2PUB", name="Publish Runner", goal="marathon",
        race_date=(date.today() + timedelta(weeks=20)).isoformat(),
        current_time="5:20:00", goal_time="4:50:00",
        experience="beginner", weekly_miles=25,
        training_days=["Tue", "Thu", "Sat", "Sun"], long_day="Sun",
        age=35, terrain="hilly", max_long_minutes=90)
    ficha = main._ficha_pt_da_en(en)
    assert ficha.terreno == "montanhoso"
    assert ficha.tempo_max_longo_min == 90
    plano = main._montar_dados_plano(ficha, "L2PUB")
    assert plano["limites_sessao"]["longo_limitado"] is True


def test_submissao_sem_campos_identica_ao_legado():
    sem = main._montar_dados_plano(_ficha(), "L2PUB")
    plano_explicito = main._montar_dados_plano(
        _ficha(terreno="plano"), "L2PUB")
    assert _hash_conteudo(sem) == _hash_conteudo(plano_explicito)
    assert sem["limites_sessao"]["terreno"] is None
    assert sem["snapshot"]["versao_motor"] == "1.3.0"
