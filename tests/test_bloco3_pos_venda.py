"""Bloco 3 (Pacote v3) — pós-venda E-1 v2 + E-3 + E-2 + D-2 + C-4.

A cadeia de 5 contatos é exercitada em laboratório com compradores
fictícios e relógio simulado (a varredura recebe `agora`): cada
contato dispara na janela certa, uma única vez, no idioma certo —
e NÃO dispara fora da janela, com opt-out ou com venda revogada.
NENHUM e-mail real é enviado: `enviar` é um coletor em memória e a
flag POS_VENDA_ATIVO nasce desligada (provado abaixo).
Usa só códigos de teste (EVO-TEST-*).
"""

import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import cadeia_pos_venda as cadeia
import codigos_store as cs
import fundacao_store
import main

HOJE = date.today()
AGORA = datetime(HOJE.year, HOJE.month, HOJE.day, 12, 0)


def _iso(d):
    return datetime(d.year, d.month, d.day, 10, 0).isoformat()


class LinksFalsos:
    """Links determinísticos para a varredura em laboratório."""

    def redirect(self, codigo, contato, destino):
        return f"https://teste.local/pv/{codigo}/{contato}/{destino}"

    def descadastro(self, codigo):
        return f"https://teste.local/descadastrar/{codigo}"


class Coletor:
    def __init__(self):
        self.enviados = []

    def __call__(self, email, nome, assunto, texto, html):
        self.enviados.append({
            "email": email, "nome": nome, "assunto": assunto,
            "texto": texto, "html": html})
        return True

    def para(self, email):
        return [e for e in self.enviados if e["email"] == email]


@pytest.fixture()
def cliente():
    return TestClient(main.app)


def _comprar(email, nome="Atleta Teste", idioma="pt", codigo=None):
    """Cria a venda (reserva o código) e devolve o código."""
    cs.inserir_codigos([codigo] if codigo else [])
    if codigo:
        ph = cs._ph()
        with cs._banco() as conn:
            with cs._cursor(conn) as cur:
                cur.execute(
                    "INSERT INTO vendas (email, nome, codigo, produto,"
                    f" transacao, criado_em, idioma) VALUES"
                    f" ({ph}, {ph}, {ph}, 'planilha', {ph}, {ph}, {ph})",
                    (email, nome, codigo, f"tx-{codigo}", _iso(HOJE),
                     idioma))
        return codigo
    return cs.reservar_codigo(email, nome, "planilha",
                              f"tx-{email}", idioma=idioma)


def _voltar_compra(codigo, dias):
    """Reescreve a data da compra (relógio simulado)."""
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"UPDATE vendas SET criado_em = {ph} WHERE codigo = {ph}",
                (_iso(HOJE - timedelta(days=dias)), codigo))


def _ficha(codigo, dias_prova, **overrides):
    dados = {
        "codigo_acesso": codigo,
        "nome": "Atleta Teste",
        "distancia": "21 km",
        "tempo_atual": "1:50:00",
        "tempo_alvo": "1:45:00",
        "experiencia": "Intermediário",
        "volume_semanal": 35,
        "data_prova": (HOJE + timedelta(days=dias_prova)).isoformat(),
        "dias_treino": ["Terça", "Quinta", "Sábado", "Domingo"],
        "dia_longo": "Domingo", "idade": 35,
    }
    dados.update(overrides)
    return dados


def _gerar(cliente, codigo, dias_prova, **overrides):
    r = cliente.post("/gerar_planilha",
                     json=_ficha(codigo, dias_prova, **overrides))
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    return r


