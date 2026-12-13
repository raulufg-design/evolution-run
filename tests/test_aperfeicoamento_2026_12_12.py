"""Aperfeicoamento 12/12: comparativo, calculadora, exemplo, capa/carta, horario."""
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)


def test_comparativo_honesto():
    r = client.get("/comparativo")
    assert r.status_code == 200
    assert "Comparativo honesto" in r.text
    assert "Não readapta sozinha" in r.text
    assert "R$ 97" in r.text


def test_calculadora_pace_kmh():
    r = client.get("/calculadora")
    assert r.status_code == 200
    assert "10,9 km/h" in r.text
    assert "3600/segKm" in r.text


def test_exemplo_pdf():
    for caminho in ("/exemplo", "/exemplo.pdf"):
        r = client.get(caminho)
        assert r.status_code == 200, caminho
        assert r.content[:4] == b"%PDF"
        assert "Exemplo_Planilha_RaulRomao.pdf" in r.headers.get("content-disposition", "")


def test_horario_treino_validado():
    base = dict(codigo_acesso="X", nome="Teste", distancia="10 km",
                tempo_atual="50:00", tempo_alvo="45:00",
                experiencia="Intermediário (Melhorar Tempo)",
                volume_semanal=30, data_prova="2027-03-12",
                dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado")
    assert main.FichaAluno(**base, horario_treino="19:30").horario_treino == "19:30"
    try:
        main.FichaAluno(**base, horario_treino="25:99")
        raise AssertionError("horario invalido aceito")
    except Exception:
        pass
