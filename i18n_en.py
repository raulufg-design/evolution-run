"""English display layer for the Personalized Running Plan.

Rebuilt directly in the official repository on 2026-12-17 from the
approved previews/reports (parity rule: same product, same quality;
only language and units change). The training engine keeps computing
in km/PT; this module only localizes what is displayed, never mutates
the PT plan, and is dormant unless EN_ENABLED=1 (see main.py routes).
"""
from __future__ import annotations

import copy
import os
import re

KM_PER_MILE = 1.609344


def en_enabled() -> bool:
    """EN routes are off by default; only an explicit flag turns them on."""
    return os.environ.get("EN_ENABLED", "").strip() == "1"


def km_to_mi(km: float) -> float:
    return km / KM_PER_MILE


def mi_to_km(mi: float) -> float:
    return mi * KM_PER_MILE


def fmt_mi(km: float) -> str:
    return f"{km_to_mi(km):.2f} mi"


def pace_km_to_mi(sec_per_km: float) -> float:
    return sec_per_km * KM_PER_MILE


def fmt_pace_mi(sec_per_km: float) -> str:
    total = round(pace_km_to_mi(sec_per_km))
    return f"{total // 60}:{total % 60:02d}/mi"


def kmh_to_mph(kmh: float) -> float:
    return kmh / KM_PER_MILE


