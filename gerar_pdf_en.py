"""English plan PDF generator (display layer over the PT engine).

Parity rule: same structure/order/quality as the PT PDF — cover
letter/how-to-read, athlete data, important notice, Z1-Z6 zones with
Pace min/mi and Speed mph labeled, weekly-volume chart in mi/week,
strength text below the chart, weeks in continuous flow (no page per
week, no large gaps), suggestion/distribution/fuel bands, workout
cards with label and mini-chart, Warm-up/Main set/Cool-down with
active recovery labeled, landscape cycle summary and final notices
gathered at the end. The engine computes in km/PT; conversion and
translation happen only here, at display time. The PT plan/ficha are
never mutated.
"""
from __future__ import annotations

import copy
import io
import os
import re
from datetime import timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from fpdf import FPDF

from i18n_en import fmt_mi, km_to_mi, translate_text
from trava_graficos import TRAVA_PYPLOT

_NAVY = (11, 42, 74)
_CYAN = (0, 176, 248)
_INK = (16, 35, 59)
_ZONE_STYLE = {
    "Z1": ("Z1 Cool-down", (134, 239, 172), (20, 83, 45)),
    "Z2": ("Z2 Easy / Long", (74, 222, 128), (20, 83, 45)),
    "Z3": ("Z3 Moderate", (253, 224, 71), (113, 63, 18)),
    "Z4": ("Z4 Threshold", (251, 191, 36), (120, 53, 15)),
    "Z5": ("Z5 Strong", (248, 113, 113), (127, 29, 29)),
    "Z6": ("Z6 Short reps", (239, 68, 68), (255, 255, 255)),
    "Alvo": ("Race pace", (56, 189, 248), (12, 74, 110)),
}
_DAY_EN = {
    "Segunda": "Monday", "Terça": "Tuesday", "Quarta": "Wednesday",
    "Quinta": "Thursday", "Sexta": "Friday", "Sábado": "Saturday",
    "Domingo": "Sunday",
}
_DAY_ORDER = {d: i for i, d in enumerate(
    ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado",
     "Domingo"])}


def _garantir_fontes():
    """Same font path as the PT generator (main.py `_garantir_fontes`):
    the repo stores only the .b64 of the subset DejaVu TTFs under
    fonts/; the .ttf is materialized on first use. Returns the fonts
    dir. Kept local because main.py imports this module (lazily) —
    importing main from here would be circular."""
    import base64

    pasta = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "fonts")
    for nome in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf",
                 "Inter-Regular.ttf", "Inter-Bold.ttf",
                 "Archivo-Bold.ttf", "Archivo-ExtraBold.ttf"):
        caminho = os.path.join(pasta, nome)
        if not os.path.exists(caminho):
            with open(caminho + ".b64", "r", encoding="ascii") as f:
                dados = base64.b64decode(f.read())
            with open(caminho, "wb") as f:
                f.write(dados)
    return pasta


def _limpar(texto):
    return (str(texto).replace("\u2014", "-").replace("\u2013", "-")
            .replace("\u00b7", "-").replace("\u2019", "'")
            .replace("\u201c", '"').replace("\u201d", '"'))


class _PDF(FPDF):
    def multi_cell(self, w, h=None, text="", *a, **k):
        self.set_x(self.l_margin)
        return super().multi_cell(w, h, _limpar(text), *a, **k)

    def cell(self, w=None, h=None, text="", *a, **k):
        return super().cell(w, h, _limpar(text), *a, **k)

    def footer(self):
        # Page numbering footer (Fase 2, Lote 2 — E2), mirroring PT:
        # discreet gray "Page X of Y" on every page but the cover.
        if self.page_no() <= 1:
            return
        self.set_y(-13)
        self.set_font("Inter", "", 7.5)
        self.set_text_color(120, 130, 140)
        self.cell(0, 6, f"Page {self.page_no()} of {{nb}}",
                  align="C")
        self.set_text_color(0, 0, 0)


def _fase_en(fase: str) -> str:
    """Phase band label for the chart, from the PT fase string."""
    f = str(fase or "")
    if "Polimento" in f or "Taper" in f:
        return "Taper"
    if "Espec" in f or "Specific" in f:
        return "Specific"
    return "Base"


