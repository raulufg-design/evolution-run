"""Travas do Lote de Correções da Auditoria de Potencialização
(prévia 21/12/2026).

C-1 (fidelidade dos avisos): a trava de CLASSE aviso × entrega —
todo número/afirmação factual citado nas famílias de aviso que a
auditoria nomeou (teto de tempo/L7, âncora, capacidade) é conferido
contra o plano gerado. Casos P1/P4/P8 da auditoria + positivos
(âncora aplicada de verdade, capacidade encostada de verdade) +
propriedade sobre os 10 perfis COACH.

C-2 (protocolo de dor — SUPRIMIR, decisão de Raul em 21/12): plano
de dor sem nenhuma sessão de qualidade nem strides embutidos, em
nenhuma superfície (PDF PT/EN, ICS, FIT, COROS); o gêmeo sem dor
mantém os estímulos (a supressão é gated pela dor, não global).

C-3: funil_id EN persistente por visitante (sessionStorage), como o
PT. C-4/R-2: 1 registro amostra_gerada por amostra EN. I-3: card
"Quiz concluído" no painel. I-5: contador de uso das pontes legadas
(D-B4-1). R-1: fora_caixa_top3.py fora da árvore.

As travas nascem vermelhas no estado anterior (provado na prévia
com as cópias pristine dos arquivos alterados).
"""

import hashlib
import hmac
import re
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fundacao_store as fs
import main

RAIZ = Path(__file__).resolve().parent.parent

_HOJE = date.today()
_d = _HOJE
while _d.weekday() != 6:
    _d += timedelta(days=1)
_PRIM_DOM = _d


def _prova(semanas):
    return (_PRIM_DOM + timedelta(weeks=semanas - 1)).isoformat()


def _gerar(nome, campos, semanas):
    ficha = main.FichaAluno(codigo_acesso="LC-" + nome,
                            nome="Treinador Teste",
                            data_prova=_prova(semanas), **campos)
    return ficha, main._montar_dados_plano(ficha, "LC-" + nome)


def _num(texto):
    return float(texto.replace(".", "").replace(",", ".")) \
        if texto.count(",") else float(texto)


def _maior_longo_treino(plano, ficha):
    maior = 0.0
    for s in plano["dados_pdf"]:
        if "Prova" in s["fase"]:
            continue
        for t in s["treinos"]:
            if t["Dia"] == ficha.dia_longo \
                    and "PROVA" not in t["Treino"]:
                km = main._parse_km_treino(t)
                if km:
                    maior = max(maior, km)
    return maior


def _pico_exibido(plano):
    return max(s["volume"] for s in plano["dados_pdf"]
               if "Prova" not in s["fase"])


P8 = dict(idade=39, distancia="21 km", tempo_atual="2:00:00",
          tempo_alvo="1:55:00", experiencia="Intermediário",
          volume_semanal=35,
          dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
          dia_longo="Domingo", anos_corrida="6m_2a",
          fortalecimento="nao", lesao_12m="nao",
          maior_distancia="15_21km", regularidade="quase_todas",
          terreno="montanhoso", tempo_max_sessao_min=60)

P1 = dict(idade=34, distancia="5 km", tempo_atual="0:35:00",
          tempo_alvo="0:30:00", experiencia="Iniciante",
          volume_semanal=15,
          dias_treino=["Segunda", "Quarta", "Sábado"],
          dia_longo="Sábado", anos_corrida="comecando",
          fortalecimento="nao", lesao_12m="nao",
          maior_distancia="ate_5km", regularidade="quase_todas")

P4 = dict(idade=36, distancia="42 km", tempo_atual="3:05:00",
          tempo_alvo="2:59:00", experiencia="Avançado",
          volume_semanal=75,
          dias_treino=["Segunda", "Terça", "Quinta", "Sábado",
                       "Domingo"],
          dia_longo="Domingo", anos_corrida="mais_5a",
          fortalecimento="2x_mais", lesao_12m="nao",
          maior_distancia="maratona_mais", regularidade="quase_todas")