def _mover_prova(codigo, dias_prova):
    """Reescreve a data da prova no plano GRAVADO (relógio simulado).

    A geração real exige prova a 4+ semanas; a varredura lê só o
    plano salvo — mover a data nele simula a passagem do tempo
    até a semana da prova, o pós-prova e a ponte.
    """
    h = hashlib.sha256(codigo.encode("utf-8")).hexdigest()
    plano = fundacao_store.plano_por_codigo_hash(h)
    assert plano is not None
    ficha = json.loads(plano["ficha_json"])
    ficha["data_prova"] = (HOJE + timedelta(days=dias_prova)).isoformat()
    ph = cs._ph()
    with cs._banco() as conn:
        with cs._cursor(conn) as cur:
            cur.execute(
                f"UPDATE planos_gerados SET ficha_json = {ph}"
                f" WHERE id = {ph}",
                (json.dumps(ficha), plano["id"]))


_FICHA_CURTA = {"distancia": "10 km", "tempo_atual": "50:00",
                "tempo_alvo": "45:00", "volume_semanal": 30}


def _varrer(coletor, teto=200):
    return cadeia.varrer(AGORA, coletor, LinksFalsos(),
                         teto_diario=teto)


# --- A cadeia nasce desligada -------------------------------------------

def test_cadeia_desligada_por_padrao_nao_envia_nada(cliente):
    codigo = _comprar("desligado@teste.local",
                      codigo="EVO-TEST-B3-OFF")
    _voltar_compra(codigo, 2)  # estaria devido para ativação
    assert main.POS_VENDA_ATIVO is False
    resultado = main._rodar_varredura_pos_venda(AGORA)
    assert resultado["enviados"] == {}
    assert resultado["suprimidos"] == {"desativado": 1}
    assert cs.contatos_pos_venda(codigo) == set()


# --- Contato 1: ativação -------------------------------------------------

def test_ativacao_dispara_em_d2_uma_unica_vez(cliente):
    codigo = _comprar("ativacao@teste.local",
                      codigo="EVO-TEST-B3-ATV")
    _voltar_compra(codigo, 2)
    coletor = Coletor()
    r = _varrer(coletor)
    assert r["enviados"] == {"ativacao": 1}
    emails = coletor.para("ativacao@teste.local")
    assert len(emails) == 1
    assert emails[0]["assunto"].startswith("Sua planilha está")
    assert "não expira" in emails[0]["texto"]
    # Segunda passada no mesmo dia: dedupe — nada de novo.
    r2 = _varrer(coletor)
    assert r2["enviados"] == {}
    assert len(coletor.para("ativacao@teste.local")) == 1


@pytest.mark.parametrize("dias", [0, 1, 8, 30])
def test_ativacao_fora_da_janela_nao_dispara(cliente, dias):
    codigo = _comprar(f"janela{dias}@teste.local",
                      codigo=f"EVO-TEST-B3-JAN{dias}")
    _voltar_compra(codigo, dias)
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para(f"janela{dias}@teste.local") == []


def test_quem_gerou_nao_recebe_ativacao(cliente):
    codigo = _comprar("gerou@teste.local", codigo="EVO-TEST-B3-GER")
    _gerar(cliente, codigo, 60)
    _voltar_compra(codigo, 2)
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para("gerou@teste.local") == []


# --- Contato 2: setup (com o E-3) ----------------------------------------

def test_setup_em_d7_com_guia_de_3_passos(cliente):
    codigo = _comprar("setup@teste.local", codigo="EVO-TEST-B3-SET")
    _gerar(cliente, codigo, 60)
    _voltar_compra(codigo, 7)
    coletor = Coletor()
    r = _varrer(coletor)
    assert r["enviados"] == {"setup": 1}
    email = coletor.para("setup@teste.local")[0]
    assert "relógio" in email["assunto"]
    for marcador in ("Garmin (.FIT)", "Calendário (.ics)",
                     "COROS", "Guia de 3 passos"):
        assert marcador in email["texto"]
    assert "/pv/" in email["texto"]  # link rastreado do pacote


# --- Contato 3: semana da prova ------------------------------------------

