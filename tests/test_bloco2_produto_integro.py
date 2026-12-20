"""Bloco 2 (Produto íntegro PT×EN, pacote v3) — travas permanentes.

Fecha, com trava, os defeitos que a reauditoria/Auditoria Total
mediram e o bloco corrigiu:

- A2 ("easy run easy"): a classe das formas em-frase do glossário.
  A régua antiga media resíduo de marcador nos inputs e NÃO via
  composição errada sem resíduo — estas travas medem a composição
  (forma em-frase traduz como a frase inteira) e os ARTEFATOS.
- A9 (fragmentos PT na folha COROS EN): marcadores ampliados com a
  classe (voltando/dentro/blocos/leves/zona/teto/minutos/toque/
  bloco) + varredura lexical ampla sobre os artefatos gerados.
- Calques registrados: família "Fartlek de ..." e rótulo Z6.
- F-ED1: deduplicação rótulo×corpo nos avisos finais.
- F-ED2: avisos finais EN nascem da mesma fonte de itens do PT
  (6 itens rotulados, com progressão de carboidrato, meta de
  processo e repetir-a-semana).
- Gráfico do PDF: linha/preenchimento no token de ação #0B6FA4.
- Nome do caso canônico localizado no EN ("Example Athlete").

Geração aqui é em processo, sobre os builders de produção, com a
data congelada no padrão da casa — custo de ~2 planos.
"""
import io
import os
import re
import subprocess
import sys
from datetime import date, timedelta

import pytest

os.environ.setdefault("PERMITIR_SQLITE", "1")
os.environ.setdefault("DESATIVAR_WORKER_EMAIL", "1")

import i18n_en
import main
from exportacao_ciclo import folha_coros, gerar_ics
from gerar_pdf_en import _ZONE_STYLE, adaptar_plano_real, \
    gerar_pdf_en_bytes


# ---------------------------------------------------------------- A2

def test_forma_em_frase_traduz_como_a_frase():
    """Toda entrada capitalizada do glossário, na forma em-frase
    (inicial minúscula), traduz exatamente como a forma derivada da
    tradução registrada — a classe inteira do A2, não um caso.
    Exceção registrada: forma que já existe como entrada explícita
    (a explícita manda; ex.: "ritmo" -> "tempo", não "pace")."""
    explicito = {}
    for pt, en in i18n_en._GLOSSARY:
        explicito.setdefault(pt, en)
    testadas = 0
    for pt, en in i18n_en._GLOSSARY:
        if len(pt) <= 1 or not pt[:1].isupper():
            continue
        forma = pt[0].lower() + pt[1:]
        if forma == pt or forma in explicito:
            continue
        esperado = en[:1].lower() + en[1:] if en else en
        assert i18n_en.translate_text(forma) == esperado, (
            f"forma em-frase sem cobertura de frase: {forma!r}")
        testadas += 1
    assert testadas >= 150, testadas  # a classe não pode encolher


def test_caso_concreto_a2():
    assert i18n_en.translate_text("rodagem leve") == "easy run"
    assert i18n_en.translate_text("Rodagem leve") == "Easy run"
    # Segunda dimensão da classe: caixa interna do rótulo-fonte.
    assert i18n_en.translate_text(
        "Rodagem Leve progressiva dentro da zona"
    ) == "Easy run progressive within the zone"
    # A distinção proposital de palavra solta não muda.
    assert i18n_en.translate_text("Ritmo") == "Pace"
    assert i18n_en.translate_text("ritmo") == "tempo"


# ---------------------------------------------------------------- A9

def test_marcadores_enxergam_a_classe_a9():
    for termo in ("voltando", "dentro", "blocos", "bloco", "leves",
                  "zona", "teto", "minutos", "toque"):
        achados = i18n_en._marcadores_residuo(f"xx {termo} yy")
        assert achados, f"marcador cego para {termo!r}"


def test_fragmentos_dos_passos_traduzem():
    casos = {
        "Rodagem Leve (6:30/km) + 4x 80m strides leves no final, "
        "voltando trotando/caminhando entre eles":
            "jogging back",
        "Rodagem Leve progressiva dentro da zona":
            "within the zone",
        "em Z3  c/ 2' leves entre blocos":
            "easy between blocks",
    }
    for fonte, trecho_en in casos.items():
        out = i18n_en.translate_text(fonte)
        assert trecho_en in out, (fonte, out)
        assert not i18n_en._marcadores_residuo(out), (fonte, out)