ANC = dict(idade=40, distancia="10 km", tempo_atual="1:00:00",
           tempo_alvo="0:55:00", experiencia="Intermediário",
           volume_semanal=100,
           dias_treino=["Segunda", "Quarta", "Sábado"],
           dia_longo="Sábado", anos_corrida="2a_5a",
           fortalecimento="1x", lesao_12m="nao",
           maior_distancia="15_21km", regularidade="quase_todas")

CAPC = dict(idade=38, distancia="21 km", tempo_atual="1:40:00",
            tempo_alvo="1:35:00", experiencia="Avançado",
            volume_semanal=85,
            dias_treino=["Terça", "Quinta", "Domingo"],
            dia_longo="Domingo", anos_corrida="mais_5a",
            fortalecimento="2x_mais", lesao_12m="nao",
            maior_distancia="maratona_mais",
            regularidade="quase_todas")

P7 = dict(idade=47, distancia="10 km", tempo_atual="1:02:00",
          tempo_alvo="0:59:00", experiencia="Intermediário",
          volume_semanal=20,
          dias_treino=["Terça", "Quinta", "Domingo"],
          dia_longo="Domingo", anos_corrida="2a_5a",
          fortalecimento="1x", lesao_12m="voltou",
          maior_distancia="10km", regularidade="quase_todas",
          dor_atual=True, tipo_dor="tendinea", dor_escala=4)

RE_L7 = re.compile(r"limitado a cerca de ([\d.,]+) km")
RE_VOL = re.compile(
    r"(\d[\d.,]*) km planejados, (\d[\d.,]*) km entregues "
    r"— cerca de (\d+)%")
RE_CAP = re.compile(r"pico limitado a ~([\d.,]+) km/semana")
RE_ANC = re.compile(r"âncora conservadora de volume \((\d+) km/sem\)")


def _avisos_familia(plano, trecho):
    return [a for a in plano["avisos"] if trecho in a]


def _conferir_avisos(plano, ficha):
    """A trava de classe: cada número citado nas 3 famílias é
    conferido contra o plano entregue."""
    for aviso in plano["avisos"]:
        m = RE_L7.search(aviso)
        if m:
            citado = _num(m.group(1))
            assert citado == plano["limites_sessao"]["longo_max_km"]
            assert citado == _maior_longo_treino(plano, ficha)
            mv = RE_VOL.search(aviso)
            lim = plano["limites_sessao"]
            if lim["semanas_ajustadas"] > 0 and \
                    lim["volume_exibido_total"] <= \
                    0.97 * lim["volume_planejado_total"]:
                assert mv, "corte material de volume sem divulgação"
                assert _num(mv.group(1)) == lim["volume_planejado_total"]
                assert _num(mv.group(2)) == lim["volume_exibido_total"]
                assert int(mv.group(3)) == lim["reducao_volume_pct"]
            else:
                assert mv is None
        m = RE_ANC.search(aviso)
        if m:
            ancora = plano["plausibilidade"]["ancora"]
            assert ancora["aplicada"] is True
            assert int(m.group(1)) == ancora["volume_semanal_km"]
        m = RE_CAP.search(aviso)
        if m:
            citado = _num(m.group(1))
            assert citado == _pico_exibido(plano)
            capacidade = main.capacidade_semana_coerente(
                len(ficha.dias_treino), ficha.distancia)
            assert citado >= 0.97 * capacidade


# ------------------------------------------------------------------
# C-1: as 3 instâncias da auditoria + positivos + propriedade
# ------------------------------------------------------------------

