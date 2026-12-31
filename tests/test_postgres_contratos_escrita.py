"""Contratos de escrita contra o Postgres real (inversão
SQLite×Postgres, 30/12/2026 — item 2 dos itens seguros).

Com a inversão, os testes de rota da suíte inteira já rodam no
dialeto de produção por padrão (a fixture comum aponta pro
Postgres). Este arquivo é a rede EXPLÍCITA das escritas que a
suíte histórica cobria só em SQLite — ou não cobria: pós-venda,
administração (metas, anúncios, ações, violações, pontes,
bloqueios), higiene (exclusões) e o expurgo de retenção. Cada
teste exercita o caminho de escrita da loja e confere a leitura
no MESMO banco real: é o contrato que a classe SQLite×Postgres
quebrava em silêncio (placeholder, relógio do banco, UNIQUE,
ON CONFLICT, tipos).

Usa a fixture `pg` compartilhada do conftest (reset fundo:
derruba e recria o schema, como num deploy novo). Sem
TEST_DATABASE_URL o arquivo pula — no modo convidado
(EVO_TESTES_SQLITE=1) é o comportamento esperado; no CI e no
local padrão (pgserver descartável) ele executa.
"""

import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main
import triagem_saude as ts

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL", "").strip(),
    reason="TEST_DATABASE_URL não definida (Postgres padrão)")


def _contar(tabela, onde="", params=()):
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM {tabela} {onde}", params)
            return cur.fetchone()[0]


# ----------------------------------------------------------------------
# Pós-venda — as escritas da cadeia (contato, tentativa, evento,
# opt-out) nunca tinham rodado no dialeto real.
# ----------------------------------------------------------------------

def test_contrato_pos_venda_escritas_completas(pg):
    cs.inserir_codigos(["EVO-TEST-PV-1"])
    codigo = cs.reservar_codigo(
        "pv@teste.com", "Maria PV", "Planilha", "tx-pv-1")
    assert codigo == "EVO-TEST-PV-1"

    # Contato: grava uma vez; a PK (codigo, contato) dedupa a
    # segunda — duas varreduras sobrepostas não mandam 2x.
    assert cs.registrar_contato_pos_venda(
        codigo, "ativacao", "2026-12-30T10:00:00") is True
    assert cs.registrar_contato_pos_venda(
        codigo, "ativacao", "2026-12-30T10:05:00") is False
    assert cs.contatos_pos_venda(codigo) == {"ativacao"}
    assert cs.contar_contatos_pos_venda_desde(
        "2026-12-30T00:00:00") == 1
    assert cs.contar_contatos_pos_venda_desde(
        "2026-12-31T00:00:00") == 0

    cs.registrar_tentativa_pos_venda(
        codigo, "setup", "smtp_recusou", "2026-12-30T10:01:00")
    tentativas = cs.tentativas_pos_venda(codigo)
    assert len(tentativas) == 1
    assert tentativas[0]["resultado"] == "smtp_recusou"

    cs.registrar_evento_pos_venda(
        codigo, "ativacao", "/gerar", "2026-12-30T10:02:00")
    stats = cs.estatisticas_pos_venda()
    assert stats["enviados"].get("ativacao") == 1
    assert stats["cliques"].get("ativacao:/gerar") == 1

    # Opt-out marca a venda; em código inexistente, nada marca.
    assert cs.definir_opt_out_relacionamento(codigo) is True
    assert cs.definir_opt_out_relacionamento("EVO-INEXISTENTE") is False
    venda = cs.buscar_venda_por_codigo(codigo)
    assert venda["opt_out_relacionamento"] == 1
    assert stats is not None and cs.estatisticas_pos_venda(
    )["opt_outs"] == 1
    listagem = cs.listar_vendas_pos_venda()
    assert len(listagem) == 1
    assert listagem[0]["codigo"] == codigo


# ----------------------------------------------------------------------
# Administração — metas, anúncios, ações, violações e pontes.
# ----------------------------------------------------------------------

