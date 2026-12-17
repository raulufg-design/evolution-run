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

_NAVY = (11, 42, 74)
_CYAN = (0, 176, 248)
_INK = (16, 35, 59)
_ZONE_STYLE = {
    "Z1": ("Z1 Cool-down", (134, 239, 172), (20, 83, 45)),
    "Z2": ("Z2 Easy / Long", (74, 222, 128), (20, 83, 45)),
    "Z3": ("Z3 Moderate", (253, 224, 71), (113, 63, 18)),
    "Z4": ("Z4 Threshold", (251, 191, 36), (120, 53, 15)),
    "Z5": ("Z5 Strong", (248, 113, 113), (127, 29, 29)),
    "Z6": ("Z6 Short strides", (239, 68, 68), (255, 255, 255)),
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


def _chart_png(volumes_mi: list[float]) -> bytes:
    fig, ax = plt.subplots(figsize=(7.2, 2.4), dpi=150)
    ax.bar(range(1, len(volumes_mi) + 1), volumes_mi, color="#00b0f8")
    ax.set_xticks(range(1, len(volumes_mi) + 1))
    ax.set_xlabel("Week")
    ax.set_ylabel("mi/week")
    ax.set_title("Weekly volume evolution")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _mini_chart_png(fractions: list[float]) -> bytes:
    fig, ax = plt.subplots(figsize=(2.1, 0.43), dpi=150)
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
                       blocos_grafico=None) -> dict:
    """Adapt the real PT engine plan to the EN PDF shape.

    ``plano`` is ``main._montar_dados_plano`` output; ``ficha`` is the
    internal PT FichaAluno (miles were converted at the EN edge).
    Neither input is mutated.
    """
    plano = copy.deepcopy(plano)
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
            treinos.append({
                "dia": _DAY_EN.get(dia_pt, dia_pt),
                "data": data_txt,
                "etiqueta": _label_en(
                    str(tr.get("Estrutura", "")), str(tr.get("Treino", "")),
                    ficha.dia_longo, dia_pt),
                "_estrutura_pt": str(tr.get("Estrutura", "")),
                "_bloco_prova": _bloco_prova_no_longo(
                    str(tr.get("Estrutura", ""))),
                "distancia_km": _parse_km(tr.get("Treino", "")),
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
        "Race strategy, sleep and contingency: keep goal pace "
        "controlled in the first third; in taper weeks, sleep and a "
        "regular schedule matter more than an extra workout; use "
        "only fuel you have tested in long runs; in heat, reduce "
        "goal pace and guide quality by effort/talk test; if you "
        "miss a workout, do not double the next one - follow the "
        "cycle.",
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
    pdf.set_auto_page_break(True, margin=12)

    # Cover letter (same opening as PT)
    pdf.add_page()
    pdf.set_fill_color(*_NAVY)
    pdf.rect(0, 0, 210, 297, "F")
    pdf.set_text_color(*_CYAN)
    pdf.set_font("helvetica", "B", 13)
    pdf.set_y(38)
    pdf.cell(0, 8, "RAUL ROMAO RUNNING COACHING", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("helvetica", "B", 27)
    pdf.ln(10)
    pdf.multi_cell(0, 13, "Your running\nplan", align="C")
    pdf.set_font("helvetica", "", 14)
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
    pdf.set_font("helvetica", "", 11)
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
        "Raul Romao - running coach\n"
        "CREF 12582-G/GO (Brazilian professional license) - marathon in 2:56:12 (Sao Paulo)")
    pdf.multi_cell(160, 6.5, carta, align="L")

    # Athlete data + important notice + zones + chart + strength
    pdf.add_page()
    pdf.set_fill_color(13, 13, 13)
    pdf.rect(0, 0, 210, 36, "F")
    pdf.set_y(12)
    pdf.set_font("helvetica", "B", 18)
    pdf.set_text_color(*_CYAN)
    pdf.cell(0, 10, "RAUL ROMAO RUNNING COACHING", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(18)
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(0, 5.8, "ATHLETE DATA:", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9.5)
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
    pdf.set_font("helvetica", "B", 9.5)
    pdf.cell(0, 5.4, "  IMPORTANT NOTICE - READ BEFORE TRAINING",
             fill=True, border="LTR", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 8.5)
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
        pdf.set_font("helvetica", "B", 11)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 6.5, "YOUR PACES - PACE AND TREADMILL SPEED:",
                 align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "B", 9)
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
        pdf.set_font("helvetica", "", 8.5)
        pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(
            0, 4.4,
            "Threshold (Z4) comes from your current time; race pace "
            "is the cycle goal - do not force threshold at race pace.",
            align="L")
        pdf.ln(2)

    volumes = [km_to_mi(float(s.get("volume_km", 0))) for s in semanas]
    if volumes:
        if pdf.get_y() > 200:
            pdf.add_page()
        pdf.image(io.BytesIO(_chart_png(volumes)),
                  x=pdf.l_margin + 11, y=pdf.get_y(), w=168)
        pdf.ln(61)
    pdf.set_font("helvetica", "B", 10)
    pdf.set_text_color(*_NAVY)
    pdf.cell(0, 5.8, "STRENGTH IN THE WEEK:", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.set_text_color(50, 50, 50)
    pdf.multi_cell(
        0, 4.9,
        plano.get("forca_texto") or (
            "Strength training: resistance work supports running "
            "economy and durability. Multi-joint exercises first "
            "with more volume; isolated work later with less. Keep "
            "strength away from the hardest quality day when "
            "possible. Joint pain is not a goal."),
        border=1, align="L")
    pdf.ln(3)
    pdf.set_text_color(0, 0, 0)

    # Weeks start on their own page, then continuous flow (PT packing)
    pdf.add_page()
    for semana in semanas:
        if pdf.get_y() > 235:
            pdf.add_page()
        pdf.set_fill_color(45, 45, 45)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("helvetica", "B", 10.5)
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
            pdf.set_font("helvetica", "", 8.5)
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
            pdf.set_font("helvetica", "", 8)
            pdf.multi_cell(
                0, 4.6,
                " Week distribution: "
                + _t(str(dist_txt)),
                fill=True, align="L")
        if semana.get("combustivel_longo"):
            pdf.set_fill_color(236, 253, 245)
            pdf.set_text_color(6, 78, 59)
            pdf.set_font("helvetica", "", 7.8)
            pdf.multi_cell(
                0, 4.2,
                " Long-run fuel: "
                + _t(str(semana["combustivel_longo"])),
                fill=True, align="L")
        pdf.set_text_color(0, 0, 0)
        for treino in semana.get("treinos", []):
            if pdf.get_y() > 268:
                pdf.add_page()
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(224, 242, 254)
            pdf.set_font("helvetica", "B", 8.6)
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
            linhas = treino.get("linhas")
            if not linhas:
                linhas = []
                for parte in ("aquecimento", "principal",
                              "desaquecimento"):
                    if treino.get(parte):
                        linhas.append(
                            _t(str(treino[parte])))
            for linha in linhas:
                pdf.set_font(
                    "helvetica",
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
    pdf.set_font("helvetica", "B", 13)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 8, "CYCLE SUMMARY - ALL WEEKS", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    dias_grade = ["Monday", "Tuesday", "Wednesday", "Thursday",
                  "Friday", "Saturday", "Sunday"]
    larg = (297 - 20 - 22) / 7
    pdf.set_x(pdf.l_margin)
    pdf.set_font("helvetica", "B", 8)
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
        pdf.set_font("helvetica", "B", 7.5)
        pdf.set_fill_color(224, 242, 254)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(
            22, 7.6,
            f"W{semana.get('numero', '')} - "
            f"{fmt_mi(float(semana.get('volume_km', 0)))}",
            border=1, fill=True, align="C")
        pdf.set_font("helvetica", "", 7.5)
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
    pdf.set_font("helvetica", "B", 13)
    pdf.set_text_color(*_NAVY)
    pdf.cell(0, 8, "FINAL NOTICES", align="L",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    pdf.set_font("helvetica", "", 8.5)
    pdf.set_text_color(50, 50, 50)
    for aviso in plano.get("avisos", []):
        pdf.multi_cell(0, 4.6, "- " + _t(str(aviso)),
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