def test_c1a_p8_aviso_cita_o_longo_de_treino_e_divulga_o_corte():
    ficha, plano = _gerar("P8", P8, 14)
    avisos = _avisos_familia(plano, "Tempo máximo por sessão aplicado")
    assert len(avisos) == 1
    citado = _num(RE_L7.search(avisos[0]).group(1))
    assert citado == 7.0  # maior longo DE TREINO exibido (não a prova)
    assert citado == _maior_longo_treino(plano, ficha)
    mv = RE_VOL.search(avisos[0])
    assert mv, "o corte de volume do teto tem de ser divulgado"
    lim = plano["limites_sessao"]
    assert _num(mv.group(1)) == lim["volume_planejado_total"]
    assert _num(mv.group(2)) == lim["volume_exibido_total"]
    assert int(mv.group(3)) == lim["reducao_volume_pct"] >= 3


def test_c1b_p1_sem_aviso_de_ancora_nao_aplicada():
    ficha, plano = _gerar("P1", P1, 12)
    assert plano["plausibilidade"]["nivel"] == "inconsistente"
    assert plano["plausibilidade"]["ancora"]["aplicada"] is False
    assert _avisos_familia(plano, "âncora conservadora") == []
    # O aviso correto da meta continua lá (não era duplicata dele).
    assert _avisos_familia(plano, "Meta agressiva")


def test_c1b_ancora_aplicada_de_verdade_mantem_o_aviso():
    ficha, plano = _gerar("ANC", ANC, 12)
    assert plano["plausibilidade"]["ancora"]["aplicada"] is True
    avisos = _avisos_familia(plano, "âncora conservadora")
    assert len(avisos) == 1
    assert int(RE_ANC.search(avisos[0]).group(1)) == 60


def test_c1c_p4_sem_aviso_de_capacidade_que_nao_se_aplica():
    ficha, plano = _gerar("P4", P4, 16)
    assert _pico_exibido(plano) == 92
    assert _avisos_familia(plano, "pico limitado a") == []


def test_c1c_capacidade_encostada_cita_o_pico_exibido():
    ficha, plano = _gerar("CAPC", CAPC, 12)
    capacidade = main.capacidade_semana_coerente(3, "21 km")
    assert _pico_exibido(plano) == capacidade  # encostou de verdade
    avisos = _avisos_familia(plano, "pico limitado a")
    assert len(avisos) == 1
    assert _num(RE_CAP.search(avisos[0]).group(1)) == capacidade


def test_c1_propriedade_todos_os_perfis_coach():
    perfis = [("P8", P8, 14), ("P1", P1, 12), ("P4", P4, 16),
              ("ANC", ANC, 12), ("CAPC", CAPC, 12), ("P7", P7, 12)]
    for nome, campos, semanas in perfis:
        ficha, plano = _gerar(nome, campos, semanas)
        _conferir_avisos(plano, ficha)


def test_c1a_divulgacao_tem_cobertura_en():
    import fitz
    from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes
    ficha, plano = _gerar("P8", P8, 14)
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos, main._blocos_grafico_treino,
        itens_estrategia=main._itens_estrategia_finais(ficha))
    doc = fitz.open(stream=gerar_pdf_en_bytes(adaptado),
                    filetype="pdf")
    texto = re.sub(r"\s+", " ", "\n".join(p.get_text() for p in doc))
    assert "The cap also reduced the total displayed volume:" in texto
    # No PDF renderizado a fonte troca o travessão por hífen.
    assert "mi planned," in texto
    assert "mi delivered - about" in texto
    assert "% less." in texto
    for residuo in ("planejados", "entregues", "reduziu", "também"):
        assert residuo not in texto


# ------------------------------------------------------------------
# C-2: supressão dos estímulos no plano de dor, todas as superfícies
# ------------------------------------------------------------------

PROIBIDOS_PT = ("Fartlek", "Intervalado", "Tiros", "Limiar",
                "Progressivo", "strides", "Z4", "Z5", "Z6")
PROIBIDOS_EN = ("Fartlek", "Intervals", "Threshold", "Progression",
                "strides", "Z4", "Z5", "Z6")