# Glossary PT -> EN. Long phrases first; short words are applied with
# word boundaries so we never produce hybrids inside other words.
_GLOSSARY = [
    ("Aquecimento", "Warm-up"),
    ("Desaquecimento", "Cool-down"),
    ("Parte principal", "Main set"),
    ("Descanso ativo", "Active recovery"),
    ("descanso ativo", "active recovery"),
    ("Corrida leve", "Easy run"),
    ("corrida leve", "easy run"),
    ("Corrida moderada", "Moderate run"),
    ("Treino longo", "Long run"),
    ("treino longo", "long run"),
    ("Treino de qualidade", "Quality session"),
    ("Intervalado", "Intervals"),
    ("intervalado", "intervals"),
    ("Ritmo de prova", "Race pace"),
    ("ritmo de prova", "race pace"),
    ("Velocidade", "Speed"),
    ("velocidade", "speed"),
    ("Descanso", "Rest"),
    ("descanso", "rest"),
    ("Segunda", "Monday"),
    ("Terça", "Tuesday"),
    ("Quarta", "Wednesday"),
    ("Quinta", "Thursday"),
    ("Sexta", "Friday"),
    ("Sábado", "Saturday"),
    ("Domingo", "Sunday"),
    ("Iniciante", "Beginner"),
    ("Intermediário", "Intermediate"),
    ("Avançado", "Advanced"),
    ("Elite amador", "Amateur elite"),
    ("Base", "Base"),
    ("Construção", "Build"),
    ("Polimento", "Taper"),
    ("polimento", "taper"),
    ("Prova", "Race"),
    ("prova", "race"),
    ("semana", "week"),
    ("Semana", "Week"),
    ("treino", "workout"),
    ("Treino", "Workout"),
    ("dor", "pain"),
    ("Dor", "Pain"),
    ("fortalecimento", "strength training"),
    ("Fortalecimento", "Strength training"),
    ("volume semanal", "weekly volume"),
    ("Volume semanal", "Weekly volume"),
    ("estimado", "estimated"),
    ("informado", "reported"),
    ("Base Aeróbica", "Aerobic Base"),
    ("Fase Específica", "Specific Phase"),
    ("Tapering", "Taper"),
    ("leve", "easy"),
    ("Leve", "Easy"),
    ("contínuos", "continuous"),
    ("contínuo", "continuous"),
    ("aquecimento", "warm-up"),
    ("desaquecimento", "cool-down"),
    ("progressivo", "progressive"),
    ("Progressivo", "Progressive"),
    ("minuto", "minute"),
    ("minutos", "minutes"),
    ("segundo", "second"),
    ("segundos", "seconds"),
    ("parado ou caminhando", "standing or walking"),
    ("entre cada stride", "between each stride"),
    ("cada", "each"),
    ("Alcançar nos strides", "Reach on the strides"),
    ("sem sprint máximo", "no maximum sprint"),
    ("Força", "Strength"),
    ("força", "strength"),
    ("como módulo separado", "as a separate module"),
    ("não conta como qualidade de corrida",
     "does not count as running quality"),
    ("multiarticulares pesados progressivos",
     "progressive heavy multi-joint work"),
    ("rumo a", "toward"),
    ("ou mais de", "or more of"),
    ("com técnica", "with good technique"),
    ("pliometria de baixo volume se tolerar",
     "low-volume plyometrics if tolerated"),
    ("longe da véspera do longo", "away from the day before the long run"),
    ("bloco mínimo de", "minimum block of"),
    ("semanas", "weeks"),
    ("Longo abaixo de", "Long run under"),
    ("água conforme sede", "water to thirst"),
    ("combustível vira treino quando o longo passar de",
     "fueling becomes training when the long run passes"),
    ("combustível vira workout quando o longo passar de",
     "fueling becomes training when the long run passes"),
    ("Volume atual baixo para maratona",
     "Current volume is low for a marathon"),
    ("pico limitado pela sua base", "the peak is limited by your base"),
    ("considere uma prova intermediária",
     "consider an intermediate race"),
    ("considere uma race intermediária",
     "consider an intermediate race"),
    ("Prontidão para a maratona incompleta neste desenho",
     "Marathon readiness is incomplete in this design"),
    ("com volume inicial abaixo de", "with starting volume below"),
    ("o maior longo construível com segurança fica em torno de",
     "the longest safely buildable long run stays around"),
    ("abaixo da faixa de", "below the"),
    ("que dá bagagem para os", "range that builds durability for"),
    ("resistência, fadiga e teste de gel",
     "endurance, fatigue and gel testing"),
    ("Não trate este ciclo como prontidão completa",
     "Do not treat this cycle as full readiness"),
    ("alongue o ciclo", "lengthen the cycle"),
    ("adicione um dia de treino ou suba o volume antes de mirar a prova",
     "add a training day or raise volume before targeting the race"),
    ("adicione um dia de workout ou suba o volume antes de mirar a race",
     "add a training day or raise volume before targeting the race"),
    ("volume inicial abaixo de", "starting volume below"),
    ("Quem busca performance", "Performance"),
    ("precisa de distribuição certa entre treino leve, ritmo e longo",
     "needs the right distribution between easy running, tempo and the long run"),
    ("precisa de distribuição certa entre workout leve, ritmo e longo",
     "needs the right distribution between easy running, tempo and the long run"),
    ("Não de volume aleatório", "Not random volume"),
    ("Corredor em evolução", "Developing runner"),
    ("com faixa", "with a band"),
    ("piramidal na base, polarizado no específico",
     "pyramidal in base, polarized in the specific phase"),
    ("ritmos e tetos Daniels", "Daniels paces and caps"),
    ("procure médico", "seek medical advice"),
    ("Dor atual", "Current pain"),
    ("gel a cada", "gel every"),
    ("min", "min"),
    ("Nome", "Name"),
    ("Nível", "Level"),
    ("Nivel", "Level"),
    ("Prova", "Race"),
    ("na maior parte", "most of the time"),
    ("qualidade na dose certa", "quality in the right dose"),
    ("moderada", "moderate"),
    ("forte", "strong"),
    ("entre repetições", "between repetitions"),
    ("atual", "current"),
    ("Primeira maratona", "First marathon"),
    ("longo até", "long run up to"),
    ("a cada", "every"),
    ("ou os", "or the"),
    ("precisa de distribuição certa entre workout easy, ritmo e longo",
     "needs the right distribution between easy running, tempo and the long run"),
    ("Meta de maratona", "Marathon goal"),
    ("tempo-alvo é teto otimista", "the target time is the optimistic top"),
    ("centro realista", "a realistic center is"),
    ("acima até o volume sustentar", "slower until volume supports it"),
    ("primeiros", "first"),
    ("no máximo", "at most"),
    ("acima do ritmo-alvo", "slower than goal pace"),
    ("acelere só depois de", "speed up only after"),
    ("se sobrar algo", "if you have anything left"),
    ("ritmo", "tempo"),
    ("longo", "long run"),
    ("acelerar só depois dos", "speed up only after"),
    ("acelerar só depois de", "speed up only after"),
    ("se sobrar", "if you have anything left"),
]

