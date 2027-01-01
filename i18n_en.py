"""English display layer for the Personalized Running Plan.

Rebuilt directly in the official repository on 2026-12-17 from the
approved previews/reports (parity rule: same product, same quality;
only language and units change). The training engine keeps computing
in km/PT; this module only localizes what is displayed, never mutates
the PT plan. EN generation mirrors PT; EN_ENABLED=0 is the reversal switch.
"""
from __future__ import annotations

import copy
import logging
import os
import re

KM_PER_MILE = 1.609344


def en_enabled() -> bool:
    """EN is on by default; EN_ENABLED=0 turns every /en route off."""
    return os.environ.get("EN_ENABLED", "1").strip() != "0"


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
    # Fase 1, Lote 2 (L6/L7): textos novos nascem com tradução pareada.
    ("Terreno ondulado considerado: nos treinos leves e no longo, o esforço manda e o pace varia nas subidas — não force para segurar o ritmo na subida; nas descidas, passos curtos e controlados.",
     "Rolling terrain taken into account: on easy runs and the long run, effort leads and pace varies on the climbs — do not push to hold pace uphill; on descents, take short, controlled steps."),
    ("Terreno montanhoso considerado: nos treinos leves e no longo, o esforço manda e o pace varia bastante nas subidas; faça os treinos de qualidade no trecho mais plano que encontrar e desça com passos curtos e controlados.",
     "Hilly terrain taken into account: on easy runs and the long run, effort leads and pace varies a lot on the climbs; do quality sessions on the flattest stretch you can find and descend with short, controlled steps."),
    ("Treinos em esteira considerados: use inclinação de 0,5% a 1% para simular a corrida ao ar livre; o pace da esteira pode divergir um pouco do pace de rua e do GPS.",
     "Treadmill sessions taken into account: use a 0.5% to 1% incline to simulate outdoor running; treadmill pace can differ slightly from road and GPS pace."),
    ("Subidas no percurso: suba em esforço leve, sem buscar pace; desça com passos curtos e controlados.",
     "Hills on the route: climb at an easy effort, without chasing pace; descend with short, controlled steps."),
    ("Subidas no percurso: inclua subidas neste treino, sempre em esforço leve; desça com passos curtos e controlados.",
     "Hills on the route: include climbs in this session, always at an easy effort; descend with short, controlled steps."),
    # Fase 2, Lote 1 (dívida EN): frases do motor/amostra que caiam no
    # fallback palavra-por-palavra e viravam híbridos PT/EN no PDF e na
    # amostra. Chaves casam com o texto como ele chega ao glossário
    # (depois das regexes de unidade; por isso a frase da meia traz
    # "13.11 mi", forma já convertida de "21 km").
    ("cada km", "each mile"),
    ("Descanso — polimento: menos dias para chegar inteiro",
     "Rest — taper: fewer days to arrive whole"),
    ("polimento: uma ativação só na semana, o resto é leve",
     "taper: only one activation in the week, the rest is easy"),
    ("suba em esforço leve, sem buscar pace; desça com passos curtos e controlados",
     "climb at an easy effort, without chasing pace; descend with short, controlled steps"),
    ("inclua subidas neste treino, sempre em esforço leve; desça com passos curtos e controlados",
     "include climbs in this session, always at an easy effort; descend with short, controlled steps"),
    ("no plano (na subida, guie-se pelo esforço, não pelo relógio)",
     "on the flat (on the climb, let effort guide you, not the clock)"),
    ("guie-se pelo esforço, não pelo relógio",
     "let effort guide you, not the clock"),
    ("Esforço equivalente", "Equivalent effort"),
    ("firmes e controlados em Z3", "firm and controlled in Z3"),
    ("respiração ainda conversável", "breathing still conversational"),
    ("Construindo base", "Building base"),
    ("Base gradual (lógica Lydiard), com run-walk quando fizer sentido",
     "Gradual base (Lydiard logic), with run-walk when it makes sense"),
    ("quando fizer sentido", "when it makes sense"),
    ("Estreante em construção", "Beginner building up"),
    ("Pelas suas respostas, o que você precisa não é de mais intensidade — é de uma progressão que o seu corpo acompanhe.",
     "From your answers, what you need is not more intensity — it is a progression your body can keep up with."),
    ("Retorno ao jogo", "Back in the game"),
    ("Você já correu antes: a volta precisa de rampa, não de atalho. A semana abaixo parte de onde você está hoje, não de onde você parou.",
     "You have run before: coming back needs a ramp, not a shortcut. The week below starts from where you are today, not from where you left off."),
    ("Rumo à primeira meia", "Toward your first half marathon"),
    ("A meia maratona pune quem improvisa. A semana abaixo é a base do ciclo que te leva aos 13.11 mi com progressão de verdade.",
     "A half marathon punishes improvisation. The week below is the base of the cycle that takes you to 13.11 mi with real progression."),
    ("Primeiro, correr sem dor", "First, run without pain"),
    ("Planilha não trata dor. Mas a semana abaixo já nasce com progressão conservadora, que é como a carga deveria subir para não machucar.",
     "A plan does not treat pain. But the week below already starts with a conservative progression, which is how the load should build so it does not injure you."),
    ("Base e constância", "Base and consistency"),
    ("Com sua distância-alvo definida, o que faz diferença é um ciclo com começo, meio e progressão — não treinos soltos que se repetem.",
     "With your target distance set, what makes the difference is a cycle with a beginning, middle and progression — not loose workouts that just repeat."),
    ("Combustível do longo: mire", "Long-run fueling: aim for"),
    ("de carboidrato neste longo, subindo",
     "of carbohydrate in this long run, building up"),
    ("a cada 1-2 longos até o alvo tolerado",
     "every 1-2 long runs up to your tolerated target"),
    ("registrando desconforto gastrointestinal; na prova, só o que foi treinado",
     "logging any gastrointestinal discomfort; on race day, use only what you have trained with"),
    ("até o alvo tolerado", "up to the tolerated target"),
    ("Com menos de 3 dias/semana, o longão concentra uma fatia maior do volume (perto de metade da semana) e a evolução é mais lenta.",
     "With fewer than 3 days/week, the long run takes a larger share of the volume (close to half the week) and progression is slower."),
    ("Calor forte previsto: ritmo-alvo", "Strong heat expected: goal pace"),
    ("mais lento que o de clima ameno, qualidade guiada por PSE/talk test e bloco de aclimatação de 10-14 dias antes da prova, sem roubar o polimento.",
     "slower than in mild weather, quality guided by RPE/talk test and a 10-14 day acclimation block before the race, without stealing the taper."),
    ("Calor previsto: ajuste o ritmo-alvo em", "Heat expected: adjust the goal pace by"),
    ("e aclimate por 10-14 dias; no treino quente, PSE e talk test mandam mais que o pace do relógio.",
     "and acclimate for 10-14 days; in hot training, RPE and the talk test matter more than watch pace."),
    ("Se a prova cair em calor, reduza o ritmo-alvo em 2-4% (mais em prova longa) e guie a qualidade por PSE/talk test.",
     "If race day is hot, reduce the goal pace by 2-4% (more in a long race) and guide quality work by RPE/talk test."),
    ("Âncoras de campo: leve é conseguir falar frases completas (PSE 2-3/10); limiar é só frases curtas (PSE 6-7/10). Em calor, cansaço ou pace velho, a âncora manda mais que o relógio.",
     "Field anchors: easy means being able to speak full sentences (RPE 2-3/10); threshold is short phrases only (RPE 6-7/10). In heat, fatigue or with a stale pace, the anchor rules over the clock."),
    ("Retorno pós-pausa/doença: recomece perto de 50-70% do volume anterior, volume antes de intensidade; cross-training mantém aeróbio, mas não substitui tolerância ao impacto.",
     "Return after a break/illness: restart near 50-70% of your previous volume, volume before intensity; cross-training maintains aerobic fitness, but does not replace impact tolerance."),
    ("Retorno de pausa de 7-14 dias: volte uma semana no ciclo e retome a progressão sem compensar o que faltou.",
     "Return from a 7-14 day break: go back one week in the cycle and resume the progression without making up for what was missed."),
    ("Pausa curta (até 7 dias): retome o ciclo sem dobrar treino para compensar.",
     "Short break (up to 7 days): resume the cycle without doubling a workout to make up for it."),
    ("Perdeu um treino, não compense dobrando o seguinte: siga o ciclo.",
     "Missed a workout? Do not make up for it by doubling the next one: follow the cycle."),
    ("Aderência: uma meta de processo por semana (ex.: cumprir os dias leves) + registro simples de feito/PSE/dor/sono; plano B de 20 min vale mais que semana zerada.",
     "Adherence: one process goal per week (e.g., completing the easy days) + a simple log of done/RPE/pain/sleep; a 20 min plan B beats a zero week."),
    ("Iniciante pode repetir a semana sem punição: concluir o ciclo vale mais que o ritmo.",
     "Beginners may repeat the week without penalty: finishing the cycle matters more than pace."),
    ("Volume atual baixo para meia maratona: pico limitado pela sua base neste ciclo.",
     "Current volume is low for a half marathon: the peak is limited by your base in this cycle."),
    ("neste ciclo", "in this cycle"),
    ("neste longo", "in this long run"),
    ("neste", "in this"),
    ("carboidrato", "carbohydrate"),
    ("equivalente", "equivalent"),
    ("relógio", "clock"),
    ("ativação", "activation"),
    ("firmes", "firm"),
    ("controlados", "controlled"),
    ("respiração", "breathing"),
    ("conversável", "conversational"),
    ("lógica", "logic"),
    ("longos", "long runs"),
    ("mire", "aim for"),
    ("subindo", "building up"),
    ("Tempo máximo por sessão aplicado: o treino longo foi limitado a cerca de",
     "Maximum session time applied: the long run was capped at about"),
    ("para caber no seu teto de tempo",
     "to fit your session time cap"),
    ("Se quiser o longo completo do ciclo, aumente o tempo máximo do dia do longo, adicione um dia de treino ou aceite uma preparação mais conservadora.",
     "If you want the full long run of this cycle, raise the maximum time on your long day, add a training day, or accept a more conservative build."),
    # C-1a (Lote Correções Potencialização): a divulgação do corte
    # de volume do teto de tempo, em fragmentos ao redor dos números.
    ("O teto também reduziu o volume total exibido:",
     "The cap also reduced the total displayed volume:"),
    ("planejados,", "planned,"),
    ("entregues — cerca de", "delivered — about"),
    ("a menos.", "less."),
    # (o "1 km" desta frase ja virou "0.62 mi" pela regex de km que
    # roda antes do glossario; a chave casa com o texto convertido)
    ("Tempo máximo por sessão muito curto: mesmo no mínimo seguro de 0.62 mi por dia, alguma sessão passa do seu teto — essas sessões saíram no mínimo seguro, acima do teto pedido. Aumente o tempo máximo por sessão para o plano caber inteiro no seu tempo.",
     "Maximum session time too short: even at the safe minimum of 0.62 mi per day, some sessions exceed your cap — those sessions came out at the safe minimum, above the requested cap. Raise the maximum session time so the plan fits fully into your schedule."),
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
    # Real-plan vocabulary (post-purchase PDF): complete phrases and
    # single words generated by the PT engine / _blocos_enxutos.
    ("Construção da primeira maratona", "First-marathon build"),
    ("este ciclo se organiza para chegar a", "this cycle is organized to reach"),
    ("de longo por marcos graduais", "for the long run through gradual milestones"),
    ("piso de", "floor of"),
    ("meta de", "target of"),
    ("concentrando a semana-pico no longo e aliviando véspera e dias comuns", "concentrating peak week on the long run and easing the day before and ordinary days"),
    ("É essa bagagem que sustenta os", "That durability is what sustains the"),
    ("resistência, fadiga e teste de gel no longo grande", "endurance, fatigue and gel testing in the big long run"),
    ("Progressão do longo", "Long-run progression"),
    ("o plano sobe por marcos dentro do ciclo, sem salto brusco de uma semana para outra", "the plan rises through milestones inside the cycle, with no abrupt jump from one week to the next"),
    ("Meta agressiva para um ciclo", "Aggressive goal for one cycle"),
    ("mais de", "more than"),
    ("o plano progride com segurança", "the plan progresses safely"),
    ("considere meta intermediária ou ciclo mais longo", "consider an intermediate goal or a longer cycle"),
    ("Volume alto para", "High volume for"),
    ("dias/semana", "days/week"),
    ("pico limitado a", "peak capped at"),
    ("para não virar dois longões seguidos", "so it does not become two long runs back to back"),
    ("Um dia a mais distribuiria melhor", "One more day would distribute it better"),
    ("Dados declarados com inconsistência entre si", "Declared data are inconsistent with each other"),
    ("o ciclo partiu de uma âncora conservadora de volume", "the cycle started from a conservative volume anchor"),
    ("Se algum dado estava errado, use a janela de correção de 30 minutos ou fale com o suporte", "If any data were wrong, use the 30-minute correction window or contact support"),
    ("Base piramidal para", "Pyramidal base for"),
    ("muito leve, moderado controlado e strides de coordenação", "mostly easy, controlled moderate work and coordination strides"),
    ("Descarga: absorver o bloco anterior, qualidade reduzida de propósito", "Deload: absorb the previous block, quality reduced on purpose"),
    ("Semana de ritmo de prova", "Race-pace week"),
    ("Semana de limiar", "Threshold week"),
    ("Semana de VO2máx", "VO2max week"),
    ("Semana de durabilidade", "Durability week"),
    ("bloco em ritmo de prova no longo", "race-pace block inside the long run"),
    ("prioridade de", "priority for"),
    ("na fase específica, dentro dos tetos de dose", "in the specific phase, inside the dose caps"),
    ("na fase específica", "in the specific phase"),
    ("Polimento: menos volume, toque de ritmo para chegar inteiro", "Taper: less volume, a touch of pace to arrive whole"),
    ("Semana da prova: chegar descansado e executar o ritmo-alvo", "Race week: arrive rested and execute goal pace"),
    ("semana da prova", "race week"),
    ("Corredor em evolução", "Developing runner"),
    ("Corredor experiente", "Experienced runner"),
    ("Corredor iniciante", "Beginner runner"),
    ("com faixa (piramidal na base, polarizado no específico), ritmos e tetos Daniels", "with a band (pyramidal in base, polarized in the specific phase), Daniels paces and caps"),
    ("Experiente: limiar fracionado, bloco específico seguro em ritmo de prova, mais qualidade dentro da faixa", "Experienced: split threshold work, a safe specific race-pace block, more quality inside the band"),
    ("começando agora: base primeiro, qualidade na dose certa", "starting now: base first, quality in the right dose"),
    ("cada terço um pouco mais firme, sem passar do limiar", "each third a little firmer, without crossing threshold"),
    ("Moderado em Terços", "Moderate in thirds"),
    ("moderados em Z3", "moderate in Z3"),
    ("Moderado", "Moderate"),
    ("moderados", "moderate"),
    ("em limiar", "at threshold"),
    ("limiar contínuo", "continuous threshold"),
    ("limiar", "threshold"),
    ("Limiar", "Threshold"),
    ("com descanso de", "with rest of"),
    ("trotando leve entre cada tiro", "jogging easy between each repetition"),
    ("trotando leve entre os blocos", "jogging easy between blocks"),
    ("trotando leve entre cada bloco", "jogging easy between each block"),
    ("trotando leve entre cada trecho", "jogging easy between each segment"),
    ("trotando leve", "jogging easy"),
    ("parado ou caminhando", "standing or walking"),
    ("se não sustentar o pace, faça parte do descanso", "if you cannot hold the pace, take part of the rest"),
    ("em vez de forçar o próximo tiro", "instead of forcing the next repetition"),
    ("qualidade acima de volume: descanso passivo (parado ou caminhando) é bem-vindo para chegar inteiro em cada tiro", "quality above volume: passive rest (standing or walking) is welcome so you arrive whole for each repetition"),
    ("trote leve é o padrão nesta fase; se o pace cair, faça parte do descanso parado ou caminhando (passivo) para sustentar o próximo tiro", "easy jogging is the standard in this phase; if pace drops, take part of the rest standing or walking (passive) to sustain the next repetition"),
    ("Obs. descanso", "Rest note"),
    ("passivo", "passive"),
    ("soltura", "shakeout"),
    ("Soltura", "Shakeout"),
    ("descarga", "deload"),
    ("Descarga", "Deload"),
    ("strides curtos; largue no ritmo-alvo sem forçar o primeiro terço", "short strides; start at goal pace without forcing the first third"),
    ("A distância da prova não entra no volume de treino da semana", "The race distance does not count toward the week's training volume"),
    ("aquecimento leve de", "easy warm-up of"),
    ("Dia da prova", "Race day"),
    ("Descanso pós-prova — recuperação", "Post-race rest - recovery"),
    ("Descanso — véspera da prova", "Rest - day before the race"),
    ("véspera da prova", "day before the race"),
    ("pós-prova", "post-race"),
    ("recuperação", "recovery"),
    ("sem forçar", "without forcing"),
    ("primeiro terço", "first third"),
    ("um pouco mais rápido", "a little faster"),
    ("um pouco mais firme", "a little firmer"),
    ("um pouco", "a little"),
    ("terminando", "finishing"),
    ("Melhorar Tempo", "Improve Time"),
    ("Completar a Prova", "Complete the Race"),
    ("Alta Performance", "High Performance"),
    ("Polimento (Tapering)", "Taper"),
    ("curtos", "short"),
    ("largue", "start"),
    ("semana de durabilidade: o bloco em pace de prova do longo é a exposição de qualidade da semana", "durability week: the race-pace block in the long run is the week's quality exposure"),
    ("semana de durabilidade", "durability week"),
    ("exposição de qualidade", "quality exposure"),
    ("Força no polimento: 1x leve, só gesto e ativação, sem carga nova nem dor muscular para a prova", "Strength in the taper: 1x light, movement and activation only, no new load or muscle soreness before the race"),
    ("Você declarou força 2x/semana ou mais: mantenha, longe do dia de qualidade e da véspera do longo", "You reported strength 2x/week or more: keep it, away from the quality day and the day before the long run"),
    ("Você declarou força 1x/semana: mantenha esse dia e, se sobrar energia na base, some a segunda sessão do módulo", "You reported strength 1x/week: keep that day and, if energy remains in base, add the module's second session"),
    ("Dor articular não é meta", "Joint pain is not a goal"),
    ("Ajuste de segurança", "Safety adjustment"),
    ("Ciclo maior que 24 semanas: esta planilha cobre as 24 primeiras semanas", "Cycle longer than 24 weeks: this plan covers the first 24 weeks"),
    ("SEM o polimento e SEM a semana da prova", "WITHOUT the taper and WITHOUT race week"),
    ("A partir de", "From"),
    ("gere o novo ciclo com um novo código", "generate the new cycle with a new code"),
    ("Dia leve é leve de verdade e a véspera do longo é protegida", "Easy days are truly easy and the day before the long run is protected"),
    ("Dor que altera a passada, dor no peito, tontura ou palpitação: pare e procure avaliação profissional", "Pain that changes your stride, chest pain, dizziness or palpitations: stop and seek professional evaluation"),
    ("O limiar (Z4) nasce do seu tempo atual; o ritmo de prova é a meta do ciclo — não force o limiar no ritmo de prova", "Threshold (Z4) comes from your current time; race pace is the cycle goal - do not force threshold at race pace"),
    ("em", "in"),
    ("com", "with"),
    ("de", "of"),
    ("e", "and"),
    ("para", "for"),
    ("sem", "without"),
    ("ou", "or"),
    ("a", "to"),
    ("o", "the"),
    ("os", "the"),
    ("as", "the"),
    ("um", "a"),
    ("uma", "a"),
    ("do", "of the"),
    ("da", "of the"),
    ("dos", "of the"),
    ("das", "of the"),
    ("no", "in the"),
    ("na", "in the"),
    ("nos", "in the"),
    ("nas", "in the"),
    ("ao", "to the"),
    ("à", "to the"),
    ("se", "if"),
    ("que", "that"),
    ("não", "not"),
    ("mais", "more"),
    ("muito", "very"),
    ("pouco", "little"),
    ("cada", "each"),
    ("entre", "between"),
    ("sobre", "about"),
    ("até", "up to"),
    ("antes", "before"),
    ("depois", "after"),
    ("hoje", "today"),
    ("agora", "now"),
    ("só", "only"),
    ("já", "already"),
    ("também", "also"),
    ("quando", "when"),
    ("onde", "where"),
    ("como", "as"),
    ("por", "by"),
    ("pelo", "by the"),
    ("pela", "by the"),
    ("seu", "your"),
    ("sua", "your"),
    ("seus", "your"),
    ("suas", "your"),
    ("você", "you"),
    ("este", "this"),
    ("esta", "this"),
    ("esse", "that"),
    ("essa", "that"),
    ("isso", "that"),
    ("aquele", "that"),
    ("muita", "much"),
    ("muitos", "many"),
    ("muitas", "many"),
    ("outro", "other"),
    ("outra", "other"),
    ("mesmo", "same"),
    ("mesma", "same"),
    ("novo", "new"),
    ("nova", "new"),
    ("primeiro", "first"),
    ("primeira", "first"),
    ("segundo", "second"),
    ("último", "last"),
    ("última", "last"),
    ("grande", "big"),
    ("pequeno", "small"),
    ("bom", "good"),
    ("boa", "good"),
    ("melhor", "better"),
    ("pior", "worse"),
    ("alto", "high"),
    ("alta", "high"),
    ("baixo", "low"),
    ("baixa", "low"),
    ("longo", "long"),
    ("curto", "short"),
    ("curta", "short"),
    ("fácil", "easy"),
    ("difícil", "hard"),
    ("rápido", "fast"),
    ("lento", "slow"),
    ("leve", "easy"),
    ("forte", "strong"),
    ("moderado", "moderate"),
    ("moderada", "moderate"),
    ("contínuo", "continuous"),
    ("contínua", "continuous"),
    ("progressivo", "progressive"),
    ("progressiva", "progressive"),
    ("específico", "specific"),
    ("específica", "specific"),
    ("geral", "general"),
    ("total", "total"),
    ("semanal", "weekly"),
    ("diário", "daily"),
    ("atual", "current"),
    ("anterior", "previous"),
    ("seguinte", "next"),
    ("próximo", "next"),
    ("próxima", "next"),
    # Paridade 17/12 (auditoria PT x EN): frases inteiras das três
    # famílias que saíam em língua mista no PDF EN — strides/base
    # do iniciante, estímulo de subida e nota de segurança da dor,
    # mais os avisos/módulos que as acompanham.
    ("sem tiro forte nas primeiras semanas", "no hard intervals in the first weeks"),
    ("nas duas primeiras semanas", "in the first two weeks"),
    ("com trechos de corrida/caminhada se precisar", "with run/walk segments if you need them"),
    ("comece técnico e submáximo nas primeiras semanas e progrida a carga com orientação; o ganho de economia pede carga alta depois da aprendizagem, não no primeiro dia", "start technical and submaximal in the first weeks and build the load with guidance; the running-economy gain calls for heavy loads after the learning phase, not on day one"),
    ("com descanso descendo leve caminhando ou trotando entre cada subida", "with recovery coming back down easy, walking or jogging, between each climb"),
    ("descendo leve caminhando ou trotando", "coming back down easy, walking or jogging"),
    ("entre cada subida", "between each climb"),
    ("sem forçar as subidas", "without pushing the climbs"),
    ("c/ descida leve", "with an easy descent"),
    ("descida leve", "easy descent"),
    ("subida firme", "firm uphill"),
    ("subida forte", "hard uphill"),
    ("subida controlada", "controlled uphill"),
    ("subidas", "climbs"),
    ("subida", "climb"),
    ("descida", "descent"),
    ("Rodagem leve com dor em observação", "Easy run with pain under observation"),
    ("rodagem leve com dor em observação", "easy run with pain under observation"),
    ("com dor em observação", "with pain under observation"),
    ("sem tiro e sem strides enquanto houver dor", "no intervals and no strides while there is pain"),
    ("se a dor aumentar durante o treino, pare", "if the pain increases during the workout, stop"),
    ("planilha não trata dor", "a plan does not treat pain"),
    ("enquanto houver dor", "while there is pain"),
    ("sem tiro forte", "no hard intervals"),
    ("sem tiro", "no intervals"),
    ("Com dor atual, o treino longo fica limitado a", "With current pain, the long run is capped at"),
    ("neste ciclo (abaixo do teto de", "in this cycle (below the ceiling of"),
    ("sem dor) e sem tiro forte: geração única não acompanha a dor, então a dose nasce conservadora", "without pain) and with no hard intervals: a one-time generation does not track the pain, so the dose starts conservative"),
    ("Dor que altera a passada ou não melhora pede avaliação presencial", "Pain that changes your stride or does not improve calls for an in-person evaluation"),
    ("Com dor atual, o plano fica conservador e sem tiro forte; dor que altera a passada, é focal no osso ou acorda à noite pede avaliação presencial", "With current pain, the plan stays conservative, with no hard intervals; pain that changes your stride, is focal on the bone or wakes you at night calls for an in-person evaluation"),
    ("Retorno de pausa: o treino longo fica limitado a", "Returning from a break: the long run is capped at"),
    ("neste ciclo, com rampa gradual de volume, para não transformar o retorno em salto", "in this cycle, with a gradual volume ramp, so the return does not become a jump"),
    ("Sem fortalecimento declarado: inclua força 1-2x/semana, longe do dia de qualidade", "No strength training reported: add strength 1-2x/week, away from the quality day"),
    ("Idade considerada: progressão gradual e recuperação priorizada", "Age taken into account: gradual progression and prioritized recovery"),
    ("Volume alto para", "High volume for"),
    ("dias/semana: pico limitado a", "days/week: peak capped at"),
    ("para não virar dois longões seguidos. Um dia a mais distribuiria melhor", "so it does not become two long runs back to back. One more day would spread it better"),
    ("Dor óssea focal é trava dura: sem testar correndo, sem qualidade nem salto; procure avaliação médica/fisioterapêutica antes de progredir", "Focal bone pain is a hard stop: no test runs, no quality work and no jumping; seek medical/physiotherapy evaluation before progressing"),
    ("Dor tendínea acima de 5/10: reduza carga e velocidade e procure avaliação; não force o ciclo por cima da dor", "Tendon pain above 5/10: reduce load and speed and seek evaluation; do not force the cycle through the pain"),
    ("Dor tendínea monitorada: só siga leve se ficar ≤5/10, voltar ao basal na manhã seguinte e não piorar semana a semana; corte velocidade/subida/salto e inclua força lenta orientada", "Monitored tendon pain: keep it easy only if it stays at or below 5/10, returns to baseline the next morning and does not worsen week to week; cut speed/climbs/jumping and add slow guided strength work"),
    ("Sem dor declarada: qualquer dor focal no osso, noturna ou que altere a passada interrompe a progressão e pede avaliação", "No pain reported: any focal bone pain, night pain or pain that changes your stride stops the progression and calls for evaluation"),
    ("Semana conservadora por causa da dor: só leve, sem progressivo, strides ou limiar enquanto houver dor", "Conservative week because of the pain: easy only, no progression run, strides or threshold work while there is pain"),
    ("Força adaptada à dor: sem pliometria nem salto; carga progressiva tolerada e, se for tendão, trabalho lento e pesado orientado (HSR) fora do dia de qualidade", "Strength adapted to the pain: no plyometrics or jumping; progressive load as tolerated and, if it is tendon pain, slow heavy guided work (HSR) away from the quality day"),
    ("carga conservadora e progressão gradual neste ciclo", "conservative load and gradual progression in this cycle"),
    ("menos de 6 meses correndo: progressão gradual neste ciclo", "running for less than 6 months: gradual progression in this cycle"),
    ("idade 60+: progressão e qualidade mais conservadoras", "age 60+: more conservative progression and quality work"),
    ("começando agora: base primeiro, qualidade na dose certa", "starting now: base first, quality work in the right dose"),
    ("retomando agora: rampa gradual, sem atalho", "returning now: gradual ramp, no shortcuts"),
    ("menor de 18 anos: progressão conservadora", "under 18: conservative progression"),
    ("dor atual", "current pain"),
    ("Rodagem", "Easy run"),
    ("rodagem", "easy run"),
    ("voltando trotando/caminhando entre eles", "jogging back easy between them"),
    ("strides leves no final", "easy strides at the end"),
    ("Rampa de Força", "Strength Ramp"),
    ("Rampa", "Ramp"),
    ("rampa", "ramp"),
    ("esforço forte", "hard effort"),
    ("esforço", "effort"),
    # Lote Cobertura do Glossário EN (18/12/2026): lacunas medidas
    # pela enumeração ampla (matriz estendida de 725 planos +
    # narrativos + sondas da família V1) — frases reais do motor que
    # caíam no caminho seguro da governança (PT íntegro no PDF EN).
    # Chaves das frases completas casam com o texto em estágio de
    # glossário (depois das regexes de unidade), como no Lote 1 da
    # Fase 2. Nenhuma tradução existente muda.
    ("Maratona em 3 dias/semana: para construir o longo de 17.40–18.64 mi, ele concentra perto de metade da semana-pico e os outros dois dias ficam aliviados. Um quarto dia distribuiria melhor a mesma bagagem.",
     "Marathon on 3 days/week: to build the 17.40–18.64 mi long run, it concentrates close to half of the peak week and the other two days are eased. A fourth day would spread the same load better."),
    ("Maratona em 3 dias/semana tem teto real de durabilidade: neste formato o longão fica em torno de até 16.16 mi, porque não há dias suficientes para distribuir um longo maior sem concentrar a semana. Para longos de 18.64–21.13 mi, o formato precisa de 4 ou mais dias/semana e volume que sustente.",
     "Marathon on 3 days/week has a real durability ceiling: in this format the long run stays around up to 16.16 mi, because there are not enough days to spread a longer long run without concentrating the week. For long runs of 18.64–21.13 mi, the format needs 4 or more days/week and the volume to sustain them."),
    ("qualidade concentrada no estímulo principal da semana",
     "quality concentrated in the week's main stimulus"),
    ("sem segundo estímulo enquanto houver dor",
     "no second stimulus while there is pain"),
    ("Ritmo de Limiar", "Threshold pace"),
    ("começando", "starting"),
    ("com o ritmo leve atual", "with the current easy pace"),
    ("de longo passariam de", "long run would exceed"),
    ("de duração segura", "of safe duration"),
    ("Construção da primeira maratona ajustada",
     "First-marathon build, adjusted"),
    ("duração máxima do longo (3h50) no seu ritmo leve: meta ajustada para",
     "maximum long-run duration (3h50) at your easy pace: target adjusted to"),
    ("o ciclo mira", "the cycle targets"),
    ("com véspera protegida e dias comuns aliviados",
     "with the day before protected and ordinary days eased"),
    # Item 2 (18/12/2026): rótulos das exportações do ciclo (título
    # da sessão e nomes de passo do calendário/Garmin/COROS). São o
    # vocabulário fechado dos rótulos do motor; frases completas
    # primeiro, fragmentos como rede — mesmo padrão dos lotes
    # anteriores. A trava de cobertura coleta este caminho também.
    ("Soltura Leve Pré-Longo", "Pre-long-run shakeout"),
    ("Tempo Aeróbico Contínuo", "Continuous aerobic tempo"),
    ("Limiar Contínuo", "Continuous threshold"),
    ("Longo específico", "Specific long run"),
    ("Rodagem Moderada Progressiva", "Progressive moderate run"),
    ("Limiar Progressivo Estendido", "Extended progressive threshold"),
    ("Cruzeiros de Limiar", "Threshold cruise intervals"),
    ("Cruzeiros Estendidos", "Extended cruise intervals"),
    ("Subidas no percurso", "Hills on the route"),
    ("Limiar Fracionado", "Fractioned threshold"),
    ("Limiar Progressivo", "Progressive threshold"),
    ("Limiar de Lactato", "Lactate threshold"),
    ("Blocos Moderados", "Moderate blocks"),
    ("Fartlek Progressivo", "Progressive fartlek"),
    ("Fartlek Ondulado", "Rolling fartlek"),
    ("Fartlek de Prova", "Race fartlek"),
    ("Fartlek Leve", "Easy fartlek"),
    ("Base inicial", "Initial base"),
    ("Cruzeiros", "Cruise intervals"),
    ("Blocos", "Blocks"),
    ("Blocos de Ritmo de Prova", "Race-pace blocks"),
    ("Ativação Progressiva Curta", "Short progressive activation"),
    ("Blocos Estendidos de Ritmo", "Extended pace blocks"),
    ("Blocos Curtos Moderados", "Short moderate blocks"),
    ("Blocos Moderados Curtos", "Short moderate blocks"),
    ("Ativação Progressiva", "Progressive activation"),
    ("Ativação em Blocos", "Block activation"),
    ("Ativação de Ritmo", "Pace activation"),
    ("Ativação Curta", "Short activation"),
    ("Blocos de Ritmo", "Pace blocks"),
    ("Blocos Crescentes", "Progressive blocks"),
    ("Cruzeiros Aeróbicos", "Aerobic cruise intervals"),
    ("Fartlek Específico", "Specific fartlek"),
    ("Fartlek Aeróbico", "Aerobic fartlek"),
    ("Fartlek de Ritmo", "Pace fartlek"),
    ("Tempo Aeróbico", "Aerobic tempo"),
    ("Longo de descarga", "Cutback long run"),
    ("Recuperação leve", "Easy recovery"),
    ("Aq progressivo", "Progressive warm-up"),
    ("Retorno leve", "Easy return"),
    ("Longo leve", "Easy long run"),
    ("Rodagem leve", "Easy run"),
    ("Sustentação", "Sustained"),
    ("Ativação", "Activation"),
    ("Corrida", "Run"),
    ("Soltura", "Shakeout"),
    ("Curtos", "Short"),
    ("Tiros", "Reps"),
    ("Ritmo", "Pace"),
    ("PROVA", "RACE"),
    ("Desaq", "Cool-down"),
    ("Aq", "Warm-up"),
    # Item 4 (19/12/2026): famílias achadas pela enumeração
    # ESTRUTURAL do banco de estímulos (produto cartesiano do banco
    # + esqueletos da reescrita de dose + geradores fixos — 7.664
    # inputs derivados). A coleta por sorteio (semente/data) nunca
    # desenhou estas famílias; a de coordenação só apareceu quando
    # o calendário virou para 19/12 e quebrou a trava na publicação
    # do item 3. Nenhuma tradução existente muda.
    ("Strides de Coordenação", "Coordination Strides"),
    # Bloco 2 (F2): buraco latente que a régua ampliada revelou —
    # "leves" virou marcador e a enumeração estrutural passou a
    # enxergar a família sem cobertura (a governança era cega a ela).
    ("Strides Estendidos Leves", "Extended Easy Strides"),
    ("strides estendidos leves", "extended easy strides"),
    ("Coordenação", "Coordination"),
    ("coordenação", "coordination"),
    ("força específica sem impacto de tiro",
     "specific strength with no interval impact"),
    ("mesmo esforço dos tiros, sem impacto",
     "same effort as the intervals, without the impact"),
    ("impacto de tiro", "interval impact"),
    ("sem impacto", "without the impact"),
    ("impacto", "impact"),
    ("cada repetição um pouco mais firme", "each rep a little firmer"),
    ("repetição", "rep"),
    ("repetições", "reps"),
    ("aceleração solta e confortável", "loose, comfortable acceleration"),
    ("aceleração solta", "loose acceleration"),
    ("confortável", "comfortable"),
    ("sem pace-alvo", "no target pace"),
    ("pace-alvo", "target pace"),
    ("Nos strides", "On the strides"),
    # Bloco 2 (F2 ampliado): titulos de fartlek que faltavam — todos
    # caiam no calque "Fartlek of ..." (a familia segue o padrao da
    # casa: adjetivo primeiro, como "Race fartlek"/"Pace fartlek").
    ("Fartlek de Blocos Crescentes", "Progressive-blocks fartlek"),
    ("Fartlek de 1500m", "1500m fartlek"),
    ("Fartlek de 600m", "600m fartlek"),
    ("Fartlek de Minutos", "Minute fartlek"),
    ("Fartlek de Toque", "Touch fartlek"),
    # Bloco 2 (F2 ampliado): rotulo da zona Z6 — o PT diz "Tiro
    # curto"; "Short strides" era outro conceito (strides sao
    # conteudo de sessao, nao o nome da zona).
    ("Tiro curto", "Short reps"),
    ("tiro curto", "short reps"),
    # Bloco 2 (F2 ampliado, A9): fragmentos-fonte dos nomes de passo
    # do COROS. Os nomes sao truncados em 40 caracteres no parsing
    # (main._passos_da_estrutura), entao a frase inteira raramente
    # chega ao tradutor: quem chega e o fragmento truncado.
    ("voltando trotando/caminhando entre eles",
     "jogging or walking back between them"),
    ("voltando", "jogging back"),
    ("dentro da zona", "within the zone"),
    # O7 (Bateria nº 4, 22/12/2026): fragmento da redação variante
    # da micro-dose ("..., terminando no teto da zona") — sem esta
    # entrada a governança rejeita a candidata por resíduo "teto"
    # e a frase vaza em PT para a entrega EN.
    ("terminando no teto da zona", "finishing at the top of the zone"),
    ("da zona", "of the zone"),
    ("zona", "zone"),
    # Bloco 2 (F2 ampliado): fragmentos de descanso que sobrevivem
    # a reescrita enxuta em linhas de fartlek ("em Z3 c/ 2' leves
    # entre blocos") e o substantivo solto da mesma familia.
    ("leves entre blocos", "easy between blocks"),
    ("leves entre trechos", "easy between stretches"),
    ("leve entre trechos", "easy between stretches"),
    ("leve entre blocos", "easy between blocks"),
    ("c/", "with"),
    ("em Z2", "in Z2"),
    ("em Z3", "in Z3"),
    ("em Z4", "in Z4"),
    ("em Z5", "in Z5"),
    ("bloco de prova", "race block"),
    ("bloco", "block"),
    # Bloco 2 (F-ED2): textos do cerebro dos avisos finais que nao
    # tinham cobertura e caiam no PT integro pela governanca. As
    # chaves vao na forma POS-conversao de unidades (o pipeline
    # converte km->mi antes do glossario).
    ("Pacing da meia: primeiros 3.11 mi controlados, nunca mais de "
     "2% acima do ritmo-alvo; permissão para acelerar só depois dos "
     "9.32 mi.",
     "Half-marathon pacing: first 3.11 mi controlled, never more "
     "than 2% above goal pace; permission to speed up only after "
     "9.32 mi."),
    ("Pacing: largue no ritmo-alvo ou um pouco abaixo; quem sai "
     "forte demais paga no final.",
     "Pacing: start at goal pace or a little below; whoever goes "
     "out too hard pays at the end."),
    ("nas semanas de polimento, sono e horário regular valem mais "
     "que um treino extra.",
     "in taper weeks, sleep and a regular schedule matter more "
     "than an extra workout."),
    # Bloco 2 (F-ED2): o corpo das âncoras SEM o rótulo de abertura
    # — é a forma que os avisos finais usam depois da deduplicação
    # rótulo×corpo (F-ED1); o EN espelha a tradução da frase inteira.
    ("leve é conseguir falar frases completas (PSE 2-3/10); limiar "
     "é só frases curtas (PSE 6-7/10). Em calor, cansaço ou pace "
     "velho, a âncora manda mais que o relógio.",
     "easy means being able to speak full sentences (RPE 2-3/10); "
     "threshold is short phrases only (RPE 6-7/10). In heat, "
     "fatigue or with a stale pace, the anchor rules over the "
     "clock."),

]

