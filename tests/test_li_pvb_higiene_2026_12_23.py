"""L-I + PV-B — Higiene de dados (prévia, 23/12/2026).

Desenho: auditoria do painel de 21/12 (V8/L-I) + Avaliação Completa
de 22/12 (frente pós-venda §5 e relatório principal): antes do
tráfego de janeiro, a base não pode carregar ruído de teste sem
ferramenta de remoção. Três itens:

1. Excluir registros de teste (lead e eventos de verificação) pelo
   painel, um alvo por vez, com confirmação explícita e trilha de
   ações — hoje não existe nenhuma rota de exclusão/arquivamento.
2. Dedupe de eventos na BORDA (POST /eventos): reenvio/retry do
   MESMO evento pelo cliente (mesmo funil, tipo, origem e payload)
   dentro de uma janela curta é a mesma ocorrência chegando duas
   vezes. A camada de dados continua gravando toda ocorrência que
   o servidor decide registrar — premissa do L-C publicado (as
   contagens brutas são ocorrências reais, rotuladas; a trava
   test_store_registra_toda_ocorrencia protege essa fronteira).
3. Retenção completa: aos 730 dias, o expurgo passa a limpar também
   o plano_json (a ficha já era anonimizada; o plano ficava).

Nada aqui toca venda, código ou desfecho: higiene é de lead/evento.
"""

import re

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main


@pytest.fixture()
def client():
    return TestClient(main.app)


# --- 1. Camada de dados: exclusão de lead e de eventos -------------

def test_excluir_lead_um_por_vez_com_resumo():
    id1 = fs.salvar_lead("TESTE Fase 0 (apagar)", "teste@exemplo.com",
                         "", "quiz", {}, {}, True, "texto", "funil-teste")
    id2 = fs.salvar_lead("Pessoa Real", "real@exemplo.com",
                         "", "quiz", {}, {}, True, "texto", "funil-real")
    assert id1 and id2
    resumo = fs.excluir_lead(id1)
    assert resumo["id"] == id1
    assert resumo["nome"] == "TESTE Fase 0 (apagar)"
    assert resumo["email"] == "teste@exemplo.com"
    assert resumo["funil_id"] == "funil-teste"
    restantes = fs.listar_leads()
    assert [l["id"] for l in restantes] == [id2]
    # Id inexistente: None, sem apagar nada.
    assert fs.excluir_lead(999999) is None
    assert len(fs.listar_leads()) == 1


def test_excluir_eventos_do_funil_exato_e_por_tipo():
    for passo in (1, 2, 3):
        fs.registrar_evento("verif-pub-teste", "quiz_iniciado", "quiz",
                            {"passo": passo}, {})
    fs.registrar_evento("verif-pub-teste", "amostra_gerada", "quiz",
                        {"passo": 4}, {})
    fs.registrar_evento("funil-real", "quiz_iniciado", "quiz",
                        {"passo": 1}, {})
    # Por tipo: sai só o tipo pedido do funil de verificação.
    assert fs.excluir_eventos_do_funil("verif-pub-teste",
                                       "amostra_gerada") == 1
    # O funil inteiro: saem os 3 restantes; o funil real não é tocado.
    assert fs.excluir_eventos_do_funil("verif-pub-teste") == 3
    restantes = fs.listar_eventos()
    assert len(restantes) == 1
    assert restantes[0]["funil_id"] == "funil-real"
    # funil_id vazio é recusado (não varre eventos sem funil).
    assert fs.excluir_eventos_do_funil("") == 0
    assert fs.excluir_eventos_do_funil("   ") == 0
    assert len(fs.listar_eventos()) == 1


# --- 2. Dedupe de eventos na borda (POST /eventos) -----------------

def test_store_registra_toda_ocorrencia():
    # Fronteira do desenho (L-C): a camada de dados NÃO deduplica —
    # 3 ocorrências idênticas afirmadas pelo servidor são 3 linhas,
    # e é a leitura que separa bruto de funis distintos.
    for _ in range(3):
        assert fs.registrar_evento("funil-a", "amostra_gerada",
                                   "gerador", {}, {}) is True
    assert len(fs.listar_eventos("funil-a")) == 3
    resumo = fs.admin_resumo()
    assert resumo["eventos_por_tipo"]["amostra_gerada"] == 3
    assert resumo["funis_por_tipo"]["amostra_gerada"] == 1


def test_dedupe_no_endpoint_evento_identico(client):
    corpo = {"funil_id": "funil-dedupe-1", "evento": "quiz_iniciado",
             "origem": "quiz", "dados": {"a": 1},
             "utms": {"utm_source": "x"}}
    r = client.post("/eventos", json=corpo)
    assert r.status_code == 200
    # Reenvio idêntico imediato (retry/duplo clique): responde ok,
    # mas NÃO grava a segunda linha.
    r = client.post("/eventos", json=corpo)
    assert r.status_code == 200
    assert len(fs.listar_eventos("funil-dedupe-1")) == 1
    # Payload diferente é ocorrência nova, mesmo dentro da janela.
    r = client.post("/eventos", json={**corpo, "dados": {"a": 2}})
    assert r.status_code == 200
    # Tipo diferente também.
    r = client.post("/eventos", json={**corpo, "evento": "quiz_concluido"})
    assert r.status_code == 200
    assert len(fs.listar_eventos("funil-dedupe-1")) == 3


