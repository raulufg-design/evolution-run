"""English plan PDF generator (display layer over the PT engine).

Rebuilt fresh in the official repository (2026-12-17) following the
approved parity rule: same structure and order as the PT PDF — cover
with welcome/how-to-read, athlete data, important notice, Z1–Z6
zones with Pace min/mi and Speed mph labeled, weekly-volume chart in
mi/week, strength text below the chart, weeks in continuous flow
(no page per week, no large gaps), suggestion/distribution/fuel
bands, workout cards with label and mini-chart, Warm-up/Main set/
Cool-down with active recovery labeled, final notices gathered on
the last page. The engine still computes in km; conversion happens
only here, at display time. Dormant until EN is activated.
"""
from __future__ import annotations

import io
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from fpdf import FPDF


def _limpar(texto):
    return (str(texto).replace("\u2014", "-").replace("\u2013", "-")
            .replace("\u00b7", "-").replace("\u2019", "'"))

from i18n_en import fmt_mi, km_to_mi, translate_text

_NAVY = (11, 31, 58)
_CYAN = (0, 176, 248)
_INK = (16, 35, 59)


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


def gerar_pdf_en(plano: dict, destino: str = "plan-en.pdf") -> str:
    """Render an EN PDF from a PT-shaped plan dict (display only)."""
    atleta = plano.get("atleta", {})
    semanas = plano.get("semanas", [])
    pdf = _PDF()
    pdf.set_auto_page_break(True, margin=16)

    # Cover / welcome / how to read / authorship
    pdf.add_page()
    pdf.set_fill_color(*_NAVY)
    pdf.rect(0, 0, 210, 40, "F")
    pdf.set_text_color(*_CYAN)
    pdf.set_font("helvetica", "B", 19)
    pdf.set_y(12)
    pdf.cell(0, 9, "Personalized Running Plan", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 11)
    pdf.cell(0, 7, "Raul Romao - Running coach - CREF 12582-G/GO",
             align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*_INK)
    pdf.set_y(50)
    pdf.set_font("helvetica", "B", 13)
    pdf.multi_cell(0, 7, "Welcome")
    pdf.set_font("helvetica", "", 11)
    pdf.multi_cell(0, 6,
                   "This cycle was built from your data. Each workout "
                   "has exactly three parts: Warm-up, Main set and "
                   "Cool-down. Labels show intent: EASY, MODERATE, "
                   "QUALITY, LONG, SHAKEOUT, RACE. Miles first; "
                   "Pace min/mi and Speed mph labeled.")
    pdf.ln(3)
    pdf.set_font("helvetica", "B", 13)
    pdf.multi_cell(0, 7, "Athlete data")
    pdf.set_font("helvetica", "", 11)
    for chave, valor in atleta.items():
        pdf.multi_cell(0, 6, f"{translate_text(str(chave))}: "
                              f"{translate_text(str(valor))}")
    pdf.ln(3)
    pdf.set_font("helvetica", "B", 13)
    pdf.multi_cell(0, 7, "Important notice before training")
    pdf.set_font("helvetica", "", 11)
    pdf.multi_cell(0, 6,
                   "For runners 18+ only. If you feel pain, stop and "
                   "seek medical advice. Single training cycle: no "
                   "check-in and no mid-cycle readjustment.")

    # Zones + evolution chart + strength below the chart
    zonas = plano.get("zonas", {})
    if zonas:
        pdf.ln(4)
        pdf.set_font("helvetica", "B", 13)
        pdf.multi_cell(0, 7, "Pace zones")
        pdf.set_font("helvetica", "", 11)
        for nome, valor in zonas.items():
            pdf.multi_cell(0, 6, f"{nome}: {translate_text(str(valor))}")
    volumes = [km_to_mi(float(s.get("volume_km", 0))) for s in semanas]
    if volumes:
        pdf.ln(4)
        img = io.BytesIO(_chart_png(volumes))
        pdf.image(img, w=170)
        pdf.set_x(pdf.l_margin)
        pdf.ln(2)
        pdf.set_font("helvetica", "", 11)
        pdf.multi_cell(0, 6,
                       "Strength training: resistance work supports "
                       "running economy and durability. Multi-joint "
                       "exercises first with more volume; isolated "
                       "work later with less. Keep strength away "
                       "from the hardest quality day when possible.")

    # Weeks in continuous flow (same packing as PT: no page per week)
    for semana in semanas:
        if pdf.get_y() > 238:  # anti-orphan: week header + first card
            pdf.add_page()
        pdf.ln(5)
        pdf.set_fill_color(*_NAVY)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("helvetica", "B", 12)
        titulo = (f"Week {semana.get('numero', '')} - "
                  f"{translate_text(str(semana.get('fase', '')))} - "
                  f"{fmt_mi(float(semana.get('volume_km', 0)))}")
        pdf.cell(0, 8, titulo, fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(*_INK)
        # Suggestion band (yellow), distribution band, long-run fuel band
        pdf.set_fill_color(255, 243, 180)
        pdf.set_font("helvetica", "", 10)
        pdf.multi_cell(0, 6, "Suggestion: "
                       + translate_text(str(semana.get("sugestao", ""))),
                       fill=True)
        dist = semana.get("distribuicao", {})
        if dist:
            pdf.multi_cell(0, 6, "Distribution: " + " · ".join(
                f"{translate_text(str(k))} {v}" for k, v in dist.items()))
        if semana.get("combustivel_longo"):
            pdf.set_fill_color(214, 245, 214)
            pdf.multi_cell(0, 6, "Long-run fuel: " + translate_text(
                str(semana["combustivel_longo"])), fill=True)
        for treino in semana.get("treinos", []):
            if pdf.get_y() > 246:  # anti-orphan card header
                pdf.add_page()
            pdf.ln(2.2)
            pdf.set_fill_color(220, 240, 253)
            pdf.set_font("helvetica", "B", 11)
            etiqueta = translate_text(str(treino.get("etiqueta", ""))).upper()
            cab = (f"{translate_text(str(treino.get('dia', '')))} - "
                   f"{etiqueta} - "
                   f"{fmt_mi(float(treino.get('distancia_km', 0)))}")
            pdf.cell(0, 7, cab, fill=True, new_x="LMARGIN", new_y="NEXT")
            frac = treino.get("mini_grafico") or [0.2, 0.6, 0.2]
            pdf.image(io.BytesIO(_mini_chart_png(frac)), w=54, h=11)
            pdf.set_x(pdf.l_margin)
            pdf.set_font("helvetica", "", 10)
            for parte in ("aquecimento", "principal", "desaquecimento"):
                if treino.get(parte):
                    pdf.multi_cell(0, 6, translate_text(str(treino[parte])))

    # Final notices gathered on the last page
    pdf.add_page()
    pdf.set_font("helvetica", "B", 13)
    pdf.multi_cell(0, 7, "Final notices")
    pdf.set_font("helvetica", "", 11)
    for aviso in plano.get("avisos", []):
        pdf.multi_cell(0, 6, "- " + translate_text(str(aviso)))
    pdf.multi_cell(0, 6,
                   "- 15-day money-back guarantee. 18+ only. "
                   "If you feel pain, stop and seek medical advice.")
    pdf.output(destino)
    return os.path.abspath(destino)