_PACE_RANGE = re.compile(
    r"Pace\s+(\d+):(\d{2})(?:\s*[–-]\s*(\d+):(\d{2}))?\s*min/km"
    r"(?:\s*[·|]\s*Velocidade\s+([\d.,]+)(?:\s*[–-]\s*([\d.,]+))?\s*km/h)?"
)
_KM_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*km\b")
_KM_RANGE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[-\u2013]\s*(\d+(?:[.,]\d+)?)\s*km\b")
_RACE_MI = {"42": "26.22 mi", "21": "13.11 mi", "15": "9.32 mi",
            "10": "6.21 mi", "5": "3.11 mi", "3": "1.86 mi"}
_KMH_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*km/h\b")


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def _pace_repl(m: re.Match) -> str:
    def one(mm: str, ss: str) -> str:
        return fmt_pace_mi(int(mm) * 60 + int(ss))

    out = "Pace " + one(m.group(1), m.group(2))
    if m.group(3):
        out += "–" + one(m.group(3), m.group(4))
    if m.group(5):
        lo = kmh_to_mph(_num(m.group(5)))
        out += f" · Speed {lo:.1f}"
        if m.group(6):
            out += f"–{kmh_to_mph(_num(m.group(6))):.1f}"
        out += " mph"
    return out


def translate_text(text: str) -> str:
    """Localize one PT display string to EN/miles. Numbers keep value."""
    if not isinstance(text, str):
        return text
    out = _PACE_RANGE.sub(_pace_repl, text)
    out = _KM_RANGE.sub(
        lambda m: f"{km_to_mi(_num(m.group(1))):.2f}\u2013"
                  f"{km_to_mi(_num(m.group(2))):.2f} mi", out)
    for km_txt, mi_txt in _RACE_MI.items():
        out = re.sub(rf"(?<!\d){km_txt}\s*km\b", mi_txt, out)
    out = _KMH_NUM.sub(lambda m: f"{kmh_to_mph(_num(m.group(1))):.1f} mph", out)
    out = _KM_NUM.sub(lambda m: fmt_mi(_num(m.group(1))), out)
    for pt, en in _GLOSSARY:
        out = re.sub(rf"(?<!\w){re.escape(pt)}(?!\w)", en, out)
    return out