def _glossario_efetivo():
    """Glossário + formas em-frase derivadas (Bloco 2, F2 — A2).

    A classe do defeito A2 ("easy run easy"): o glossário registra a
    frase como ela aparece no início de linha ("Rodagem leve"), mas
    no meio da frase o PT usa a mesma frase com a inicial minúscula
    ("...: rodagem leve (...)"), e essa forma caía na composição
    palavra por palavra. A correção é no mecanismo, não frase a
    frase: toda entrada cuja forma PT começa com maiúscula ganha a
    forma em-frase derivada (inicial minúscula no PT -> inicial
    minúscula no EN). Entrada explícita sempre vence a derivada —
    a única colisão do inventário atual é "ritmo": a explícita
    ("ritmo", "tempo") prevalece sobre a derivada de
    ("Ritmo", "Pace"), e a trava do Bloco 2 registra a exceção.
    """
    explicito = {}
    for pt, en in _GLOSSARY:
        explicito.setdefault(pt, en)
    efetivo = list(_GLOSSARY)
    for pt, en in _GLOSSARY:
        if len(pt) > 1 and pt[:1].isupper():
            forma = pt[0].lower() + pt[1:]
            if forma != pt and forma not in explicito:
                efetivo.append(
                    (forma, en[:1].lower() + en[1:] if en else en))
    return efetivo