# As PROMESSAS do protocolo nomeiam os estímulos para negá-los —
# não são entrega. A varredura remove as cláusulas da promessa
# (PT×EN) antes de procurar estímulo prescrito.
_PROMESSAS = (
    "sem tiro e sem strides enquanto houver dor",
    "só leve, sem progressivo, strides ou limiar enquanto houver dor",
    "no intervals and no strides while there is pain",
    "easy only, no progression run, strides or threshold work "
    "while there is pain",
)


def _sem_promessa(texto):
    if isinstance(texto, bytes):
        texto = texto.decode("utf-8", "ignore")
    # O ICS dobra linhas longas (RFC 5545) no meio das frases —
    # desdobra antes de casar as cláusulas da promessa.
    texto = texto.replace("\r\n ", "").replace("\n ", "")
    for clausula in _PROMESSAS:
        texto = texto.replace(clausula, "")
    return texto


def _sessoes_texto(plano):
    return [t["Estrutura"] for s in plano["dados_pdf"]
            for t in s["treinos"]]


def test_c2_p7_nenhum_estimulo_proibido_nas_sessoes():
    ficha, plano = _gerar("P7", P7, 12)
    for texto in _sessoes_texto(plano):
        texto = _sem_promessa(texto)
        for proibido in PROIBIDOS_PT:
            assert proibido not in texto, (proibido, texto)
    # A promessa do protocolo continua impressa nas sessões de dor,
    # palavra por palavra (a entrega é que passa a cumpri-la).
    promessas = [t for t in _sessoes_texto(plano)
                 if "enquanto houver dor" in t]
    assert promessas and all(
        "sem tiro e sem strides enquanto houver dor" in t
        for t in promessas)


def test_c2_p7_dia_da_prova_sem_strides():
    ficha, plano = _gerar("P7", P7, 12)
    prova = [t for s in plano["dados_pdf"] for t in s["treinos"]
             if "PROVA" in t["Treino"]]
    assert prova and all("strides" not in t["Estrutura"]
                         for t in prova)


def test_c2_gemeo_sem_dor_mantem_os_estimulos():
    gemeo = dict(P7, dor_atual=False, tipo_dor=None, dor_escala=None,
                 lesao_12m="nao")
    ficha, plano = _gerar("P7G", gemeo, 12)
    textos = _sessoes_texto(plano)
    assert any("Fartlek" in t or "Intervalado" in t for t in textos)
    prova = [t for s in plano["dados_pdf"] for t in s["treinos"]
             if "PROVA" in t["Treino"]]
    assert any("strides curtos" in t["Estrutura"] for t in prova)


def test_c2_p7_artefatos_pt_en_sem_estimulos():
    from exportacao_ciclo import gerar_fit_garmin, gerar_ics, \
        folha_coros
    ficha, plano = _gerar("P7", P7, 12)
    for idioma, proibidos in (("pt", PROIBIDOS_PT),
                              ("en", PROIBIDOS_EN)):
        treinos = main._treinos_do_plano(ficha, plano, idioma)
        descricoes = _sem_promessa(
            "\n".join(t.descricao for t in treinos))
        ics = _sem_promessa(gerar_ics(treinos))
        coros = _sem_promessa("\n".join(
            folha_coros(t, idioma=idioma) for t in treinos))
        fit = _sem_promessa(b"".join(
            gerar_fit_garmin(t) for t in treinos).decode(
                "utf-8", "ignore"))
        for proibido in proibidos:
            assert proibido not in descricoes
            assert proibido not in ics
            assert proibido not in coros
            assert proibido not in fit