def _chart_png(volumes_mi: list[float], fases=None) -> bytes:
    """Weekly volume chart mirroring the PT chart (Fase 2, Lote 2 —
    E3): same line+area style, phase bands and per-week value labels,
    with EN labels and miles. Before this lot the EN chart was a
    generic bar chart with no phases and no value labels."""
    with TRAVA_PYPLOT:  # B-1: pyplot global nao e thread-safe
        semanas = [f"W{i + 1}" for i in range(len(volumes_mi))]
        rotulos = [_fase_en(f) for f in (fases or [])]
        while len(rotulos) < len(volumes_mi):
            rotulos.append("Base")

        fig, ax = plt.subplots(figsize=(8.5, 3.0), dpi=180)
        try:
            fig.patch.set_facecolor("#ffffff")
            ax.set_facecolor("#f8fafc")

            x = list(range(len(semanas)))
            _cores_fase = {"Base": "#dbeafe", "Specific": "#fef3c7",
                           "Taper": "#ffedd5"}
            _inicio = 0
            for _i in range(1, len(rotulos) + 1):
                if _i == len(rotulos) or rotulos[_i] != rotulos[_inicio]:
                    _rotulo = rotulos[_inicio]
                    ax.axvspan(_inicio - .5, _i - .5,
                               color=_cores_fase[_rotulo], alpha=.55, zorder=0)
                    ax.text((_inicio + _i - 1) / 2,
                            max(volumes_mi) * 1.13 if volumes_mi else 1,
                            _rotulo, ha="center", fontsize=7.5,
                            fontweight="bold", color="#475569")
                    _inicio = _i
            # Bloco 2: linha e preenchimento no token de ação do design
            # system (decisão D-01) — os cianos antigos foram banidos da
            # vitrine no Bloco 1 e saem do gráfico.
            ax.plot(x, volumes_mi, color="#0b6fa4", linewidth=3.2, marker="o",
                    markersize=6.5, zorder=3)
            ax.fill_between(x, volumes_mi, color="#0b6fa4", alpha=0.38, zorder=2)
            # Side room so edge value labels never touch the plot border (E8).
            ax.set_xlim(-0.7, max(len(semanas) - 0.3, 0.7))

            for idx, rotulo in enumerate(rotulos):
                if rotulo == "Taper":
                    ax.scatter([x[idx]], [volumes_mi[idx]], color="#e07a00",
                               s=45, zorder=4)

            for idx, vol in enumerate(volumes_mi):
                txt = f"{vol:.1f}".rstrip("0").rstrip(".")
                ax.annotate(txt, (x[idx], volumes_mi[idx]), xytext=(0, 6),
                            textcoords="offset points", ha="center",
                            fontsize=7.5, fontweight="bold", color="#1e293b")

            ax.set_title("WEEKLY VOLUME EVOLUTION (MI / WEEK)", fontsize=9.5,
                         fontweight="bold", color="#0f172a", loc="left", pad=10)
            ax.set_xticks(x)
            ax.set_xticklabels(semanas, fontsize=7.5, color="#334155")
            ax.set_ylabel("Volume (mi)", fontsize=8, color="#334155")
            ax.tick_params(axis="y", labelsize=7.5, colors="#475569")
            ax.set_ylim(0, max(volumes_mi) * 1.22 if volumes_mi else 10)
            ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5,
                    color="#cbd5e1", zorder=1)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#cbd5e1")
            ax.spines["bottom"].set_color("#cbd5e1")
            plt.tight_layout()
            buf = io.BytesIO()
            plt.savefig(buf, format="png", dpi=180)
        finally:
            plt.close(fig)
        return buf.getvalue()


def _mini_chart_png(fractions: list[float]) -> bytes:
    with TRAVA_PYPLOT:  # B-1: pyplot global nao e thread-safe
        fig, ax = plt.subplots(figsize=(2.1, 0.43), dpi=150)
        try:
            left = 0.0
            colors = ["#7fd4fc", "#00b0f8", "#0b1f3a", "#ffd34d"]
            for i, frac in enumerate(fractions):
                ax.barh([0], [frac], left=left, color=colors[i % len(colors)])
                left += frac
            ax.set_xlim(0, max(left, 1))
            ax.axis("off")
            fig.tight_layout(pad=0)
            buf = io.BytesIO()
            fig.savefig(buf, format="png")
        finally:
            plt.close(fig)
        return buf.getvalue()


def _draw_mini_blocks(pdf, blocks, x0, y0, largura=54, altura=11):
    """PT mini-chart: zone-coloured blocks, width by km, height by zone."""
    if not blocks:
        return
    base = y0 + altura
    total = sum(float(b[0]) for b in blocks) or 1.0
    x = x0
    for largura_km, alt, cor in blocks:
        w = max(largura * float(largura_km) / total, 0.7)
        h = max(altura * float(alt), 0.9)
        pdf.set_fill_color(*cor)
        pdf.rect(x, base - h, max(w - 0.15, 0.55), h, "F")
        x += w
        if x > x0 + largura:
            break
    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.15)
    pdf.line(x0, base, x0 + largura, base)


def _parse_km(texto) -> float:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*km", str(texto or ""))
    return float(m.group(1).replace(",", ".")) if m else 0.0


def _race_km(texto) -> float:
    """Exact race distance for display (42 km label = marathon)."""
    km = _parse_km(texto)
    return {42.0: 42.195, 21.0: 21.0975}.get(km, km)


def _label_en(estrutura: str, treino: str, dia_longo: str, dia: str) -> str:
    e = (estrutura or "").lower()
    if "dia da prova" in e or "prova" in str(treino).lower():
        return "RACE"
    if _parse_km(treino) <= 0 or e.startswith("descanso"):
        return "REST"
    if "soltura" in e:
        return "SHAKEOUT"
    # Classificação a partir do próprio plano (paridade 17/12):
    # toda sessão de qualidade montada pelo cérebro tem a marca
    # estrutural "Aq progressivo" (montar_estrutura_qualidade);
    # textos leves/de base podem CITAR "tiro forte" numa negação
    # ("sem tiro forte...") e nunca são qualidade.
    if "aq progressivo" in e:
        return "QUALITY"
    if dia == dia_longo or e.startswith("longo") \
            or e.startswith("endurance"):
        return "LONG"
    if e.startswith("base inicial") or e.startswith("rodagem"):
        return "EASY"
    if any(k in e for k in ("limiar", "moderado", "tiros", "fartlek",
                            "forte", "vo2", "ritmo de prova", "z3",
                            "z4", "z5")):
        return "QUALITY"
    return "EASY"


