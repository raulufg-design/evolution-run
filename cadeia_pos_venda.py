# -*- coding: utf-8 -*-
"""Bloco 3 (Pacote v3) — E-1 v2: a cadeia de pós-venda de 5 contatos.

Hoje o comprador recebe 2 e-mails (código e PDF) e depois silêncio.
Esta cadeia cria os 5 momentos que faltam, usando SÓ dados que o
sistema já tem (comprou, gerou ou não, data da prova, idioma):

    1. ativacao     D+2 da compra, só se ainda NÃO gerou
    2. setup        D+7 da compra, só se já gerou (pacote E-3)
    3. semana_prova D-7 da prova (janela de captura 5..7 dias)
    4. pos_prova    D+1 da prova (janela 1..3) — pedido de avaliação
                    real + pedido expresso de permissão de publicação
    5. ponte        D+7 da prova (janela 7..10) — assessoria OU
                    novo ciclo, sem misturar as promessas

Guardas (desenho auditado no confronto de melhorias):
- revogado (reembolso/chargeback) fica fora da cadeia inteira;
- flag `opt_out_relacionamento`: descadastro em 1 clique em todo
  contato, respeitado pela varredura;
- dedupe por (comprador, contato) no banco — um envio só;
- trava de volume diário (o remetente é um Gmail pessoal);
- ciclo curto (prova a menos de 7 dias da compra) suprime o
  contato que já nasceria vencido (semana_prova);
- nenhum contato promete adaptação, check-in ou reteste: a cadeia
  fala de MOMENTO, nunca de mudar o plano (fronteira do produto).

A varredura é idempotente e não envia nada sozinha: quem chama
injeta `enviar` (em produção, o SMTP de main.py atrás da flag
POS_VENDA_ATIVO; em teste, um coletor). Medição é por clique via
redirect próprio (injetado em `links`) — nada de pixel de abertura.
"""

import hashlib
import json
from datetime import date, datetime

import codigos_store
import fundacao_store

CONTATOS = ("ativacao", "setup", "semana_prova", "pos_prova", "ponte")

_WHATSAPP = "5562981045600"
_WHATSAPP_TXT = "+55 62 98104-5600"
_URL_BASE = "https://raulromao.com.br"

_RODAPE_PT = (
    "Raul Romão Assessoria Esportiva · CREF 12582-G/GO\n"
    "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO\n"
    "Você recebeu este e-mail porque comprou a Planilha "
    "Personalizada; seus dados são usados só para entregar "
    "seu produto (LGPD).")
_RODAPE_EN = (
    "Raul Romão Running Coaching · CREF 12582-G/GO\n"
    "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO, "
    "Brazil\n"
    "You received this email because you bought the Personalized "
    "Running Plan; your data is used only to deliver your product.")

_ASSINATURA_PT = "Bons treinos!\nRaul Romão, treinador de corrida, já fiz diversas maratonas"
_ASSINATURA_EN = "Happy training!\nRaul Romão, running coach — I've run many marathons"

_ROTULO_EN = {
    "5 km": "5K", "10 km": "10K", "15 km": "15K",
    "21 km": "half marathon", "42 km": "marathon",
}


def _primeiro(nome):
    return ((nome or "").strip().split() or ["corredor(a)"])[0]


def _data_txt(d, idioma):
    if d is None:
        return ""
    return d.strftime("%m/%d/%Y" if idioma == "en" else "%d/%m/%Y")


def _distancia_rotulo(distancia, idioma):
    distancia = (distancia or "").strip()
    if idioma == "en":
        return _ROTULO_EN.get(distancia, distancia)
    return distancia


def _longa(distancia):
    return (distancia or "").strip() in ("21 km", "42 km")


def _descadastro(link):
    return link


# ---------------------------------------------------------------------
# Templates — texto (a redação final é do Raul: prévia apresenta,
# publicação só ativa com a palavra dele sobre estes textos)
# ---------------------------------------------------------------------