_GLOSSARY_EFETIVO = _glossario_efetivo()


def _frases_insensiveis():
    """Frases multipalavra para o casamento insensível à caixa
    (Bloco 2, F2 — segunda dimensão da classe A2).

    O PT de exibição mistura padrões de caixa: a chave do glossário
    pode ser "Rodagem leve" e o nome-fonte vir "Rodagem Leve"
    (rótulo), e vice-versa. O casamento exato não pega a outra
    caixa e a frase compõe palavra por palavra ("Easy run Easy").
    Entram aqui só os grupos casefold SEM ambiguidade de redação:
    variantes que diferem além da caixa inicial ficam de fora e
    mantêm o comportamento exato de sempre (1 grupo hoje, o de
    "começando agora: base primeiro, ...", registrado na trava).
    """
    grupos = {}
    for pt, en in _GLOSSARY:
        if " " not in pt:
            continue
        chave = pt.casefold()
        grupos.setdefault(chave, []).append((pt, en))
    saida = []
    for itens in grupos.values():
        redacoes = {en[:1].lower() + en[1:] for _pt, en in itens}
        if len(redacoes) == 1:
            saida.append(itens[0])
    return sorted(saida, key=lambda item: -len(item[0]))


_FRASES_INSENSIVEIS = _frases_insensiveis()