def _bloco_prova_no_longo(estrutura: str) -> bool:
    """Longo com bloco em pace de prova: o cérebro conta essa
    sessão como a exposição de qualidade da semana (durabilidade),
    embora o rótulo do dia continue LONG."""
    e = (estrutura or "").lower()
    return e.startswith("longo") and "em pace de prova" in e


def _tempo_legivel(tempo: str) -> str:
    return str(tempo or "").strip()


def adaptar_plano_real(plano: dict, ficha, blocos_enxutos=None,
                       blocos_grafico=None, itens_estrategia=None) -> dict:
    """Adapt the real PT engine plan to the EN PDF shape.

    ``plano`` is ``main._montar_dados_plano`` output; ``ficha`` is the
    internal PT FichaAluno (miles were converted at the EN edge).
    Neither input is mutated.
    """
    plano = copy.deepcopy(plano)
    # Bloco 2 (F2): o nome exibido do caso canônico da vitrine é
    # localizado ("Atleta Exemplo" -> "Example Athlete"). Só o caso
    # canônico: nome real de comprador nunca é tocado.
    if getattr(ficha, "nome", None) == "Atleta Exemplo":
        ficha = copy.copy(ficha)
        ficha.nome = "Example Athlete"
    zonas_pt = plano.get("zonas") or {}
    data_prova = plano["data_prova"]
    inicio = plano["inicio_ciclo"]
    perfil = plano.get("perfil_info") or {}
    forca_rotulo = {
        "nao": "none", "vezes": "now and then", "1x": "1x/week",
        "2x_mais": "2x/week or more",
    }.get(getattr(ficha, "fortalecimento", None), "not reported")
    idade_txt = (f" - {ficha.idade} years old"
                 if getattr(ficha, "idade", None) else "")
    dias_en = [_DAY_EN.get(d, d) for d in ficha.dias_treino]
    atleta = {
        "Name": f"{ficha.nome}{idade_txt}",
        "Race/goal": (
            f"{fmt_mi(_race_km(ficha.distancia))} on "
            f"{data_prova.strftime('%m/%d/%Y')} - current time "
            f"{_tempo_legivel(ficha.tempo_atual)} - goal "
            f"{_tempo_legivel(ficha.tempo_alvo)}"),
        "Level": (
            f"{translate_text(str(ficha.experiencia))} - profile "
            f"{translate_text(str(perfil.get('perfil_nome', '')))}"),
        "Current volume": (
            f"{km_to_mi(float(ficha.volume_semanal)):.2f} mi/week - "
            f"{len(ficha.dias_treino)} days/week "
            f"({', '.join(dias_en)}) - long run on "
            f"{_DAY_EN.get(ficha.dia_longo, ficha.dia_longo)}"),
        "Cycle": (
            f"{inicio.strftime('%m/%d/%Y')} to "
            f"{data_prova.strftime('%m/%d/%Y')} - "
            f"{plano['semanas_totais']} weeks (taper of "
            f"{plano['polimento_semanas']}, counting race week) - "
            f"current strength: {forca_rotulo}"),
    }
    zonas = {}
    for chave in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
        if zonas_pt.get(chave):
            zonas[chave] = translate_text(str(zonas_pt[chave]))

    avisos_topo = []
    if perfil.get("travas"):
        avisos_topo.append(
            "Safety adjustment: " + "; ".join(
                translate_text(str(t)) for t in perfil["travas"]) + ".")
    for aviso in plano.get("avisos") or []:
        if plano.get("aviso_ciclo_longo") and str(aviso).startswith(
                "Ciclo maior que 24 semanas"):
            continue
        avisos_topo.append(translate_text(str(aviso)))
    if plano.get("aviso_ciclo_longo"):
        avisos_topo.append(
            "Cycle longer than 24 weeks: this plan covers the first "
            f"24 weeks ({inicio.strftime('%m/%d/%Y')} to "
            f"{plano['fim_exibicao'].strftime('%m/%d/%Y')}), WITHOUT "
            "the taper and WITHOUT race week. From "
            f"{plano['data_novo_ciclo'].strftime('%m/%d/%Y')}, "
            "generate the new cycle with a new code.")
    avisos_topo.append(
        "Easy days are truly easy and the day before the long run is "
        "protected. Pain that changes your stride, chest pain, "
        "dizziness or palpitations: stop and seek professional "
        "evaluation.")

    semanas = []
    combustivel_anterior = 0
    for sem in plano.get("dados_pdf") or []:
        resumo = sem.get("resumo_8020") or {}
        combustivel = ""
        alvo_g = (resumo.get("combustivel_longo") or {}).get(
            "alvo_g_h") or 0
        if alvo_g and alvo_g != combustivel_anterior:
            combustivel = (
                f"aim for ~{alvo_g} g/hour of carbohydrate, only what "
                "you tolerate and have already tested.")
        combustivel_anterior = alvo_g or combustivel_anterior
        treinos = []
        for tr in sem.get("treinos") or []:
            dia_pt = str(tr.get("Dia", "")).split(" —")[0].strip()
            data_txt = ""
            if sem.get("inicio_semana") and dia_pt in _DAY_ORDER:
                data_txt = (
                    sem["inicio_semana"]
                    + timedelta(days=_DAY_ORDER[dia_pt])
                ).strftime("%m/%d")
            if blocos_enxutos is not None:
                linhas_pt = blocos_enxutos(
                    tr.get("Estrutura", ""), tr.get("Treino", ""),
                    zonas_pt.get("Z2"), p_z6=zonas_pt.get("Z6"),
                    fase=sem.get("fase"), p_z5=zonas_pt.get("Z5"))
            else:
                linhas_pt = [str(tr.get("Estrutura", ""))]
            linhas = [translate_text(str(linha)) for linha in linhas_pt]
            etiqueta = _label_en(
                str(tr.get("Estrutura", "")), str(tr.get("Treino", "")),
                ficha.dia_longo, dia_pt)
            treinos.append({
                "dia": _DAY_EN.get(dia_pt, dia_pt),
                "data": data_txt,
                "etiqueta": etiqueta,
                "_estrutura_pt": str(tr.get("Estrutura", "")),
                "_bloco_prova": _bloco_prova_no_longo(
                    str(tr.get("Estrutura", ""))),
                # FB-C3 (Fase Brutal 22/12): a sessão da prova exibe a
                # distância EXATA da prova (42,195/21,0975 km), como a
                # capa e os dados do atleta já faziam via _race_km —
                # o _parse_km do texto ("42 km") rendia 26.10 mi no
                # cartão do dia e no resumo do ciclo (correto: 26.22).
                # Distâncias de TREINO seguem o valor do texto.
                "distancia_km": (
                    _race_km(ficha.distancia) if etiqueta == "RACE"
                    else _parse_km(tr.get("Treino", ""))),
                "linhas": linhas,
                "mini_blocos": (
                    blocos_grafico(tr.get("Estrutura", ""))
                    if blocos_grafico is not None else []),
            })
        # Reconciliação com a contagem 80/20 do cérebro (paridade
        # 17/12): exposições de qualidade exibidas na semana =
        # QUALITY + longo com bloco de prova (LONG) devem igualar
        # resumo_8020.estimulos_qualidade do próprio plano.
        esperado = int(resumo.get("estimulos_qualidade") or 0)

        def _exposicoes():
            return sum(
                1 for t in treinos
                if t["etiqueta"] == "QUALITY"
                or (t["etiqueta"] == "LONG" and t["_bloco_prova"]))

        while _exposicoes() > esperado:
            alvo = next(
                (t for t in reversed(treinos)
                 if t["etiqueta"] == "QUALITY"
                 and "aq progressivo" not in t["_estrutura_pt"].lower()),
                None)
            if alvo is None:
                break
            alvo["etiqueta"] = "EASY"
        while _exposicoes() < esperado:
            alvo = next(
                (t for t in treinos
                 if t["etiqueta"] in ("EASY", "SHAKEOUT")
                 and any(k in t["_estrutura_pt"].lower() for k in (
                     "aq progressivo", "limiar", "moderado", "tiros",
                     "fartlek", "vo2", "ritmo de prova", "blocos",
                     "ativação"))),
                None)
            if alvo is None:
                break
            alvo["etiqueta"] = "QUALITY"
        for t in treinos:
            t.pop("_estrutura_pt", None)
            t.pop("_bloco_prova", None)
        semanas.append({
            "numero": sem.get("semana"),
            "fase": translate_text(str(sem.get("fase", ""))),
            "volume_km": float(sem.get("volume") or 0),
            "inicio": sem.get("inicio_semana"),
            "sugestao": translate_text(str(sem.get("intencao", ""))),
            "distribuicao_texto": translate_text(
                str(resumo.get("distribuicao_texto", ""))),
            "combustivel_longo": combustivel,
            "treinos": treinos,
        })

    forca_texto = ""
    if semanas:
        primeiro_resumo = (
            (plano.get("dados_pdf") or [{}])[0].get("resumo_8020")
            or {})
        modulo = (primeiro_resumo.get("modulo_forca") or {}).get(
            "texto", "")
        forca = getattr(ficha, "fortalecimento", None)
        if forca == "2x_mais":
            prefixo = ("You reported strength 2x/week or more: keep "
                       "it, away from the quality day and the day "
                       "before the long run. ")
        elif forca == "1x":
            prefixo = ("You reported strength 1x/week: keep that day "
                       "and, if energy remains in base, add the "
                       "module's second session. ")
        else:
            prefixo = ""
        sufixo = ("" if forca in ("1x", "2x_mais")
                  else " Joint pain is not a goal.")
        forca_texto = prefixo + translate_text(str(modulo)) + sufixo

    # Bloco 2 (F-ED2): o bloco de estratégia do EN nasce da MESMA
    # fonte de itens do PT (main._itens_estrategia_finais, injetada
    # pelo chamador ou importada tardiamente — quando o adaptar
    # roda, main já está carregado em todos os caminhos reais).
    # Antes era um parágrafo único comprimido, sem a progressão de
    # carboidrato, a meta de processo e o repetir-a-semana do PT.
    if itens_estrategia is None:
        from main import _itens_estrategia_finais
        itens_estrategia = _itens_estrategia_finais(ficha)
    _ROTULOS_ESTRATEGIA_EN = {
        "Prova": "Race", "Sono e rotina": "Sleep and routine",
        "Combustível": "Fuel", "Calor": "Heat", "Âncoras": "Anchors",
        "Contingência": "Contingency",
    }
    _estrategia_en = (
        "Race strategy, sleep and contingency:\n" + "\n".join(
            f"- {_ROTULOS_ESTRATEGIA_EN[rotulo]}: "
            f"{translate_text(corpo)}"
            for rotulo, corpo in itens_estrategia))

    avisos_finais = [
        "Take this cycle to your calendar and watch: on the same "
        "page where you generated this plan, with the same code and "
        "name, download the same cycle in other formats at no extra "
        "code cost: (1) cycle calendar (.ics, with reminders) for "
        "Google Calendar/Apple/Outlook; (2) Garmin workout files "
        "(.FIT) - copy by USB to the watch GARMIN/NewFiles folder "
        "and check the steps before running (Garmin Connect does "
        "not import planned workouts by file; compatibility varies "
        "by model/firmware); (3) the guided COROS sheet, with order, "
        "duration and pace for each step to build in the app/Training "
        "Hub and sync (COROS does not import planned workout files - "
        "that is why it is a build sheet, not a file). It is the "
        "specific cycle you bought, only in another format.",
        _estrategia_en,
        "Safety guidance and warning signs: expected sensations "
        "include proportional breathlessness, fatigue and/or "
        "temporary muscle burn in threshold work and repetitions, "
        "and mild initial stiffness that eases with the warm-up. "
        "Pay closer attention to abnormal palpitations, chest pain "
        "or tightness, dizziness, sudden malaise, or acute/recurring "
        "joint or muscle pain that changes your biomechanics/stride. "
        "In those cases, stop or adapt the workout and seek a "
        "doctor, physiotherapist and your physical-education "
        "professional. Physiological durability takes time to adapt. "
        "Respect the loads.",
        "Weekly readiness checklist: before the quality workout and "
        "the long run, mentally check sufficient sleep; pain that "
        "does not change your stride; easy days truly easy by "
        "perceived effort; fuel tested in the previous long run; "
        "shoes/clothing and route defined. If two signs are bad, "
        "reduce the day's workout and do not compensate later. This "
        "checklist helps you execute the cycle; it does not replace "
        "professional evaluation or promise individual adaptation. "
        "On race eve: bib number, shoes, fuel already trained, "
        "wake-up time, known breakfast and controlled pace in the "
        "first miles.",
        "15-day money-back guarantee. 18+ only. If you feel pain, "
        "stop and seek medical advice. Single training cycle: no "
        "check-in and no mid-cycle readjustment.",
    ]
    return {
        "_en_ready": True,
        "atleta": atleta,
        "nome": ficha.nome,
        "distancia_km": _race_km(ficha.distancia),
        "data_prova": data_prova,
        "semanas_totais": plano["semanas_totais"],
        "perfil_nome": translate_text(
            str(perfil.get("perfil_nome", ""))),
        "zonas": zonas,
        "avisos_topo": avisos_topo,
        "forca_texto": forca_texto,
        "semanas": semanas,
        "avisos": avisos_finais,
    }