def _txt_ativacao(c):
    if c["idioma"] == "en":
        return (
            f"Your plan is waiting for you, {c['primeiro']}",
            "\n".join([
                f"Hi, {c['primeiro']},",
                "",
                "Your purchase is confirmed, and your access code has "
                "not been used yet — your plan is waiting for you.",
                "",
                "Generating it takes just a few minutes:",
                f"1. Open {c['link_gerador']}",
                "2. Enter the code from your purchase email and "
                "answer the 4 steps.",
                "3. Check the summary, generate and download the "
                "PDF — the watch files are on the same screen.",
                "",
                "Your code does not expire: generate it whenever "
                "suits you. If you get stuck at any step, message "
                f"support on WhatsApp: {_WHATSAPP_TXT}.",
                "",
                _ASSINATURA_EN,
            ]))
    return (
        f"Sua planilha está te esperando, {c['primeiro']}",
        "\n".join([
            f"Olá, {c['primeiro']},",
            "",
            "Sua compra foi confirmada e o seu código ainda não foi "
            "usado — sua planilha está te esperando.",
            "",
            "Gerar leva poucos minutos:",
            f"1. Abra {c['link_gerador']}",
            "2. Informe o código que chegou no e-mail da compra e "
            "responda às 4 etapas.",
            "3. Confira o resumo, gere e baixe o PDF — os arquivos "
            "de relógio vêm na mesma tela.",
            "",
            "Seu código não expira: gere quando for melhor para "
            "você. Se travar em qualquer passo, chama no WhatsApp "
            f"de suporte: {_WHATSAPP_TXT}.",
            "",
            _ASSINATURA_PT,
        ]))


def _txt_setup(c):
    guia = [
        "1. Garmin (.FIT): baixe o pacote, conecte o relógio por "
        "USB e copie os arquivos para a pasta GARMIN/NewFiles. "
        "Abra Treino > Treinos no relógio e confira os passos "
        "antes de correr.",
        "2. Calendário (.ics): baixe o arquivo e importe no "
        "Google Calendar, Apple ou Outlook — cada treino entra "
        "na data certa, com lembrete.",
        "3. COROS: a COROS não importa arquivo de treino "
        "planejado; a folha guiada traz cada sessão com ordem, "
        "duração e ritmo para montar no app ou no Training Hub "
        "e sincronizar o relógio.",
    ]
    guide = [
        "1. Garmin (.FIT): download the package, connect the "
        "watch over USB and copy the files into the GARMIN/"
        "NewFiles folder. Open Training > Workouts on the watch "
        "and check the steps before running.",
        "2. Calendar (.ics): download the file and import it "
        "into Google Calendar, Apple or Outlook — every workout "
        "lands on the right date, with a reminder.",
        "3. COROS: COROS does not import planned workout files; "
        "the guided sheet lists each session with order, "
        "duration and pace so you can build it in the app or "
        "the Training Hub and sync the watch.",
    ]
    if c["idioma"] == "en":
        return (
            f"Are your workouts on your watch yet, {c['primeiro']}?",
            "\n".join([
                f"Hi, {c['primeiro']},",
                "",
                f"Your {c['distancia_rotulo']} plan (race on "
                f"{c['data_prova_txt']}) is generated. If the files "
                "are not on your watch and calendar yet, this email "
                "fixes that — everything is regenerated from your "
                "saved plan, no need to generate again:",
                "",
                "The 3-step guide:",
                *guide,
                "",
                f"Download everything here: {c['link_arquivos']}",
                "(your package page: PDF, calendar, Garmin and "
                "COROS files.)",
                "",
                "If anything does not show up on the watch, tell "
                f"support on WhatsApp: {_WHATSAPP_TXT}.",
                "",
                _ASSINATURA_EN,
            ]))
    return (
        f"Seus treinos já estão no relógio, {c['primeiro']}?",
        "\n".join([
            f"Olá, {c['primeiro']},",
            "",
            f"Sua planilha de {c['distancia_rotulo']} (prova em "
            f"{c['data_prova_txt']}) já foi gerada. Se os arquivos "
            "ainda não estão no seu relógio e no seu calendário, "
            "este e-mail resolve — tudo regenerado do seu plano "
            "salvo, sem precisar gerar de novo:",
            "",
            "Guia de 3 passos:",
            *guia,
            "",
            f"Baixe tudo aqui: {c['link_arquivos']}",
            "(a página do seu pacote: PDF, calendário, Garmin e "
            "COROS.)",
            "",
            "Se algo não aparecer no relógio, chama no WhatsApp de "
            f"suporte: {_WHATSAPP_TXT}.",
            "",
            _ASSINATURA_PT,
        ]))


