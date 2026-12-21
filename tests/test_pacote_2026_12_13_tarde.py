"""Pacote 13/12 (tarde): sem LAMOVH/mestrado, A7, A8, A10/A11, P0.

- Nenhuma menção pública a LAMOVH/mestrado/laboratório (Raul ainda
  não entrou no mestrado); EF/UFG, CREF e 2:56:12 permanecem.
- A7: comparativo enxuto + mini-calculadora dentro da /venda.
- A8: amostra com cache (respostas iguais, funil próprio por visita).
- A10/A11: e-mail híbrido pós-geração (PDF anexo + .ics + link de
  re-download assinado) e assuntos exatos.
- P0: moderado sem tiros não fala "entre cada tiro"; 0 km é
  Descanso; todo bloco de corrida traz Pace e Velocidade.
"""

import re
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import codigos_store as cs
import main

RAIZ = Path(__file__).resolve().parent.parent
P_Z2 = "05:35 a 06:11/km · 9,7–10,7 km/h"
P_Z5 = "04:48 a 05:00/km · 12,0–12,5 km/h"
P_Z6 = "04:09 a 04:19/km · 13,9–14,5 km/h"


# --- 1) Sem LAMOVH/mestrado/laboratório -------------------------------

def test_sem_mencao_lamovh_mestrado_laboratorio():
    for nome in ("venda.html", "index.html", "calculadora.html",
                 "comparativo.html", "main.py"):
        texto = (RAIZ / nome).read_text(encoding="utf-8").lower()
        for proibido in ("lamovh", "mestrado", "laboratório",
                         "laboratorio"):
            assert proibido not in texto, (nome, proibido)
    venda = (RAIZ / "venda.html").read_text(encoding="utf-8")
    assert "Educação Física (UFG)" in venda
    assert "CREF 12582-G/GO" in venda
    assert "2:56:12" in venda


# --- 2) A7: comparativo + mini-calculadora na /venda ------------------

def test_venda_tem_mini_calculadora_e_comparativo_enxuto():
    venda = (RAIZ / "venda.html").read_text(encoding="utf-8")
    assert 'id="mini-calculadora"' in venda
    assert 'id="mc-pace"' in venda and 'id="mc-vel"' in venda
    assert "preencherMiniCalculadora" in venda
    assert 'id="comparativo-enxuto"' in venda
    assert "não readapta sozinha" in venda
    # Ordem (rodada gráfica 16/12): amostra (quiz) -> comparativo -> preço
    # -> mini-calculadora no fim, sem desvio antes da decisão.
    assert venda.index('id="quiz-embutido"') \
        < venda.index('id="comparativo-enxuto"') \
        < venda.index("Um pagamento. Sem mensalidade.") \
        < venda.index('id="mini-calculadora"')
    # Páginas próprias continuam linkadas.
    assert 'href="/calculadora"' in venda
    assert 'href="/comparativo"' in venda


# --- 5) P0 -------------------------------------------------------------

def test_p0_moderado_sem_tiros_fala_entre_os_blocos():
    linhas = main._blocos_enxutos(
        "3km Aq (05:35 a 06:11/km · 9,7–10,7 km/h) + "
        "Tempo Aeróbico: 2km moderados em Z3 "
        "(05:09 a 05:28/km · 11,0–11,7 km/h) c/ 2'45\" rec + "
        "1km Desaq (06:11 a 06:41/km · 9,0–9,7 km/h)",
        "6km", P_Z2, p_z6=P_Z6, p_z5=P_Z5)
    texto = "\n".join(linhas)
    assert "entre cada tiro" not in texto
    assert "2x1 km moderado" in texto
    assert "entre os blocos" in texto


def test_p0_zero_km_e_descanso():
    assert main._blocos_enxutos(
        "Descanso — polimento: menos dias para chegar inteiro",
        "0km", P_Z2) == [
        "Descanso — polimento: menos dias para chegar inteiro"]
    assert main._blocos_enxutos(
        "Descanso — véspera da prova", "0km", P_Z2) == [
        "Descanso — véspera da prova"]