def localize(obj):
    """Deep-localize strings in dict/list/str; never mutates the input."""
    if isinstance(obj, str):
        return translate_text(obj)
    if isinstance(obj, dict):
        return {k: localize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [localize(v) for v in obj]
    return copy.deepcopy(obj)


def display_plan_en(plan_pt):
    """EN display copy of a PT plan; the PT plan is left untouched."""
    return localize(copy.deepcopy(plan_pt))


# ---------------------------------------------------------------------
# Language detection for delivery (fail-safe PT)
# ---------------------------------------------------------------------
def detect_language(payload: dict, product_en_expected: str = "") -> str:
    """Return 'en' only on an explicit English signal; otherwise 'pt'."""
    if not isinstance(payload, dict):
        return "pt"
    explicit = str(
        payload.get("idioma") or payload.get("language")
        or payload.get("lang") or ""
    ).strip().lower()
    if explicit in ("en", "en-us", "en_us", "english"):
        return "en"
    product = str(payload.get("produto") or payload.get("product") or "")
    if product_en_expected and product.strip() == product_en_expected.strip():
        return "en"
    if "Personalized Running Plan" in product:
        return "en"
    return "pt"


# ---------------------------------------------------------------------
# Delivery e-mails in English (mirror of the PT ones; nothing is sent
# from here — builders only, sending stays with the existing flow).
# ---------------------------------------------------------------------
_SENDER_EN = "Raul Romão — Running"
_FOOTER_EN = (
    "Raul Romão Running Coaching · CREF 12582-G/GO\n"
    "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO, Brazil\n"
    "You received this e-mail because you bought the Personalized "
    "Running Plan; your data is used only to deliver your product "
    "(LGPD/GDPR)."
)
FALLBACK_EBOOK_EN = (
    "Bonus: The Runner's Guide download link is temporarily "
    "unavailable in this e-mail. Message us on WhatsApp support and "
    "we will send you the file — your bonus is guaranteed.")
_WHATSAPP = "https://wa.me/5562981045600"
_GENERATOR_EN = "https://raulromao.com.br/en"


def build_code_email_en(name: str, code: str,
                        bonus_url: str | None = None) -> dict:
    """Mirror of the PT code e-mail: same steps, window, guarantee."""
    first = ((name or "").strip().split() or ["runner"])[0]
    subject = f"Your code is here — generate your plan, {first}"
    bonus_text = (
        f"Bonus: download The Runner's Guide e-book here:\n{bonus_url}"
        if bonus_url else FALLBACK_EBOOK_EN)
    text = (
        f"Hi, {name or 'runner'},\n\n"
        "Your purchase of the Personalized Running Plan — Raul Romão "
        "Running Coaching is confirmed.\n"
        "Here is your one-time access code:\n\n"
        f"    {code}\n\n"
        "How to use it:\n"
        f"1. Open {_GENERATOR_EN}\n"
        "2. Enter the code above and answer the 4 steps (access, "
        "race, current moment and your week).\n"
        "3. Check the summary, click generate and download your plan "
        "PDF. After generating, you also receive the PDF and the "
        "cycle calendar in this e-mail, as a backup copy.\n"
        "4. On the same screen, also download the cycle calendar "
        "(.ics), the Garmin files (.FIT) and the guided COROS sheet, "
        "if you want. If it lands in spam/promotions, mark it as "
        "not spam.\n\n"
        "Important: the code is one-time use. If you mistype "
        "anything, you have a 30-minute window (30 minutes) after "
        "the first generation "
        "to generate the PDF again with the same code and the same "
        "name, without spending another code.\n\n"
        "Your purchase has an unconditional 15-day money-back "
        "guarantee. For runners 18+ only. Single training cycle: "
        "no check-in and no mid-cycle readjustment.\n\n"
        f"{bonus_text}\n\n"
        f"Questions? Message us on WhatsApp:\n{_WHATSAPP}\n\n"
        "Happy training!\n"
        "Raul Romão, marathoner 2:56:12\n\n"
        f"{_FOOTER_EN}\n"
    )
    bonus_html = (
        f'<p><strong>Bonus:</strong> download The Runner\'s Guide '
        f'e-book here: <a href="{bonus_url}">{bonus_url}</a></p>'
        if bonus_url else
        f"<p><strong>Bonus:</strong> {FALLBACK_EBOOK_EN}</p>")
    html = (
        '<html><body style="margin:0;background:#f7f8fa;'
        'font-family:Arial,sans-serif;color:#223">'
        '<div style="display:none">Your code is here: generate your '
        'plan in 2 minutes.</div>'
        '<div style="max-width:600px;margin:0 auto;background:#fff;'
        'border-radius:16px;overflow:hidden">'
        '<div style="background:#112036;color:#fff;padding:24px 32px">'
        '<strong style="font-size:24px">RAUL ROMÃO</strong><br>'
        '<span style="color:#00b0f8;font-size:13px">RUNNING COACHING '
        '· CREF 12582-G/GO</span></div>'
        '<div style="padding:28px 32px">'
        f"<p>Hi, {name or 'runner'} — your plan is one step away.</p>"
        "<p>Your purchase of the <strong>Personalized Running Plan "
        "— Raul Romão Running Coaching</strong> is confirmed. Here "
        "is your one-time access code:</p>"
        f'<p style="font-size:22px;font-weight:bold;'
        f'letter-spacing:1px">{code}</p>'
        f'<p><a href="{_GENERATOR_EN}" style="display:block;'
        'text-align:center;background:#0077b6;color:#fff;'
        'padding:14px;border-radius:999px;text-decoration:none;'
        'font-weight:bold">Generate my plan</a></p>'
        "<p><strong>How to use it:</strong></p><ol>"
        f'<li>Open <a href="{_GENERATOR_EN}">{_GENERATOR_EN}</a></li>'
        "<li>Enter the code above and answer the 4 steps (access, "
        "race, current moment and your week).</li>"
        "<li>Check the summary, click generate and download your "
        "plan PDF. After generating, you also receive the PDF and "
        "the cycle calendar in this e-mail, as a backup copy.</li>"
        "<li>On the same screen, also download the cycle calendar "
        "(.ics), the Garmin files (.FIT) and the guided COROS sheet, "
        "if you want.</li></ol>"
        "<p><strong>Important:</strong> the code is one-time use. "
        "If you mistype anything, you have <strong>30 minutes</"
        "strong> after the first generation to generate the PDF "
        "again with the same code and the same name.</p>"
        "<p>Your purchase has an unconditional 15-day money-back "
        "guarantee. For runners 18+ only.</p>"
        f"{bonus_html}"
        f'<p>Questions? Message us on WhatsApp: '
        f'<a href="{_WHATSAPP}">+55 62 98104-5600</a></p>'
        "<p>Happy training!<br><strong>Raul Romão, marathoner "
        "2:56:12</strong></p>"
        '<hr><p style="font-size:12px;color:#778">'
        + _FOOTER_EN.replace("\n", "<br>") + "</p>"
        "</div></div></body></html>"
    )
    return {"from_name": _SENDER_EN, "subject": subject,
            "text": text, "html": html}


def build_pdf_email_en(name: str, distance_km: float,
                       race_date_mmddyyyy: str,
                       bonus_url: str | None = None,
                       updated: bool = False,
                       redownload_url: str | None = None,
                       has_ics: bool = True) -> dict:
    """Mirror of the PT post-generation PDF e-mail (A10 hybrid)."""
    first = ((name or "").strip().split() or ["runner"])[0]
    subject = (f"Your plan is ready (PDF attached) — "
               f"{fmt_mi(distance_km)} by {race_date_mmddyyyy}")
    if updated:
        subject += " (updated version)"
    lines = [
        f"Hi, {first},",
        "",
        ("Your plan was updated and the corrected version is "
         "attached." if updated else
         "Your plan is ready and attached to this e-mail."),
        f"{fmt_mi(distance_km)} cycle, race on {race_date_mmddyyyy}.",
        "",
        "Attached:",
        "- the complete PDF of your plan, with a weekly readiness "
        "checklist, in miles, Pace min/mi and Speed mph labeled;",
        "- on the generation page, with the same code and name, "
        "the Garmin (.FIT) files and the guided COROS sheet for "
        "the same cycle;",
    ]
    if has_ics:
        lines.append(
            "- the cycle calendar (.ics), to import into Google "
            "Calendar, Apple or Outlook, with a reminder for each "
            "workout.")
    if bonus_url:
        lines += ["", "Bonus — The Runner's Guide:", bonus_url]
    if redownload_url:
        lines += ["",
                  "If you lose the attachment, download it again "
                  "from this link (valid for 30 days):",
                  redownload_url]
    lines += [
        "",
        "If this e-mail lands in spam or promotions, mark it as "
        "not spam to receive the next copies.",
        "Keep this e-mail: it is the copy of the cycle you "
        "generated. The code stays one-time use — this link does "
        "not generate a new cycle.",
        "If you feel pain, stop and seek medical advice. Single "
        "training cycle: no check-in and no mid-cycle readjustment.",
        "",
        "Questions? Message us on WhatsApp:",
        _WHATSAPP,
        "",
        "Happy training!",
        "Raul Romão, marathoner 2:56:12",
        "",
        _FOOTER_EN,
    ]
    text = "\n".join(lines) + "\n"
    html = ("<p>" + text.replace("\n\n", "</p><p>")
            .replace("\n", "<br>") + "</p>")
    return {"from_name": _SENDER_EN, "subject": subject,
            "text": text, "html": html}