def _txt_semana_prova(c):
    if c["idioma"] == "en":
        linha = (
            "In your race, the pace of the first kilometers runs "
            "the whole show: start slower than the urge asks and "
            "build the race."
            if _longa(c["distancia"]) else
            "A short race is not an easy race: warm up well, start "
            "on target pace and hold your form when it gets hard.")
        return (
            f"{c['dias']} days to your {c['distancia_rotulo']}, "
            f"{c['primeiro']}",
            "\n".join([
                f"Hi, {c['primeiro']},",
                "",
                f"{c['dias']} days left to your "
                f"{c['distancia_rotulo']} on {c['data_prova_txt']}. "
                "Race week is not the week to train more — it is "
                "the week to arrive whole:",
                "",
                "- Sleep: prioritize the next nights; it is the "
                "recovery tool you already have.",
                "- Fuel: only what you already tested on your long "
                "runs. Nothing new — no new gel, drink or dinner "
                "the night before.",
                "- Logistics: kit laid out the night before, bib, "
                "chip, route to the start and wake-up time decided "
                "today, not on race morning.",
                "- The taper is already in your plan: the last "
                "week was built for you to arrive rested. The "
                "final notes in your PDF sum up the race strategy.",
                "",
                linha,
                "",
                f"Your plan and files are here if you need them: "
                f"{c['link_arquivos']}",
                "",
                "Have a great race — you did the work.",
                "",
                _ASSINATURA_EN,
            ]))
    linha = (
        "Na sua prova, o ritmo dos primeiros quilômetros manda "
        "na prova inteira: saia mais lento do que a vontade pede "
        "e construa a prova."
        if _longa(c["distancia"]) else
        "Prova curta não é prova fácil: aqueça bem, saia no "
        "ritmo alvo desde o início e segure a técnica quando o "
        "cansaço bater.")
    return (
        f"Faltam {c['dias']} dias para os seus "
        f"{c['distancia_rotulo']}, {c['primeiro']}",
        "\n".join([
            f"Olá, {c['primeiro']},",
            "",
            f"Faltam {c['dias']} dias para a sua prova de "
            f"{c['distancia_rotulo']} ({c['data_prova_txt']}). A "
            "semana da prova não é semana de treinar mais — é "
            "semana de chegar inteiro:",
            "",
            "- Sono: priorize as próximas noites; é o recuperador "
            "que você já tem.",
            "- Combustível: só o que você já testou nos longos. "
            "Nada de estrear gel, bebida ou jantar na véspera.",
            "- Logística: kit separado na véspera, número de "
            "peito, chip, trajeto até a largada e horário de "
            "acordar definidos hoje, não na manhã da prova.",
            "- O polimento já está na sua planilha: a última "
            "semana foi desenhada para você chegar descansado. "
            "Os avisos finais do seu PDF resumem a estratégia "
            "da prova.",
            "",
            linha,
            "",
            f"Seu plano e seus arquivos estão aqui, se precisar: "
            f"{c['link_arquivos']}",
            "",
            "Boa prova — você fez o trabalho.",
            "",
            _ASSINATURA_PT,
        ]))