def test_semana_da_prova_em_d_menos_7(cliente):
    codigo = _comprar("prova@teste.local", codigo="EVO-TEST-B3-PRO")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, 7)
    _voltar_compra(codigo, 30)
    coletor = Coletor()
    r = _varrer(coletor)
    assert r["enviados"] == {"semana_prova": 1}
    email = coletor.para("prova@teste.local")[0]
    assert email["assunto"].startswith("Faltam 7 dias")
    assert "Combustível" in email["texto"]


def test_semana_da_prova_captura_d6_com_contagem_real(cliente):
    codigo = _comprar("prova6@teste.local", codigo="EVO-TEST-B3-PR6")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, 6)
    _voltar_compra(codigo, 30)
    coletor = Coletor()
    _varrer(coletor)
    email = coletor.para("prova6@teste.local")[0]
    assert email["assunto"].startswith("Faltam 6 dias")


@pytest.mark.parametrize("dias_prova", [4, 8, 20])
def test_semana_da_prova_fora_da_janela(cliente, dias_prova):
    codigo = _comprar(f"sp{dias_prova}@teste.local",
                      codigo=f"EVO-TEST-B3-SP{dias_prova}")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, dias_prova)
    _voltar_compra(codigo, 40)
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para(f"sp{dias_prova}@teste.local") == []


def test_ciclo_curto_suprime_semana_da_prova(cliente):
    # Prova 6 dias depois da compra: o D-7 nasceu vencido.
    codigo = _comprar("curto@teste.local", codigo="EVO-TEST-B3-CUR")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, 5)
    _voltar_compra(codigo, 1)
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para("curto@teste.local") == []


# --- Contato 4: pós-prova (avaliação real) --------------------------------

def test_pos_prova_pede_avaliacao_e_permissao(cliente):
    codigo = _comprar("posprova@teste.local",
                      codigo="EVO-TEST-B3-POS")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, -1)
    _voltar_compra(codigo, 40)
    coletor = Coletor()
    r = _varrer(coletor)
    assert r["enviados"] == {"pos_prova": 1}
    email = coletor.para("posprova@teste.local")[0]
    assert email["assunto"].startswith("Como foi a sua prova")
    assert "avaliação" in email["texto"]
    assert "posso publicar" in email["texto"]
    assert "permissão expressa" in email["texto"]


# --- Contato 5: ponte ------------------------------------------------------

def test_ponte_em_d_mais_7_com_dois_caminhos(cliente):
    codigo = _comprar("ponte@teste.local", codigo="EVO-TEST-B3-PON")
    _gerar(cliente, codigo, 35, **_FICHA_CURTA)
    _mover_prova(codigo, -7)
    _voltar_compra(codigo, 47)
    coletor = Coletor()
    r = _varrer(coletor)
    assert r["enviados"] == {"ponte": 1}
    email = coletor.para("ponte@teste.local")[0]
    assert "Assessoria online recorrente" in email["texto"]
    assert "novo ciclo" in email["texto"].lower()
    assert "/whatsapp" in email["texto"]
    assert "/novo_ciclo" in email["texto"]


# --- Guardas ----------------------------------------------------------------

def test_opt_out_nao_recebe_nada(cliente):
    codigo = _comprar("optout@teste.local", codigo="EVO-TEST-B3-OPT")
    _voltar_compra(codigo, 2)
    assert cs.definir_opt_out_relacionamento(codigo)
    coletor = Coletor()
    r = _varrer(coletor)
    assert coletor.para("optout@teste.local") == []
    assert r["suprimidos"].get("opt_out", 0) >= 1


def test_revogado_fora_da_cadeia_inteira(cliente):
    codigo = _comprar("revogado@teste.local",
                      codigo="EVO-TEST-B3-REV")
    _voltar_compra(codigo, 2)
    venda = cs.buscar_venda_por_codigo(codigo)
    cs.revogar_transacao(venda["transacao"])
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para("revogado@teste.local") == []


