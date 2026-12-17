"""P0 da análise profunda 12/12: coerência e segurança."""
import main


def test_amostra_nao_vaza_bloqueado():
    r = main.RespostasQuizCurto(objetivo="21 km", nivel="intermediario",
                                rotina="moderada", dor="nenhuma", idade_faixa="30_39")
    dados = main.gerar_amostra(r)
    for tr in dados["semana"]["treinos"]:
        if not tr["visivel"]:
            assert set(tr) == {"dia", "visivel"}


def test_email_marca_raul_romao():
    texto = main._corpo_email_texto("Ana", "EVO-XXXX", "")
    html = main._corpo_email_html("Ana", "EVO-XXXX", "")
    for corpo in (texto, html):
        assert "Evolution Run" not in corpo
        assert "Raul Romão Assessoria Esportiva" in corpo
        assert "GERAR MINHA PLANILHA (PDF)" not in corpo
        assert "4 etapas" in corpo


def test_erro_geracao_nao_vaza_interno(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("segredo interno xyz")
    monkeypatch.setattr(main, "_montar_dados_plano", boom)
    monkeypatch.setattr(main, "validar_codigo_acesso", lambda c, n: c)
    ficha = main.FichaAluno(
        codigo_acesso="EVO-TESTE", nome="Ana Teste", distancia="10 km",
        data_prova="2027-03-01", tempo_atual="50:00", tempo_alvo="45:00",
        volume_semanal=30, experiencia="Intermediário",
        dias_treino=["Terça", "Quinta", "Sábado"], dia_longo="Sábado", idade=35)
    try:
        main.gerar_planilha_pdf(ficha)
        assert False
    except Exception as e:
        assert getattr(e, "status_code", None) == 500
        assert "segredo interno" not in str(e.detail)
        assert "NÃO foi gasto" in e.detail
