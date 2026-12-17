import main
from fastapi.testclient import TestClient

def test_dor_sem_alvo_strides():
    linhas = main._blocos_enxutos(
        "Rodagem leve com dor em observação (05:35 a 06:11/km · 9,7–10,7 km/h): sem tiro e sem strides enquanto houver dor",
        "6km", "05:35 a 06:11/km · 9,7–10,7 km/h", p_z6="03:37 a 03:45/km · 16,0–16,6 km/h")
    assert not any("Alcançar nos strides" in l for l in linhas)

def test_moderado_blocos_explicitos():
    linhas = main._blocos_enxutos(
        "3km Aq (05:35 a 06:11/km · 9,7–10,7 km/h) + 6km moderados em Z3 (04:30 a 04:45/km · 12,6–13,3 km/h) c/ 2' rec + 1km Desaq (06:00 a 06:30/km · 9,2–10,0 km/h)",
        "10km", "05:35 a 06:11/km · 9,7–10,7 km/h")
    texto = "\n".join(linhas)
    assert "3x2 km moderado" in texto
    assert "moderado em blocos" not in texto

def test_tipo_grade():
    assert main._tipo_curto_dia("Soltura Leve Pré-Longo") == "soltura"
    assert main._tipo_curto_dia("6x 1000m forte") == "qualidade"
    assert main._tipo_curto_dia("Rodagem Leve + strides de ativação") == "leve"
    assert main._tipo_curto_dia("Dia da prova (21 km)") == "PROVA"

def test_erro_validacao_especifico():
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.post("/amostra", json={"objetivo": "21 km"})
    assert r.status_code == 422
    assert "Confira o campo" not in r.text
    assert "Informe" in r.text

def test_avancado_nao_primeira_meia():
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.post("/amostra", json={"objetivo":"21 km","nivel":"avancado","rotina":"intensa","dor":"nenhuma", "idade_faixa": "30_39"})
    assert r.status_code == 200
    assert r.json()["perfil_titulo"] == "Performance"
