"""Bloco 4 (Bastidor, pacote v3): PV-1, A-OP1/2/3/4, A-SEG1 v3,
A-SEG2, PRG-1, G-1, F6 e páginas legais PT×EN.

Painel de ponta a ponta com autenticação real (login + CSRF),
cartões financeiros com dados de teste gravados pelo caminho real
(webhook e store), segredos separados sem quebrar login/sessão/
monitoramento, PRG nos reenvios, violação de invariante visível e
páginas legais servidas nos dois idiomas. Nenhum e-mail real:
sem configuração de envio, a entrega falha do jeito honesto.
"""
import re
from types import SimpleNamespace

from fastapi.testclient import TestClient

import codigos_store as cs
import entrega_email
import fundacao_store as fs
import main

SENHA = "senha-teste-bloco4"


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": SENHA})
    assert resp.status_code == 200
    return client


def _csrf(client, url="/admin"):
    pagina = client.get(url).text
    return re.search(r"name='csrf' value='([0-9a-f]+)'", pagina).group(1)


# --- PV-1: abertura em 10 segundos ------------------------------------

def test_painel_abre_comando_dinheiro_tendencia_e_saude(monkeypatch):
    # 150 códigos: acima do limiar de alerta do estoque (<100).
    cs.inserir_codigos([f"EVO-B4-S{i:03d}" for i in range(150)])
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    texto = resp.text
    # Command Center primeiro: comando, dinheiro, tendência.
    assert "Centro de comando" in texto
    assert "Dinheiro do mês (gravado dos webhooks)" in texto
    assert "Vendas × leads por dia (últimos 30 dias)" in texto
    # Estado saudável EXPLÍCITO quando nada pede atenção.
    assert "nada pendente agora" in texto
    # Novas seções na navegação.
    assert "data-aba='posvenda'" in texto
    assert "data-aba='alertas'" in texto
    # Inter auto-hospedada e reduced-motion na pele do painel.
    assert "<link rel='stylesheet' href='/inter.css'>" in texto
    assert "prefers-reduced-motion: reduce" in texto


# --- A-OP1: o dinheiro gravado -----------------------------------------

def test_webhook_hotmart_grava_valor_comissao_e_afiliado(monkeypatch):
    monkeypatch.setenv("HOTMART_HOTTOK", "tok-b4")
    monkeypatch.setenv("PRODUTO_ESPERADO", "Planilha Evolution Run")
    cs.inserir_codigos(["EVO-B4-W1"])
    client = TestClient(main.app, base_url="https://testserver")
    payload = {
        "event": "PURCHASE_APPROVED",
        "data": {
            "purchase": {
                "transaction": "tx-b4-1", "status": "approved",
                "price": {"value": 97.0, "currency_value": "BRL"},
            },
            "product": {"name": "Planilha Evolution Run"},
            "buyer": {"email": "a@teste.com", "name": "Comprador A"},
            "commissions": [
                {"source": "PRODUCER", "value": 67.90},
                {"source": "AFFILIATE", "value": 29.10},
            ],
            "affiliates": [{"name": "Parceiro Teste",
                            "email": "parceiro@teste.com"}],
        },
    }
    r = client.post("/webhook/hotmart?hottok=tok-b4", json=payload)
    assert r.status_code == 200
    desfechos = [d for d in fs.admin_desfechos(10)
                 if d["transacao"] == "tx-b4-1"]
    assert len(desfechos) == 1
    d = desfechos[0]
    assert d["valor"] == 97.0
    assert d["moeda"] == "BRL"
    assert d["comissao_afiliado"] == 29.10
    assert d["afiliado"] == "Parceiro Teste"
    fin = fs.admin_financeiro()
    assert fin["BRL"]["atual"] == 97.0
    assert fin["BRL"]["comissao_atual"] == 29.10
    por_afiliado = fs.admin_vendas_por_afiliado()
    assert por_afiliado and por_afiliado[0]["afiliado"] == "Parceiro Teste"


def test_cartao_financeiro_aparece_no_painel(monkeypatch):
    fs.registrar_desfecho(
        "hotmart", "tx-b4-card", "PURCHASE_APPROVED", "approved",
        "a@teste.com", "Comprador", "Planilha Personalizada", {},
        valor=97.0, moeda="BRL", comissao_afiliado=29.1,
        afiliado="Parceiro Card")
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    assert "Receita BR no mês" in texto
    assert "R$ 97,00" in texto
    assert "Parceiro Card" in texto  # tabela de afiliados em Parceiros
    # Histórico sem valor NÃO é inventado: linha com "—".
    fs.registrar_desfecho(
        "hotmart", "tx-b4-antiga", "PURCHASE_APPROVED", "approved",
        "b@teste.com", "Antigo", "Planilha Personalizada", {})
    texto = client.get("/admin").text
    assert "tx-b4-antiga" in texto


