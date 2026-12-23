"""Item 6 do Pacote de Marketing (prévia 23/12/2026) — identidade
tela × e-mail da amostra (escopo corrigido pelo veredito D3).

O envio ao lead que consente já existe desde 19/12 (LEAD-1); o que
este item trava é a IDENTIDADE: o e-mail que o lead recebe tem que
ser a mesma amostra que a tela do quiz exibiu — mesmo payload (a
regeneração no gancho é determinística pós-F-2) e mesmo conteúdo
exibido (os corpos texto/HTML nascem de UMA fonte de blocos que
espelha tudo o que a tela mostra a partir do payload).

Decisão registrada da prévia: SEM PDF anexo — identidade é de
conteúdo, não de formato (a tela é HTML); gerar PDF por lead
custaria o pico de memória conhecido da instância num endpoint
público gratuito e anexo em e-mail frio prejudica entregabilidade.
A trava correspondente está em test_disparo_completo_sem_anexo.
"""
import html as _html
import json

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


P1 = {
    "objetivo": "10 km", "nivel": "intermediario", "rotina": "moderada",
    "dias_treino": ["Segunda", "Quarta", "Sexta", "Sábado"],
    "dor": "nenhuma", "idade_faixa": "30_39", "anos_corrida": "2a_5a",
    "fortalecimento": "1x", "tempo_distancia": "10 km",
    "tempo_recente": "50:00"}

P2 = {
    "objetivo": "42 km", "nivel": "iniciante", "rotina": "leve",
    "dias_treino": ["Terça", "Quinta", "Sábado"],
    "dor": "atual", "idade_faixa": "40_49", "anos_corrida": "comecando",
    "fortalecimento": "nao"}


def _tela(client, respostas, funil):
    r = client.post("/amostra", json=dict(
        respostas, funil_id=funil, utms={}))
    assert r.status_code == 200, r.text
    return r.json()


def _captura_email(client, monkeypatch, respostas, funil, email):
    capturado = {}
    monkeypatch.setattr(
        main, "_enviar_amostra_lead",
        lambda e, n, a: capturado.update(
            email=e, nome=n, amostra=a) or True)
    monkeypatch.setattr(main, "LEAD1_ENVIO_ATIVO", True)
    r = client.post("/leads", json={
        "funil_id": funil, "nome": "Trava Item6", "email": email,
        "whatsapp": "", "origem": "quiz_embutido",
        "respostas": respostas, "utms": {}, "consentimento": True})
    assert r.status_code == 200, r.text
    assert capturado, "o gancho do LEAD-1 não chamou o enviador"
    return capturado


def _roundtrip(d):
    return json.loads(json.dumps(d, ensure_ascii=False, default=str))


def _num_pt(x):
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    return str(x).replace(".", ",")


def _conteudos_da_tela(amostra):
    """Tudo o que a tela exibe a partir do payload (espelho do JS de
    venda.html, montarResultadoQE + linhaTreinoQE)."""
    itens = []
    itens.append(amostra["perfil_titulo"])
    itens.append(amostra["perfil_descricao"])
    pc = amostra.get("perfil_corredor") or {}
    if pc:
        itens.append(pc["perfil_nome"])
        itens.append(pc["metodologia"])
        itens.extend(pc.get("travas") or [])
    itens.extend(amostra.get("avisos") or [])
    painel = amostra.get("painel") or {}
    if painel:
        itens.append(_num_pt(painel["vdot"]))
        itens.append(painel["nivel_corredor"])
        if painel.get("aviso_coerencia"):
            itens.append(painel["aviso_coerencia"])
    rb = amostra.get("ritmo_base") or {}
    if rb.get("origem") == "informado":
        itens.append(rb["tempo"])
        itens.append("Ritmos calculados do seu tempo de")
    if amostra.get("aviso_dor"):
        itens.append("progressão conservadora")
        itens.append("planilha não trata dor")
    sem = amostra["semana"]
    itens.append(sem["fase"])
    itens.append(_num_pt(sem["volume_visivel_km"]))
    r = sem.get("resumo_8020") or {}
    if r:
        itens.append(f"{r['leve_pct']}% leve")
        itens.append(f"{r['qualidade_pct']}% qualidade")
        if (r.get("modulo_forca") or {}).get("texto"):
            itens.append(r["modulo_forca"]["texto"])
        if (r.get("combustivel_longo") or {}).get("texto"):
            itens.append(r["combustivel_longo"]["texto"])
    for t in sem["treinos"]:
        itens.append(t["dia"])
        if t.get("visivel"):
            itens.append(t["treino"])
            itens.extend(t.get("blocos") or [])
    rx = sem.get("raio_x_ciclo") or {}
    if rx:
        itens.append(str(rx["semanas_totais"]))
        itens.append(_num_pt(rx["volume_inicial_km"]))
        itens.append(_num_pt(rx["volume_pico_km"]))
        for f in rx["fases"]:
            itens.append(f["fase"])
            itens.append(
                f"Semanas {f['semana_inicio']}–{f['semana_fim']}")
        cpm = rx.get("construcao_primeira_maratona")
        if cpm:
            itens.append(cpm["aviso"])
    return [i for i in itens if i]


@pytest.mark.parametrize("respostas,rotulo", [(P1, "p1"), (P2, "p2")])
def test_payload_do_gancho_identico_ao_da_tela(client, monkeypatch,
                                               respostas, rotulo):
    """A amostra que o gancho regenera para o e-mail é O MESMO payload
    que a tela recebeu (identidade na fonte, pós-F-2)."""
    funil = f"item6-{rotulo}"
    tela = _tela(client, respostas, funil)
    cap = _captura_email(client, monkeypatch, respostas, funil,
                         f"item6{rotulo}@example.com")
    assert _roundtrip(cap["amostra"]) == _roundtrip(tela)