# Listas ordenadas pré-computadas (Bloco 2, F2 — desempenho): o
# casamento em camadas ordena por tamanho a cada chamada; ordenar
# uma vez na carga preserva a semântica e não cobra o custo por
# tradução. O índice da camada insensível agrupa por primeira
# palavra (casefold): frase cuja primeira palavra não está no texto
# não pode casar — o pré-filtro é exato, não heurístico.
_FRASES_ORDENADAS = sorted(
    (p for p in _GLOSSARY_EFETIVO if " " in p[0]),
    key=lambda item: -len(item[0]))
_PALAVRAS_ORDENADAS = sorted(
    (p for p in _GLOSSARY_EFETIVO if " " not in p[0]),
    key=lambda item: -len(item[0]))
_INDICE_CI = {}
for _pt, _en in _FRASES_INSENSIVEIS:
    _INDICE_CI.setdefault(_pt.split()[0].casefold(), []).append(
        (_pt, _en))

_PACE_RANGE = re.compile(
    r"(?:Pace\s+)?(\d+):(\d{2})(?:\s*(?:[\u2013-]|a)\s*(\d+):(\d{2}))?"
    r"\s*(?:min/km|/km)"
    r"(?:\s*[\u00b7|]\s*(?:Velocidade\s+|Speed\s+)?([\d.,]+)"
    r"(?:\s*[\u2013-]\s*([\d.,]+))?\s*km/h)?"
)
_KM_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*km\b")
_KM_RANGE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[-\u2013]\s*(\d+(?:[.,]\d+)?)\s*km\b")
_RACE_MI = {"42": "26.22 mi", "21": "13.11 mi", "15": "9.32 mi",
            "10": "6.21 mi", "5": "3.11 mi", "3": "1.86 mi"}