def _txt_pos_prova(c):
    if c["idioma"] == "en":
        return (
            f"How was your race, {c['primeiro']}?",
            "\n".join([
                f"Hi, {c['primeiro']},",
                "",
                f"Your race was a few days ago: "
                f"{c['distancia_rotulo']}, "
                "the end of a whole training cycle. Congratulations "
                "on getting there — whatever the clock said, you "
                "did the work.",
                "",
                "Two things I would like to ask, no strings:",
                "",
                "1. How did it go? Reply to this email and tell me "
                "about your race — I read every reply.",
                "2. If the plan helped you, leave your review on "
                "the product page on Hotmart (the link is in "
                "Hotmart's confirmation email). A real review from "
                "someone who raced is what lets other runners "
                "trust the product.",
                "",
                "And a separate ask, only if you are up for it: "
                "may I publish your name and your story as a "
                "testimonial? Reply saying you allow it — without "
                "your express permission, nothing is published.",
                "",
                "Thank you for training with me.",
                "",
                _ASSINATURA_EN,
            ]))
    return (
        f"Como foi a sua prova, {c['primeiro']}?",
        "\n".join([
            f"Olá, {c['primeiro']},",
            "",
            f"Sua prova foi há poucos dias: "
            f"{c['distancia_rotulo']}, o "
            "fim de um ciclo inteiro de treinos. Parabéns por ter "
            "chegado até aqui — independente do relógio, você fez "
            "o trabalho.",
            "",
            "Queria te pedir duas coisas, sem compromisso:",
            "",
            "1. Como foi? Responda a este e-mail contando como "
            "foi a sua prova — eu leio todas as respostas.",
            "2. Se a planilha te ajudou, deixe sua avaliação na "
            "página do produto na Hotmart (o link está no e-mail "
            "de confirmação da Hotmart). Avaliação real de quem "
            "correu é o que permite que outros corredores "
            "confiem no produto.",
            "",
            "E um pedido separado, só se você topar: posso "
            "publicar seu nome e seu relato como depoimento? "
            "Responda dizendo que autoriza — sem a sua permissão "
            "expressa, nada é publicado.",
            "",
            "Obrigado por treinar comigo.",
            "",
            _ASSINATURA_PT,
        ]))


def _txt_ponte(c):
    if c["idioma"] == "en":
        return (
            f"What's next, {c['primeiro']}?",
            "\n".join([
                f"Hi, {c['primeiro']},",
                "",
                f"With your {c['distancia_rotulo']} behind you, it "
                "is time to pick the next step. There are two "
                "honest paths, and the choice is yours:",
                "",
                "1. Ongoing online coaching: continuous human "
                "coaching, with me adjusting your routine for "
                "real — a different product, made for runners who "
                "want to keep evolving with a coach by their "
                f"side. Talk to me on WhatsApp: "
                f"{c['link_whatsapp']}",
                "2. A new plan cycle: a new distance or a new "
                "race, with a fresh cycle generated from your "
                f"current times: {c['link_novo_ciclo']}",
                "",
                "No rush and no push: if your body still asks "
                "for rest, rest — the next cycle starts better "
                "that way.",
                "",
                _ASSINATURA_EN,
            ]))
    return (
        f"E agora, {c['primeiro']}: qual é o próximo pórtico?",
        "\n".join([
            f"Olá, {c['primeiro']},",
            "",
            f"Com a prova de "
            f"{c['distancia_rotulo']} para trás, é hora de decidir o "
            "próximo passo. Tem dois caminhos honestos, e quem "
            "escolhe é você:",
            "",
            "1. Assessoria online recorrente: acompanhamento "
            "humano contínuo, comigo ajustando sua rotina de "
            "verdade — é outro produto, pensado para quem quer "
            "seguir evoluindo com um treinador do lado. Fale "
            f"comigo no WhatsApp: {c['link_whatsapp']}",
            "2. Um novo ciclo da planilha: próxima distância ou "
            "nova prova, com um ciclo novo gerado dos seus "
            f"tempos de agora: {c['link_novo_ciclo']}",
            "",
            "Sem pressa e sem empurrão: se o corpo ainda pede "
            "descanso, descanse — o próximo ciclo começa melhor "
            "assim.",
            "",
            _ASSINATURA_PT,
        ]))


_TEMPLATES = {
    "ativacao": _txt_ativacao,
    "setup": _txt_setup,
    "semana_prova": _txt_semana_prova,
    "pos_prova": _txt_pos_prova,
    "ponte": _txt_ponte,
}