@pytest.mark.parametrize("respostas,rotulo", [(P1, "p1"), (P2, "p2")])
def test_corpos_contem_tudo_o_que_a_tela_exibe(client, monkeypatch,
                                               respostas, rotulo):
    """Identidade de conteúdo: cada item exibido na tela está no
    corpo de texto E no corpo HTML do e-mail."""
    funil = f"item6-cob-{rotulo}"
    tela = _tela(client, respostas, funil)
    cap = _captura_email(client, monkeypatch, respostas, funil,
                         f"item6cob{rotulo}@example.com")
    texto = main._corpo_email_amostra_lead_texto(
        cap["nome"], cap["amostra"])
    # o HTML é conferido como texto renderizado (sem entidades)
    html_ = _html.unescape(main._corpo_email_amostra_lead_html(
        cap["nome"], cap["amostra"]))
    for item in _conteudos_da_tela(tela):
        assert item in texto, f"fora do texto: {item!r}"
        assert item in html_, f"fora do HTML: {item!r}"


def test_bloqueadas_listadas_sem_revelar_conteudo(client, monkeypatch):
    """A tela lista cada sessão bloqueada (dia + selo); o e-mail
    também — e, como na tela (trava C1), sem nenhum conteúdo dela."""
    funil = "item6-lock"
    tela = _tela(client, P2, funil)
    cap = _captura_email(client, monkeypatch, P2, funil,
                         "item6lock@example.com")
    texto = main._corpo_email_amostra_lead_texto(
        cap["nome"], cap["amostra"])
    html_ = main._corpo_email_amostra_lead_html(
        cap["nome"], cap["amostra"])
    bloqueados = [t for t in tela["semana"]["treinos"]
                  if not t.get("visivel")]
    assert bloqueados, "o perfil precisa ter sessões bloqueadas"
    for t in bloqueados:
        # o servidor nunca serializa conteúdo da bloqueada (C1)
        assert set(t) == {"dia", "visivel"}
    for corpo in (texto, html_):
        assert corpo.count("NO SEU CICLO COMPLETO") == len(bloqueados)
        for t in bloqueados:
            assert t["dia"] in corpo


def test_texto_e_html_nascem_da_mesma_fonte(client):
    """Os dois corpos carregam as mesmas linhas de bloco (a fonte
    única impede o texto e o HTML de divergirem entre si)."""
    amostra = main.gerar_amostra(main.RespostasQuizCurto(**P2), None)
    texto = main._corpo_email_amostra_lead_texto("Trava", amostra)
    html_ = _html.unescape(
        main._corpo_email_amostra_lead_html("Trava", amostra))
    for bloco in main._blocos_email_amostra(amostra):
        for linha in bloco.get("linhas") or []:
            assert linha in texto
            assert linha in html_


class _SMTPFalso:
    mensagens = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, *a):
        pass

    def send_message(self, mensagem):
        _SMTPFalso.mensagens.append(mensagem)


def test_disparo_completo_sem_anexo(client, monkeypatch):
    """Prova de disparo em laboratório: POST /leads com consentimento
    → gancho → mensagem REAL montada (SMTP capturado) → evento
    registrado. E a decisão do item: nenhum anexo (sem PDF)."""
    _SMTPFalso.mensagens = []
    monkeypatch.setattr(main, "LEAD1_ENVIO_ATIVO", True)
    monkeypatch.setattr(main, "_config_email",
                        lambda: ("remetente@example.com", "senha-falsa"))
    monkeypatch.setattr(main.smtplib, "SMTP", _SMTPFalso)
    funil = "item6-fogo"
    tela = _tela(client, P1, funil)
    r = client.post("/leads", json={
        "funil_id": funil, "nome": "Fogo Item6",
        "email": "item6fogo@example.com", "whatsapp": "",
        "origem": "quiz_embutido", "respostas": P1,
        "utms": {}, "consentimento": True})
    assert r.status_code == 200, r.text
    assert len(_SMTPFalso.mensagens) == 1, "exatamente um envio"
    msg = _SMTPFalso.mensagens[0]
    assert msg["To"] == "item6fogo@example.com"
    assert msg["Subject"] == main.LEAD1_ASSUNTO
    assert list(msg.iter_attachments()) == [], "sem anexo (decisão)"
    texto = msg.get_body(("plain",)).get_content()
    for item in _conteudos_da_tela(tela):
        assert item in texto, f"fora da mensagem enviada: {item!r}"
    eventos = [e for e in main.fundacao_store.listar_eventos()
               if e.get("evento") == "lead_amostra_email_enviada"]
    assert eventos, "o evento do envio tem que estar registrado"


def test_blocos_robustos_a_amostra_minima():
    """Amostra mínima (sem semana/painel) não quebra os corpos — o
    e-mail continua válido e com a roupagem do Desafio."""
    amostra = {"perfil_titulo": "Estreante em construção",
               "distancia": "10 km", "semana": {"treinos": []}}
    texto = main._corpo_email_amostra_lead_texto("Ana", amostra)
    html_ = main._corpo_email_amostra_lead_html("Ana", amostra)
    for corpo in (texto, html_):
        assert "Desafio Semana 1" in corpo
        assert "sem grupo" in corpo and "sem acompanhamento" in corpo