def test_fartlek_sem_calque():
    esperado = {
        "Fartlek de Blocos Crescentes": "Progressive-blocks fartlek",
        "Fartlek de 1500m": "1500m fartlek",
        "Fartlek de 600m": "600m fartlek",
        "Fartlek de Minutos": "Minute fartlek",
        "Fartlek de Toque": "Touch fartlek",
        "Fartlek de Prova": "Race fartlek",
        "Fartlek de Ritmo": "Pace fartlek",
    }
    for pt, en in esperado.items():
        assert i18n_en.translate_text(pt) == en, pt


def test_z6_short_reps():
    assert _ZONE_STYLE["Z6"][0] == "Z6 Short reps"
    assert i18n_en.translate_text("Tiro curto") == "Short reps"
    assert i18n_en.translate_text("tiro curto") == "short reps"


# ------------------------------------------------------- F-ED1/F-ED2

class _FichaNS:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _fichas_variantes():
    base = dict(tempo_alvo="4:20:00", volume_semanal=45,
                calor_prova=None, pausa_recente=None,
                experiencia="Iniciante", tipo_dor=None,
                dor_escala=None, dor_atual=False, lesao_12m=None)
    return [
        _FichaNS(distancia="42 km", **base),
        _FichaNS(distancia="21 km", **{**base, "calor_prova": "quente",
                                        "pausa_recente": "7_14d"}),
        _FichaNS(distancia="5 km", **{**base,
                                      "calor_prova": "muito_quente",
                                      "pausa_recente": "mais_14d"}),
        _FichaNS(distancia="10 km", **base),
    ]


def _primeira_palavra(s):
    import unicodedata
    return "".join(
        c for c in unicodedata.normalize("NFKD", s.split()[0])
        if not unicodedata.combining(c)).casefold()


def test_itens_estrategia_sem_rotulo_duplicado():
    for ficha in _fichas_variantes():
        itens = main._itens_estrategia_finais(ficha)
        assert len(itens) == 6
        assert [r for r, _ in itens] == [
            "Prova", "Sono e rotina", "Combustível", "Calor",
            "Âncoras", "Contingência"]
        for rotulo, corpo in itens:
            m = re.match(r"([^:]{1,60}):\s", corpo)
            if m and len(m.group(1).split()) <= 5:
                assert _primeira_palavra(m.group(1)) != \
                    _primeira_palavra(rotulo), (rotulo, corpo)
    # Os dois casos medidos na Auditoria Total:
    itens = main._itens_estrategia_finais(_fichas_variantes()[0])
    corpos = dict(itens)
    assert corpos["Combustível"].startswith("mire ~")
    assert corpos["Âncoras"].startswith("leve é conseguir")


def test_corpos_da_estrategia_traduzem_sem_residuo():
    for ficha in _fichas_variantes():
        for _rotulo, corpo in main._itens_estrategia_finais(ficha):
            out = i18n_en.translate_text(corpo)
            assert not i18n_en._marcadores_residuo(out), (
                _rotulo, out)


# ------------------------------------------- artefatos (régua nova)

_HOJE = date(2026, 12, 14)


class _DataCongelada(date):
    @classmethod
    def today(cls):
        return _HOJE


_PROVA = (_HOJE + timedelta(days=140 + (6 - _HOJE.weekday()) % 7)
          ).isoformat()

DEFEITOS = ("easy run easy", "Easy run Easy", "voltando", "dentro",
            "Fartlek of", "Short strides", "Atleta Exemplo")
LEXICO_PT = (
    "voltando", "dentro", "blocos", "bloco", "leves", "zona",
    "teto", "minutos", "toque", "treino", "semana", "prova",
    "ritmo", "rodagem", "longo", "descanso", "aquecimento",
    "desaquecimento", "soltura", "tiro", "sessão", "qualidade",
    "moderado", "limiar", "caminhando", "trotando", "parado",
    "descarga", "você", "não", "está", "também", "depois",
    "antes", "cada", "neste", "nesta", "relógio", "combustível",
    "carboidrato", "mire", "correr", "distância", "início",
    "atenção", "saúde", "lesão", "objetivo", "planilha",
    "corrida", "iniciante", "maior", "menor", "forte", "contra",
    "curtos", "frases", "âncora", "calor", "velho", "manda",
    "registrando", "desconforto", "tolerado", "subindo",
    "largue", "permissão", "acelerar", "controlados",
)