# --- A-SEG1 v3: segredos separados --------------------------------------

def test_monitoramento_so_header_e_segredo_proprio(monkeypatch):
    client = TestClient(main.app, base_url="https://testserver")
    # Sem nada configurado: tudo 401.
    assert client.get("/admin/codigos_disponiveis").status_code == 401
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    monkeypatch.delenv("MONITOR_TOKEN", raising=False)
    # Query string MORREU (era o vazamento desenhado no A-SEG1).
    assert client.get(
        "/admin/codigos_disponiveis",
        params={"token": SENHA}).status_code == 401
    # Ponte: sem MONITOR_TOKEN, o header admin ainda monitora.
    assert client.get(
        "/admin/codigos_disponiveis",
        headers={"x-admin-token": SENHA}).status_code == 200
    # Com MONITOR_TOKEN, a família fecha: só ele, só por header.
    monkeypatch.setenv("MONITOR_TOKEN", "tok-monitor-b4")
    assert client.get(
        "/admin/codigos_disponiveis",
        headers={"x-monitor-token": "tok-monitor-b4"}).status_code == 200
    assert client.get(
        "/admin/codigos_disponiveis",
        headers={"x-admin-token": SENHA}).status_code == 401
    assert client.get(
        "/admin/codigos_disponiveis",
        params={"token": "tok-monitor-b4"}).status_code == 401