def test_dedupe_no_endpoint_apos_janela_volta_a_contar(client):
    corpo = {"funil_id": "funil-janela-1", "evento": "checkout_clicado",
             "origem": "venda", "dados": {}, "utms": {}}
    assert client.post("/eventos", json=corpo).status_code == 200
    # Envelhece a ocorrência além da janela: a próxima é nova.
    # (O carimbo é calculado em Python: datetime('now', ...) é
    # sintaxe só do SQLite — lote Postgres-padrão, 30/12/2026.)
    from datetime import datetime, timedelta, timezone
    velho = (datetime.now(timezone.utc) - timedelta(seconds=60)
             ).strftime("%Y-%m-%d %H:%M:%S+00:00")
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"UPDATE eventos_funil SET criado_em = {cs._ph()}",
                (velho,))
    assert client.post("/eventos", json=corpo).status_code == 200
    assert len(fs.listar_eventos("funil-janela-1")) == 2


# --- 3. Retenção: plano_json entra no expurgo de 730 dias ----------

def test_retencao_limpa_plano_json_aos_730_dias():
    fs.salvar_plano_gerado({"nome": "Antigo", "dor_atual": True},
                           {"semanas": [{"n": 1}]}, "funil-antigo")
    fs.salvar_plano_gerado({"nome": "Recente"},
                           {"semanas": [{"n": 1}]}, "funil-recente")
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                "UPDATE planos_gerados SET criado_em = '2020-01-01'"
                " WHERE funil_id = 'funil-antigo'")
    resultado = fs.expurgar_retencao()
    assert resultado["fichas_anonimizadas"] == 1
    planos = {p["funil_id"]: p for p in fs.listar_planos_gerados()}
    antigo = planos["funil-antigo"]
    assert antigo["nome"] == "[expurgado]"
    assert antigo["ficha_json"] == "{}"
    assert antigo["plano_json"] == "{}"
    # O plano recente não é tocado: plano segue íntegro.
    recente = planos["funil-recente"]
    assert recente["nome"] == "Recente"
    assert recente["plano_json"] != "{}"


# --- 4. Rotas do painel: guarda, confirmação e trilha --------------

def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-higiene")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post(
        "/admin/entrar",
        data={"email": "raul.ufg@gmail.com", "senha": "senha-teste-higiene"})
    assert resp.status_code == 200
    return client


def _csrf(client):
    pagina = client.get("/admin").text
    return re.search(r"name='csrf' value='([0-9a-f]+)'", pagina).group(1)


def test_rota_excluir_lead_exige_login_csrf_e_confirmacao(monkeypatch):
    lead_id = fs.salvar_lead("TESTE Fase 0 (apagar)", "t@exemplo.com",
                             "", "quiz", {}, {}, True, "texto", "funil-t")
    # Sem login: 401.
    anon = TestClient(main.app, base_url="https://testserver")
    r = anon.post("/admin/higiene/lead",
                  data={"lead_id": str(lead_id), "confirmo": "sim"})
    assert r.status_code == 401
    client = _client_logado(monkeypatch)
    # Sem CSRF: 403 e o lead continua lá.
    r = client.post("/admin/higiene/lead",
                    data={"lead_id": str(lead_id), "confirmo": "sim"})
    assert r.status_code == 403
    assert len(fs.listar_leads()) == 1
    # Sem a confirmação explícita: 400 e o lead continua lá.
    r = client.post("/admin/higiene/lead",
                    data={"lead_id": str(lead_id), "csrf": _csrf(client)})
    assert r.status_code == 400
    assert len(fs.listar_leads()) == 1
    # Com tudo: 303 (PRG), lead some e a trilha registra o que saiu.
    r = client.post("/admin/higiene/lead",
                    data={"lead_id": str(lead_id), "confirmo": "sim",
                          "csrf": _csrf(client)},
                    follow_redirects=False)
    assert r.status_code == 303
    assert fs.listar_leads() == []
    acoes = [a for a in fs.admin_acoes(20)
             if a["acao"] == "excluir_lead_teste"]
    assert len(acoes) == 1
    assert "t@exemplo.com" in acoes[0]["detalhe"]
    assert "funil-t" in acoes[0]["detalhe"]


def test_rota_excluir_eventos_com_trilha_e_contagem(monkeypatch):
    fs.registrar_evento("verif-xyz", "quiz_iniciado", "quiz", {"p": 1}, {})
    fs.registrar_evento("verif-xyz", "amostra_gerada", "quiz", {"p": 2}, {})
    fs.registrar_evento("funil-real", "quiz_iniciado", "quiz", {"p": 1}, {})
    client = _client_logado(monkeypatch)
    # funil_id vazio: 400, nada sai.
    r = client.post("/admin/higiene/eventos",
                    data={"funil_id": "", "confirmo": "sim",
                          "csrf": _csrf(client)})
    assert r.status_code == 400
    assert len(fs.listar_eventos()) == 3
    # Válido: 303, saem os 2 do funil de verificação, trilha com a conta.
    r = client.post("/admin/higiene/eventos",
                    data={"funil_id": "verif-xyz", "confirmo": "sim",
                          "csrf": _csrf(client)},
                    follow_redirects=False)
    assert r.status_code == 303
    restantes = fs.listar_eventos()
    assert len(restantes) == 1
    assert restantes[0]["funil_id"] == "funil-real"
    acoes = [a for a in fs.admin_acoes(20)
             if a["acao"] == "excluir_eventos_teste"]
    assert len(acoes) == 1
    assert acoes[0]["alvo"] == "verif-xyz"
    assert "2 evento" in acoes[0]["detalhe"]


def test_painel_exibe_formularios_de_higiene(monkeypatch):
    fs.salvar_lead("TESTE Fase 0 (apagar)", "t@exemplo.com", "", "quiz",
                   {}, {}, True, "texto", "funil-t")
    client = _client_logado(monkeypatch)
    pagina = client.get("/admin").text
    assert "/admin/higiene/lead" in pagina
    assert "/admin/higiene/eventos" in pagina
    assert "Excluir" in pagina
