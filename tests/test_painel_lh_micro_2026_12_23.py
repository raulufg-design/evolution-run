"""Micro-lote L-H (23/12/2026) — residuais de data crua em TELA.

A prévia do L-H nomeou três pontos de tela fora do desenho das
tabelas que ainda exibiam o carimbo cru do banco; o Raul aprovou
o micro-lote junto com o L-H completo ("Publicar o L-H completo +
micro-lote"). Os três pontos passam pelo mesmo _fmt_quando:

1. "Gerada em" da TELA do detalhe da planilha (o "Gerada em" do
   PDF de recuperação é documento, não tela — fora deste lote);
2. "Registro do painel atualizado em …" da seção Anúncios;
3. Coluna "Próxima tentativa" da tabela de Vendas pendentes.

Fora, declarados: CSVs de exportação (formato de dados), o rótulo
"D-B4-1" em Links e o "Gerada em" do PDF de recuperação.
"""
import codigos_store as cs
import fundacao_store as fs
import main
from fastapi.testclient import TestClient

SENHA = "senha-teste-painel-lh-micro"


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA)
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": SENHA})
    assert resp.status_code == 200
    return client


def _atualizar(sql, params):
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(sql, params)


# --- 1. "Gerada em" da tela do detalhe da planilha --------------------

def test_micro_detalhe_plano_gerada_em_em_brasilia(monkeypatch):
    plano_id = fs.salvar_plano_gerado(
        {"nome": "Plano Micro LH", "distancia": "10km",
         "tempo_atual": "55:00", "tempo_alvo": "50:00",
         "experiencia": "intermediario", "data_prova": "2027-03-07"},
        {"zonas": {"Z2": "6:30-6:50"}, "semanas_totais": 1,
         "semanas": [{"semana": 1, "fase": "Base", "volume": 20,
                      "treinos": [["Segunda", "Rodagem leve 5 km"]]}]},
        "funil-micro-lh", "teste")
    _atualizar(
        f"UPDATE planos_gerados SET criado_em = {cs._ph()}"
        f" WHERE id = {cs._ph()}",
        ("2026-12-19 08:15:00.123456+00:00", plano_id))
    html = _client_logado(monkeypatch).get(
        f"/admin/plano/{plano_id}").text
    assert "Gerada em:</strong> 19/12/2026 05:15" in html
    assert "08:15:00.123456" not in html
    assert "2026-12-19 08:15" not in html


# --- 2. "atualizado em" da seção Anúncios -----------------------------

def test_micro_anuncios_atualizado_em_em_brasilia(monkeypatch):
    fs.salvar_anuncios({"cliques": "10"})
    _atualizar(
        f"UPDATE anuncios_admin SET atualizado_em = {cs._ph()}",
        ("2026-12-18 23:59:00.654321+00:00",))
    html = _client_logado(monkeypatch).get("/admin").text
    assert "atualizado em 18/12/2026 20:59" in html
    assert "23:59:00.654321" not in html
    assert "2026-12-18 23:59" not in html


# --- 3. "Próxima tentativa" de Vendas pendentes ------------------------

def test_micro_pendentes_proxima_tentativa_em_brasilia(monkeypatch):
    cs.inserir_codigos(["EVO-TEST-MICRO-LH-1"])
    cs.reservar_codigo("micro@teste.com", "Micro LH", "Planilha",
                       "tx-micro-lh-1")
    _atualizar(
        f"UPDATE vendas SET email_proxima_tentativa = {cs._ph()}"
        f" WHERE transacao = {cs._ph()}",
        ("2026-12-20 05:45:00.999999+00:00", "tx-micro-lh-1"))
    html = _client_logado(monkeypatch).get("/admin").text
    assert "20/12/2026 02:45" in html
    assert "05:45:00.999999" not in html
    assert "2026-12-20 05:45" not in html


def test_micro_pendentes_sem_proxima_tentativa_segue_agora(monkeypatch):
    # Sem carimbo gravado, a coluna continua dizendo "agora" —
    # o fallback de exibição não muda com o micro-lote.
    cs.inserir_codigos(["EVO-TEST-MICRO-LH-2"])
    cs.reservar_codigo("micro2@teste.com", "Micro LH 2", "Planilha",
                       "tx-micro-lh-2")
    html = _client_logado(monkeypatch).get("/admin").text
    assert "Próxima tentativa" in html
    assert "agora" in html
