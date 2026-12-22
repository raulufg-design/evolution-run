"""Gera as páginas do hub "Base científica" (PT x EN) a partir de uma
única tabela de referências — paridade por construção.

Lote SEO técnico (prévia, 22/12/2026). Regra da casa: só entra estudo
de fato usado (base do motor auditada em 16/12/2026 + conteúdo já
produzido com auditoria da fonte) ou artigo-âncora do banco de temas
em estudo, marcado como tal. Citação só com o que o registro da casa
tem: autores, ano, periódico quando consta; DOI só quando consta.
Nada de completar citação por fora.

Uso: python gerar_base_cientifica.py  (regenera os dois HTML)
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

# (id, citacao_compartilhada_ou_(pt, en), frase_pt, frase_en, doi)
MOTOR = [
    ("ref-daniels-gilbert",
     ("Daniels, J.; Gilbert, J. — modelo VDOT e zonas de treino E/M/T/I/R.",
      "Daniels, J.; Gilbert, J. — VDOT model and E/M/T/I/R training zones."),
     "É daqui que saem os ritmos da sua planilha: cada zona é uma fração do seu VDOT, não um fator fixo sobre o pace de prova.",
     "This is where your plan's paces come from: every zone is a fraction of your VDOT, not a fixed factor over race pace.",
     None),
    ("ref-seiler-2013",
     "Seiler, S. et al. (2013). Adaptations to aerobic interval training: interactive effects of exercise intensity and total work duration. <i>Scandinavian Journal of Medicine &amp; Science in Sports</i>, 23, 74–83.",
     "Acumular tempo em intensidade forte e sustentável (o formato 4×8 min) rendeu mais que formatos mais curtos ou mais longos: sustenta a dose dos intervalados longos.",
     "Accumulating time at a strong, sustainable intensity (the 4×8 min format) gained more than shorter or longer formats: it supports the long-interval dose.",
     None),
    ("ref-rosenblat-2020",
     "Rosenblat, M. A. et al. (2020). Effect of HIIT vs. sprint interval training on time-trial performance: systematic review and meta-analysis. <i>Sports Medicine</i>, 50, 1145–1161.",
     "Intervalados longos, com repetições de 4 minutos ou mais, melhoraram o contrarrelógio mais que o treino de sprints: sustenta o desenho dos treinos de qualidade.",
     "Long intervals, with repetitions of 4 minutes or more, improved time-trial performance more than sprint training: it supports how the quality sessions are designed.",
     None),
    ("ref-londeree-1997",
     "Londeree, B. R. (1997). Effect of training on lactate/ventilatory thresholds: a meta-analysis. <i>Medicine &amp; Science in Sports &amp; Exercise</i>, 29, 837–843.",
     "Quem começa melhora o limiar com regularidade; quem já é treinado responde a intensidade maior: sustenta a dose de limiar ajustada ao seu nível.",
     "Beginners improve threshold with regularity; trained runners respond to higher intensity: it supports threshold dosing adjusted to your level.",
     None),
    ("ref-haugen-2022",
     "Haugen, T. et al. (2022). The training characteristics of world-class distance runners. <i>Sports Medicine – Open</i>, 8, 46.",
     "Corredores de elite mantêm 80% ou mais do volume em baixa intensidade o ano todo: copiamos a proporção e a lógica, nunca a dose de elite.",
     "Elite runners keep 80% or more of their volume at low intensity all year: we copy the proportion and the logic, never the elite dose.",
     None),
    ("ref-casado-2023",
     ("Casado, A. et al. (2023). Descrição do modelo norueguês de duplo limiar e dos limites da evidência dele.",
      "Casado, A. et al. (2023). Description of the Norwegian double-threshold model and its evidence limits."),
     "É prática observacional, não método provado: a lição que aproveitamos é controlar a intensidade do limiar para acumular trabalho sem quebrar a semana.",
     "It is observational practice, not a proven method: the lesson we take is controlling threshold intensity to accumulate work without breaking the week.",
     None),
    ("ref-jones-2023",
     "Jones, A. M. (2023). The fourth dimension: physiological resilience/durability. <i>The Journal of Physiology</i>.",
     "A durabilidade — quanto o desempenho se mantém depois de corrida longa — é um determinante da maratona: sustenta os longos com bloco em ritmo de prova sob fadiga.",
     "Durability — how much performance holds after long running — is a marathon determinant: it supports long runs with race-pace blocks under fatigue.",
     None),
    ("ref-nielsen-2014",
     "Nielsen, R. Ø. et al. (2014). Excessive progression in weekly running distance and risk of running-related injuries. <i>Journal of Orthopaedic &amp; Sports Physical Therapy</i>.",
     "Saltos grandes e súbitos na distância semanal apareceram ligados a mais lesões em corredores novatos: sustenta a progressão gradual e os tetos do treino longo.",
     "Large, sudden jumps in weekly distance were linked to more injuries in novice runners: it supports gradual progression and the long-run caps.",
     None),
    ("ref-buist-2008",
     "Buist, I. et al. (2008). No effect of a graded training program on injury incidence in novice runners. <i>The American Journal of Sports Medicine</i>.",
     "A famosa “regra dos 10%” não reduziu lesões em ensaio randomizado com novatos: aqui, a progressão é gradual por desenho, não por um número mágico.",
     "The famous “10% rule” did not reduce injuries in a randomized trial with novices: here, progression is gradual by design, not by a magic number.",
     None),
    ("ref-fredette-2022",
     ("Fredette, A. et al. (2022). Revisão sistemática de progressões de treino e lesão em corredores (23.047 corredores).",
      "Fredette, A. et al. (2022). Systematic review of training progressions and injury in runners (23,047 runners)."),
     "A revisão ampla confirma a mesma leitura das progressões: subir a carga aos poucos, sem saltos, é a conduta prudente.",
     "The broad review confirms the same reading of progressions: raising the load little by little, without jumps, is the prudent course.",
     None),
]

PUBLICADO = [
    ("Distribuição de intensidade", "Intensity distribution", [
        ("ref-silva-oliveira-2024",
         "Silva Oliveira, P.; Boppre, G.; Fonseca, H. (2024). Comparison of polarized versus other types of endurance training intensity distribution on athletes' endurance performance: a systematic review with meta-analysis. <i>Sports Medicine</i>, 54(8), 2071–2095.",
         "Meta-análise de 17 estudos e 437 atletas sobre distribuir a intensidade em polos — a maior parte leve, uma parte menor forte: é a base do 80/20 aplicado no Ciclo.",
         "Meta-analysis of 17 studies and 437 athletes on polarized intensity distribution — most of it easy, a smaller part hard: the basis of the 80/20 applied in the plan.",
         "10.1007/s40279-024-02034-z"),
    ]),
    ("Treinamento resistido e economia de corrida", "Resistance training and running economy", [
        ("ref-llanos-lagos-2024",
         "Llanos-Lagos, C.; Ramirez-Campillo, R.; Moran, J.; Sáez de Villarreal, E. (2024). Effect of strength training programs in middle- and long-distance runners' economy at different running speeds: a systematic review with meta-analysis. <i>Sports Medicine</i>, 54(4), 895–932.",
         "O treinamento resistido melhora a economia de corrida em várias velocidades: é por isso que força, para corredor, faz parte do treino — não é enfeite.",
         "Resistance training improves running economy at several speeds: that is why strength, for a runner, is part of training — not decoration.",
         "10.1007/s40279-023-01978-y"),
    ]),
    ("Sono e recuperação", "Sleep and recovery", [
        ("ref-goldberg-2025",
         "Goldberg, M. et al. (2025). Poor sleep quality is associated with an increased risk of running-related injuries: a prospective study of 339 runners over six months. <i>Scandinavian Journal of Medicine &amp; Science in Sports</i>, 35(11), e70164.",
         "Qualidade ruim do sono apareceu associada a 36% mais risco de lesão em 339 corredores acompanhados por seis meses.",
         "Poor sleep quality was associated with a 36% higher injury risk in 339 runners followed for six months.",
         "10.1111/sms.70164"),
        ("ref-de-jonge-taris-2025",
         "de Jonge, J.; Taris, T. W. (2025). Sleep matters: profiling sleep patterns to predict sports injuries in recreational runners. <i>Applied Sciences</i>, 15(19), 10814.",
         "Corredores com perfil de sono ruim tiveram probabilidade de lesão de 68%, contra 55% no perfil estável — lesões autorrelatadas, por isso este estudo reforça, não ancora.",
         "Runners with a poor sleep profile had a 68% injury probability, versus 55% in the stable profile — self-reported injuries, which is why this study reinforces rather than anchors.",
         "10.3390/app151910814"),
        ("ref-johnston-2020",
         "Johnston, R. et al. (2020). General health complaints and sleep associated with new injury within an endurance sporting population: a prospective study. <i>Journal of Science and Medicine in Sport</i>, 23(3), 252–257.",
         "Dormir menos de 7 horas por dia apareceu associado a mais lesão nova em atletas de endurance acompanhados por 52 semanas.",
         "Sleeping less than 7 hours a day was associated with more new injuries in endurance athletes followed for 52 weeks.",
         "10.1016/j.jsams.2019.10.013"),
        ("ref-walsh-2021",
         ("Walsh, N. P. et al. (2021). Consenso de especialistas sobre sono e o atleta. <i>British Journal of Sports Medicine</i>, 55, 356–368.",
          "Walsh, N. P. et al. (2021). Expert consensus on sleep and the athlete. <i>British Journal of Sports Medicine</i>, 55, 356–368."),
         "O consenso organiza a prática: regularidade, luz e tela, ambiente, cafeína e álcool, cochilo curto e a noite antes da prova sem pânico.",
         "The consensus organizes practice: regularity, light and screens, environment, caffeine and alcohol, short naps and a no-panic night before the race.",
         "10.1136/bjsports-2020-102025"),
    ]),
    ("Joelho e articulações", "Knees and joints", [
        ("ref-alentorn-geli-2017",
         "Alentorn-Geli, E.; Samuelsson, K.; Musahl, V.; Green, C. L.; Bhandari, M.; Karlsson, J. (2017). The association of recreational and competitive running with hip and knee osteoarthritis: a systematic review and meta-analysis. <i>Journal of Orthopaedic &amp; Sports Physical Therapy</i>, 47(6), 373–390.",
         "Corredores recreativos tiveram menos artrose de quadril e joelho que sedentários (3,5% contra 10,2%); nos competitivos, 13,3% — o quadro completo, sem esconder a parte que joga contra.",
         "Recreational runners had less hip and knee osteoarthritis than sedentary people (3.5% vs. 10.2%); in competitive runners, 13.3% — the full picture, without hiding the part that cuts the other way.",
         "10.2519/jospt.2017.7137"),
    ]),
]

BANCO = [
    ("ref-blagrove-2018", "Blagrove et al. (2018)",
     "Treinamento resistido melhora a economia de corrida",
     "Resistance training improves running economy"),
    ("ref-lauersen-2014", "Lauersen et al. (2014)",
     "Alongamento previne lesão? E o que previne de verdade",
     "Does stretching prevent injury? And what actually does"),
    ("ref-hoogkamer-2018", "Hoogkamer et al. (2018)",
     "Tênis com placa de carbono: o que a ciência mediu",
     "Carbon-plated shoes: what science measured"),
    ("ref-heiderscheit-2011", "Heiderscheit et al. (2011)",
     "Cadência e carga nas articulações",
     "Cadence and joint load"),
    ("ref-dupuy-2018", "Dupuy et al. (2018)",
     "Banho de gelo ajuda ou atrapalha a recuperação?",
     "Do ice baths help or hinder recovery?"),
    ("ref-roberts-2015", "Roberts et al. (2015)",
     "Banho de gelo ajuda ou atrapalha a recuperação?",
     "Do ice baths help or hinder recovery?"),
    ("ref-bosquet-2007", "Bosquet et al. (2007)",
     "Tapering: chegar descansado sem perder forma",
     "Tapering: arriving rested without losing fitness"),
    ("ref-mcnulty-2020", "McNulty et al. (2020)",
     "Mulheres corredoras: ciclo menstrual e disponibilidade de energia",
     "Women runners: menstrual cycle and energy availability"),
]

CSS = """
:root{--acao:#0b6fa4;--acao-hover:#095983;--acento:#7dd3fc;--escuro:#16202b;--navy:#0b2a4a;--texto:#1f2d3d;--suave:#475569;--prata:#e2e8f0;--fundo-suave:#f6f9fc;--fundo-azul:#f4f9fd}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Inter',system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--texto);background:#fff;line-height:1.55}
header{display:flex;justify-content:space-between;align-items:center;padding:14px 5vw;background:var(--escuro);flex-wrap:wrap;gap:10px}
.logo{display:flex;align-items:center;gap:12px;font-weight:800;letter-spacing:.04em;color:#fff}
.logo img{height:44px;width:auto;display:block}
.logo .sub-marca{font-size:12px;letter-spacing:.18em;color:#b9cddd;font-weight:700}
header nav a{color:#dbe7f1;margin-left:20px;text-decoration:none;font-weight:600;font-size:15px}
header nav a.destaque{color:var(--acento)}
section{padding:44px 5vw;max-width:1180px;margin:0 auto}
h1{font-size:clamp(30px,4.6vw,48px);line-height:1.12;color:var(--escuro);max-width:820px}
h2{font-size:clamp(24px,3vw,32px);color:var(--escuro);margin-bottom:10px;letter-spacing:-.01em}
h2::after{content:"";display:block;width:54px;height:4px;border-radius:2px;background:var(--acao);margin-top:10px}
h3{font-size:20px;color:var(--escuro);margin:26px 0 6px}
.lead{color:var(--suave);max-width:760px;margin:14px 0 8px;font-size:17px}
section .lead{margin-bottom:22px}
.ref{border:1px solid var(--prata);border-radius:14px;padding:18px 22px;margin-bottom:12px;background:#fff}
.ref .cit{color:var(--escuro);font-size:15.5px}
.ref .uso{color:var(--suave);margin-top:8px;font-size:15.5px}
.ref .doi{font-size:14px;margin-top:6px}
.ref .doi a{color:var(--acao);font-weight:600}
footer{background:var(--escuro);color:#cfe2ef;padding:38px 5vw;text-align:center}
footer b{color:#fff}
footer img.logo-rodape{height:44px;width:auto;vertical-align:middle}
footer nav{margin:14px 0}
footer nav a{color:#dbe7f1;margin:0 10px;text-decoration:none;font-weight:600;font-size:15px}
footer .legal{font-size:13px;color:#b9cddd}
footer .legal a{color:#b9cddd;margin:0 8px}
a:focus-visible{outline:3px solid #0b6fa4;outline-offset:2px;border-radius:6px}
.skip{position:absolute;left:-999px;top:0;background:var(--acao);color:#fff;padding:10px 16px;font-weight:700;z-index:50;border-radius:0 0 10px 0}
.skip:focus{left:0}
@media(max-width:760px){.logo .sub-marca{display:none}header nav a{margin-left:12px}}
"""


def _ref_html(ref, lang):
    rid, cit, fpt, fen, doi = ref
    if isinstance(cit, tuple):
        cit = cit[0] if lang == "pt" else cit[1]
    frase = fpt if lang == "pt" else fen
    doi_html = ""
    if doi:
        rotulo = "DOI" if lang == "pt" else "DOI"
        doi_html = (f'<p class="doi">{rotulo}: '
                    f'<a href="https://doi.org/{doi}" target="_blank" '
                    f'rel="noopener">{doi}</a></p>')
    return (f'<article class="ref" id="{rid}">\n'
            f'<p class="cit">{cit}</p>\n'
            f'<p class="uso">{frase}</p>\n{doi_html}</article>')


def _pagina(lang):
    pt = lang == "pt"
    if pt:
        titulo = "Base científica — Raul Romão Assessoria Esportiva"
        desc = ("As referências científicas que sustentam a metodologia do "
                "Ciclo Completo de Treinamento e o conteúdo da Raul Romão "
                "Assessoria Esportiva, organizadas por tema.")
        canon = "https://raulromao.com.br/base-cientifica"
        outra = "https://raulromao.com.br/en/scientific-basis"
        h1 = "Base científica"
        intro = ("A metodologia desta casa não é opinião: o motor que monta "
                 "o Ciclo Completo e o conteúdo que publicamos nascem da "
                 "literatura científica do treinamento de corrida. Esta "
                 "página reúne as referências, organizadas por tema, cada "
                 "uma com uma frase do que ela sustenta. Quando um artigo "
                 "novo entra no ar, ele aponta para as referências dele "
                 "aqui.")
        nav = [("/", "Início"), ("/venda", "Ciclo Completo de Treinamento"),
               (outra, "EN")]
        h2_motor = "A base do motor"
        lead_motor = ("As referências que sustentam as decisões do motor: "
                      "ritmos, distribuição de intensidade, progressão, "
                      "treino longo e taper. Elas foram confrontadas com o "
                      "código na auditoria do motor contra a literatura "
                      "científica (dezembro de 2026).")
        h2_pub = "Conteúdo publicado, com a fonte"
        lead_pub = ("Os temas científicos que já viraram conteúdo passaram "
                    "por auditoria da fonte antes de publicar — peso da "
                    "revista, desenho do estudo, números conferidos no "
                    "resumo e limites declarados. São estas as referências "
                    "deles.")
        h2_banco = "Banco de temas em estudo"
        lead_banco = ("Estes temas estão na nossa fila de estudo, cada um "
                      "com o artigo-âncora já identificado. Nada aqui virou "
                      "conteúdo ainda: cada tema só entra no ar depois da "
                      "auditoria completa da fonte.")
        nota_banco = ("Artigo-âncora deste tema no banco de estudo; o "
                      "conteúdo só é publicado depois da auditoria completa "
                      "da fonte.")
        rodape_nav = [("/", "Início"),
                      ("/venda", "Ciclo Completo de Treinamento"),
                      ("/gerar", "Gerar minha planilha")]
        legal = ('<a href="/privacidade">Privacidade</a> · '
                 '<a href="/termos">Termos</a>')
        pular = "Pular para o conteúdo"
        nav_label = "Navegação principal"
        rodape_label = "Navegação do rodapé"
    else:
        titulo = "Scientific basis — Raul Romão Running Coaching"
        desc = ("The scientific references behind the methodology of the "
                "Personalized Running Plan and the content of Raul Romão "
                "Running Coaching, organized by topic.")
        canon = "https://raulromao.com.br/en/scientific-basis"
        outra = "https://raulromao.com.br/base-cientifica"
        h1 = "Scientific basis"
        intro = ("The methodology of this house is not opinion: the engine "
                 "that builds the Personalized Running Plan and the content "
                 "we publish are born from the scientific literature of "
                 "running training. This page gathers the references, "
                 "organized by topic, each with one sentence on what it "
                 "supports. When a new article goes live, it points to its "
                 "references here.")
        nav = [("/en", "Home"), ("/en/quiz", "Free Week 1 quiz"),
               (outra, "PT")]
        h2_motor = "The engine's foundation"
        lead_motor = ("The references behind the engine's decisions: paces, "
                      "intensity distribution, progression, the long run "
                      "and taper. They were checked against the code in the "
                      "audit of the engine against the scientific literature "
                      "(December 2026).")
        h2_pub = "Published content, with its source"
        lead_pub = ("The scientific topics that already became content "
                    "went through a source audit before publishing — "
                    "journal weight, study design, numbers checked against "
                    "the abstract and stated limits. These are their "
                    "references.")
        h2_banco = "Study bank"
        lead_banco = ("These topics are in our study queue, each with its "
                      "anchor paper already identified. Nothing here has "
                      "become content yet: each topic only goes live after "
                      "a full source audit.")
        nota_banco = ("Anchor paper for this topic in the study bank; "
                      "content is only published after a full source audit.")
        rodape_nav = [("/en", "Home"),
                      ("/en", "The Personalized Running Plan"),
                      ("/en/quiz", "Free Week 1 quiz")]
        legal = ('<a href="/en/privacy">Privacy</a> · '
                 '<a href="/en/terms">Terms</a>')
        pular = "Skip to content"
        nav_label = "Main navigation"
        rodape_label = "Footer navigation"

    nav_html = "\n    ".join(
        f'<a href="{href}">{rot}</a>' for href, rot in nav)
    motor_html = "\n".join(_ref_html(r, lang) for r in MOTOR)
    pub_html = ""
    for sec_pt, sec_en, refs in PUBLICADO:
        pub_html += f"<h3>{sec_pt if pt else sec_en}</h3>\n"
        pub_html += "\n".join(_ref_html(r, lang) for r in refs) + "\n"
    banco_html = ""
    for rid, cit, tema_pt, tema_en in BANCO:
        tema = tema_pt if pt else tema_en
        banco_html += (
            f'<article class="ref" id="{rid}">\n'
            f'<p class="cit">{cit} — {tema}.</p>\n'
            f'<p class="uso">{nota_banco}</p>\n</article>\n')
    rodape_nav_html = "\n    ".join(
        f'<a href="{href}">{rot}</a>' for href, rot in rodape_nav)
    lang_attr = "pt-BR" if pt else "en-US"
    hreflang_pt = "https://raulromao.com.br/base-cientifica"
    hreflang_en = "https://raulromao.com.br/en/scientific-basis"

    return f"""<!DOCTYPE html>
<html lang="{lang_attr}">
<head>
<meta charset="UTF-8"><meta name="p:domain_verify" content="adee75091bc0eada94bb5f7cdc221477"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{titulo}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{canon}">
<link rel="alternate" hreflang="pt-BR" href="{hreflang_pt}">
<link rel="alternate" hreflang="en" href="{hreflang_en}">
<link rel="alternate" hreflang="x-default" href="{hreflang_pt}">
<meta property="og:type" content="website">
<meta property="og:title" content="{titulo}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{canon}">
<meta property="og:image" content="https://raulromao.com.br/og-venda.jpg">
<meta name="twitter:card" content="summary_large_image">
<link rel="stylesheet" href="/site.css?v=822f3799f8de">
<style>{CSS}</style>
</head>
<body>
<a class="skip" href="#conteudo">{pular}</a>
<header>
  <div class="logo"><img src="/logo-vertente.png" alt="{'Logo Raul Romão Assessoria Esportiva' if pt else 'Raul Romão Running Coaching logo'}"><span class="sub-marca">ASSESSORIA ESPORTIVA</span></div>
  <nav aria-label="{nav_label}">
    {nav_html}
  </nav>
</header>
<main id="conteudo">
<section>
  <h1>{h1}</h1>
  <p class="lead">{intro}</p>
</section>
<section id="motor">
  <h2>{h2_motor}</h2>
  <p class="lead">{lead_motor}</p>
{motor_html}
</section>
<section id="conteudo-publicado">
  <h2>{h2_pub}</h2>
  <p class="lead">{lead_pub}</p>
{pub_html}</section>
<section id="banco">
  <h2>{h2_banco}</h2>
  <p class="lead">{lead_banco}</p>
{banco_html}</section>
</main>
<footer>
  <p style="margin-bottom:10px"><img class="logo-rodape" src="/logo-vertente.png" loading="lazy" alt="{'Logo Raul Romão Assessoria Esportiva' if pt else 'Raul Romão Running Coaching logo'}"><br><b>{'Assessoria Esportiva' if pt else 'Running Coaching'}</b> · {'Goiânia/GO e online' if pt else 'Goiânia/GO, Brazil and online'}</p>
  <nav aria-label="{rodape_label}">
    {rodape_nav_html}
  </nav>
  <p class="legal">{legal}</p>
</footer>
</body>
</html>
"""


def main():
    (RAIZ / "base-cientifica.html").write_text(_pagina("pt"),
                                               encoding="utf-8")
    (RAIZ / "scientific-basis-en.html").write_text(_pagina("en"),
                                                   encoding="utf-8")
    total = len(MOTOR) + sum(len(r) for _, _, r in PUBLICADO) + len(BANCO)
    print(f"hub gerado: {total} referencias "
          f"(motor {len(MOTOR)}, publicado "
          f"{sum(len(r) for _, _, r in PUBLICADO)}, banco {len(BANCO)})")


if __name__ == "__main__":
    main()