def test_teto_diario_segura_o_excedente(cliente):
    for i in range(3):
        codigo = _comprar(f"teto{i}@teste.local",
                          codigo=f"EVO-TEST-B3-TET{i}")
        _voltar_compra(codigo, 2)
    coletor = Coletor()
    r = _varrer(coletor, teto=2)
    assert sum(r["enviados"].values()) == 2
    assert r["suprimidos"].get("teto_diario", 0) >= 1


def test_en_recebe_em_ingles(cliente):
    codigo = _comprar("buyer@test.local", nome="Test Runner",
                      idioma="en", codigo="EVO-TEST-B3-EN1")
    _voltar_compra(codigo, 2)
    coletor = Coletor()
    _varrer(coletor)
    email = coletor.para("buyer@test.local")[0]
    assert email["assunto"].startswith("Your plan is waiting")
    assert "Unsubscribe in 1 click" in email["texto"]


@pytest.mark.parametrize("contato", list(cadeia.CONTATOS))
@pytest.mark.parametrize("idioma", ["pt", "en"])
def test_templates_sem_promessa_proibida_e_com_descadastro(
        contato, idioma):
    ctx = {
        "codigo": "EVO-TEST-B3-TPL", "email": "x@teste.local",
        "nome": "Atleta Teste", "primeiro": "Atleta",
        "idioma": idioma, "distancia": "42 km",
        "distancia_rotulo": "42 km" if idioma == "pt" else "marathon",
        "data_prova": HOJE + timedelta(days=7),
        "data_prova_txt": "01/01/2027", "dias": 7,
    }
    assunto, texto, html = cadeia.montar_email(
        contato, ctx, LinksFalsos())
    assert assunto and texto and html
    for proibido in ("check-in", "reteste", "readapt"):
        assert proibido not in texto.lower()
    assert "descadastr" in texto.lower() \
        or "unsubscribe" in texto.lower()


# --- Redação × janela (correção aprovada na publicação, 2026-12-21) --------
# Pós-prova sai em D+1..D+3 e a ponte em D+7..D+10: nenhum dos dois pode
# pressupor um dia exato ("ontem", "uma semana depois"). A redação tem de
# ser verdade em qualquer dia da janela, nos dois idiomas.

_FRASES_DIA_EXATO = (
    "ontem foi dia de prova", "yesterday was race day",
    "uma semana depois", "a week after",
)

_REDACAO_JANELA = {
    ("pos_prova", "pt"): "Sua prova foi há poucos dias",
    ("pos_prova", "en"): "Your race was a few days ago",
    ("ponte", "pt"): "para trás, é hora de decidir",
    ("ponte", "en"): "behind you, it is time to pick the next step",
}


def _ctx_template(idioma):
    return {
        "codigo": "EVO-TEST-B3-TPL", "email": "x@teste.local",
        "nome": "Atleta Teste", "primeiro": "Atleta",
        "idioma": idioma, "distancia": "42 km",
        "distancia_rotulo": "42 km" if idioma == "pt" else "marathon",
        "data_prova": HOJE + timedelta(days=7),
        "data_prova_txt": "01/01/2027", "dias": 7,
    }


@pytest.mark.parametrize("contato", list(cadeia.CONTATOS))
@pytest.mark.parametrize("idioma", ["pt", "en"])
def test_nenhum_template_pressupoe_dia_exato(contato, idioma):
    assunto, texto, html = cadeia.montar_email(
        contato, _ctx_template(idioma), LinksFalsos())
    for frase in _FRASES_DIA_EXATO:
        assert frase not in texto.lower()
        assert frase not in html.lower()


@pytest.mark.parametrize("contato,idioma", sorted(_REDACAO_JANELA))
def test_redacao_compativel_com_a_janela(contato, idioma):
    assunto, texto, html = cadeia.montar_email(
        contato, _ctx_template(idioma), LinksFalsos())
    assert _REDACAO_JANELA[(contato, idioma)] in texto


# --- Medição por redirect e descadastro (rotas reais) ----------------------

@pytest.fixture()
def segredo(monkeypatch):
    monkeypatch.setenv("REDOWNLOAD_SECRET", "segredo-teste-b3")
    return True