_KMH_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*km/h\b")

# ---------------------------------------------------------------------
# Lote F4 (21/12/2026) — casamento pré-compilado e pré-filtrado.
#
# O defeito (Bateria 20/12, achado F4 + Bateria nº 2, achado N1):
# _translate_candidato chamava re.sub com um padrão textual novo
# para cada entrada do glossário (~555 por chamada); o cache do
# módulo re (512 entradas) não comporta o conjunto e recompilava
# tudo a cada tradução — e, desde o casamento em camadas do
# Bloco 2, cada camada varria o texto com todas as entradas
# (+49% de CPU por chamada, medido em process_time). A correção é
# mecânica, sem mudar a lógica: compilar cada padrão UMA vez, na
# carga do módulo, e pular o sub que não pode casar.
#
# O pré-filtro é exato, não heurístico: um padrão literal
# (?<!\w)PT(?!\w) só casa se o literal PT ocorre no texto, e as
# substituições das camadas só inserem marcadores \x00N\x00 —
# que nunca criam ocorrência nova de literal do glossário (um
# literal que cruzasse um marcador conteria \x00, e nenhum
# literal do glossário contém). Logo, literal ausente no retrato
# do texto na entrada da camada está ausente na hora do sub, e
# pular esse sub é provadamente sem efeito. A ordem de
# aplicação, as substituições e os textos são exatamente os de
# sempre; a prova do lote é a igualdade byte a byte das saídas
# sobre o corpus estrutural completo e sobre planos EN inteiros.
# ---------------------------------------------------------------------


