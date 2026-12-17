"""Generate The Runner's Guide PDF from runners-guide-en.md.

Rebuilt fresh in the official repository (2026-12-17). Brand colors
navy/cyan, miles first. Dormant: only run manually / by the delivery
flow when the EN edition is activated with Raul's word.
"""
from __future__ import annotations

import os

from fpdf import FPDF


def _limpar(texto):
    return (str(texto).replace("\u2014", "-").replace("\u2013", "-")
            .replace("\u00b7", "-").replace("\u2019", "'"))


class _PDF(FPDF):
    def footer(self):
        self.set_y(-14)
        self.set_font("helvetica", "", 8)
        self.set_text_color(90, 116, 140)
        self.cell(0, 8, "The Runner's Guide - Raul Romao Running "
                  f"Coaching - page {self.page_no()}/{{nb}}",
                  align="C")

    def multi_cell(self, w, h=None, text="", *a, **k):
        self.set_x(self.l_margin)
        return super().multi_cell(w, h, _limpar(text), *a, **k)


def _montar_manual_en(fonte: str = "runners-guide-en.md") -> _PDF:
    if not os.path.isabs(fonte):
        fonte = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             fonte)
    with open(fonte, encoding="utf-8") as f:
        linhas = f.read().splitlines()
    pdf = _PDF()
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    pdf.set_fill_color(11, 31, 58)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(0, 176, 248)
    pdf.set_font("helvetica", "B", 20)
    pdf.set_y(10)
    pdf.cell(0, 10, "The Runner's Guide", align="C", new_x="LMARGIN",
             new_y="NEXT")
    pdf.set_text_color(16, 35, 59)
    pdf.set_y(42)
    pdf.set_font("helvetica", "B", 13)
    pdf.multi_cell(0, 7, "Contents")
    pdf.set_font("helvetica", "", 11)
    for linha in linhas:
        if linha.startswith("## "):
            pdf.multi_cell(0, 6, "- " + linha[3:].strip())
    pdf.ln(4)
    for linha in linhas:
        texto = _limpar(linha.replace("**", "").strip())
        if not texto:
            pdf.ln(3)
            continue
        if texto.startswith("# "):
            continue  # title already on the cover band
        if texto.startswith("## "):
            pdf.set_font("helvetica", "B", 13)
            pdf.ln(4)
            pdf.multi_cell(0, 7, texto[3:])
            pdf.set_font("helvetica", "", 11)
            continue
        pdf.set_font("helvetica", "", 11)
        pdf.multi_cell(0, 6, texto.lstrip("- "))
    return pdf


def gerar_manual_en(destino: str = "manual-en.pdf",
                    fonte: str = "runners-guide-en.md") -> str:
    _montar_manual_en(fonte).output(destino)
    return os.path.abspath(destino)


def gerar_manual_en_bytes(fonte: str = "runners-guide-en.md") -> bytes:
    """Manual EN em memória, para servir do próprio domínio atrás
    do token assinado do bônus (sem hospedagem externa)."""
    return bytes(_montar_manual_en(fonte).output())


if __name__ == "__main__":
    print(gerar_manual_en())
