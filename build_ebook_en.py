"""Build do The Runner's Guide EN PARIDADE (traducao integral do Guia do Corredor PT).
Uso: python build_ebook_en.py && python -m weasyprint runners-guide-en-parity.html runners-guide-en-parity.pdf
PREPARADO em 2026-12-17 — a troca do manual servido so ativa com a palavra do Raul (ver TROCA-MANUAL-EN-PARIDADE.md).
"""
import markdown, pathlib, re, os

src = pathlib.Path(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runners-guide-en-parity.md')).read_text()
chunks = [c.strip() for c in src.split('---PAGE---')]
md = markdown.Markdown(extensions=['tables', 'sane_lists'])

CSS = """@page { size: A4; margin: 0; }
* { box-sizing: border-box; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
body { margin: 0; font-family: 'Liberation Sans', 'Noto Sans', sans-serif; color: #1a1a1a; }
.page { min-height: 297mm; padding: 20mm 18mm 18mm 18mm; position: relative; }
.page:not(.cover) { border-top: 2mm solid #00AEEF; /*WM*/ }
.cover-logo { display: block; width: 46mm; margin: 0 0 4mm 0; }
.page-head { position: absolute; top: 4mm; left: 18mm; }
.page-head-logo { display: block; height: 6mm; width: auto; }
.page-head-sub { font-size: 8pt; letter-spacing: 2.5px; text-transform: uppercase; color: #0077a8; font-weight: bold; margin-top: 1mm; }
.page p, .page li { font-size: 11.5pt; line-height: 1.6; }
.page p { margin: 0 0 10pt 0; }
.page li { margin-bottom: 5pt; }
h1 { font-size: 26pt; line-height: 1.2; margin: 0 0 12pt 0; }
h2 { font-size: 19pt; line-height: 1.25; color: #0077a8; margin: 0 0 12pt 0; }
h2, h3 { break-after: avoid; }
h3 { font-size: 13pt; color: #0a2e3d; margin: 12pt 0 6pt 0; padding-bottom: 3pt; border-bottom: 1pt solid #cfe3ea; }
.kicker { font-size: 10pt; letter-spacing: 2.5px; text-transform: uppercase; color: #00AEEF; font-weight: bold; margin: 0 0 4pt 0; }
.lead { font-size: 12.5pt; line-height: 1.6; color: #333; }
table { width: 100%; border-collapse: collapse; margin: 8pt 0 10pt 0; font-size: 10.5pt; break-inside: avoid; }
th { background: #0a2e3d; color: #fff; text-align: left; padding: 7pt 8pt; }
td { border-bottom: 1px solid #ccc; padding: 6pt 8pt; vertical-align: top; }
tr.z-verde td { background: #dcf5e1; }
tr.z-amarelo td { background: #fff5c8; }
tr.z-vermelho td { background: #fad7d7; }
tr.z-verde td:first-child { font-weight: bold; color: #146c24; }
tr.z-amarelo td:first-child { font-weight: bold; color: #8a6d00; }
tr.z-vermelho td:first-child { font-weight: bold; color: #8f1d1d; }
strong { color: #0a2e3d; }
blockquote { background: #eaf6fc; border-left: 3mm solid #00AEEF; margin: 10pt 0 12pt 0; padding: 10pt 12pt; break-inside: avoid; }
blockquote p { margin: 0 0 6pt 0; }
blockquote p:last-child { margin-bottom: 0; }
blockquote strong { color: #0a2e3d; }
.foot { position: absolute; bottom: 12mm; left: 18mm; right: 18mm; font-size: 8.5pt; color: #888; border-top: 1px solid #ddd; padding-top: 5pt; }
.cover { background: #0a2e3d; color: #fff; padding: 0; border-top: none; }
.cover-inner { padding: 24mm 18mm 16mm 18mm; min-height: 297mm; position: relative; }
.cover .brand { font-size: 12pt; letter-spacing: 3px; color: #00AEEF; font-weight: bold; text-transform: uppercase; }
.cover h1 { font-size: 34pt; color: #fff; margin: 12mm 0 8mm 0; }
.cover .sub { font-size: 14pt; color: #bfe9f7; line-height: 1.5; margin: 0 0 10mm 0; }
.cover .rule { width: 22mm; height: 2mm; background: #00AEEF; margin: 0 0 10mm 0; }
.cover .author { font-size: 12pt; color: #fff; }
.cover .author small { display: block; color: #9fc6d4; font-size: 10pt; margin-top: 3pt; }
.cover-photo { display: block; width: 72mm; height: 108mm; object-fit: cover; margin: 10mm auto 0; border: 1.5pt solid #00AEEF; border-radius: 2mm; }
.author-photo { float: right; width: 58mm; height: 87mm; object-fit: cover; margin: 2pt 0 8pt 12pt; border: 1.5pt solid #00AEEF; border-radius: 2mm; }
.cover .zonestrip { position: absolute; left: 18mm; right: 18mm; bottom: 20mm; display: flex; gap: 2mm; }
.cover .zonestrip .zs { flex: 1; text-align: center; font-size: 10pt; font-weight: bold; padding: 4pt 0; border-radius: 1mm; }
.cover .zonestrip .z1, .cover .zonestrip .z2 { background: #dcf5e1; color: #146c24; }
.cover .zonestrip .z3, .cover .zonestrip .z4 { background: #fff5c8; color: #8a6d00; }
.cover .zonestrip .z5, .cover .zonestrip .z6 { background: #fad7d7; color: #8f1d1d; }
.cover .foot { color: #7fa8b8; border-top-color: #1d4a5e; }
ul, ol { padding-left: 16pt; }
table.compact { font-size: 10pt; }
table.compact th, table.compact td { padding: 5pt 7pt; }
.box-gold { background: #fff8e1; border-left: 3mm solid #e6a817; margin: 10pt 0 12pt 0; padding: 10pt 12pt; break-inside: avoid; }
.box-gold p { margin: 0 0 6pt 0; }
.box-gold p:last-child { margin-bottom: 0; }
.box-gold strong { color: #7a5b00; }
.box-gold ul { margin: 4pt 0 6pt 0; }
.box-gold li { margin-bottom: 4pt; }
.box-dark { background: #0a2e3d; color: #fff; margin: 10pt 0 12pt 0; padding: 12pt 14pt; border-left: 3mm solid #00AEEF; break-inside: avoid; }
.box-dark p { color: #fff; margin: 0 0 6pt 0; }
.box-dark p:last-child { margin-bottom: 0; }
.box-dark strong { color: #fff; }
.zonebar { display: flex; gap: 2mm; margin: 8pt 0 3pt 0; break-inside: avoid; }
.zb { flex: 1; text-align: center; padding: 4pt 2pt; border-radius: 1mm; }
.zb strong { display: block; font-size: 12pt; }
.zb span { display: block; font-size: 8.5pt; margin-top: 2pt; }
.zb.z-verde { background: #dcf5e1; color: #146c24; }
.zb.z-amarelo { background: #fff5c8; color: #8a6d00; }
.zb.z-vermelho { background: #fad7d7; color: #8f1d1d; }
.caption { font-size: 9.5pt; color: #555; margin: 2pt 0 8pt 0; }
.chart { display: block; width: 100%; max-width: 150mm; margin: 8pt auto 4pt; }
.timeline { display: flex; position: relative; margin: 14pt 0 16pt 0; break-inside: avoid; }
.timeline::before { content: ''; position: absolute; top: 5mm; left: 12%; right: 12%; border-top: 1.5pt solid #bfe9f7; }
.tl-step { flex: 1; text-align: center; position: relative; padding: 0 2mm; }
.tl-dot { width: 10mm; height: 10mm; line-height: 10mm; border-radius: 50%; background: #00AEEF; color: #fff; font-weight: bold; font-size: 12pt; margin: 0 auto 4pt auto; position: relative; z-index: 1; }
.tl-label { font-weight: bold; font-size: 10pt; color: #0a2e3d; }
.tl-text { font-size: 8.5pt; color: #555; line-height: 1.4; margin-top: 2pt; }
.chapnum { position: absolute; top: 6mm; right: 14mm; font-size: 34pt; font-weight: bold; color: #eaf6fc; line-height: 1; z-index: 0; }
.page h2 { position: relative; z-index: 1; }
"""

ZONA_CLS = {'Z1': 'z-verde', 'Z2': 'z-verde', 'Z3': 'z-amarelo',
            'Z4': 'z-amarelo', 'Z5': 'z-vermelho', 'Z6': 'z-vermelho'}

def _zonas(html):
    def sub(m):
        return '<tr class="%s"><td>%s</td>' % (ZONA_CLS[m.group(1)], m.group(1))
    return re.sub(r'<tr>\s*<td>(Z[1-6])</td>', sub, html)

def _kicker(html):
    def sub(m):
        n = m.group(1)
        label = 'Chapter 00' if n == '0' else 'Chapter %s' % n
        num = '00' if n == '0' else n
        return ('<div class="kicker">%s</div><h2>%s</h2>'
                '<div class="chapnum">%s</div>' % (label, m.group(2), num))
    return re.sub(r'<h2>(\d+)\.\s*(.*?)</h2>', sub, html)

import base64 as _b64
_MEDIA = pathlib.Path('/home/hatch/workspace/your_files/ebook-corrida-evolution-run.src/media')
def _data_uri(fname, mime='image/jpeg'):
    return 'data:%s;base64,' % mime + _b64.b64encode((_MEDIA / fname).read_bytes()).decode()
import pathlib as _pl
_CHART_EN = _pl.Path(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ciclo_barras_en.png'))
if not _CHART_EN.exists() and _pl.Path(str(_CHART_EN) + '.b64').exists():
    _CHART_EN.write_bytes(_b64.b64decode(_pl.Path(str(_CHART_EN) + '.b64').read_text(encoding='ascii')))
CHART_IMG = ('<img class="chart" src="data:image/png;base64,' + _b64.b64encode(_CHART_EN.read_bytes()).decode() +
             '" alt="Weekly volume in the 4-week block: 26, 27, 29 and 22 miles">')
COVER_IMG = ('<img class="cover-photo" src="' + _data_uri('cover_print.jpg') +
             '" alt="Raul Romão with his São Paulo Marathon medal">')
AUTOR_IMG = ('<img class="author-photo" src="' + _data_uri('autor_print.jpg') +
             '" alt="Raul Romão with his São Paulo Marathon medal">')
LOGO_V = ('<img class="cover-logo" src="' + _data_uri('logo_vertical.png', 'image/png') +
          '" alt="Raul Romão — Assessoria Esportiva">')
LOGO_H = ('<img class="page-head-logo" src="' + _data_uri('logo_horizontal_light.png', 'image/png') +
          '" alt="Raul Romão — Assessoria Esportiva">')
WM_CSS = ('background-image: url("' + _data_uri('watermark.png', 'image/png') + '"); '
          'background-repeat: no-repeat; background-position: center 46%; background-size: 78mm auto;')
CSS = CSS.replace('/*WM*/', WM_CSS)
CSS += '\n.cover-photo { height: 62mm; margin-top: 0; } .cover-logo { width: 30mm; margin-bottom: 2mm; } .cover h1 { margin: 8mm 0 6mm 0; } .cover .sub { margin-bottom: 6mm; } .cover .rule { margin-bottom: 6mm; } .cover .zonestrip { position: static; margin-top: 8mm; }\n'
ZONESTRIP = ('<div class="zonestrip">'
             '<span class="zs z1">Z1</span><span class="zs z2">Z2</span>'
             '<span class="zs z3">Z3</span><span class="zs z4">Z4</span>'
             '<span class="zs z5">Z5</span><span class="zs z6">Z6</span></div>')

pages = []
for i, chunk in enumerate(chunks):
    html = md.convert(chunk)
    md.reset()
    n = i + 1
    if i == 0:
        # restructure cover: h1 stays, wrap the bold line as sub, rest as author
        # markdown gives: <h1>..</h1><p><strong>..</strong></p><p>Raul Romão — ...<br>Maratonista ...</p>
        parts = html.split('</h1>', 1)
        head, rest = parts[0] + '</h1>', parts[1]
        # first <p><strong>...</strong></p> becomes .sub
        rest = rest.replace('<p><strong>', '<div class="rule"></div><p class="sub">', 1).replace('</strong></p>', '</p>', 1)
        rest = rest.replace('<p>Raul Romão', '<p class="author">Raul Romão', 1)
        body = head + rest
        body = body.replace('<p class="author">', COVER_IMG + '<p class="author">', 1)
        pages.append(f'''<div class="page cover"><div class="cover-inner">
{LOGO_V}<div class="brand">Evolution Run</div>
{body}
{ZONESTRIP}
<div class="foot">The Runner's Guide — support material for the Personalized Running Plan</div>
</div></div>''')
    else:
        html = _kicker(_zonas(html))
        html = html.replace('<!--CICLO_CHART-->', CHART_IMG)
        if '<h2>About the author</h2>' in html:
            html = html.replace('<h2>About the author</h2>',
                                '<h2>About the author</h2>' + AUTOR_IMG, 1)
        pages.append(f'''<div class="page">
<div class="page-head">{LOGO_H}<div class="page-head-sub">Evolution Run</div></div>
{html}
<div class="foot">The Runner's Guide &bull; page {n}</div>
</div>''')

out = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>The Runner's Guide</title>
<style>{CSS}</style>
</head>
<body>
{''.join(pages)}
</body>
</html>"""

out_path = pathlib.Path(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runners-guide-en-parity.html'))
out_path.write_text(out)
print('pages:', len(pages))
print('bytes:', len(out))