def _varrer(texto, onde):
    for d in DEFEITOS:
        assert d not in texto, f"{onde}: defeito {d!r} presente"
    for p in LEXICO_PT:
        assert not re.search(rf"(?<!\w){re.escape(p)}(?!\w)", texto,
                             flags=re.I), f"{onde}: léxico PT {p!r}"


def _ficha_referencia(distancia, experiencia, volume, atual, alvo,
                      dias, anos, maior):
    return main.FichaAluno(
        codigo_acesso="B2-TRAVA", nome="Trava Teste",
        distancia=distancia, idade=35, data_prova=_PROVA,
        dias_treino=dias, dia_longo="Domingo", fortalecimento="1x",
        lesao_12m="nao", regularidade="quase_todas",
        tempo_atual=atual, tempo_alvo=alvo, volume_semanal=volume,
        experiencia=experiencia, anos_corrida=anos,
        maior_distancia=maior)


@pytest.fixture(scope="module")
def _planos_ref():
    antigo = main.date
    main.date = _DataCongelada
    try:
        fichas = [
            _ficha_referencia(
                "42 km", "Iniciante (Completar a Prova)", 40,
                "5:20:00", "4:50:00",
                ["Terça", "Quinta", "Sábado", "Domingo"],
                "comecando", "ate_5km"),
            _ficha_referencia(
                "21 km", "Avançado (Alta Performance)", 70,
                "1:30:00", "1:26:00",
                ["Segunda", "Terça", "Quarta", "Quinta", "Sexta",
                 "Domingo"], "mais_5a", "maratona_mais"),
        ]
        return [(f, main._montar_dados_plano(f, "B2-TRAVA"))
                for f in fichas]
    finally:
        main.date = antigo


def test_artefatos_en_sem_defeitos(_planos_ref, tmp_path):
    for ficha, plano in _planos_ref:
        treinos = main._treinos_do_plano(ficha, plano, "en")
        coros = "\n".join(folha_coros(t, "en") for t in treinos)
        _varrer(coros, "COROS EN")
        ics = gerar_ics(treinos, nome_calendario="Running Plan",
                        prodid="-//Raul Romao//Running Plan//EN"
                        ).decode("utf-8")
        ics = ics.replace("@planilha.raulromao", "@UID")
        ics = "\n".join(l for l in ics.replace("\r\n ", "")
                        .split("\r\n")
                        if not l.startswith(("UID:", "PRODID:")))
        _varrer(ics, "ICS EN")
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        pdf = tmp_path / "plano-en.pdf"
        pdf.write_bytes(gerar_pdf_en_bytes(adaptado))
        txt = subprocess.run(
            ["pdftotext", "-layout", str(pdf), "-"],
            capture_output=True, text=True).stdout
        _varrer(txt, "PDF EN")


def test_avisos_finais_en_paridade_de_itens(_planos_ref):
    ficha, plano = _planos_ref[0]  # maratona iniciante
    adaptado = adaptar_plano_real(
        plano, ficha, main._blocos_enxutos,
        main._blocos_grafico_treino)
    estrategia = next(a for a in adaptado["avisos"]
                      if a.startswith("Race strategy"))
    linhas = [l for l in estrategia.split("\n")
              if l.startswith("- ")]
    assert len(linhas) == len(main._itens_estrategia_finais(ficha)) == 6
    rotulos = [re.match(r"- ([^:]+):", l).group(1) for l in linhas]
    assert rotulos == ["Race", "Sleep and routine", "Fuel", "Heat",
                       "Anchors", "Contingency"]
    # O conteúdo que o EN não tinha (F-ED2), provado presente:
    assert "10-15 g/h" in estrategia            # progressão de carbo
    assert "one process goal per week" in estrategia  # meta processo
    assert "repeat the week" in estrategia      # repetir a semana
    assert not i18n_en._marcadores_residuo(estrategia)


def test_nome_do_caso_en_localizado(_planos_ref):
    ficha, plano = _planos_ref[0]
    nome_original = ficha.nome
    ficha.nome = "Atleta Exemplo"
    try:
        adaptado = adaptar_plano_real(
            plano, ficha, main._blocos_enxutos,
            main._blocos_grafico_treino)
        assert adaptado["atleta"]["Name"].startswith(
            "Example Athlete")
        assert adaptado["nome"] == "Example Athlete"
        assert ficha.nome == "Atleta Exemplo"  # original intocado
    finally:
        ficha.nome = nome_original


# ------------------------------------------------------------- gráfico

