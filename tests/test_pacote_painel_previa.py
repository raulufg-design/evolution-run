"""Pacote Painel (prévia 21/12/2026): L-A "Trilha e feedback",
L-B "Blueprint completo" e L-C "Funil completo e honesto".

Estende a bateria autenticada do Bloco 4 com os casos da auditoria
do painel (relatorio-painel-admin.md): S1, U4, U5, S5, U6, U7
(L-A); K2 (L-B); V1, card do whatsapp_clicado e CSV de leads com
UTMs/consentimento (L-C). Cada teste nasce do defeito nomeado:
no código anterior à prévia, eles falham (vermelho por desenho).
"""
import re
from pathlib import Path

from fastapi.testclient import TestClient

import codigos_store as cs
import fundacao_store as fs
import main

SENHA = "senha-teste-pacote-painel"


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


# --- L-A / S1: exportações CSV na trilha de ações ----------------------

def test_s1_exportacoes_csv_registram_trilha(monkeypatch):
    fs.salvar_lead("Lead Trilha", "trilha@teste.com", "629999",
                   "quiz", {}, {}, True, "autorizo", "funil-trilha")
    fs.salvar_plano_gerado(
        {"nome": "Plano Trilha", "email": "plano@teste.com",
         "distancia": "10 km"}, {"semanas_totais": 8, "semanas": []},
        "funil-trilha", "teste")
    client = _client_logado(monkeypatch)
    r = client.get("/admin/exportar/leads.csv")
    assert r.status_code == 200
    r = client.get("/admin/exportar/planilhas.csv")
    assert r.status_code == 200
    acoes = [a for a in fs.admin_acoes(20)
             if a["acao"] == "exportar_csv"]
    alvos = {a["alvo"] for a in acoes}
    assert "leads.csv" in alvos and "planilhas.csv" in alvos
    for a in acoes:
        assert "1 linha(s)" in a["detalhe"]
        assert a["email"] == "raul.ufg@gmail.com"
    # Sem login: 401 e NENHUMA trilha nova.
    anonimo = TestClient(main.app, base_url="https://testserver")
    assert anonimo.get("/admin/exportar/leads.csv").status_code == 401
    assert len([a for a in fs.admin_acoes(20)
                if a["acao"] == "exportar_csv"]) == 2


# --- L-A / U4: ?aviso= em todos os PRGs do painel -----------------------