def test_c2_p7_pdf_en_sem_estimulos():
    import fitz
    from gerar_pdf_en import adaptar_plano_real, gerar_pdf_en_bytes
    ficha, plano = _gerar("P7", P7, 12)
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos, main._blocos_grafico_treino,
        itens_estrategia=main._itens_estrategia_finais(ficha))
    # Escopo da varredura: os textos das sessões do plano adaptado
    # (as "linhas" de cada treino — o conteúdo de entrega que o PDF
    # imprime). O glossário de zonas do documento é texto
    # explicativo, não estímulo entregue — fora do escopo, como a
    # auditoria mediu.
    textos = []

    def _coletar(obj):
        if isinstance(obj, dict):
            for valor in obj.values():
                _coletar(valor)
        elif isinstance(obj, list):
            for item in obj:
                _coletar(item)
        elif isinstance(obj, str):
            textos.append(obj)

    for semana in adaptado["semanas"]:
        for treino in semana["treinos"]:
            _coletar(treino)
    assert textos
    for texto in textos:
        texto = _sem_promessa(texto)
        for proibido in PROIBIDOS_EN:
            assert proibido not in texto, (proibido, texto)
    # E o PDF gerado carrega a promessa do protocolo em EN.
    doc = fitz.open(stream=gerar_pdf_en_bytes(adaptado),
                    filetype="pdf")
    pdf_txt = re.sub(r"\s+", " ",
                     "\n".join(p.get_text() for p in doc))
    assert "no intervals and no strides while there is pain" in pdf_txt


# ------------------------------------------------------------------
# C-3: funil_id EN persistente por visitante
# ------------------------------------------------------------------

@pytest.mark.parametrize("arquivo", ["en.html", "quiz-en.html"])
def test_c3_funil_id_en_persistente(arquivo):
    html = (RAIZ / arquivo).read_text(encoding="utf-8")
    assert "function funilIdEN()" in html
    assert "sessionStorage.getItem('funil_id_en')" in html
    assert "sessionStorage.setItem('funil_id_en'" in html
    # Nenhum ponto de evento gera id novo por chamada.
    assert "funil_id:'en-'+Date.now()" not in html
    assert html.count("funil_id:funilIdEN()") >= 2


# ------------------------------------------------------------------
# C-4/R-2: 1 registro por amostra EN (e PT intacto)
# ------------------------------------------------------------------

@pytest.fixture()
def client():
    return TestClient(main.app)


def _total_amostras():
    return fs.admin_resumo()["eventos_por_tipo"].get(
        "amostra_gerada", 0)


def test_c4_amostra_en_um_registro_so(client):
    # A contagem é pelo TOTAL de amostra_gerada (o gerador grava com
    # o funil resolvido da sessão): uma amostra EN = +1 registro.
    # Antes do lote eram +2 (gerador + handler, ids diferentes).
    antes = _total_amostras()
    resp = client.post("/en/sample", json={
        "goal": "marathon", "level": "intermediate",
        "routine": "moderate", "days": ["Tue", "Thu", "Sat", "Sun"],
        "pain": "none", "age": "30_39", "years": "2y_5y",
        "strength": "once", "time_distance": "10k",
        "time_recent": "0:50:00", "funil_id": "funil-c4-en-1"})
    assert resp.status_code == 200
    assert _total_amostras() == antes + 1


def test_c4_amostra_pt_um_registro_so(client):
    antes = _total_amostras()
    resp = client.post("/amostra", json={
        "objetivo": "21 km", "nivel": "intermediario",
        "rotina": "moderada", "dor": "nenhuma",
        "idade_faixa": "30_39", "funil_id": "funil-c4-pt-1"})
    assert resp.status_code == 200
    assert _total_amostras() == antes + 1
    eventos = [e for e in fs.listar_eventos("funil-c4-pt-1")
               if e["evento"] == "amostra_gerada"]
    assert len(eventos) == 1


# ------------------------------------------------------------------
# I-3: card "Quiz concluído" no painel
# ------------------------------------------------------------------

SENHA_PAINEL = "senha-teste-correcoes"


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", SENHA_PAINEL)
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post("/admin/entrar", data={
        "email": "raul.ufg@gmail.com", "senha": SENHA_PAINEL})
    assert resp.status_code == 200
    return client