def test_grafico_do_pdf_no_token_de_acao():
    import inspect
    import gerar_pdf_en
    fontes = (inspect.getsource(main.gerar_grafico_bytes)
              + inspect.getsource(gerar_pdf_en._chart_png)).lower()
    assert "#0b6fa4" in fontes
    assert "#0077b6" not in fontes
    assert "#00aeef" not in fontes


def test_grafico_renderizado_usa_o_token():
    PIL = pytest.importorskip("PIL")
    from PIL import Image
    import gerar_pdf_en
    for png in (main.gerar_grafico_bytes(
                    [{"semana": i + 1, "volume": 30 + i * 2,
                      "fase": "Base"} for i in range(8)]).getvalue(),
                gerar_pdf_en._chart_png(
                    [18.6 + i * 1.2 for i in range(8)],
                    ["Base"] * 8)):
        img = Image.open(io.BytesIO(png)).convert("RGB")
        cores = img.getcolors(maxcolors=1 << 24)
        presentes = {c for _n, c in cores}

        def _perto(alvo):
            return any(abs(c[0] - alvo[0]) <= 12
                       and abs(c[1] - alvo[1]) <= 12
                       and abs(c[2] - alvo[2]) <= 12
                       for c in presentes)

        assert _perto((0x0B, 0x6F, 0xA4)), "token ausente no PNG"
        assert not _perto((0x00, 0x77, 0xB6)), "ciano banido no PNG"
        assert not _perto((0x00, 0xAE, 0xEF)), "ciano banido no PNG"


# ---------------------------------------------------------- F-ED4
# Aviso x entrega (F1 da Bateria Aleatoria de 20/12; redacao aprovada
# pelo Raul em 20/12/2026): em planos de poucos dias, nenhum aviso
# pode afirmar teto numerico que a distribuicao entregue viole.

_FED4_PT = ("Com menos de 3 dias/semana, o longão concentra uma "
            "fatia maior do volume (perto de metade da semana) e a "
            "evolução é mais lenta.")
_FED4_EN = ("With fewer than 3 days/week, the long run takes a "
            "larger share of the volume (close to half the week) and "
            "progression is slower.")
_FED4_VELHO_PT = ("Com menos de 3 dias/semana, o longão fica "
                  "limitado a 30% do volume e a evolução é mais lenta.")


def _ficha_dois_dias():
    return _ficha_referencia(
        "5 km", "Iniciante (Completar a Prova)", 18, "35:00", "32:00",
        ["Quarta", "Domingo"], "comecando", "ate_5km")


def test_fed4_redacao_aprovada_presente_e_a_velha_fora():
    avisos = main.avisos_do_plano(_ficha_dois_dias())
    assert _FED4_PT in avisos
    assert _FED4_VELHO_PT not in avisos
    assert all("limitado a 30%" not in a for a in avisos)


def test_fed4_traducao_en_e_a_redacao_aprovada():
    assert i18n_en.translate_text(_FED4_PT) == _FED4_EN


def test_fed4_aviso_nao_contradiz_a_entrega():
    antigo = main.date
    main.date = _DataCongelada
    try:
        ficha = _ficha_dois_dias()
        plano = main._montar_dados_plano(ficha, "B2-FED4")
    finally:
        main.date = antigo
    fatias = []
    for sem in plano["dados_pdf"]:
        # a semana da prova fica fora: o volume dela conta so a
        # carga de treino e o dia da prova nao e distribuicao
        if any("PROVA" in (t.get("Treino", "")
                           + t.get("Estrutura", ""))
               for t in sem.get("treinos", [])):
            continue
        vol = sem.get("volume") or 0
        if not vol:
            continue
        kms = []
        for t in sem.get("treinos", []):
            m = re.search(r"([\d]+(?:[.,]\d+)?)\s*km",
                          t.get("Treino", ""))
            if m:
                kms.append(float(m.group(1).replace(",", ".")))
        if kms:
            fatias.append(max(kms) / vol)
    assert fatias, "plano de referencia sem semanas mensuraveis"
    maior_fatia = max(fatias)
    # o caso reproduz a classe medida: o longo entregue passa dos
    # 30% que o aviso antigo afirmava como teto
    assert maior_fatia > 0.30, maior_fatia
    for aviso in plano["avisos"]:
        for m in re.finditer(r"(?:limitado a|capped at)\s*(\d+)\s*%",
                             aviso):
            teto = int(m.group(1)) / 100
            assert maior_fatia <= teto + 1e-9, (aviso, maior_fatia)
