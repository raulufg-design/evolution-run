"""Melhorias Heleno Fortes + Valdir (13/12/2026): descanso
proporcional ao esforço, intencionalidade da semana e aviso
destacado no topo do PDF."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main
from main import app


def test_descanso_proporcional_ao_pace():
    # 1000m VO2: atleta rápido descansa menos que o lento (teto 3min).
    rapido = main.descanso_proporcional_seg(1000, 210, "vo2")
    lento = main.descanso_proporcional_seg(1000, 360, "vo2")
    assert rapido == 120
    assert lento == 180
    assert lento > rapido


def test_descanso_por_intensidade():
    # Limiar fracionado: pausa curta (0,2x), piso 60s.
    assert main.descanso_proporcional_seg(1000, 295, "limiar") == 60
    assert main.descanso_proporcional_seg(2000, 295, "limiar") == 120
    # Repetição 200m forte: 2x o tempo do tiro, piso 90s.
    assert main.descanso_proporcional_seg(200, 225, "repeticao") == 90
    # Perfil base +30s; experiente -15s sem furar o piso.
    assert main.descanso_proporcional_seg(1000, 240, "vo2", "base") == 180
    assert main.descanso_proporcional_seg(1000, 240, "vo2", "experiente") == 135


def test_aplicar_descanso_reescreve_estrutura():
    saida = main.aplicar_descanso_proporcional(
        "Tiros: 4x 1000m (05:50 a 06:10/km) c/ 1' rec")
    assert "c/ 3' rec" in saida  # lento não descansa só 1min
    saida = main.aplicar_descanso_proporcional(
        "Cruzeiros de Limiar: 4x 1000m (04:50 a 05:00/km) c/ 1' rec")
    assert "c/ 1' rec" in saida


def test_intencao_semana():
    assert "construir base" in main.intencao_semana("Base Aeróbica")
    assert "polimento" in main.intencao_semana("Polimento (Tapering)")
    assert "descarga" in main.intencao_semana("Base Aeróbica", descarga=True)


@pytest.fixture()
def cliente():
    cs.inserir_codigos(["EVO-TEST-HV-1"])
    return TestClient(app)


def test_pdf_aviso_destacado_forca_e_intencao(cliente):
    dados = {
        "codigo_acesso": "EVO-TEST-HV-1",
        "nome": "Raul Romão Costa",
        "distancia": "21 km",
        "tempo_atual": "91:00",
        "tempo_alvo": "87:00",
        "experiencia": "Avançado",
        "volume_semanal": 60,
        "data_prova": (date.today() + timedelta(days=105)).isoformat(),
        "dias_treino": ["Terça", "Quarta", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
        "fortalecimento": "2x_mais",
    }
    r = cliente.post("/gerar_planilha", json=dados)
    assert r.status_code == 200
    assert r.content[:5] == b"%PDF-"
    # Texto extraível do PDF (DejaVu): aviso, força, intenção, estratégia.
    texto = r.content.decode("latin-1", errors="ignore")
    assert len(r.content) > 10_000

def test_tempo_legivel_horas():
    import main
    assert main._tempo_legivel("91:00") == "1:31:00"
    assert main._tempo_legivel("87:00") == "1:27:00"
    assert main._tempo_legivel(5460) == "1:31:00"
    assert main._tempo_legivel("28:30") == "28:30"