def _render_pdf_en(plano: dict) -> bytes:
    _en_ready = bool(plano.get("_en_ready"))

    def _t(texto):
        texto = str(texto)
        return texto if _en_ready else translate_text(texto)

    atleta = plano.get("atleta", {})
    semanas = plano.get("semanas", [])
    pdf = _PDF()
    # Single typeface PT x EN (Item 4, E5): register the same fonts as
    # the PT generator does, so both PDFs render in the same font.
    _fonts_dir = _garantir_fontes()
    pdf.add_font("DejaVu", "", os.path.join(_fonts_dir, "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B",
                 os.path.join(_fonts_dir, "DejaVuSans-Bold.ttf"))
    pdf.add_font("Inter", "", os.path.join(_fonts_dir, "Inter-Regular.ttf"))
    pdf.add_font("Inter", "B", os.path.join(_fonts_dir, "Inter-Bold.ttf"))
    pdf.add_font("Archivo", "", os.path.join(_fonts_dir, "Archivo-Bold.ttf"))
    pdf.add_font("Archivo", "B", os.path.join(_fonts_dir, "Archivo-ExtraBold.ttf"))
    pdf.set_auto_page_break(True, margin=15)

    # Cover letter (same opening as PT)
    pdf.add_page()
    pdf.set_fill_color(*_NAVY)
    pdf.rect(0, 0, 210, 297, "F")
    pdf.set_text_color(*_CYAN)
    pdf.set_font("Archivo", "B", 13)
    pdf.set_y(38)
    pdf.cell(0, 8, "RAUL ROMAO RUNNING COACHING", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Archivo", "B", 27)
    pdf.ln(10)
    pdf.multi_cell(0, 13, "Your running\nplan", align="C")
    pdf.set_font("Archivo", "", 14)
    pdf.ln(4)
    nome = plano.get("nome") or atleta.get("Name", "")
    data_prova = plano.get("data_prova")
    data_txt = (data_prova.strftime("%m/%d/%Y")
                if hasattr(data_prova, "strftime") else "")
    dist_txt = (fmt_mi(float(plano["distancia_km"]))
                if plano.get("distancia_km") else "")
    pdf.multi_cell(
        0, 8,
        f"{nome}\n{dist_txt} - race on {data_txt}\n"
        f"{plano.get('semanas_totais', len(semanas))} weeks - profile "
        f"{plano.get('perfil_nome', '')}",
        align="C")
    pdf.ln(14)
    pdf.set_x(25)
    pdf.set_font("Inter", "", 11)
    carta = (
        "Hello! This is your specific cycle, built from where you are now: "
        "your real days, your current time, your volume and your "
        "safety locks. Zones come from your fitness today. Keep easy "
        "days truly easy, protect the day before the long run and, "
        "if pain appears, reduce and seek professional evaluation. "
        "Have a great race!\n\n"
        "How to read each workout: distance and intensity, then "
        "Pace in min/mi and Speed in mph for the treadmill. Each "
        "quality workout has only Warm-up, Main set and Cool-down. "
        "In repetitions, rest is written with time and how to rest: "
        "standing or walking, or jogging easy at the indicated easy "
        "pace.\n\n"
        "Raul Romao - running coach - I've run many marathons\n"
        "CREF 12582-G/GO (Brazilian professional license)")
    pdf.multi_cell(160, 6.5, carta, align="L")

    # Athlete data + important notice + zones + chart + strength.
    # No brand band on this page (Fase 2, Lote 2 — E4): the PT data
    # page opens straight at the athlete data; EN mirrors it now.
    pdf.add_page()
    pdf.set_y(pdf.t_margin)
    pdf.set_text_color(*_CYAN)
    pdf.set_font("Inter", "B", 12)
    pdf.cell(0, 5.8, "ATHLETE DATA:", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Inter", "", 9.5)
    pdf.set_text_color(40, 40, 40)
    info = "\n".join(
        f"{_t(str(k))}: {_t(str(v))}"
        for k, v in atleta.items())
    pdf.multi_cell(0, 4.9, info, border=1, align="L")
    pdf.ln(1.8)

    avisos_topo = plano.get("avisos_topo") or [
        "For runners 18+ only. If you feel pain, stop and seek "
        "medical advice. Single training cycle: no check-in and no "
        "mid-cycle readjustment."]
    pdf.set_fill_color(254, 243, 199)
    pdf.set_draw_color(217, 119, 6)
    pdf.set_line_width(0.7)
    pdf.set_text_color(146, 64, 14)
    pdf.set_font("Inter", "B", 9.5)
    pdf.cell(0, 5.4, "  IMPORTANT NOTICE - READ BEFORE TRAINING",
             fill=True, border="LTR", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Inter", "", 8.5)
    pdf.set_text_color(120, 53, 15)
    for aviso in avisos_topo:
        pdf.multi_cell(0, 4.3, f"  - {_t(str(aviso))}",
                       fill=True, border="LR", align="L")
    pdf.cell(0, 1.2, "", fill=True, border="LBR",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_line_width(0.2)
    pdf.set_draw_color(0, 0, 0)
    pdf.ln(1.8)

    zonas = plano.get("zonas", {})
    if zonas:
        pdf.set_font("Inter", "B", 11)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 6.5, "YOUR PACES - PACE AND TREADMILL SPEED:",
                 align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Inter", "B", 9)
        for chave in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
            if chave not in zonas:
                continue
            rotulo, fundo, texto = _ZONE_STYLE[chave]
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(*fundo)
            pdf.set_text_color(*texto)
            pdf.cell(48, 5.2, f" {rotulo}", border=1, fill=True,
                     align="L")
            pdf.cell(142, 5.2,
                     f" {_t(str(zonas[chave]))}",
                     border=1, fill=True, align="L",
                     new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Inter", "", 8.5)
        pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(
            0, 4.4,
            "Threshold (Z4) comes from your current time; race pace "
            "is the cycle goal - do not force threshold at race pace.",
            align="L")
        pdf.ln(2)

    # Strength text first (Fase 2, Lote 2 — E7): chart + strength
    # are kept together as one block when the break is decided,
    # measuring the real box height (dry-run) like the PT path.
    _forca_txt = plano.get("forca_texto") or (
        "Strength training: resistance work supports running "
        "economy and durability. Multi-joint exercises first "
        "with more volume; isolated work later with less. Keep "
        "strength away from the hardest quality day when "
        "possible. Joint pain is not a goal.")
    pdf.set_font("Inter", "", 9)
    _alt_forca = pdf.multi_cell(0, 4.9, _forca_txt, dry_run=True,
                                output="HEIGHT")
    volumes = [km_to_mi(float(s.get("volume_km", 0))) for s in semanas]
    if volumes:
        if pdf.get_y() + 61 + 5.8 + _alt_forca + 3 > 282:
            pdf.add_page()
        pdf.image(io.BytesIO(_chart_png(
            volumes, [str(s.get("fase", "")) for s in semanas])),
                  x=pdf.l_margin + 11, y=pdf.get_y(), w=168)
        pdf.ln(61)
    if pdf.get_y() + 5.8 + _alt_forca + 3 > 282:
        pdf.add_page()
    pdf.set_font("Inter", "B", 10)
    pdf.set_text_color(*_NAVY)
    pdf.cell(0, 5.8, "STRENGTH IN THE WEEK:", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Inter", "", 9)
    pdf.set_text_color(50, 50, 50)
    pdf.multi_cell(0, 4.9, _forca_txt, border=1, align="L")
    pdf.ln(3)
    pdf.set_text_color(0, 0, 0)

    # Weeks start on their own page, then continuous flow (PT packing)
    pdf.add_page()
    for semana in semanas:
        # Week header never orphaned at the page foot (Fase 2,
        # Lote 2 — E1b), mirroring PT: with whole cards, the header
        # block must fit together with the FIRST card, whose real
        # height is measured here (dry-run).
        _alt_primeiro = 0.0
        _treinos_sem = semana.get("treinos", [])
        if _treinos_sem:
            _linhas0 = _treinos_sem[0].get("linhas")
            if not _linhas0:
                _linhas0 = []
                for _parte in ("aquecimento", "principal",
                               "desaquecimento"):
                    if _treinos_sem[0].get(_parte):
                        _linhas0.append(
                            _t(str(_treinos_sem[0][_parte])))
            _alt_primeiro = 8.6 + 1.1
            for _linha0 in _linhas0:
                pdf.set_font(
                    "Inter",
                    "B" if str(_linha0).rstrip().endswith(":") else "",
                    9)
                _alt_primeiro += pdf.multi_cell(
                    0, 4.9, f"  {_t(str(_linha0))}", dry_run=True,
                    output="HEIGHT")
        if pdf.get_y() > 235 or (
                _alt_primeiro
                and pdf.get_y() + 24 + _alt_primeiro > 282
                and 24 + _alt_primeiro <= 268):
            pdf.add_page()
        pdf.set_fill_color(45, 45, 45)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Inter", "B", 10.5)
        inicio = semana.get("inicio")
        datas = ""
        if inicio is not None and hasattr(inicio, "strftime"):
            datas = (
                f" | {inicio.strftime('%m/%d/%Y')} to "
                f"{(inicio + timedelta(days=6)).strftime('%m/%d/%Y')}")
        titulo = (
            f" WEEK {semana.get('numero', '')} - "
            f"{_t(str(semana.get('fase', '')))} | Volume: "
            f"{fmt_mi(float(semana.get('volume_km', 0)))}{datas}")
        pdf.cell(0, 6.6, titulo, fill=True, align="L",
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(_INK[0], _INK[1], _INK[2])
        if semana.get("sugestao"):
            pdf.set_fill_color(254, 249, 195)
            pdf.set_text_color(113, 63, 18)
            pdf.set_font("Inter", "", 8.5)
            pdf.multi_cell(
                0, 5.0,
                " " + _t(str(semana["sugestao"])),
                fill=True, align="L")
        dist_txt = semana.get("distribuicao_texto")
        if not dist_txt and isinstance(semana.get("distribuicao"), dict):
            dist_txt = " - ".join(
                f"{_t(str(k))} {v}"
                for k, v in semana["distribuicao"].items())
        if dist_txt:
            pdf.set_fill_color(241, 245, 249)
            pdf.set_text_color(71, 85, 105)
            pdf.set_font("Inter", "", 8)
            pdf.multi_cell(
                0, 4.6,
                " Week distribution: "
                + _t(str(dist_txt)),
                fill=True, align="L")
        if semana.get("combustivel_longo"):
            pdf.set_fill_color(236, 253, 245)
            pdf.set_text_color(6, 78, 59)
            pdf.set_font("Inter", "", 7.8)
            pdf.multi_cell(
                0, 4.2,
                " Long-run fuel: "
                + _t(str(semana["combustivel_longo"])),
                fill=True, align="L")
        pdf.set_text_color(0, 0, 0)
        for treino in semana.get("treinos", []):
            linhas = treino.get("linhas")
            if not linhas:
                linhas = []
                for parte in ("aquecimento", "principal",
                              "desaquecimento"):
                    if treino.get(parte):
                        linhas.append(
                            _t(str(treino[parte])))
            # Whole card on one page (Fase 2, Lote 2 — E1), same
            # rule as PT: measure the real card height (header +
            # dry-run lines + closing strip) and break BEFORE it
            # when it does not fit here but fits on a fresh page.
            _alt_cartao = 8.6 + 1.1
            for _linha in linhas:
                pdf.set_font(
                    "Inter",
                    "B" if str(_linha).rstrip().endswith(":") else "",
                    9)
                _alt_cartao += pdf.multi_cell(
                    0, 4.9, f"  {_t(str(_linha))}", dry_run=True,
                    output="HEIGHT")
            if pdf.get_y() > 268 or (
                    pdf.get_y() + _alt_cartao > 282
                    and _alt_cartao <= 268):
                pdf.add_page()
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(224, 242, 254)
            pdf.set_font("Inter", "B", 8.6)
            pdf.set_text_color(0, 0, 0)
            etiqueta = _t(
                str(treino.get("etiqueta", ""))).upper()
            distancia = float(treino.get("distancia_km", 0) or 0)
            vol_txt = "REST" if distancia <= 0 else fmt_mi(distancia)
            data_txt = (f" {treino['data']}"
                        if treino.get("data") else "")
            cab = (f" {_t(str(treino.get('dia', '')))}"
                   f"{data_txt} - {etiqueta} - {vol_txt}")
            y_cab = pdf.get_y()
            pdf.cell(124, 8.6, cab, fill=True, align="L", border="LT")
            pdf.set_fill_color(255, 255, 255)
            pdf.cell(66, 8.6, "", fill=True, border="TR",
                     new_x="LMARGIN", new_y="NEXT")
            if treino.get("mini_blocos"):
                _draw_mini_blocks(
                    pdf, treino["mini_blocos"],
                    pdf.l_margin + 124, y_cab + 1.2)
            elif distancia > 0:
                pdf.image(
                    io.BytesIO(_mini_chart_png(
                        treino.get("mini_grafico") or [0.2, 0.6, 0.2])),
                    x=pdf.l_margin + 124, y=y_cab + 1.2, w=54, h=11)
                pdf.set_y(y_cab + 8.6)
            for linha in linhas:
                pdf.set_font(
                    "Inter",
                    "B" if str(linha).rstrip().endswith(":") else "",
                    9)
                pdf.multi_cell(
                    0, 4.9, f"  {_t(str(linha))}",
                    align="L", border="LR")
            pdf.cell(0, 1.1, "", border="LBR",
                     new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2.2)

    # Landscape cycle summary (same as PT)
    pdf.add_page(orientation="L")
    pdf.set_fill_color(13, 13, 13)
    pdf.rect(0, 0, 297, 22, "F")
    pdf.set_y(6)
    pdf.set_font("Archivo", "B", 13)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 8, "CYCLE SUMMARY - ALL WEEKS", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    dias_grade = ["Monday", "Tuesday", "Wednesday", "Thursday",
                  "Friday", "Saturday", "Sunday"]
    larg = (297 - 20 - 22) / 7
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Inter", "B", 8)
    pdf.set_fill_color(*_NAVY)
    pdf.cell(22, 6, "Week", border=1, fill=True, align="C")
    for dia in dias_grade:
        pdf.cell(larg, 6, dia, border=1, fill=True, align="C")
    pdf.ln()
    for semana in semanas:
        if pdf.get_y() > 192:
            pdf.add_page(orientation="L")
        por_dia = {}
        for treino in semana.get("treinos", []):
            por_dia[_t(str(treino.get("dia", "")))] = treino
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", "B", 7.5)
        pdf.set_fill_color(224, 242, 254)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(
            22, 7.6,
            f"W{semana.get('numero', '')} - "
            f"{fmt_mi(float(semana.get('volume_km', 0)))}",
            border=1, fill=True, align="C")
        pdf.set_font("Inter", "", 7.5)
        for dia in dias_grade:
            treino = por_dia.get(dia)
            if not treino or float(
                    treino.get("distancia_km", 0) or 0) <= 0:
                pdf.set_fill_color(241, 245, 249)
                pdf.cell(larg, 7.6, "Rest", border=1, fill=True,
                         align="C")
            else:
                etiqueta = str(treino.get("etiqueta", "")).upper()
                pdf.set_fill_color(
                    (254, 249, 195) if etiqueta in ("QUALITY",)
                    else (220, 252, 231)
                    if etiqueta in ("LONG", "RACE")
                    else (255, 255, 255))
                rotulo = (
                    fmt_mi(float(treino["distancia_km"]))
                    if etiqueta == "RACE" else
                    f"{fmt_mi(float(treino['distancia_km']))} "
                    f"{etiqueta.lower()}")
                pdf.cell(larg, 7.6, rotulo, border=1, fill=True,
                         align="C")
        pdf.ln()

    # Final notices gathered at the end (last section, own page)
    pdf.add_page()
    pdf.set_font("Archivo", "B", 13)
    pdf.set_text_color(*_NAVY)
    pdf.cell(0, 8, "FINAL NOTICES", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    pdf.set_font("Inter", "", 8.5)
    pdf.set_text_color(50, 50, 50)
    for aviso in plano.get("avisos", []):
        # Section headings on the final page (Fase 2, Lote 2 — E9),
        # mirroring the PT hierarchy: the notice's own lead-in label
        # ("Race strategy, sleep and contingency:" etc.) becomes a
        # bold heading above the box — navy, red for safety. Same
        # words, only the hierarchy changes; notices without a
        # lead-in label keep the plain boxed rendering.
        _texto = _t(str(aviso))
        _m = re.match(r"^([^:]{3,60}):\s+(.+)$", _texto, flags=re.S)
        if _m and "." not in _m.group(1):
            _rotulo, _corpo = _m.group(1), _m.group(2)
            pdf.set_font("Inter", "B", 10)
            if _rotulo.lower().startswith("safety"):
                pdf.set_text_color(180, 25, 25)
            else:
                pdf.set_text_color(*_NAVY)
            pdf.cell(0, 6.5, _rotulo + ":", align="L",
                     new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Inter", "", 8.5)
            pdf.set_text_color(50, 50, 50)
            # Bloco 2 (F-ED3): corpo com itens "- Rótulo: ..." (o
            # bloco de estratégia, F-ED2) renderiza item a item —
            # rótulo em negrito + corpo em caixa, com respiro —
            # espelhando o render PT dos avisos finais. Os demais
            # avisos seguem no parágrafo único de sempre.
            _itens = re.findall(r"^- ([^:]{2,40}): (.+)$", _corpo,
                                flags=re.M)
            if len(_itens) >= 3 and _corpo.lstrip().startswith("- "):
                for _rot, _corp in _itens:
                    pdf.set_font("Inter", "B", 8.5)
                    pdf.set_text_color(*_NAVY)
                    pdf.cell(0, 4.6, _rot + ":", align="L",
                             new_x="LMARGIN", new_y="NEXT")
                    pdf.set_font("Inter", "", 8.5)
                    pdf.set_text_color(50, 50, 50)
                    pdf.multi_cell(0, 4.6, _corp, border=1, align="L")
                    pdf.ln(1.2)
            else:
                pdf.multi_cell(0, 4.6, _corpo, border=1, align="L")
        else:
            pdf.multi_cell(0, 4.6, "- " + _texto,
                           border=1, align="L")
        pdf.ln(2)
    return bytes(pdf.output())


def gerar_pdf_en_bytes(plano: dict) -> bytes:
    """Render an adapted EN plan dict to PDF bytes."""
    return _render_pdf_en(copy.deepcopy(plano))


def gerar_pdf_en(plano: dict, destino: str = "plan-en.pdf") -> str:
    """Render an EN PDF from an adapted plan dict (display only)."""
    with open(destino, "wb") as arquivo:
        arquivo.write(_render_pdf_en(copy.deepcopy(plano)))
    return os.path.abspath(destino)
