"""Polimento Raul 13/12: menos dias, véspera descanso, sem 2km."""
import main
from tests.test_motor_v2 import PERFIS, _semanas

def test_vespera_descanso_e_semana_prova_poucos_dias():
    for nome in PERFIS:
        for info,tabela,vol,_ in [(i,t,v,None) for i,t,v in _semanas(PERFIS[nome])]:
            if info["semana_prova"]:
                treinos=[t for t in tabela if not t["Treino"].startswith("0") and "PROVA" not in t["Treino"]]
                assert len(treinos)<=3,(nome,tabela)
                assert not any("soltura de véspera" in t["Estrutura"].lower() and not t["Treino"].startswith("0") for t in tabela)

def test_semana_anterior_perde_um_dia():
    semanas=[(i,t,v,None) for i,t,v in _semanas(PERFIS["meia"])]
    ant=[x for x in semanas if x[0]["semanas_faltando"]==1][0]
    treinos=[t for t in ant[1] if not t["Treino"].startswith("0")]
    assert len(treinos)<=4, ant[1]
    assert any("polimento: menos dias" in t["Estrutura"] for t in ant[1])
