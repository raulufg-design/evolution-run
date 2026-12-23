# -*- coding: utf-8 -*-
"""Lote PV-A — verde das correções da Avaliação Pós-venda 22/12.
Par dos probes (que provaram as brechas no código original)."""
import hashlib
from datetime import date, datetime, timedelta
import pytest
from fastapi.testclient import TestClient
import cadeia_pos_venda as cadeia
import codigos_store as cs
import fundacao_store
import main

HOJE = date.today(); AGORA = datetime(HOJE.year, HOJE.month, HOJE.day, 12, 0)
RESP = {"objetivo":"10 km","nivel":"intermediario","rotina":"moderada",
 "dias_treino":["Segunda","Quarta","Sexta","Sábado"],"dor":"nenhuma",
 "idade_faixa":"30_39","anos_corrida":"2a_5a","fortalecimento":"1x",
 "tempo_distancia":"10 km","tempo_recente":"50:00"}

@pytest.fixture()
def client(): return TestClient(main.app)

def _lead(client, funil):
    return client.post("/leads", json={"funil_id":funil,"nome":"Corredora Teste",
      "email":"lead1@example.com","whatsapp":"","origem":"quiz_embutido",
      "respostas":RESP,"utms":{},"consentimento":True})

def test_pva_lead_nao_duplica(client, monkeypatch):
    ch=[]
    monkeypatch.setattr(main,"_enviar_amostra_lead", lambda *a: ch.append(a) or True)
    monkeypatch.setattr(main,"LEAD1_ENVIO_ATIVO", True)
    _lead(client,"funil-a1"); _lead(client,"funil-b1"); _lead(client,"funil-a1")
    assert len(ch)==1, "uma única vez por e-mail, como promete o consentimento"

def test_pva_lead_falha_registra_e_retentativa_envia(client, monkeypatch):
    ch=[]; estado={"ok":False}
    monkeypatch.setattr(main,"_enviar_amostra_lead", lambda *a: ch.append(a) or estado["ok"])
    monkeypatch.setattr(main,"LEAD1_ENVIO_ATIVO", True)
    _lead(client,"funil-f1")
    ev=fundacao_store.listar_eventos("funil-f1")
    assert any(e["evento"]=="lead_amostra_email_falhou" for e in ev)
    estado["ok"]=True; _lead(client,"funil-f2")
    assert len(ch)==2, "falha não queima a única vez: retentativa envia"

class Links:
    def redirect(self,c,ct,d): return f"https://t.local/{c}/{ct}/{d}"
    def descadastro(self,c): return f"https://t.local/desc/{c}"
def _iso(d): return datetime(d.year,d.month,d.day,10,0).isoformat()
def _comprar(codigo, dias, usado):
    cs.inserir_codigos([codigo])
    if usado:
        with cs._banco() as conn:
            with cs._cursor(conn) as cur:
                cur.execute(f"UPDATE codigos SET usado=1 WHERE codigo={cs._ph()}",(codigo,))
    ph=cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(f"INSERT INTO vendas (email,nome,codigo,produto,transacao,criado_em,idioma) VALUES ({ph},{ph},{ph},'planilha',{ph},{ph},'pt')",
                (f"{codigo}@ex.com","Atleta",codigo,f"tx-{codigo}",_iso(HOJE-timedelta(days=dias))))

def test_pva_falha_no_fim_da_janela_tem_graca_e_registro():
    codigo="EVO-TEST-PVA-FALHA"; _comprar(codigo,30,True)
    ficha={"nome":"Atleta","data_prova":(HOJE-timedelta(days=3)).isoformat(),"distancia":"21 km"}
    fundacao_store.salvar_plano_gerado(ficha,{},codigo_hash=hashlib.sha256(codigo.encode()).hexdigest())
    r1=cadeia.varrer(AGORA, lambda *a: False, Links(), teto_diario=200)
    assert r1["erros"]==1
    assert cs.tentativas_pos_venda(codigo)[0]["resultado"]=="falha"
    ok=[]
    r2=cadeia.varrer(AGORA+timedelta(days=1), lambda *a: ok.append(a) or True, Links(), teto_diario=200)
    assert len(ok)==1 and r2["enviados"].get("pos_prova")==1, "graça de +2 dias salva o contato"

def test_pva_teto_no_fim_da_janela_tem_graca():
    _comprar("EVO-TEST-PVA-T1",7,False); _comprar("EVO-TEST-PVA-T2",7,False)
    env=[]
    cadeia.varrer(AGORA, lambda *a: env.append(a) or True, Links(), teto_diario=1)
    assert len(env)==1
    env2=[]
    cadeia.varrer(AGORA+timedelta(days=1), lambda *a: env2.append(a) or True, Links(), teto_diario=200)
    assert len(env2)==1, "o suprimido por teto no dia 7 sai no dia 8 pela graça"

def test_pva_varredura_persistida_na_trilha(client, monkeypatch):
    monkeypatch.setattr(main,"POS_VENDA_ATIVO", True)
    monkeypatch.setattr(main,"_enviar_email_relacionamento", lambda *a: True)
    r=main._rodar_varredura_pos_venda(AGORA)
    assert "enviados" in r
    acoes=fundacao_store.admin_acoes(20)
    assert any(a["acao"]=="pos_venda_varredura" for a in acoes), "resultado persistido, visível no painel"