def _html_de_texto(assunto, texto):
    """HTML simples no mesmo casco visual dos e-mails atuais."""
    import html as _html
    corpo = "".join(
        f"<p>{_html.escape(linha)}</p>" if linha.strip() else ""
        for linha in texto.split("\n"))
    return (
        '<html><body style="margin:0;background:#f7f8fa;'
        'font-family:Arial,sans-serif;color:#223">'
        f'<div style="display:none">{_html.escape(assunto)}</div>'
        '<div style="max-width:600px;margin:0 auto;background:#fff;'
        'border-radius:16px;overflow:hidden">'
        '<div style="background:#0b2a4a;color:#fff;'
        'padding:24px 32px"><strong style="font-size:24px">'
        'RAUL ROMÃO</strong><br><span style="color:#00b0f8;'
        'font-size:13px">ASSESSORIA ESPORTIVA · CORRIDA · '
        'CREF 12582-G/GO</span></div>'
        f'<div style="padding:28px 32px">{corpo}</div>'
        "</div></body></html>")


def montar_email(contato, ctx, links):
    """Monta (assunto, texto, html) de um contato para um comprador.

    `links` injeta as URLs rastreadas/descadastro (em produção,
    main.py assina os tokens; em teste, links determinísticos).
    """
    c = dict(ctx)
    c["link_gerador"] = links.redirect(ctx["codigo"], contato,
                                       "gerador")
    c["link_arquivos"] = links.redirect(ctx["codigo"], contato,
                                        "arquivos")
    c["link_whatsapp"] = links.redirect(ctx["codigo"], contato,
                                        "whatsapp")
    c["link_novo_ciclo"] = links.redirect(ctx["codigo"], contato,
                                          "novo_ciclo")
    c["link_descadastro"] = links.descadastro(ctx["codigo"])
    assunto, texto = _TEMPLATES[contato](c)
    if c["idioma"] == "en":
        texto += (
            "\n\n—\nDon't want these follow-up emails? "
            "Unsubscribe in 1 click: "
            f"{c['link_descadastro']}\n" + _RODAPE_EN)
    else:
        texto += (
            "\n\n—\nSe não quiser receber estes e-mails de "
            "acompanhamento, descadastre em 1 clique: "
            f"{c['link_descadastro']}\n" + _RODAPE_PT)
    return assunto, texto, _html_de_texto(assunto, texto)


# ---------------------------------------------------------------------
# Varredura
# ---------------------------------------------------------------------