def _token_legado_redownload(plano_id, segredo, dias=30):
    import hashlib
    import hmac as _hmac
    import time
    chave = hashlib.sha256(("redownload:" + segredo).encode()).digest()
    expira = int(time.time()) + dias * 86400
    base = f"{plano_id}.{expira}"
    sig = _hmac.new(chave, base.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{base}.{sig}"


def test_redownload_assina_so_com_segredo_proprio(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-b4")
    monkeypatch.delenv("REDOWNLOAD_SECRET", raising=False)
    # Sem o segredo próprio, NENHUM link novo nasce (antes caía
    # para a senha do painel e até para a senha do Gmail).
    assert main._token_redownload(7) is None
    monkeypatch.setenv("REDOWNLOAD_SECRET", "segredo-redownload-b4")
    token = main._token_redownload(7)
    assert token and main._plano_id_do_token(token) == 7
    # Ponte de migração: link emitido ANTES, assinado com a chave
    # legada derivada do ADMIN_TOKEN, continua válido.
    legado = _token_legado_redownload(9, SENHA)
    assert main._plano_id_do_token(legado) == 9
    # Adulterado não passa.
    assert main._plano_id_do_token(token[:-2] + "xx") is None


def test_ebook_assina_so_com_segredo_proprio(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    monkeypatch.delenv("EBOOK_LINK_SECRET", raising=False)
    assert entrega_email.token_ebook() is None
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-ebook-b4")
    token = entrega_email.token_ebook()
    assert token and entrega_email.token_ebook_valido(token)
    # Ponte: token legado (derivado do ADMIN_TOKEN) ainda valida.
    import hashlib
    import hmac as _hmac
    import time
    chave = hashlib.sha256(("ebook:" + SENHA).encode()).digest()
    expira = int(time.time()) + 3600
    sig = _hmac.new(chave, str(expira).encode(),
                    hashlib.sha256).hexdigest()[:32]
    assert entrega_email.token_ebook_valido(f"{expira}.{sig}")


# --- PRG-1 + A-SEG2: reenvios -------------------------------------------

def test_prg_reenvio_venda_303_trilha_e_ultimo_reenvio(monkeypatch):
    monkeypatch.delenv("EMAIL_REMETENTE", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    cs.inserir_codigos(["EVO-B4-PEND-1"])
    cs.reservar_codigo("pendente@teste.com", "Pendente",
                       "Planilha", "tx-b4-pend")
    client = _client_logado(monkeypatch)
    painel = client.get("/admin").text
    assert "VENDA PENDENTE DE ENTREGA" in painel
    assert "Último reenvio" in painel
    assert "nunca" in painel  # ainda sem reenvio manual
    csrf = _csrf(client)
    resp = client.post("/admin/venda/tx-b4-pend/reenviar",
                       data={"csrf": csrf}, follow_redirects=False)
    assert resp.status_code == 303
    # Pacote Painel (L-A/U4): o PRG ganhou o ?aviso= — o destino
    # confirma o reenvio em vez de voltar em silêncio.
    assert resp.headers["location"] == "/admin?aviso=reenvio#vendas"
    acoes = [a for a in fs.admin_acoes(10)
             if a["acao"] == "reenvio_codigo"]
    assert acoes and acoes[0]["alvo"] == "tx-b4-pend"
    assert fs.ultimo_reenvio_codigo("tx-b4-pend") is not None


def test_prg_reenvio_planilha_303_e_aviso_no_detalhe(monkeypatch):
    monkeypatch.delenv("EMAIL_REMETENTE", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    plano_id = fs.salvar_plano_gerado(
        {"nome": "Aluno B4", "email": "aluno@teste.com",
         "distancia": "10km"}, {"semanas_totais": 1, "semanas": []},
        "funil-b4", "teste")
    client = _client_logado(monkeypatch)
    csrf = _csrf(client, f"/admin/plano/{plano_id}")
    resp = client.post(f"/admin/plano/{plano_id}/reenviar",
                       data={"email": "aluno@teste.com",
                             "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == \
        f"/admin/plano/{plano_id}?aviso=falha"
    detalhe = client.get(f"/admin/plano/{plano_id}",
                         params={"aviso": "falha"})
    assert "Não consegui enviar" in detalhe.text
    resp = client.post(f"/admin/plano/{plano_id}/reenviar",
                       data={"email": "invalido", "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert "aviso=invalido" in resp.headers["location"]


# --- A-OP2/3/4 -----------------------------------------------------------

def test_gerar_codigos_no_painel(monkeypatch):
    client = _client_logado(monkeypatch)
    csrf = _csrf(client)
    antes = cs.contar_disponiveis()
    # Sem confirmação explícita: 400 e nada nasce.
    resp = client.post("/admin/codigos/gerar",
                       data={"quantidade": "5", "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 400
    assert cs.contar_disponiveis() == antes
    resp = client.post("/admin/codigos/gerar",
                       data={"quantidade": "25", "confirmo": "sim",
                             "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert cs.contar_disponiveis() == antes + 25
    acoes = [a for a in fs.admin_acoes(10)
             if a["acao"] == "gerar_codigos"]
    assert acoes and "25" in acoes[0]["detalhe"]
    # Sem login: 401.
    anonimo = TestClient(main.app, base_url="https://testserver")
    resp = anonimo.post("/admin/codigos/gerar",
                        data={"quantidade": "5", "confirmo": "sim"},
                        follow_redirects=False)
    assert resp.status_code == 401


def test_anuncios_editavel_datado_e_migracao_honesta(monkeypatch):
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    # Migração honesta: os números de 11/12 com a data real deles.
    assert "R$ 19,19" in texto and "até 11/12/2026" in texto
    csrf = _csrf(client)
    resp = client.post("/admin/anuncios",
                       data={"gasto": "R$ 49,82", "cliques": "61",
                             "leads": "3", "referencia": "até 20/12/2026",
                             "nota": "voo 15-17/12", "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    texto = client.get("/admin").text
    assert "R$ 49,82" in texto and "até 20/12/2026" in texto
    assert "atualizado em" in texto


def test_csv_leads_e_planilhas(monkeypatch):
    fs.salvar_lead("Lead CSV", "leadcsv@teste.com", "629999",
                   "quiz", {}, {}, True, "autorizo", "funil-csv")
    fs.salvar_plano_gerado(
        {"nome": "Plano CSV", "email": "plano@teste.com",
         "distancia": "21 km", "experiencia": "Intermediário"},
        {"semanas_totais": 12, "semanas": []}, "funil-csv", "1.4.0")
    client = _client_logado(monkeypatch)
    r = client.get("/admin/exportar/leads.csv")
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "leadcsv@teste.com" in r.text
    r = client.get("/admin/exportar/planilhas.csv")
    assert r.status_code == 200
    assert "plano@teste.com" in r.text and "21 km" in r.text
    anonimo = TestClient(main.app, base_url="https://testserver")
    assert anonimo.get("/admin/exportar/leads.csv").status_code == 401
    assert anonimo.get(
        "/admin/exportar/planilhas.csv").status_code == 401


# --- G-1 -----------------------------------------------------------------

def test_g1_violacao_gravada_e_visivel_no_painel(monkeypatch):
    monkeypatch.setattr(
        main, "_verificar_invariantes",
        lambda plano, ficha: [
            "semana 3: qualidade 30% acima da faixa 80/20"])
    ficha = SimpleNamespace(distancia="42 km")
    violacoes = main._violacoes_com_alerta({}, ficha)
    assert violacoes  # a geração NÃO é bloqueada: devolve e segue
    gravadas = fs.admin_violacoes_invariantes(5)
    assert gravadas and gravadas[0]["distancia"] == "42 km"
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    assert "Alertas do motor" in texto
    assert "qualidade 30% acima da faixa 80/20" in texto
    assert "violação de invariante do motor" in texto  # item de atenção


# --- Pós-venda: a tela da medição do Bloco 3 ------------------------------

def test_posvenda_tela_mostra_enviados_cliques_e_optout(monkeypatch):
    from datetime import datetime, timezone
    cs.inserir_codigos(["EVO-B4-PV1"])
    codigo = cs.reservar_codigo("pv@teste.com", "PV", "Planilha",
                                 "tx-b4-pv")
    agora = datetime.now(timezone.utc)
    cs.registrar_contato_pos_venda(codigo, "ativacao", agora)
    cs.registrar_evento_pos_venda(codigo, "ativacao", "quiz", agora)
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    assert "Pós-venda (cadeia de relacionamento)" in texto
    assert "Contatos enviados" in texto
    assert "Cliques medidos" in texto
    assert "Ativação (D+2 a D+7)" in texto


# --- Páginas legais --------------------------------------------------------

def test_paginas_legais_servidas_pt_en_e_rodape(monkeypatch):
    client = TestClient(main.app, base_url="https://testserver")
    r = client.get("/privacidade")
    assert r.status_code == 200 and "LGPD" in r.text
    assert "38.424.267/0001-89" in r.text
    r = client.get("/termos")
    assert r.status_code == 200 and "15 dias de garantia" in r.text
    assert "Não é acompanhamento contínuo" in r.text or \
        "Não é acompanhamento" in r.text
    r = client.get("/en/privacy")
    assert r.status_code == 200 and "LGPD" in r.text
    r = client.get("/en/terms")
    assert r.status_code == 200 and "15-day guarantee" in r.text
    # Links no rodapé das três vitrines.
    assert 'href="/privacidade"' in client.get("/venda").text
    assert 'href="/termos"' in client.get("/").text
    assert 'href="/en/privacy"' in client.get("/en").text


# --- G-3: achado confirmado — corrida na migração de schema --------------

def test_migracao_aditiva_imune_a_corrida_de_primeiro_acesso():
    """Reprodução determinística do achado do experimento de carga:
    a checagem de colunas pode estar VELHA (outra conexão criou a
    coluna entre a checagem e o ALTER). Com a foto velha, o ALTER
    antigo estourava "duplicate column name"; o novo absorve.
    """
    with cs._banco() as conn:
        cs._migrar_colunas_envio(conn)  # garante o schema atual
        with cs._cursor(conn) as cur:
            # Coluna já existe de verdade (criada pela "outra
            # conexão"); a foto `existentes` diz que não existe.
            cs._adicionar_coluna(
                cur, conn, "vendas", "opt_out_relacionamento",
                "INTEGER NOT NULL DEFAULT 0", set())
            # E uma coluna genuinamente nova nasce normalmente.
            cs._adicionar_coluna(
                cur, conn, "vendas", "coluna_teste_g3",
                "TEXT NOT NULL DEFAULT ''", set())
        assert "coluna_teste_g3" in cs._colunas_tabela(conn, "vendas")


# --- F6: harness e changelog ------------------------------------------------

def test_harness_congelado_amplo_e_verde(capsys):
    import harness_matriz
    assert harness_matriz._HOJE_CONGELADO.isoformat() == "2026-12-18"
    assert harness_matriz.main_harness() == 0
    saida = capsys.readouterr().out
    assert "312 planos, 0 violações" in saida


def test_changelog_sem_previa_nao_publicada():
    from pathlib import Path
    fonte = (Path(main.__file__).with_name("cerebro_software.py")
             .read_text(encoding="utf-8"))
    assert "PREVIA nao publicada" not in fonte
    assert "a2fad5f" in fonte and "0b22632" in fonte
