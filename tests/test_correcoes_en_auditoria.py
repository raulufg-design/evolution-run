"""Trava correcoes EN auditoria 17/12: entrada/SEO + naturalidade americana."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_sem_calques_nem_residuo_pt_en():
    for name in ("en.html", "quiz-en.html", "calculadora-en.html",
                 "runners-guide-en.md"):
        s = _read(name)
        for bad in ("Portuguese edition", "Your moment", "Buy direct",
                    "no makeup", "e-mail", "e-book", "dd/mm/aaaa"):
            assert bad not in s, (name, bad)


def test_distancias_lideram_nome_nativo():
    en = _read("en.html")
    assert "5K (3.11 mi)" in en and "Marathon (26.22 mi)" in en
    assert "3.11 mi (5K)" not in en


def test_data_hora_eua_e_suporte_e_imposto():
    en = _read("en.html")
    assert "mm/dd/yyyy" in en and "04/12/2027" in en
    assert "raul.ufg@gmail.com" in en
    assert "1 business day" in en and "UTC" in en
    assert "US$39 + applicable taxes" in en
    assert "professional license" in en
    assert "Federal University of Goiás" in en


def test_manual_paridade_fahrenheit_oz():
    manual = _read("runners-guide-en.md")
    assert len(manual.split()) >= 1800
    assert "°F" in manual and "oz" in manual
    assert "polishing" not in manual
