"""Prévia brechas alta (16/12): B1 idade, B2 outbox/ebook, B3 FIT/ICS."""
import os, struct, sys
from datetime import date, datetime, timezone
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main, entrega_email
from exportacao_ciclo import Treino, Passo, gerar_fit_garmin, gerar_ics, folha_coros, _fit_crc

def ficha(idade):
    return dict(codigo_acesso="TESTE", nome="Atleta Teste", distancia="42 km",
        tempo_atual="4:40:00", tempo_alvo="4:20:00", experiencia="Iniciante",
        volume_semanal=45, data_prova="2027-04-04",
        dias_treino=["Segunda","Quarta","Sexta","Sábado","Domingo"],
        dia_longo="Domingo", idade=idade)

@pytest.mark.parametrize("idade", [10, 17])
def test_b1_menor_bloqueia(idade):
    with pytest.raises(Exception) as e:
        main.FichaAluno(**ficha(idade))
    assert "18 anos" in str(e.value)

def test_b1_18_passa_e_adulto_intacto():
    assert main.FichaAluno(**ficha(18)).idade == 18
    assert main.FichaAluno(**ficha(38)).idade == 38
    assert main.FichaAluno(**{**ficha(38), "idade": None}).idade is None

def test_b1_quiz_menor_bloqueia():
    with pytest.raises(Exception) as e:
        main.RespostasQuizCurto(objetivo="21 km", nivel="iniciante",
            rotina="moderada", dor="nenhuma", idade_faixa="menor_18")
    assert "18 anos" in str(e.value)
    ok = main.RespostasQuizCurto(objetivo="21 km", nivel="iniciante",
        rotina="moderada", dor="nenhuma", idade_faixa="18_29")
    assert ok.idade_faixa == "18_29"

def test_b2_outbox_idempotente_retry_deadletter(tmp_path):
    db = str(tmp_path / "out.db")
    assert entrega_email.enqueue(db, "venda:1", "a@b.com", "s", "corpo", agora=0)
    assert not entrega_email.enqueue(db, "venda:1", "a@b.com", "s", "corpo", agora=0)
    alertas = []
    agora = 0
    for i in range(entrega_email.MAX_TENTATIVAS):
        st = entrega_email.drenar(db, lambda *a: False,
            alerta=lambda *a: alertas.append(a), agora=agora)
        agora += 7200
    assert st["mortos"] == 1 and len(alertas) == 1
    assert entrega_email.pendentes(db)[0]["estado"] == "morto"

def test_b2_outbox_envia_e_nao_reenvia(tmp_path):
    db = str(tmp_path / "out.db")
    entrega_email.enqueue(db, "venda:2", "a@b.com", "s", "c", agora=0)
    enviados = []
    st = entrega_email.drenar(db, lambda d, s, c: enviados.append(d) or True, agora=0)
    assert st["enviados"] == 1
    st = entrega_email.drenar(db, lambda *a: True, agora=10)
    assert st["enviados"] == 0 and len(enviados) == 1

def test_b2_ebook_url_verificacao_e_fallback(monkeypatch):
    assert entrega_email.verificar_ebook_url("")[0] is False
    assert entrega_email.verificar_ebook_url("http://x")[0] is False
    assert entrega_email.verificar_ebook_url("https://x", buscar=lambda u: 200)[0]
    assert entrega_email.verificar_ebook_url("https://x", buscar=lambda u: 404)[0] is False
    corpo = main._corpo_email_texto("Ana", "CODIGO-TESTE", "")
    assert "bônus está garantido" in corpo  # nunca some em silêncio
    corpo2 = main._corpo_email_texto("Ana", "CODIGO-TESTE", "https://exemplo/ebook")
    assert "https://exemplo/ebook" in corpo2

def test_b2_token_ebook_expira(monkeypatch):
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-teste")
    tok = entrega_email.token_ebook(dias=30, agora=1_000_000)
    assert entrega_email.token_ebook_valido(tok, agora=1_000_100)
    assert not entrega_email.token_ebook_valido(tok, agora=1_000_000 + 31 * 86400)
    assert not entrega_email.token_ebook_valido(tok + "x", agora=1_000_100)

def _treino():
    return Treino(data=date(2027, 1, 10), titulo="Longo 24 km", duracao_min=150,
        passos=[Passo("Aquecimento", ("tempo", 600), "aquecimento", (390, 420)),
                Passo("Principal", ("distancia", 22000), "ativo", (360, 390)),
                Passo("Desaquecimento", ("tempo", 600), "desaquecimento", (400, 440))])

def test_b3_fit_oraculo_local():
    dados = gerar_fit_garmin(_treino(), agora=datetime(2026, 12, 16, tzinfo=timezone.utc))
    assert dados[8:12] == b".FIT"
    tamanho_corpo = struct.unpack("<I", dados[4:8])[0]
    corpo = dados[14:14 + tamanho_corpo]
    assert len(dados) == 14 + tamanho_corpo + 2
    assert struct.unpack("<H", dados[12:14])[0] == _fit_crc(dados[:12])
    assert struct.unpack("<H", dados[-2:])[0] == _fit_crc(corpo)
    assert b"Longo 24 km" in corpo  # nome do workout presente

def test_b3_ics_e_coros_oraculo():
    ics = gerar_ics([_treino()]).decode("utf-8")
    assert "BEGIN:VCALENDAR" in ics and "SUMMARY:Longo 24 km" in ics
    assert all(len(l.encode()) <= 75 for l in ics.split("\r\n"))
    folha = folha_coros(_treino())
    assert "Biblioteca de Treinos" in folha and "22000 m" in folha