def test_contrato_admin_metas_anuncios_acoes(pg):
    # Metas: só chaves conhecidas entram; desconhecida é ignorada.
    fs.salvar_metas({"vendas_mes": 12, "leads_mes": 40,
                     "chave_inventada": 99})
    metas = fs.admin_metas()
    assert metas["vendas_mes"] == 12
    assert metas["leads_mes"] == 40
    assert "chave_inventada" not in metas
    assert _contar("metas_admin") == 2
    # Salvar de novo ATUALIZA (ON CONFLICT), não duplica.
    fs.salvar_metas({"vendas_mes": 15})
    assert fs.admin_metas()["vendas_mes"] == 15
    assert _contar("metas_admin") == 2

    # Anúncios: só os campos conhecidos da seção são salvos.
    fs.salvar_anuncios({"gasto": "R$ 300,00", "cliques": "50"})
    anuncios = fs.admin_anuncios()
    assert anuncios["gasto"] == "R$ 300,00"
    assert anuncios["cliques"] == "50"
    assert anuncios["atualizado_em"] is not None

    fs.registrar_acao_admin(
        "raul.ufg@gmail.com", "excluir_lead_teste", "lead 7",
        "Teste · teste@teste.com")
    acoes = fs.admin_acoes(5)
    assert len(acoes) == 1
    assert acoes[0]["acao"] == "excluir_lead_teste"
    assert acoes[0]["alvo"] == "lead 7"

    # Violações de invariante: grava e conta na janela.
    fs.registrar_violacoes_invariantes("21 km", ["v1", "v2"])
    fs.registrar_violacoes_invariantes("21 km", ["v3"])
    assert fs.contar_violacoes_invariantes(30) == 2
    assert len(fs.admin_violacoes_invariantes(5)) == 2

    # Pontes (medidor de uso da chave legada): grava e resume.
    fs.registrar_uso_ponte("redownload", "legada")
    fs.registrar_uso_ponte("redownload", "propria")
    fs.registrar_uso_ponte("ebook", "legada")
    resumo = fs.resumo_uso_pontes()
    assert resumo[("redownload", "legada")]["total"] == 1
    assert resumo[("redownload", "propria")]["total"] == 1
    assert resumo[("ebook", "legada")]["total"] == 1


def test_contrato_admin_bloqueio_lockout_persistido(pg):
    # A política do L-F: 5 falhas abrem o bloqueio (persistido).
    email = "invasor@teste.com"
    for i in range(4):
        reg = fs.admin_bloqueio_registrar_falha(email, agora=1000.0 + i)
        assert reg["novo_bloqueio"] is False
    reg = fs.admin_bloqueio_registrar_falha(email, agora=1005.0)
    assert reg["novo_bloqueio"] is True
    assert reg["bloqueios"] == 1
    assert reg["bloqueado_ate"] > 1005.0
    gravado = fs.admin_bloqueio(email)
    assert gravado is not None
    assert gravado["bloqueios"] == 1
    # Login bom limpa o registro inteiro.
    fs.admin_bloqueio_limpar(email)
    assert fs.admin_bloqueio(email) is None


def test_contrato_bloqueado_ate_precisao_de_epoch_real(pg):
    # Regressão do lote Postgres-padrão (30/12/2026): a coluna
    # bloqueado_ate nasceu REAL nos dois dialetos — no Postgres
    # REAL é float4 e um epoch de hoje (~1,8e9) arredondava com
    # erro de até ~128 s na janela do lockout (no SQLite REAL é
    # float8 e o defeito não aparecia). Com epoch realista, o
    # prazo gravado tem que voltar exato (±1 s).
    base = 1798671000.0
    email = "precisao@teste.com"
    for i in range(5):
        reg = fs.admin_bloqueio_registrar_falha(email, agora=base + i)
    assert reg["novo_bloqueio"] is True
    esperado = base + 4 + 900
    assert abs(reg["bloqueado_ate"] - esperado) < 1.0
    gravado = fs.admin_bloqueio(email)
    assert abs(gravado["bloqueado_ate"] - esperado) < 1.0


def test_contrato_migracao_bloqueado_ate_para_float8(pg):
    # Banco antigo (coluna REAL/float4) é convertido pela garantia
    # de schema; banco novo já nasce DOUBLE PRECISION (teste acima).
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute("DROP TABLE IF EXISTS admin_bloqueios")
            cur.execute(
                "CREATE TABLE admin_bloqueios ("
                " email TEXT PRIMARY KEY,"
                " falhas INTEGER NOT NULL DEFAULT 0,"
                " bloqueios INTEGER NOT NULL DEFAULT 0,"
                " bloqueado_ate REAL NOT NULL DEFAULT 0,"
                " atualizado_em TIMESTAMPTZ)")
    fs._SCHEMA_GARANTIDO.clear()
    with cs._banco() as conn:
        fs._garantir_schema(conn)
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                "SELECT data_type FROM information_schema.columns"
                " WHERE table_name = 'admin_bloqueios'"
                " AND column_name = 'bloqueado_ate'")
            assert cur.fetchone()[0] == "double precision"


