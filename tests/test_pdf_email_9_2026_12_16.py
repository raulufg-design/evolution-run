import main
from types import SimpleNamespace

def ficha(**kw):
    base=dict(distancia="42 km",experiencia="Iniciante",volume_semanal=45,dias_treino=["Segunda","Quarta","Sexta","Sábado","Domingo"],dia_longo="Domingo",dor_atual=False,lesao_12m=None,idade=35,anos_corrida=1,regularidade="regular",maior_distancia="21 km",fortalecimento="1x",tempo_atual="4:15:00",tempo_alvo="3:55:00",pausa_recente=None)
    base.update(kw); return SimpleNamespace(**base)

def test_longao_iniciante_e_performance():
    # Distribuicao 16/12: alvo do ciclo separado do teto da
    # semana; piso por marcos rumo ao alvo, limitado pelo
    # suporte de volume da semana.
    a=main.administracao_longao_cerebro(ficha(),"Fase Específica",4,False,375,30,volume_semana=70)
    # Opcao C (Raul 16/12): primeira maratona piso 28/meta 30.
    assert a["alvo_km"]==30 and a["piso_km"]==30  # suporte 70*0.50
    b=main.administracao_longao_cerebro(ficha(experiencia="Avançado",volume_semanal=85,anos_corrida=8,maior_distancia="42 km",maior_sessao_30d_km=28),"Fase Específica",4,False,316,32,volume_semana=105)
    assert b["alvo_km"]==34 and b["piso_km"]==34

def test_longao_menor_limite_dor_ponte_tempo():
    assert main.administracao_longao_cerebro(ficha(dor_atual=True),"Fase Específica",4,False,375,30)["piso_km"]==0
    c=main.administracao_longao_cerebro(ficha(),"Fase Específica",4,False,375,20,volume_semana=70)
    assert c["alvo_km"]==30 and c["teto_semana_km"]==22  # marco +2 km/exposicao, nao salto
    # Lento (7:30/km leve) alcanca 30 km dentro do teto de 3h50.
    assert main.administracao_longao_cerebro(ficha(),"Fase Específica",4,False,450,40)["alvo_km"]==30

def test_distribuicao_piso_especifico():
    vols=main.distribuir_volumes_proporcionais(63,["Segunda","Quarta","Sexta","Sábado","Domingo"],"Domingo","Quarta",None,"Sábado","Iniciante","Fase Específica","42 km",pace_longo_seg_km=375,teto_longao_km=32,duracao_longao_max_min=200,piso_longao_km=26)
    assert vols["Domingo"]>=26 and vols["Domingo"]<=32

def test_email_e_forca_textos():
    texto=main._corpo_email_texto("Ana","CODIGO-TESTE","https://exemplo.com/ebook.pdf")
    html=main._corpo_email_html("Ana","CODIGO-TESTE","https://exemplo.com/ebook.pdf")
    for trecho in ("Garmin (.FIT)","COROS","spam/promoções","15 dias"):
        assert trecho in texto and trecho in html
    assert "80% ou mais de 1RM" in main.modulo_forca_cerebro(ficha(experiencia="Intermediário"))["texto"]