def test_p0_todo_bloco_com_pace_e_velocidade():
    casos = [
        # subida por esforço: referência rotulada
        "3km Aq (05:35 a 06:11/km · 9,7–10,7 km/h) + "
        "Rampa de Força: 10x 100m subida firme (esforço forte) "
        "c/ descida leve + 1km Desaq (06:11 a 06:41/km · 9,0–9,7 km/h)",
        # bloco combinado com duas faixas
        "2km Aq (05:35 a 06:11/km · 9,7–10,7 km/h) + "
        "Blocos de Ritmo: 3x (1km Z4 [05:16 a 05:28/km · 11,0–11,4 km/h] "
        "+ 400m Z5 [04:48 a 05:00/km · 12,0–12,5 km/h]) c/ 2' rec + "
        "1km Desaq (06:11 a 06:41/km · 9,0–9,7 km/h)",
        # strides sem descanso duplicado
        "2km Aq (05:35 a 06:11/km · 9,7–10,7 km/h) + "
        "Strides de Coordenação: 9x 100m progressivos até Z4 "
        "(05:16 a 05:28/km · 11,0–11,4 km/h) c/ 1'15\" rec + "
        "1km Desaq (06:11 a 06:41/km · 9,0–9,7 km/h)",
    ]
    for estrutura in casos:
        linhas = main._blocos_enxutos(
            estrutura, "6km", P_Z2, p_z6=P_Z6, p_z5=P_Z5)
        texto = "\n".join(linhas)
        assert texto.count("com descanso de") <= 2, texto
        for i, linha in enumerate(linhas):
            if linha.endswith(":") or linha.startswith("    "):
                continue
            seguinte = linhas[i + 1] if i + 1 < len(linhas) else ""
            assert "Pace" in seguinte and "Velocidade" in seguinte, \
                (linha, seguinte, texto)


def test_p0_varredura_sem_entre_cada_tiro_sem_repeticoes():
    ficha = SimpleNamespace(
        distancia="21 km", experiencia="Intermediário",
        volume_semanal=30,
        dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
        dia_longo="Domingo", tempo_atual="1:50:00",
        tempo_alvo="1:42:00",
        data_prova=(date.today() + timedelta(weeks=16)).isoformat(),
        dor_atual=False, idade=35, anos_corrida="2a_5a",
        fortalecimento="1x", lesao_12m=None,
        maior_distancia="15_21km", regularidade="quase_todas",
        metodologia_escolhida=None, nome="Teste")
    plano = main._montar_dados_plano(ficha, "TESTE-P0")
    zonas = plano["zonas"]
    for sem in plano["dados_pdf"]:
        for tr in sem["treinos"]:
            linhas = main._blocos_enxutos(
                tr["Estrutura"], tr["Treino"], zonas["Z2"],
                p_z6=zonas["Z6"], fase=sem["fase"], p_z5=zonas["Z5"])
            for linha in linhas:
                if "entre cada tiro" in linha:
                    assert re.search(r"\d+x", linha), linha
                assert not re.search(r"\b0 km\b", linha), linha


# --- 3) A8: cache da amostra ------------------------------------------

def test_a8_amostra_cache_mesma_semana_funil_proprio():
    main._CACHE_AMOSTRA.clear()
    cliente = TestClient(main.app)
    payload = {"objetivo": "21 km", "nivel": "intermediario",
               "rotina": "moderada",
               "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
               "dor": "nenhuma", "idade_faixa": "30_39", "tempo_distancia": "10 km",
               "tempo_recente": "50:00", "funil_id": "funil-a8-um-123"}
    r1 = cliente.post("/amostra", json=payload)
    assert r1.status_code == 200
    payload2 = dict(payload, funil_id="funil-a8-dois-456")
    inicio = time.perf_counter()
    r2 = cliente.post("/amostra", json=payload2)
    duracao = time.perf_counter() - inicio
    assert r2.status_code == 200
    d1, d2 = r1.json(), r2.json()
    assert d1["semana"] == d2["semana"]
    assert d2["funil_id"] == "funil-a8-dois-456"
    assert "funil-a8-dois-456" in d2["checkout_url"]
    assert duracao < 1.5
    # Moderado da amostra já sem "entre cada tiro".
    texto = str(d2["semana"])
    assert "moderado com descanso" not in texto or \
        "entre os blocos" in texto


# --- 4) A10/A11 --------------------------------------------------------

class _SMTPFalso:
    enviados = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, u, s):
        pass

    def send_message(self, mensagem):
        _SMTPFalso.enviados.append(mensagem)