# ----------------------------------------------------------------------
# Higiene — as exclusões cirúrgicas (por id e por funil exato).
# ----------------------------------------------------------------------

def test_contrato_higiene_exclusoes(pg):
    lid = fs.salvar_lead(
        "Lead Teste", "lead@teste.com", "629999", "quiz",
        {}, {}, True, "texto", funil_id="verif-higiene")
    outro = fs.salvar_lead(
        "Lead Vizinho", "vizinho@teste.com", "629999", "quiz",
        {}, {}, True, "texto", funil_id="funil-real")
    fs.registrar_evento("verif-higiene", "quiz_start")
    fs.registrar_evento("verif-higiene", "quiz_fim")
    fs.registrar_evento("funil-real", "quiz_start")

    # Eventos: por funil exato e, com tipo, só aquele tipo.
    assert fs.excluir_eventos_do_funil(
        "verif-higiene", "quiz_start") == 1
    assert _contar("eventos_funil", "WHERE funil_id = %s",
                   ("verif-higiene",)) == 1
    assert fs.excluir_eventos_do_funil("verif-higiene") == 1
    assert _contar("eventos_funil") == 1  # o do funil vizinho fica

    # Lead: exclui pelo id exato e devolve o resumo; repetir = None.
    resumo = fs.excluir_lead(lid)
    assert resumo["email"] == "lead@teste.com"
    assert fs.excluir_lead(lid) is None
    assert fs.listar_leads()[0]["id"] == outro


# ----------------------------------------------------------------------
# Retenção — o expurgo decide pelo relógio DO BANCO (NOW()).
# ----------------------------------------------------------------------

def test_contrato_expurgar_retencao(pg):
    fs.salvar_lead(
        "Velho", "velho@teste.com", "629999", "quiz",
        {}, {}, True, "texto", funil_id="funil-velho")
    fs.salvar_lead(
        "Novo", "novo@teste.com", "629999", "quiz",
        {}, {}, True, "texto", funil_id="funil-novo")
    fs.registrar_evento("funil-velho", "quiz_start")
    fs.registrar_evento("funil-novo", "quiz_start")
    fs.salvar_plano_gerado(
        {"nome": "Velho"}, {"semanas": []}, "funil-velho")
    fs.salvar_plano_gerado(
        {"nome": "Novo"}, {"semanas": []}, "funil-novo")

    # Envelhece as linhas do funil velho além das retenções
    # (leads/eventos 365d; fichas 730d) — direto no banco, como o
    # tempo faria.
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                "UPDATE leads SET criado_em = NOW()"
                " - INTERVAL '400 days' WHERE funil_id = %s",
                ("funil-velho",))
            cur.execute(
                "UPDATE eventos_funil SET criado_em = NOW()"
                " - INTERVAL '400 days' WHERE funil_id = %s",
                ("funil-velho",))
            cur.execute(
                "UPDATE planos_gerados SET criado_em = NOW()"
                " - INTERVAL '800 days' WHERE funil_id = %s",
                ("funil-velho",))

    resultado = fs.expurgar_retencao()
    assert resultado == {"leads": 1, "eventos": 1,
                         "fichas_anonimizadas": 1}
    # O que é novo não é tocado; a ficha velha é anonimizada,
    # nunca apagada (a linha e o desfecho ficam).
    assert [l["nome"] for l in fs.listar_leads()] == ["Novo"]
    planos = {p["funil_id"]: p for p in fs.listar_planos_gerados()}
    assert planos["funil-velho"]["nome"] == "[expurgado]"
    assert planos["funil-novo"]["nome"] == "Novo"
    # Idempotente: rodar de novo não mexe em mais nada.
    assert fs.expurgar_retencao() == {
        "leads": 0, "eventos": 0, "fichas_anonimizadas": 0}


# ----------------------------------------------------------------------
# Rotas públicas — o contrato no caminho inteiro (rota → loja →
# Postgres), nos pontos de escrita de maior risco.
# ----------------------------------------------------------------------