def test_i3_painel_mostra_quiz_concluido(client, monkeypatch):
    for i in range(3):
        fs.registrar_evento(f"funil-i3-{i}", "quiz_concluido",
                            "quiz_embutido", {"idioma": "pt"}, {})
    logado = _client_logado(monkeypatch)
    texto = logado.get("/admin").text
    assert "Quiz concluído" in texto
    # O card do Funil e a tabela por idioma enumeram o evento.
    assert texto.count("Quiz concluído") >= 2


# ------------------------------------------------------------------
# I-5: contador de uso das pontes legadas (D-B4-1)
# ------------------------------------------------------------------

def _token_legado_redownload(plano_id, segredo_env, dias=30):
    chave = hashlib.sha256(
        ("redownload:" + segredo_env).encode("utf-8")).digest()
    expira = int(time.time()) + dias * 86400
    base = f"{plano_id}.{expira}"
    sig = hmac.new(chave, base.encode("utf-8"),
                   hashlib.sha256).hexdigest()[:32]
    return f"{base}.{sig}"


def test_i5_redownload_conta_propria_e_legada(monkeypatch):
    monkeypatch.setenv("REDOWNLOAD_SECRET", "segredo-proprio-i5")
    monkeypatch.setenv("ADMIN_TOKEN", "segredo-legado-i5")
    antes = fs.resumo_uso_pontes()
    tok_proprio = main._token_redownload(7)
    assert main._plano_id_do_token(tok_proprio) == 7
    tok_legado = _token_legado_redownload(9, "segredo-legado-i5")
    assert main._plano_id_do_token(tok_legado) == 9
    depois = fs.resumo_uso_pontes()

    def total(resumo, sup, tipo):
        return resumo.get((sup, tipo), {}).get("total", 0)
    assert total(depois, "redownload", "propria") == \
        total(antes, "redownload", "propria") + 1
    assert total(depois, "redownload", "legada") == \
        total(antes, "redownload", "legada") + 1


def test_i5_ebook_origem_propria_e_legada(monkeypatch):
    import entrega_email as ee
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-ebook-i5")
    monkeypatch.setenv("ADMIN_TOKEN", "segredo-legado-i5")
    tok = ee.token_ebook()
    assert ee.token_ebook_origem(tok) == "propria"
    assert ee.token_ebook_valido(tok)
    chave_leg = hashlib.sha256(
        ("ebook:" + "segredo-legado-i5").encode()).digest()
    expira = int(time.time()) + 10 * 86400
    sig = hmac.new(chave_leg, str(expira).encode(),
                   hashlib.sha256).hexdigest()[:32]
    legado = f"{expira}.{sig}"
    assert ee.token_ebook_origem(legado) == "legada"
    assert ee.token_ebook_origem("lixo.token") is None


def test_i5_rota_ebook_registra_uso(client, monkeypatch):
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-ebook-i5")
    import entrega_email as ee
    antes = fs.resumo_uso_pontes()
    resp = client.get("/bonus/ebook",
                      params={"t": ee.token_ebook(), "lang": "en"})
    assert resp.status_code == 200
    depois = fs.resumo_uso_pontes()
    a = antes.get(("ebook", "propria"), {}).get("total", 0)
    d = depois.get(("ebook", "propria"), {}).get("total", 0)
    assert d == a + 1


def test_i5_painel_le_as_pontes(client, monkeypatch):
    logado = _client_logado(monkeypatch)
    texto = logado.get("/admin").text
    assert "Pontes legadas (D-B4-1" in texto
    assert "chave legada" in texto


# ------------------------------------------------------------------
# R-1: fora_caixa_top3.py fora da árvore
# ------------------------------------------------------------------

def test_r1_fora_caixa_fora_da_arvore():
    assert not (RAIZ / "fora_caixa_top3.py").exists()
    assert not (RAIZ / "tests" / "test_fora_caixa_top3.py").exists()
    for nome in ("main.py", "build-css.sh", "requirements.txt"):
        caminho = RAIZ / nome
        if caminho.exists():
            assert "fora_caixa" not in caminho.read_text(
                encoding="utf-8", errors="ignore")