def test_u4_aviso_nos_prgs_do_painel(monkeypatch):
    monkeypatch.delenv("EMAIL_REMETENTE", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    cs.inserir_codigos(["EVO-PP-PEND-1"])
    cs.reservar_codigo("pendente@teste.com", "Pendente",
                       "Planilha", "tx-pp-pend")
    client = _client_logado(monkeypatch)
    csrf = _csrf(client)
    # Metas.
    resp = client.post("/admin/metas", data={
        "vendas_br_mes": "5", "csrf": csrf}, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin?aviso=metas#metas"
    # Códigos.
    resp = client.post("/admin/codigos/gerar", data={
        "quantidade": "10", "confirmo": "sim", "csrf": csrf},
        follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin?aviso=codigos#codigos"
    # Anúncios.
    resp = client.post("/admin/anuncios", data={
        "gasto": "R$ 1,00", "cliques": "1", "leads": "0",
        "referencia": "teste", "nota": "", "csrf": csrf},
        follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin?aviso=anuncios#anuncios"
    # Reenvio de código da venda pendente.
    resp = client.post("/admin/venda/tx-pp-pend/reenviar",
                       data={"csrf": csrf}, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin?aviso=reenvio#vendas"
    # As faixas aparecem na seção de destino de cada aviso…
    assert "Metas salvas" in client.get(
        "/admin", params={"aviso": "metas"}).text
    assert "Lote de códigos gerado" in client.get(
        "/admin", params={"aviso": "codigos"}).text
    assert "Números de anúncios atualizados" in client.get(
        "/admin", params={"aviso": "anuncios"}).text
    assert "Reenvio do código solicitado" in client.get(
        "/admin", params={"aviso": "reenvio"}).text
    # …e NÃO vazam para a abertura normal do painel.
    texto = client.get("/admin").text
    for frase in ("Metas salvas", "Lote de códigos gerado",
                  "Números de anúncios atualizados",
                  "Reenvio do código solicitado"):
        assert frase not in texto


# --- L-A / U5: seção que falha aparece marcada --------------------------

def test_u5_secao_que_falha_aparece_marcada(monkeypatch):
    client = _client_logado(monkeypatch)
    # Painel saudável: nenhum marcador.
    assert "Não foi possível carregar esta seção agora" not in \
        client.get("/admin").text

    def _boom(*args, **kwargs):
        raise RuntimeError("banco indisponível (teste)")

    monkeypatch.setattr(fs, "admin_acessos", _boom)
    texto = client.get("/admin").text
    assert "Não foi possível carregar esta seção agora" in texto
    monkeypatch.setattr(cs, "estatisticas_pos_venda", _boom)
    texto = client.get("/admin").text
    # Duas seções quebradas, dois marcadores — e o painel abre.
    assert texto.count(
        "Não foi possível carregar esta seção agora") >= 2
    assert "Centro de comando" in texto


# --- L-A / S5: logout só POST com CSRF ----------------------------------

def test_s5_logout_so_post_com_csrf(monkeypatch):
    client = _client_logado(monkeypatch)
    # GET não desloga mais (405) — e a sessão segue viva.
    resp = client.get("/admin/sair", follow_redirects=False)
    assert resp.status_code == 405
    assert "Centro de comando" in client.get("/admin").text
    # POST sem CSRF: 403 e a sessão NÃO é encerrada.
    resp = client.post("/admin/sair", data={}, follow_redirects=False)
    assert resp.status_code == 403
    assert "Centro de comando" in client.get("/admin").text
    # POST com CSRF: sai de verdade.
    csrf = _csrf(client)
    resp = client.post("/admin/sair", data={"csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    texto = client.get("/admin").text
    assert "Centro de comando" not in texto
    assert "E-mail" in texto  # tela de login


# --- L-A / U6: busca sem acento, com feedback na aba certa ---------------

def test_u6_busca_insensivel_a_acento_e_com_feedback(monkeypatch):
    fs.salvar_plano_gerado(
        {"nome": "Raul Romão Teste", "email": "raul@teste.com",
         "distancia": "21 km"}, {"semanas_totais": 12, "semanas": []},
        "funil-busca", "teste")
    fs.salvar_lead("Raul Romão Teste", "raul@teste.com", "", "quiz",
                   {}, {}, True, "autorizo", "funil-busca")
    client = _client_logado(monkeypatch)
    # Sem acento na busca, com acento no dado: encontra.
    resp = client.get("/admin", params={"q": "Raul Romao"})
    assert "Raul Romão Teste" in resp.text
    # A faixa quantifica por área (e aparece na página da busca).
    assert "1 planilha(s), 1 lead(s) e 0 venda(s)/desfecho(s)" \
        in resp.text
    assert "Limpar busca" in resp.text
    # Com acento na busca: o mesmo resultado.
    resp = client.get("/admin", params={"q": "Raul Romão"})
    assert "Raul Romão Teste" in resp.text
    # Sem resultado: frase PRÓPRIA, distinta de "banco vazio".
    resp = client.get("/admin", params={"q": "zzz-nada"})
    assert "Nada encontrado para “zzz-nada”." in resp.text
    assert "0 planilha(s), 0 lead(s) e 0 venda(s)/desfecho(s)" \
        in resp.text


# --- L-A / U7: trilha de ações no menu -----------------------------------

def test_u7_trilha_de_acoes_tem_lugar_no_menu(monkeypatch):
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    assert "data-aba='acessos'" in texto
    assert "Acessos e ações" in texto


# --- L-B / K2: flags declaradas no render.yaml, sem valor -----------------

def test_lb_render_yaml_declara_flags_sem_valor():
    texto = Path(main.__file__).with_name(
        "render.yaml").read_text(encoding="utf-8")
    blocos = {}
    for parte in texto.split("- key:")[1:]:
        blocos[parte.split("\n", 1)[0].strip()] = parte
    for chave in ("POS_VENDA_ATIVO", "LEAD_AMOSTRA_EMAIL_ATIVO"):
        assert chave in blocos, chave
        assert "sync: false" in blocos[chave]
        # O valor NUNCA entra no arquivo versionado.
        assert "value:" not in blocos[chave]


# --- L-C / V1: funil por funis distintos, com teto ------------------------

def test_lc_resumo_separa_funis_distintos_de_eventos_brutos():
    for _ in range(3):
        fs.registrar_evento("funil-a", "amostra_gerada", "gerador",
                            {}, {})
    fs.registrar_evento("funil-a", "quiz_iniciado", "quiz", {}, {})
    fs.registrar_evento("funil-b", "quiz_iniciado", "quiz", {}, {})
    fs.registrar_evento("funil-b", "amostra_gerada", "gerador", {}, {})
    # Funil fora da ordem linear: amostra sem quiz no mesmo funil.
    fs.registrar_evento("funil-c", "amostra_gerada", "gerador", {}, {})
    resumo = fs.admin_resumo()
    assert resumo["eventos_por_tipo"]["amostra_gerada"] == 5
    assert resumo["eventos_por_tipo"]["quiz_iniciado"] == 2
    assert resumo["funis_por_tipo"]["amostra_gerada"] == 3
    assert resumo["funis_por_tipo"]["quiz_iniciado"] == 2


def test_lc_grafico_funil_teto_e_eventos_rotulados():
    html = main._grafico_funil([
        ("Quiz iniciado", 2, 2),
        ("Amostra gerada", 3, 5),
        ("Contato deixado", 1, 1),
    ])
    # O número da etapa é o de funis distintos…
    assert "<strong>3</strong>" in html
    # …a conversão tem teto de 100% DITO (3/2 = 150% sem teto)…
    assert "100% da etapa anterior (teto" in html
    assert "· 150% da etapa anterior" not in html
    # …e os eventos brutos aparecem rotulados como eventos.
    assert "5 eventos no total" in html
    # Etapa sem divergência: conversão simples, sem ruído extra.
    html2 = main._grafico_funil([("A", 4, 4), ("B", 2, 2)])
    assert "50% da etapa anterior" in html2
    assert "eventos no total" not in html2


def test_lc_painel_funil_honesto_e_card_whatsapp(monkeypatch):
    for _ in range(3):
        fs.registrar_evento("funil-a", "amostra_gerada", "gerador",
                            {}, {})
    fs.registrar_evento("funil-a", "quiz_iniciado", "quiz", {}, {})
    # Publicação sobre a base com o I-3: o gráfico ganhou a etapa
    # "Quiz concluído" entre o quiz e a amostra — o funil-a conclui
    # o quiz (1 funil distinto) para a etapa existir no cenário.
    fs.registrar_evento("funil-a", "quiz_concluido", "quiz", {}, {})
    fs.registrar_evento("funil-a", "whatsapp_clicado", "venda", {}, {})
    # Segundo funil com amostra e SEM quiz: funis distintos da
    # amostra (2) superam os da etapa anterior (1) — a conversão
    # crua seria 200%, e a exibição aplica o teto dizendo por quê.
    fs.registrar_evento("funil-b", "amostra_gerada", "gerador", {}, {})
    client = _client_logado(monkeypatch)
    texto = client.get("/admin").text
    # O impossível de antes (281 × 48 = 585,4%) não se repete.
    assert "100% da etapa anterior (teto" in texto
    assert "· 200% da etapa anterior" not in texto
    # Os brutos seguem visíveis, rotulados como eventos.
    assert "4 eventos no total" in texto
    # C4 do L-C: o clique no WhatsApp ganhou cartão.
    assert "Clique no WhatsApp" in texto
    # A tabela por idioma fala a mesma língua (funis distintos).
    assert "Funil por idioma (funis distintos, total)" in texto


# --- L-C: CSV de leads com UTMs e consentimento ---------------------------

def test_lc_csv_leads_com_utms_e_consentimento(monkeypatch):
    fs.salvar_lead(
        "Lead UTM", "utm@teste.com", "629888", "quiz", {},
        {"utm_source": "instagram", "utm_medium": "social",
         "utm_campaign": "lancamento-jan", "utm_content": "reel-1"},
        True, "Autorizo o contato", "funil-utm")
    client = _client_logado(monkeypatch)
    r = client.get("/admin/exportar/leads.csv")
    assert r.status_code == 200
    linhas = r.text.lstrip("﻿").splitlines()
    cabecalho = linhas[0]
    for coluna in ("consentimento", "consentimento_em", "utm_source",
                   "utm_medium", "utm_campaign", "utm_content",
                   "utm_term", "consentimento_texto"):
        assert coluna in cabecalho, coluna
    corpo = "\n".join(linhas[1:])
    assert "utm@teste.com" in corpo
    assert "instagram" in corpo and "lancamento-jan" in corpo
    assert "reel-1" in corpo
    assert "Autorizo o contato" in corpo