@pytest.fixture()
def smtp_falso(monkeypatch):
    _SMTPFalso.enviados = []
    monkeypatch.setattr("smtplib.SMTP", _SMTPFalso)
    monkeypatch.setenv("EMAIL_REMETENTE", "loja@teste.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "senha-app-teste-16")
    # Bloco 4 (A-SEG1 v3): o link de re-download do e-mail híbrido
    # só nasce com o segredo próprio REDOWNLOAD_SECRET — o fallback
    # para ADMIN_TOKEN/GMAIL_APP_PASSWORD foi removido de
    # propósito. A fixture declara o segredo, como a produção fará
    # pelo checklist de publicação do bloco.
    monkeypatch.setenv("REDOWNLOAD_SECRET", "segredo-redownload-teste")
    return _SMTPFalso


def test_a11_assuntos_exatos():
    assert main._assunto_codigo("Maria Silva") == \
        "Seu código chegou — gere sua planilha, Maria"
    assert main._assunto_pdf("21 km", date(2027, 3, 7)) == \
        "Sua planilha está pronta (PDF anexo) — 21 km até 07/03/2027"
    assert main._assunto_pdf("21 km", date(2027, 3, 7),
                             atualizada=True).endswith(
                                 "(versão atualizada)")


def test_a10_email_pdf_anexo_ics_e_link(smtp_falso):
    ok = main.enviar_pdf_por_email(
        "compradora@teste.com", "Maria Silva", "21 km",
        date(2027, 3, 7), b"%PDF-falso",
        ics_bytes=b"BEGIN:VCALENDAR\r\nEND:VCALENDAR",
        link_redownload="https://raulromao.com.br/re-download/1.2.abc")
    assert ok is True
    mensagem = _SMTPFalso.enviados[0]
    assert mensagem["Subject"] == \
        "Sua planilha está pronta (PDF anexo) — 21 km até 07/03/2027"
    assert mensagem["From"] == "Raul Romão — Corrida <loja@teste.com>"
    anexos = {p.get_filename(): p.get_content_type()
              for p in mensagem.iter_attachments()}
    assert any(nome.endswith(".pdf") for nome in anexos)
    assert any(nome.endswith(".ics") for nome in anexos)
    corpo = mensagem.get_body(preferencelist=("plain",)).get_content()
    assert "re-download" in corpo and "30 dias" in corpo
    assert "uso único" in corpo


def test_a10_token_redownload_assinado_e_expira(monkeypatch):
    monkeypatch.setenv("REDOWNLOAD_SECRET", "segredo-teste")
    token = main._token_redownload(42)
    assert main._plano_id_do_token(token) == 42
    assert main._plano_id_do_token(token + "x") is None
    assert main._plano_id_do_token("42.1." + "0" * 32) is None
    cliente = TestClient(main.app)
    assert cliente.get("/re-download/invalido").status_code == 404


def test_a10_geracao_dispara_email_para_comprador(smtp_falso):
    cs.inserir_codigos(["EVO-TEST-HIBRIDO-1"])
    cs.reservar_codigo("compradora@teste.com", "Maria Silva",
                       "Planilha", "tx-hibrido-1")
    # reservar_codigo reserva um código disponível qualquer; usa o
    # código efetivamente reservado na venda.
    venda = cs.buscar_venda_por_transacao("tx-hibrido-1")
    codigo = venda["codigo"]
    cliente = TestClient(main.app)
    payload = {
        "codigo_acesso": codigo, "nome": "Maria Silva",
        "distancia": "10 km", "tempo_atual": "50:00",
        "tempo_alvo": "46:00", "experiencia": "Intermediário",
        "volume_semanal": 25,
        "data_prova": (date.today() + timedelta(weeks=12)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
    }
    resp = cliente.post("/gerar_planilha", json=payload)
    assert resp.status_code == 200
    assert resp.headers["content-disposition"].startswith(
        'attachment; filename="Planilha_RaulRomao_')
    # Envio em thread: espera curta pelo e-mail híbrido.
    for _ in range(50):
        if _SMTPFalso.enviados:
            break
        time.sleep(0.1)
    assert _SMTPFalso.enviados, "e-mail híbrido não saiu"
    mensagem = _SMTPFalso.enviados[-1]
    assert mensagem["To"] == "compradora@teste.com"
    assert mensagem["Subject"].startswith(
        "Sua planilha está pronta (PDF anexo) — 10 km até ")
    nomes = [p.get_filename() for p in mensagem.iter_attachments()]
    assert any(n.endswith(".pdf") for n in nomes)
    assert any(n.endswith(".ics") for n in nomes)
    corpo = mensagem.get_body(preferencelist=("plain",)).get_content()
    m = re.search(r"/re-download/([\w.]+)", corpo)
    assert m, corpo
    r = cliente.get(f"/re-download/{m.group(1)}")
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")