def _padrao_literal(pt: str) -> "re.Pattern":
    return re.compile(rf"(?<!\w){re.escape(pt)}(?!\w)")


_FRASES_COMPILADAS = [(_padrao_literal(pt), pt, en)
                      for pt, en in _FRASES_ORDENADAS]
_PALAVRAS_COMPILADAS = [(_padrao_literal(pt), pt, en)
                        for pt, en in _PALAVRAS_ORDENADAS]
_INDICE_CI_COMPILADO = {
    primeira: [(re.compile(rf"(?<!\w){re.escape(pt)}(?!\w)", re.I),
                en)
               for pt, en in grupo]
    for primeira, grupo in _INDICE_CI.items()}
_KM_SEMANA_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*km/sem(?:ana)?\b")
_RACE_MI_COMPILADOS = [
    (re.compile(rf"(?<![\d.,]){km_txt}\s*km\b"), mi_txt)
    for km_txt, mi_txt in _RACE_MI.items()]
_TOKEN_RE = re.compile(r"\w+")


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


def _translate_candidato(text: str) -> str:
    """Raw localization pipeline (units + glossary), no governance.

    Anything without glossary coverage passes through unchanged, mixed
    with the translated parts — that silent hybrid is exactly what the
    governance wrapper in translate_text() exists to catch.
    """
    if not isinstance(text, str):
        return text
    out = _PACE_RANGE.sub(_pace_repl, text)
    out = _KM_RANGE.sub(
        lambda m: f"{km_to_mi(_num(m.group(1))):.2f}\u2013"
                  f"{km_to_mi(_num(m.group(2))):.2f} mi", out)
    out = _KM_SEMANA_RE.sub(
        lambda m: f"{km_to_mi(_num(m.group(1))):.2f} mi/week", out)
    for _padrao, mi_txt in _RACE_MI_COMPILADOS:
        out = _padrao.sub(mi_txt, out)
    out = _KMH_NUM.sub(lambda m: f"{kmh_to_mph(_num(m.group(1))):.1f} mph", out)
    out = _KM_NUM.sub(lambda m: fmt_mi(_num(m.group(1))), out)
    # Protect each replacement: English output must never be
    # re-translated by short PT words ("no" -> "in the", "a" -> "to").
    # Casamento em camadas (Bloco 2, F2): (A) frases multipalavra na
    # caixa exata (inclui as formas em-frase derivadas); (B) frases
    # multipalavra insensíveis à caixa, com a caixa da saída
    # adaptada à ocorrência — fecha a classe "Rodagem Leve" x
    # "Rodagem leve" sem tocar no comportamento exato; (C) palavras
    # soltas na caixa exata (a distinção "Ritmo"/"ritmo" mora aqui
    # e é proposital). Frase sempre vence palavra, como no passe
    # único ordenado por tamanho que existia antes.
    protected = []

    def _protect(en):
        protected.append(en)
        return f"\x00{len(protected) - 1}\x00"

    _retrato = out
    for _padrao, pt, en in _FRASES_COMPILADAS:
        if pt not in _retrato:
            continue
        out = _padrao.sub(lambda _m, en=en: _protect(en), out)
    _palavras_do_texto = set(_TOKEN_RE.findall(out.casefold()))
    for _primeira, _grupo in _INDICE_CI_COMPILADO.items():
        if _primeira not in _palavras_do_texto:
            continue
        for _padrao, en in _grupo:
            def _protect_ci(_m, en=en):
                if _m.group(0)[:1].islower():
                    en = en[:1].lower() + en[1:]
                return _protect(en)
            out = _padrao.sub(_protect_ci, out)
    _retrato = out
    for _padrao, pt, en in _PALAVRAS_COMPILADAS:
        if pt not in _retrato:
            continue
        out = _padrao.sub(lambda _m, en=en: _protect(en), out)
    for i, en in enumerate(protected):
        out = out.replace(f"\x00{i}\x00", en)
    return out