def _data(valor):
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return datetime.fromisoformat(
            str(valor).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(str(valor)[:10])
        except ValueError:
            return None


def _plano_da_venda(codigo):
    h = hashlib.sha256((codigo or "").encode("utf-8")).hexdigest()
    return fundacao_store.plano_por_codigo_hash(h)


def _ctx_da_venda(venda, plano):
    ficha = {}
    if plano:
        try:
            ficha = json.loads(plano.get("ficha_json") or "{}")
        except (ValueError, TypeError):
            ficha = {}
    idioma = (venda.get("idioma") or "pt").lower()
    if idioma not in ("pt", "en"):
        idioma = "pt"
    data_prova = _data(ficha.get("data_prova"))
    distancia = ficha.get("distancia") or ""
    return {
        "codigo": venda.get("codigo") or "",
        "email": (venda.get("email") or "").strip(),
        "nome": venda.get("nome") or "",
        "primeiro": _primeiro(venda.get("nome")),
        "idioma": idioma,
        "distancia": distancia,
        "distancia_rotulo": _distancia_rotulo(distancia, idioma),
        "data_prova": data_prova,
        "data_prova_txt": _data_txt(data_prova, idioma),
        "dias": 0,
    }


def _devidos(venda, plano, hoje, graca=frozenset()):
    """Contatos devidos hoje para uma venda (regras da cadeia).

    Lote PV-A (V-5): contato em `graca` (tentativa falha/teto
    registrada nos últimos 3 dias) ganha +2 dias no fim da janela —
    sem a graça, uma falha ou o teto no último dia da janela
    apagava o contato para sempre, sem registro.
    """
    ctx = _ctx_da_venda(venda, plano)
    data_compra = _data(venda.get("criado_em"))
    if data_compra is None:
        return ctx, []
    dias_compra = (hoje - data_compra).days
    gerou = bool(venda.get("usado"))
    data_prova = ctx["data_prova"]

    def _fim(contato, padrao):
        return padrao + (2 if contato in graca else 0)

    devidos = []
    if not gerou and 2 <= dias_compra <= _fim("ativacao", 7):
        devidos.append("ativacao")
    if gerou and 7 <= dias_compra <= _fim("setup", 21):
        devidos.append("setup")
    if gerou and data_prova is not None:
        dias_prova = (data_prova - hoje).days
        ciclo_curto = (data_prova - data_compra).days < 7
        if 5 <= dias_prova <= 7 and not ciclo_curto:
            ctx["dias"] = dias_prova
            devidos.append("semana_prova")
        if 1 <= -dias_prova <= _fim("pos_prova", 3):
            devidos.append("pos_prova")
        if 7 <= -dias_prova <= _fim("ponte", 10):
            devidos.append("ponte")
    return ctx, devidos


def _graca_da_venda(codigo, hoje):
    """Contatos com tentativa falha/teto nos últimos 3 dias."""
    graca = set()
    try:
        tentativas = codigos_store.tentativas_pos_venda(codigo)
    except Exception:
        return graca
    for t in tentativas:
        if t.get("resultado") not in ("falha", "teto"):
            continue
        quando = _data(t.get("criado_em"))
        if quando is not None and 0 <= (hoje - quando).days <= 3:
            graca.add(t.get("contato"))
    return graca


def varrer(agora, enviar, links, teto_diario=200):
    """Uma passada da varredura. Devolve os contadores do dia.

    `enviar(email, nome, assunto, texto, html) -> bool` é injetado:
    a cadeia nunca envia por conta própria.
    """
    hoje = _data(agora)
    carimbo = agora.isoformat() if hasattr(agora, "isoformat") \
        else str(agora)
    resultado = {"enviados": {}, "suprimidos": {}, "erros": 0}

    def suprimir(motivo):
        resultado["suprimidos"][motivo] = (
            resultado["suprimidos"].get(motivo, 0) + 1)

    inicio_dia = hoje.isoformat()
    enviados_hoje = codigos_store.contar_contatos_pos_venda_desde(
        inicio_dia)
    for venda in codigos_store.listar_vendas_pos_venda():
        if venda.get("revogado"):
            continue
        if venda.get("opt_out_relacionamento"):
            suprimir("opt_out")
            continue
        email = (venda.get("email") or "").strip()
        if not email or "@" not in email:
            suprimir("sem_email")
            continue
        plano = _plano_da_venda(venda.get("codigo")) \
            if venda.get("usado") else None
        ctx, devidos = _devidos(
            venda, plano, hoje,
            graca=_graca_da_venda(venda.get("codigo"), hoje))
        if not devidos:
            continue
        ja = codigos_store.contatos_pos_venda(venda.get("codigo"))
        for contato in devidos:
            if contato in ja:
                suprimir("ja_enviado")
                continue
            if enviados_hoje >= teto_diario:
                suprimir("teto_diario")
                try:
                    codigos_store.registrar_tentativa_pos_venda(
                        venda.get("codigo"), contato, "teto", carimbo)
                except Exception:
                    pass
                return resultado
            assunto, texto, html = montar_email(contato, ctx, links)
            try:
                ok = enviar(email, venda.get("nome") or "",
                            assunto, texto, html)
            except Exception:
                ok = False
            if not ok:
                resultado["erros"] += 1
                try:
                    codigos_store.registrar_tentativa_pos_venda(
                        venda.get("codigo"), contato, "falha", carimbo)
                except Exception:
                    pass
                continue
            if codigos_store.registrar_contato_pos_venda(
                    venda.get("codigo"), contato, carimbo):
                enviados_hoje += 1
                resultado["enviados"][contato] = (
                    resultado["enviados"].get(contato, 0) + 1)
            else:
                suprimir("ja_enviado")
    return resultado