def test_redirect_registra_clique_e_redireciona(cliente, segredo):
    codigo = _comprar("clique@teste.local", codigo="EVO-TEST-B3-CLI")
    _gerar(cliente, codigo, 60)
    token = main._token_link_pos_venda(codigo, "setup", "arquivos")
    r = cliente.get(f"/pv/{token}", follow_redirects=False)
    assert r.status_code == 302
    assert "/arquivos/" in r.headers["location"]
    stats = cs.estatisticas_pos_venda()
    assert stats["cliques"].get("setup:arquivos") == 1


def test_redirect_token_adulterado_404(cliente, segredo):
    codigo = _comprar("adv@teste.local", codigo="EVO-TEST-B3-ADV")
    token = main._token_link_pos_venda(codigo, "setup", "arquivos")
    adulterado = token[:-1] + ("0" if token[-1] != "0" else "1")
    r = cliente.get(f"/pv/{adulterado}", follow_redirects=False)
    assert r.status_code == 404


def test_descadastro_em_1_clique_para_a_cadeia(cliente, segredo):
    codigo = _comprar("sair@teste.local", codigo="EVO-TEST-B3-SAI")
    _voltar_compra(codigo, 2)
    token = main._token_descadastro_pos_venda(codigo)
    r = cliente.get(f"/pv/descadastrar/{token}")
    assert r.status_code == 200
    assert "Descadastro feito" in r.text
    venda = cs.buscar_venda_por_codigo(codigo)
    assert venda["opt_out_relacionamento"] == 1
    coletor = Coletor()
    _varrer(coletor)
    assert coletor.para("sair@teste.local") == []


def test_varredura_via_main_com_flag_ligada(cliente, segredo,
                                            monkeypatch):
    codigo = _comprar("flagon@teste.local", codigo="EVO-TEST-B3-FLG")
    _voltar_compra(codigo, 2)
    coletor = Coletor()
    monkeypatch.setattr(main, "POS_VENDA_ATIVO", True)
    monkeypatch.setattr(main, "_enviar_email_relacionamento",
                        lambda e, n, a, t, h: coletor(e, n, a, t, h))
    r = main._rodar_varredura_pos_venda(AGORA)
    assert r["enviados"] == {"ativacao": 1}
    assert "raulromao.com.br/pv/" in coletor.enviados[0]["texto"]


# --- E-3: pacote regenerado do plano gravado -------------------------------

def test_pacote_do_plano_salvo_iguala_a_entrega(cliente):
    codigo = _comprar("pacote@teste.local", codigo="EVO-TEST-B3-PAC")
    ficha = _ficha(codigo, 60)
    r = cliente.post("/gerar_planilha", json=ficha)
    assert r.status_code == 200
    h = hashlib.sha256(codigo.encode("utf-8")).hexdigest()
    plano = fundacao_store.plano_por_codigo_hash(h)
    assert plano is not None
    pacote = main._pacote_plano_salvo(plano, "pt")

    ics_vivo = cliente.post("/exportar/calendario.ics", json=ficha)
    assert ics_vivo.status_code == 200
    # Bloco 5 (higiene): o gerador grava DTSTAMP com o instante da
    # geração (segundo, UTC); pacote e exportação viva são gerados
    # em instantes distintos e a comparação byte a byte flutuava
    # quando as duas gerações cruzavam a virada do segundo sob
    # contenção (registrado nas publicações dos Blocos 3 e 4).
    # Normaliza o carimbo dos dois lados, como este teste já faz
    # com o carimbo do FIT abaixo — o restante do ICS continua
    # comparado byte a byte.
    def _sem_dtstamp(b):
        return re.sub(rb"DTSTAMP:[^\r\n]*", b"DTSTAMP:<geracao>",
                      b)
    assert _sem_dtstamp(pacote["ics"]) == _sem_dtstamp(ics_vivo.content)

    coros_vivo = cliente.post("/exportar/coros.txt", json=ficha)
    assert coros_vivo.status_code == 200
    assert pacote["coros"] == coros_vivo.text

    zip_vivo = cliente.post("/exportar/garmin.zip", json=ficha)
    assert zip_vivo.status_code == 200
    z_vivo = zipfile.ZipFile(io.BytesIO(zip_vivo.content))
    z_pacote = zipfile.ZipFile(io.BytesIO(pacote["garmin_zip"]))
    assert z_vivo.namelist() == z_pacote.namelist()
    assert (z_vivo.read("LEIA-ME-GARMIN.txt")
            == z_pacote.read("LEIA-ME-GARMIN.txt"))
    for nome in z_vivo.namelist():
        if nome.endswith(".fit"):
            # O .FIT carrega o instante da geração: compara a
            # estrutura (tamanho), não o carimbo de tempo.
            assert (len(z_vivo.read(nome))
                    == len(z_pacote.read(nome)))

    assert pacote["pdf"][:5] == b"%PDF-"