def test_contrato_rotas_leads_eventos_webhook(pg, monkeypatch):
    client = TestClient(main.app)

    # /leads: com consentimento grava no banco real (e o evento
    # lead_capturado nasce no mesmo funil); sem, 422 e nada grava.
    resp = client.post("/leads", json={
        "funil_id": "funil-rota-lead", "nome": "Maria Rota",
        "email": "Maria.Rota@Teste.com", "whatsapp": "62 99999-0000",
        "origem": "quiz_embutido", "respostas": {"objetivo": "21 km"},
        "utms": {"utm_source": "instagram"},
        "consentimento": True})
    assert resp.status_code == 200
    leads = fs.listar_leads()
    assert len(leads) == 1
    assert leads[0]["email"] == "maria.rota@teste.com"
    assert [e["evento"] for e in fs.listar_eventos(
        "funil-rota-lead")] == ["lead_capturado"]

    resp = client.post("/leads", json={
        "funil_id": "funil-rota-lead", "nome": "Sem Consentimento",
        "email": "sem@teste.com", "origem": "quiz_embutido",
        "consentimento": False})
    assert resp.status_code == 422
    assert len(fs.listar_leads()) == 1

    # /eventos: evento conhecido grava; desconhecido é recusado.
    resp = client.post("/eventos", json={
        "funil_id": "funil-rota", "evento": "quiz_iniciado",
        "origem": "quiz_completo", "utms": {"utm_source": "tiktok"}})
    assert resp.status_code == 200
    resp = client.post("/eventos", json={
        "funil_id": "funil-rota", "evento": "inventado"})
    assert resp.status_code == 422
    assert [e["evento"] for e in fs.listar_eventos(
        "funil-rota")] == ["quiz_iniciado"]

    # /webhook/hotmart: a compra grava desfecho + venda (reservando
    # o código); a reentrega do MESMO webhook é idempotente no
    # dialeto real — nem desfecho nem código em dobro.
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-teste")
    monkeypatch.delenv("PRODUTO_ESPERADO", raising=False)
    cs.inserir_codigos(["EVO-TEST-ROTA-WH"])
    compra = {
        "event": "PURCHASE_APPROVED",
        "data": {
            "purchase": {"transaction": "tx-rota-1",
                         "status": "approved"},
            "product": {
                "name": "Planilha Personalizada de Corrida de Rua"},
            "buyer": {"email": "comprador@teste.com",
                      "name": "Comprador Rota"},
        },
    }
    r1 = client.post("/webhook/hotmart?hottok=tok-teste", json=compra)
    r2 = client.post("/webhook/hotmart?hottok=tok-teste", json=compra)
    assert r1.json() == {"status": "ok"}
    assert r2.json() == {"status": "ok"}
    assert _contar("desfechos", "WHERE transacao = %s",
                   ("tx-rota-1",)) == 1
    assert _contar("vendas", "WHERE transacao = %s",
                   ("tx-rota-1",)) == 1
    assert cs.contar_disponiveis() == 0


def test_contrato_rota_gerar_com_triagem(pg, monkeypatch):
    # O caminho completo do comprador no banco real: código →
    # triagem (modo ciência, como em produção) → plano salvo,
    # triagem registrada e código queimado.
    monkeypatch.setenv("TRIAGEM_GERACAO_MODO", "ciencia")
    client = TestClient(main.app)
    cs.inserir_codigos(["EVO-TEST-ROTA-TRIAGEM"])
    respostas = ts.RespostasTriagem(
        consentimento_saude=True,
        versao_termo=ts.TERMO_TRIAGEM_VERSAO,
        parq={q: False for q in
              ("q1", "q2", "q3", "q4", "q5", "q6", "q7")},
        condicoes={}, liberacao_medica=False, detalhamentos={},
        ciencia_orientacao=False, liberacao_pos_triagem=False)
    payload = {
        "codigo_acesso": "EVO-TEST-ROTA-TRIAGEM",
        "nome": "Atleta Rota",
        "distancia": "10 km",
        "tempo_atual": "50:00",
        "tempo_alvo": "45:00",
        "experiencia": "Intermediário",
        "volume_semanal": 30,
        "data_prova": (date.today() + timedelta(weeks=16)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
        "funil_id": "funil-rota-triagem",
        "triagem": respostas.model_dump(),
    }
    resp = client.post("/gerar_planilha", json=payload)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert _contar("planos_gerados") == 1
    assert _contar("triagens_saude") == 1
    assert cs.contar_disponiveis() == 0  # o código queimou na geração