# ---------------------------------------------------------------------
# Coverage governance (Fase 2, governança do fallback — 17/12/2026).
#
# The raw pipeline above lets uncovered PT pass through unchanged,
# mixed with translated parts: a silent PT/EN hybrid (the Fase 2
# Lote 1 debt: "each km", "neste ciclo", "Combustível... mire...").
# Governance closes that door at the origin:
#   * every candidate output is screened for PT residue (distinctive
#     PT markers + PT accents outside permitted proper names — the
#     same detection base as tests/test_fase2_lote1_divida_en.py);
#   * clean candidate -> returned byte-for-byte as before;
#   * residue -> the occurrence is RECORDED (structured registry
#     below + one warning log per phrase) and the buyer receives the
#     WHOLE PT sentence instead of a disguised hybrid: an honest,
#     visible defect, never a silent one. Production NEVER raises
#     for a missing translation — delivery is never broken.
#   * strict mode (tests/CI only, I18N_EN_ESTRITO=1 or
#     definir_modo_estrito(True)) raises TraducaoSemCobertura naming
#     the phrase, so the suite demands full coverage. NEVER enable
#     strict mode in production.
# Known limit: an accented proper name outside the permitted list may
# be recorded as a false positive; the output is unaffected (the
# candidate equals the input in those cases) — registry noise for
# human triage, documented on purpose.
# ---------------------------------------------------------------------
_log_cobertura = logging.getLogger("i18n_en.cobertura")

_MARCADORES_PT = (
    "Aquecimento", "Desaquecimento", "Parte principal", "semana",
    "treino", "prova", "leve", "longo", "longos", "longão", "ritmo",
    "moderado", "limiar", "trotando", "caminhando", "parado",
    "descarga", "soltura", "terço", "tiro", "km", "min/km", "km/h",
    "força", "você", "não", "dias", "cada", "neste", "nesta",
    "equivalente", "relógio", "suba", "desça", "buscar", "passos",
    "controlados", "firmes", "respiração", "conversável", "ainda",
    "ativação", "resto", "combustível", "carboidrato", "mire",
    "chegar", "inteiro", "precisa", "intensidade", "progressão",
    "corpo", "acompanhe", "trata", "abaixo", "nasce", "carga",
    "deveria", "machucar", "construção", "estreante", "primeiro",
    "correr", "fizer", "lógica", "distância", "início", "atenção",
    "saúde", "lesão", "objetivo", "planilha", "corrida",
    "aquecimento", "desaquecimento", "descanso", "velocidade",
    "iniciante", "construindo", "também", "está", "depois", "isso",
    "maior", "menor", "começando", "terminando", "qualidade",
    "sentido", "guie", "sessão", "foi", "quem", "pune", "improvisa",
    "verdade", "rampa", "atalho", "volta", "jogo", "rumo", "meia",
    "constância", "diferença", "soltos", "repetem", "começo",
    "definida", "correu", "antes", "hoje", "parou", "onde", "suas",
    "respostas", "registrando", "desconforto", "treinado",
    "tolerado", "subindo",
    # Ampliação da governança (17/12/2026): plurais e vocabulário
    # plausível de treino fora da lista original da trava — nenhum
    # destes termos é palavra válida em inglês, então o custo de
    # falso positivo é nulo e a rede fica mais larga.
    "semanas", "treinos", "provas", "ritmos", "sessões", "tiros",
    "descansos", "pista", "vento", "forte", "contra", "curtos",
    "banho", "gelo", "polimento", "alongamento", "mobilidade",
    "quadril", "sair", "dinâmico",
    # Bloco 2 (F2 ampliado — classe A9): os fragmentos que escaparam
    # pela folha COROS EN ("voltando", "dentro") e os calques sem
    # resíduo de marcador ("blocos", "leves", "zona", "teto",
    # "minutos", "toque"). Nenhum é palavra válida em inglês neste
    # domínio — custo de falso positivo nulo, mesmo critério da
    # ampliação de 17/12. Sem isto, fragmento futuro sem tradução
    # embarca como híbrido silencioso em vez de cair na governança.
    "voltando", "dentro", "blocos", "bloco", "leves", "zona",
    "teto", "minutos", "toque",
)
_MARCADORES_RE = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(p) for p in sorted(set(_MARCADORES_PT),
                                            key=len, reverse=True))
    + r")(?!\w)",
    flags=re.I,
)
_ACENTO_PT_RE = re.compile(r"[ãõçáéíóúâêôà]")
_NOMES_PERMITIDOS = ("Raul Romão", "Romão", "Goiás", "Goiânia",
                     "Brasília", "São Paulo")


class TraducaoSemCobertura(RuntimeError):
    """Strict mode: a phrase would leave the translator with PT
    residue. Carries the offending phrase and the markers found."""

    def __init__(self, frase: str, marcadores):
        self.frase = frase
        self.marcadores = list(marcadores)
        super().__init__(
            "Tradução EN sem cobertura para a frase: "
            f"{frase!r} (marcadores PT: {', '.join(self.marcadores)})")


_REGISTRO_COBERTURA: dict = {}
_MODO_ESTRITO = os.environ.get("I18N_EN_ESTRITO", "").strip() == "1"


def definir_modo_estrito(ativo: bool) -> None:
    """Enable/disable strict mode (tests/CI only — see header)."""
    global _MODO_ESTRITO
    _MODO_ESTRITO = bool(ativo)


def modo_estrito() -> bool:
    return _MODO_ESTRITO


def registros_cobertura() -> list:
    """Recorded missing-coverage occurrences, sorted by phrase.

    Each item: {"frase_pt", "candidata_rejeitada", "marcadores",
    "ocorrencias"}. Inspect in tests via this function; in production
    the same events appear once per phrase in the log (logger
    "i18n_en.cobertura")."""
    return [dict(_REGISTRO_COBERTURA[k]) for k in sorted(_REGISTRO_COBERTURA)]


def limpar_registros_cobertura() -> None:
    _REGISTRO_COBERTURA.clear()


def _marcadores_residuo(texto: str) -> list:
    limpo = texto
    for nome in _NOMES_PERMITIDOS:
        limpo = limpo.replace(nome, "")
    achados = {m.group(0) for m in _MARCADORES_RE.finditer(limpo)}
    if _ACENTO_PT_RE.search(limpo):
        achados.add("<acento-pt>")
    return sorted(achados)


def _registrar_sem_cobertura(frase: str, candidata: str,
                             marcadores) -> None:
    item = _REGISTRO_COBERTURA.get(frase)
    if item is None:
        _REGISTRO_COBERTURA[frase] = {
            "frase_pt": frase,
            "candidata_rejeitada": candidata,
            "marcadores": list(marcadores),
            "ocorrencias": 1,
        }
        _log_cobertura.warning(
            "traducao_sem_cobertura frase=%r marcadores=%s",
            frase, ",".join(marcadores))
    else:
        item["ocorrencias"] += 1


def corpo_sem_rotulo_repetido(rotulo: str, texto: str) -> str:
    """Remove a abertura do corpo quando ela repete o rótulo do item
    (Bloco 2, F-ED1: "- Combustível: Combustível do longo: ...").

    A duplicação nasce da JUNÇÃO rótulo + corpo na composição dos
    avisos finais — os textos do cérebro começam com o próprio
    rótulo ("Combustível do longo: mire...", "Âncoras de campo:
    leve é..."). Regra: se o segmento do corpo até o primeiro ": "
    (<= 5 palavras) começa com a primeira palavra do rótulo
    (comparação sem acento/caixa), o corpo passa a começar depois
    desse segmento. Corpo cuja abertura não repete o rótulo volta
    intacto. Função única usada pelos dois lados (PT compõe e o EN
    traduz o corpo já deduplicado — paridade estrutural F-ED2).
    """
    import unicodedata

    def _norm(s: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFKD", s)
            if not unicodedata.combining(c)).casefold()

    palavras_rotulo = (rotulo or "").split()
    if not palavras_rotulo or not isinstance(texto, str):
        return texto
    m = re.match(r"([^:]{1,60}):\s+(.*)$", texto, flags=re.S)
    if not m or len(m.group(1).split()) > 5:
        return texto
    if _norm(m.group(1).split()[0]) == _norm(palavras_rotulo[0]):
        return m.group(2)
    return texto


def translate_text(text: str) -> str:
    """Localize one PT display string to EN/miles. Numbers keep value.

    Governance wrapper over _translate_candidato: a candidate with PT
    residue is never shipped as a hybrid — the occurrence is recorded
    and the whole PT sentence is returned instead (strict mode raises
    TraducaoSemCobertura). Clean candidates are returned byte-for-byte
    as the raw pipeline produced them.
    """
    if not isinstance(text, str):
        return text
    candidata = _translate_candidato(text)
    marcadores = _marcadores_residuo(candidata)
    if not marcadores:
        return candidata
    _registrar_sem_cobertura(text, candidata, marcadores)
    if _MODO_ESTRITO:
        raise TraducaoSemCobertura(text, marcadores)
    return text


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
# Delivery emails in English (mirror of the PT ones; nothing is sent
# from here — builders only, sending stays with the existing flow).
# ---------------------------------------------------------------------
_SENDER_EN = "Raul Romão — Running"
_FOOTER_EN = (
    "Raul Romão Running Coaching · CREF 12582-G/GO\n"
    "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO, Brazil\n"
    "You received this email because you bought the Personalized "
    "Running Plan; your data is used only to deliver your product "
    "(LGPD/GDPR)."
)
FALLBACK_EBOOK_EN = (
    "Bonus: The Runner's Guide download link is temporarily "
    "unavailable in this email. Message us on WhatsApp support "
    "and we will send you the file — your bonus is guaranteed.")
