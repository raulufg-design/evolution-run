"""Lote L-H "Números que se explicam" (prévia 23/12/2026).

Desenho: auditoria do painel de 21/12/2026 (V7, V2b, V11b, V12 e a
carona V14) + Avaliação Completa de 22/12/2026 (P-5, P-7, P-11,
P-12, P-13 — todos vivos em 439c75b). Só exibição e texto; nenhum
comportamento muda. Cada teste nasce do defeito nomeado: no código
anterior a esta prévia, eles falham (vermelho comprovado).
"""
import codigos_store as cs
import fundacao_store as fs
import main
from fastapi.testclient import TestClient

SENHA = "senha-teste-painel-lh"


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": SENHA})
    assert resp.status_code == 200
    return client


# --- V11b: horários das tabelas em Brasília, sem microssegundos ------

def test_v11b_fmt_quando_converte_utc_para_brasilia_sem_micros():
    # 01:30 UTC de 23/12 = 22:30 de Brasília de 22/12.
    assert main._fmt_quando(
        "2026-12-23 01:30:00.123456+00:00") == "22/12/2026 22:30"
    assert main._fmt_quando(
        "2026-12-23T14:05:09Z") == "23/12/2026 11:05"


def test_v11b_fmt_quando_sem_fuso_e_tratado_como_utc():
    # Mesmo critério de fundacao_store._no_mes e de admin_series.
    assert main._fmt_quando("2026-12-23 01:30:00") == "22/12/2026 22:30"


def test_v11b_fmt_quando_aceita_datetime_e_nunca_quebra_a_tela():
    from datetime import datetime, timezone
    instante = datetime(2026, 12, 23, 1, 30, tzinfo=timezone.utc)
    assert main._fmt_quando(instante) == "22/12/2026 22:30"
    assert main._fmt_quando(None) == ""
    assert main._fmt_quando("") == ""
    assert main._fmt_quando("não é data") == "não é data"


def test_v11b_painel_nao_mostra_carimbo_cru(monkeypatch):
    fs.admin_resumo()  # garante o schema no banco de teste
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            ph = cs._ph()
            cur.execute(
                "INSERT INTO leads (criado_em, funil_id, nome, email,"
                f" whatsapp, origem) VALUES ({ph}, {ph}, {ph}, {ph},"
                f" {ph}, {ph})",
                ("2026-12-23 01:30:00.123456+00:00", "funil-lh",
                 "Lead LH", "lh@teste.com", "629999", "quiz"))
    html = _client_logado(monkeypatch).get("/admin").text
    assert "22/12/2026 22:30" in html
    assert "01:30:00.123456" not in html
    assert "2026-12-23 01:30" not in html


# --- V7: projeção de códigos em anos acima de ~52 semanas -------------

def test_v7_duracao_estoque_abaixo_do_teto_segue_em_semanas():
    assert main._fmt_duracao_estoque(None) is None
    assert main._fmt_duracao_estoque(45.3) == "45.3 semanas"
    assert main._fmt_duracao_estoque(52) == "52 semanas"


def test_v7_duracao_estoque_absurda_vira_anos():
    assert main._fmt_duracao_estoque(1996.0) == "38 anos"
    assert main._fmt_duracao_estoque(53) == "1 ano"
    assert main._fmt_duracao_estoque(100) == "1,9 anos"


def test_v7_painel_mostra_anos_no_cartao_e_no_aviso(monkeypatch):
    reais = cs.estatisticas_codigos()
    falsas = dict(reais, disponiveis=998, ritmo_semana=0.5,
                  semanas_restantes=1996.0, alerta=False)
    monkeypatch.setattr(cs, "estatisticas_codigos", lambda: falsas)
    html = _client_logado(monkeypatch).get("/admin").text
    assert "~38 anos" in html                 # cartão de Metas
    assert "(cerca de 38 anos)" in html       # aviso de Códigos
    assert "1996 semanas" not in html
    assert "~1996" not in html


# --- V12: jargão de bastidor fora das telas ----------------------------

def test_v12_painel_sem_bloco_nos_textos_de_tela(monkeypatch):
    html = _client_logado(monkeypatch).get("/admin").text
    assert "Bloco 4" not in html
    assert "Bloco 3" not in html
    # A informação fica — com data e descrição do negócio.
    assert "desde 21/12/2026" in html
    assert "medição que roda desde" in html


# --- V2b: o corte da tabela de afiliados se explica -------------------

def test_v2b_tabela_de_afiliados_rotula_o_corte(monkeypatch):
    html = _client_logado(monkeypatch).get("/admin").text
    assert "Só vendas com afiliado atribuído" in html


# --- P-7: projeção de vendas rotula a soma BR + EN --------------------

def test_p7_projecao_de_vendas_diz_br_mais_en(monkeypatch):
    html = _client_logado(monkeypatch).get("/admin").text
    assert "Vendas projetadas (BR + EN, em unidades)" in html


# --- V14: seletor de administrador decorativo fora da tela ------------

def test_v14_sem_seletor_decorativo(monkeypatch):
    html = _client_logado(monkeypatch).get("/admin").text
    assert "Selecionar administrador" not in html
    assert "Raul Romão" in html  # o nome segue visível, como texto