def test_pagina_e_download_do_pacote(cliente, segredo):
    codigo = _comprar("dl@teste.local", codigo="EVO-TEST-B3-DL1")
    _gerar(cliente, codigo, 60)
    h = hashlib.sha256(codigo.encode("utf-8")).hexdigest()
    plano = fundacao_store.plano_por_codigo_hash(h)
    token = main._token_pacote_pos_venda(plano["id"], "pt")
    r = cliente.get(f"/arquivos/{token}")
    assert r.status_code == 200
    assert "Arquivos da sua planilha" in r.text
    r = cliente.get(f"/arquivos/{token}/calendario.ics")
    assert r.status_code == 200
    assert b"BEGIN:VCALENDAR" in r.content
    r = cliente.get(f"/arquivos/{token}/coros.txt")
    assert r.status_code == 200
    r = cliente.get(f"/arquivos/{token}/garmin.zip")
    assert r.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    adulterado = token[:-1] + ("0" if token[-1] != "0" else "1")
    r = cliente.get(f"/arquivos/{adulterado}/calendario.ics")
    assert r.status_code == 404


# --- E-2 + D-2: e-mail do código --------------------------------------------

def test_e2_sem_redundancia_pt():
    texto = main._corpo_email_texto("Atleta", "EVO-TEST-X", None)
    assert texto.count("cópia de segurança") == 1
    assert texto.count("chegam neste e-mail") == 1
    assert "marque como não é spam" in texto
    html = main._corpo_email_html("Atleta", "EVO-TEST-X", None)
    assert html.count("cópia de segurança") == 1


def test_e2_sem_redundancia_en():
    from i18n_en import build_code_email_en
    email = build_code_email_en("Runner", "EVO-TEST-X")
    assert email["text"].count("as a backup copy") == 1
    assert email["html"].count("as a backup copy") == 1
    assert email["html"].count("also arrive in this email") == 0


def test_d2_linha_das_duas_vozes_nos_emails():
    texto = main._corpo_email_texto("Atleta", "EVO-TEST-X", None)
    assert "A Hotmart também te manda" in texto
    assert "é o código deste e-mail" in texto
    html = main._corpo_email_html("Atleta", "EVO-TEST-X", None)
    assert "A Hotmart também te manda" in html
    from i18n_en import build_code_email_en
    email = build_code_email_en("Runner", "EVO-TEST-X")
    assert "Hotmart also sends you" in email["text"]
    assert "Hotmart also sends you" in email["html"]


def test_d2_e_c4_nas_paginas():
    raiz = Path(__file__).resolve().parent.parent
    venda = (raiz / "venda.html").read_text(encoding="utf-8")
    assert "é o código do nosso e-mail que gera a planilha" in venda
    assert venda.count("respondemos em até 1 dia útil") == 2
    en = (raiz / "en.html").read_text(encoding="utf-8")
    assert "our email is the one that generates your plan" in en