_WHATSAPP = "https://wa.me/5562981045600"
_GENERATOR_EN = "https://raulromao.com.br/en"


def build_code_email_en(name: str, code: str,
                        bonus_url: str | None = None) -> dict:
    """Mirror of the PT code email: same steps, window, guarantee."""
    first = ((name or "").strip().split() or ["runner"])[0]
    subject = f"Your code is here — generate your plan, {first}"
    bonus_text = (
        f"Bonus: download The Runner's Guide ebook here:\n{bonus_url}"
        if bonus_url else FALLBACK_EBOOK_EN)
    text = (
        f"Hi, {name or 'runner'},\n\n"
        "Your purchase of the Personalized Running Plan — Raul Romão "
        "Running Coaching is confirmed.\n"
        "Hotmart also sends you an email confirming the payment — "
        "it is the same purchase. The code that generates your "
        "plan is the one in this email, below.\n"
        "Here is your one-time access code:\n\n"
        f"    {code}\n\n"
        "How to use it:\n"
        f"1. Open {_GENERATOR_EN}\n"
        "2. Enter the code above and answer the 4 steps (access, "
        "race, current moment and your week).\n"
        "3. Check the summary, click generate and download your plan "
        "PDF. After generating, you also receive the PDF and the "
        "cycle calendar in this email, as a backup copy.\n"
        "4. On the same screen, also download the cycle calendar "
        "(.ics), the Garmin files (.FIT) and the guided COROS sheet, "
        "if you want. If it lands in spam/promotions, mark it as "
        "not spam.\n\n"
        "Important: the code is one-time use. If you mistype "
        "anything, you have 30 minutes after "
        "the first generation "
        "to generate the PDF again with the same code and the same "
        "name, without spending another code.\n\n"
        "Your purchase has an unconditional 15-day money-back "
        "guarantee. For runners 18+ only. Single training cycle: "
        "no check-in and no mid-cycle readjustment.\n\n"
        f"{bonus_text}\n\n"
        f"Questions? Email support in English: raul.ufg@gmail.com "
        f"(replies within 1 business day, Mon-Fri, Brasilia time UTC-3).\n"
        f"WhatsApp is also available:\n{_WHATSAPP}\n\n"
        "Happy training!\n"
        "Raul Romão, running coach — I've run many marathons\n\n"
        f"{_FOOTER_EN}\n"
    )
    bonus_html = (
        f'<p><strong>Bonus:</strong> download The Runner\'s Guide '
        f'ebook here: <a href="{bonus_url}">{bonus_url}</a></p>'
        if bonus_url else
        f"<p><strong>Bonus:</strong> {FALLBACK_EBOOK_EN}</p>")
    html = (
        '<html><body style="margin:0;background:#f7f8fa;'
        'font-family:Arial,sans-serif;color:#223">'
        '<div style="display:none">Your code is here: generate your '
        'plan in 2 minutes.</div>'
        '<div style="max-width:600px;margin:0 auto;background:#fff;'
        'border-radius:16px;overflow:hidden">'
        '<div style="background:#0b2a4a;color:#fff;padding:24px 32px">'
        '<strong style="font-size:24px">RAUL ROMÃO</strong><br>'
        '<span style="color:#00b0f8;font-size:13px">RUNNING COACHING '
        '· CREF 12582-G/GO</span></div>'
        '<div style="padding:28px 32px">'
        f"<p>Hi, {name or 'runner'} — your plan is one step away.</p>"
        "<p>Your purchase of the <strong>Personalized Running Plan "
        "— Raul Romão Running Coaching</strong> is confirmed.</p>"
        "<p>Hotmart also sends you an email confirming the "
        "payment — it is the same purchase. The code that "
        "generates your plan is the one in this email, below.</p>"
        "<p>Here is your one-time access code:</p>"
        f'<p style="font-size:22px;font-weight:bold;'
        f'letter-spacing:1px">{code}</p>'
        f'<p><a href="{_GENERATOR_EN}" style="display:block;'
        'text-align:center;background:#0b6fa4;color:#fff;'
        'padding:14px;border-radius:999px;text-decoration:none;'
        'font-weight:bold">Generate my plan</a></p>'
        "<p><strong>How to use it:</strong></p><ol>"
        f'<li>Open <a href="{_GENERATOR_EN}">{_GENERATOR_EN}</a></li>'
        "<li>Enter the code above and answer the 4 steps (access, "
        "race, current moment and your week).</li>"
        "<li>Check the summary, click generate and download your "
        "plan PDF. After generating, you also receive the PDF and "
        "the cycle calendar in this email, as a backup copy.</li>"
        "<li>On the same screen, also download the cycle calendar "
        "(.ics), the Garmin files (.FIT) and the guided COROS sheet, "
        "if you want. If it lands in spam/promotions, mark it as "
        "not spam.</li></ol>"
        "<p><strong>Important:</strong> the code is one-time use. "
        "If you mistype anything, you have <strong>30 minutes</"
        "strong> after the first generation to generate the PDF "
        "again with the same code and the same name, without "
        "spending another code.</p>"
        "<p>Your purchase has an unconditional 15-day money-back "
        "guarantee. For runners 18+ only. Single training cycle: "
        "no check-in and no mid-cycle readjustment.</p>"
        f"{bonus_html}"
        f'<p>Questions? Email support in English: '
        f'raul.ufg@gmail.com (replies within 1 business day, '
        f'Mon-Fri, Brasilia time UTC-3), or message us on '
        f'WhatsApp: <a href="{_WHATSAPP}">+55 62 98104-5600</a></p>'
        "<p>Happy training!<br><strong>Raul Romão, running coach "
        "— I've run many marathons</strong></p>"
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
    """Mirror of the PT post-generation PDF email (A10 hybrid)."""
    first = ((name or "").strip().split() or ["runner"])[0]
    # Paridade 17/12: mês por extenso no assunto e no corpo —
    # data numérica mm/dd/yyyy é ambígua para leitura rápida.
    data_extenso = race_date_mmddyyyy
    try:
        from datetime import datetime as _dt
        _d = _dt.strptime(str(race_date_mmddyyyy).strip(), "%m/%d/%Y")
        data_extenso = f"{_d.strftime('%b')} {_d.day}, {_d.year}"
    except (ValueError, TypeError):
        pass
    subject = (f"Your plan is ready (PDF attached) — "
               f"{fmt_mi(distance_km)} by {data_extenso}")
    if updated:
        subject += " (updated version)"
    lines = [
        f"Hi, {first},",
        "",
        ("Your plan was updated and the corrected version is "
         "attached." if updated else
         "Your plan is ready and attached to this email."),
        f"{fmt_mi(distance_km)} cycle, race on {data_extenso}.",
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
    else:
        # B2 parity: the bonus never vanishes in silence (same
        # rule as the PT emails and the EN code email).
        lines += ["", FALLBACK_EBOOK_EN]
    if redownload_url:
        lines += ["",
                  "If you lose the attachment, download it again "
                  "from this link (valid for 30 days):",
                  redownload_url]
    lines += [
        "",
        "If this email lands in spam or promotions, mark it as "
        "not spam to receive the next copies.",
        "Keep this email: it is the copy of the cycle you "
        "generated. The code stays one-time use — this link does "
        "not generate a new cycle.",
        "If you feel pain, stop and seek medical advice. Single "
        "training cycle: no check-in and no mid-cycle readjustment.",
        "",
        "Questions? Email support in English: raul.ufg@gmail.com (replies within 1 business day, Mon-Fri, Brasilia time UTC-3). WhatsApp:",
        _WHATSAPP,
        "",
        "Happy training!",
        "Raul Romão, running coach — I've run many marathons",
        "",
        _FOOTER_EN,
    ]
    text = "\n".join(lines) + "\n"
    html = ("<p>" + text.replace("\n\n", "</p><p>")
            .replace("\n", "<br>") + "</p>")
    return {"from_name": _SENDER_EN, "subject": subject,
            "text": text, "html": html}
