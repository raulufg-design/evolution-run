"""Prévia top-3 fora da caixa (16/12/2026) — NÃO publicado.

1) Cartão compartilhável da Semana 1 (imagem a partir da amostra real,
   só sessões visíveis, sem dado sensível, sem semana paga).
2) Coleta honesta de prova social pós-compra (dia 15, consentimento
   explícito, moderação do Raul antes de exibir; Beehiiv só desenhada).
3) Prévia folheável da planilha (estrutura visível, detalhe bloqueado).
"""
from __future__ import annotations

import base64
import html
import io
import os
import re
from dataclasses import dataclass, field

CIANO = (0, 176, 248)
PRATA = (184, 184, 184)
GRAFITE = (31, 45, 61)
AZUL_CTA = (0, 119, 182)  # contraste branco 4,87:1 (auditoria 16/12)
BRANCO = (255, 255, 255)


def _fonte(tamanho, negrito=False):
    from PIL import ImageFont
    nome = "DejaVuSans-Bold.ttf.b64" if negrito else "DejaVuSans.ttf.b64"
    caminho = os.path.join(os.path.dirname(__file__), "fonts", nome)
    with open(caminho, "rb") as f:
        dados = base64.b64decode(f.read())
    return ImageFont.truetype(io.BytesIO(dados), tamanho)


def _quebrar(draw, texto, fonte, largura):
    palavras, linhas, atual = texto.split(), [], ""
    for p in palavras:
        teste = (atual + " " + p).strip()
        if draw.textlength(teste, font=fonte) <= largura:
            atual = teste
        else:
            if atual:
                linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    return linhas


def gerar_cartao_semana1(amostra: dict, formato="feed") -> bytes:
    """PNG 1080x1350 (feed) ou 1080x1920 (stories).

    Só usa sessões visíveis da amostra; ignora qualquer campo de
    sessão bloqueada mesmo se vier no dict (defesa em profundidade).
    Sem nome, e-mail, dor ou qualquer dado sensível.
    """
    from PIL import Image, ImageDraw
    w, h = (1080, 1920) if formato == "stories" else (1080, 1350)
    img = Image.new("RGB", (w, h), GRAFITE)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 18], fill=CIANO)
    margem = 72
    y = 90
    d.text((margem, y), "MINHA SEMANA 1", font=_fonte(64, True), fill=BRANCO)
    y += 84
    dist = str(amostra.get("distancia", "")).strip()
    d.text((margem, y), f"Objetivo: {dist}" if dist else "Planilha Personalizada",
           font=_fonte(42, True), fill=CIANO)
    y += 110
    semana = amostra.get("semana") or {}
    visiveis = [t for t in semana.get("treinos", []) if t.get("visivel")]
    for t in visiveis[:2]:
        d.rounded_rectangle([margem, y, w - margem, y + 300], 28, fill=(42, 60, 80))
        d.text((margem + 36, y + 30), str(t.get("dia", "")).upper(),
               font=_fonte(36, True), fill=PRATA)
        titulo = str(t.get("treino", ""))
        estrutura = str(t.get("estrutura", ""))
        detalhe = ""
        for linha in estrutura.splitlines():
            linha = linha.strip()
            if linha and not linha.endswith(":") and "Pace" not in linha \
                    and "aquecimento" not in linha.lower() \
                    and "desaquecimento" not in linha.lower():
                detalhe = linha
                break
        texto = titulo if not detalhe else f"{titulo} · {detalhe}"
        linhas = _quebrar(d, texto, _fonte(40, True), w - 2 * margem - 72)
        ly = y + 92
        for linha in linhas[:4]:
            d.text((margem + 36, ly), linha, font=_fonte(40, True), fill=BRANCO)
            ly += 52
        y += 340
    bloqueados = (semana.get("bloqueados") or {}).get("quantidade", 0)
    if bloqueados:
        d.text((margem, y + 10), f"+ {bloqueados} treinos na semana completa",
               font=_fonte(38), fill=PRATA)
        y += 80
    rodape = "raulromao.com.br/venda"
    d.text((margem, h - 150), "Raul Romão Assessoria Esportiva",
           font=_fonte(38, True), fill=BRANCO)
    d.text((margem, h - 96), rodape, font=_fonte(36), fill=CIANO)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def link_compartilhar_whatsapp(amostra: dict) -> str:
    from urllib.parse import quote
    dist = str(amostra.get("distancia", "corrida")).strip()
    texto = (f"Montei minha Semana 1 para {dist} no quiz do Raul Romão. "
             "Dá uma olhada e monta a sua grátis: raulromao.com.br/venda")
    return "https://wa.me/?text=" + quote(texto)


# ---------------- Prova social honesta (dia 15) ----------------

@dataclass
class Avaliacao:
    comprador_id: str
    texto: str = ""
    consentimento_uso: bool = False
    nome_exibicao: str = ""
    estado: str = "aguardando"  # aguardando|recebida|aprovada|recusada|revogada
    historico: list = field(default_factory=list)


def pode_exibir(av: Avaliacao) -> bool:
    """Só exibe com consentimento explícito E aprovação do Raul."""
    return bool(av.consentimento_uso and av.estado == "aprovada" and av.texto.strip())


def registrar_resposta(av: Avaliacao, texto: str, consentimento: bool,
                       nome_exibicao: str = "") -> Avaliacao:
    av.texto = (texto or "").strip()[:600]
    av.consentimento_uso = bool(consentimento)
    av.nome_exibicao = (nome_exibicao or "").strip()[:60] if consentimento else ""
    av.estado = "recebida" if av.texto else "aguardando"
    av.historico.append("resposta_registrada")
    return av


def moderar(av: Avaliacao, aprovado: bool) -> Avaliacao:
    if av.estado != "recebida":
        raise ValueError("só modera avaliação recebida")
    av.estado = "aprovada" if aprovado else "recusada"
    av.historico.append(av.estado)
    return av


def revogar(av: Avaliacao) -> Avaliacao:
    av.consentimento_uso = False
    av.estado = "revogada"
    av.historico.append("revogada")
    return av


TEXTOS_PROVA_SOCIAL = {
    "email_dia15_assunto": "Como foram suas primeiras semanas de treino?",
    "email_dia15": (
        "Oi! Aqui é o Raul Romão. Você comprou a Planilha Personalizada há "
        "15 dias — tempo de sentir as primeiras semanas e também o fim da "
        "garantia. Se a planilha está te ajudando, posso te pedir um favor? "
        "Responda este e-mail com 2 ou 3 frases sobre como está sendo treinar "
        "com ela. Só publico com a sua autorização explícita, com o nome que "
        "você escolher, e você pode pedir para retirar quando quiser. Se algo "
        "não funcionou, me conta também — é assim que eu melhoro o produto. "
        "Obrigado pela confiança!"),
    "whatsapp_dia15": (
        "Oi! Aqui é o Raul. Faz 15 dias da sua Planilha Personalizada. "
        "Como estão as primeiras semanas? Se estiver gostando, posso usar "
        "2 ou 3 frases suas na página, só com sua autorização e com o nome "
        "que você escolher. Se preferir não, sem problema nenhum."),
    "consentimento": (
        "Autorizo Raul Romão Assessoria Esportiva a publicar meu depoimento, "
        "com o nome de exibição que eu informar, na página de venda e nas "
        "redes sociais. Posso revogar esta autorização a qualquer momento "
        "pelo WhatsApp de suporte, e a publicação será retirada."),
    "beehiiv_desenho": (
        "Rota única desenhada (sem cadastrar/enviar nesta prévia): automação "
        "Beehiiv disparada 15 dias após a compra aprovada, 1 e-mail + "
        "lembrete único em 3 dias se não responder; respostas caem em fila "
        "de moderação do Raul; nada é exibido sem consentimento + aprovação."),
}


# ---------------- Prévia folheável ----------------

def paginas_folheaveis(amostra: dict, total_semanas: int) -> list[dict]:
    """Estrutura visível, detalhe bloqueado.

    Página 1: semana 1 com sessões visíveis. Demais páginas: só número
    da semana e fase genérica — sem treino, pace, volume ou estrutura
    de semana paga.
    """
    semana = amostra.get("semana") or {}
    visiveis = [{"dia": t.get("dia", ""), "treino": t.get("treino", "")}
                for t in semana.get("treinos", []) if t.get("visivel")]
    paginas = [{"numero": 1, "titulo": "Semana 1 — sua amostra",
                "bloqueada": False, "treinos": visiveis}]
    for n in range(2, max(2, int(total_semanas)) + 1):
        paginas.append({"numero": n, "titulo": f"Semana {n}",
                        "bloqueada": True, "treinos": []})
    return paginas


def html_folheavel(amostra: dict, total_semanas: int) -> str:
    paginas = paginas_folheaveis(amostra, total_semanas)
    blocos = []
    for p in paginas:
        if p["bloqueada"]:
            corpo = '<p class="lock">🔒 Detalhe liberado na planilha completa</p>'
        else:
            itens = "".join(
                f'<li><strong>{html.escape(str(t["dia"]))}</strong> — '
                f'{html.escape(str(t["treino"]))}</li>' for t in p["treinos"])
            corpo = f"<ul>{itens}</ul>"
        blocos.append(
            f'<section class="pagina" aria-label="{html.escape(p["titulo"])}">'
            f"<h3>{html.escape(p['titulo'])}</h3>{corpo}</section>")
    return (
        "<style>.folheavel{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;"
        "gap:12px;padding:8px}.pagina{flex:0 0 86%;scroll-snap-align:center;"
        "background:#fff;border:1px solid #d7dee8;border-radius:16px;padding:20px;"
        "color:#1f2d3d}.pagina h3{margin:0 0 12px}.lock{color:#5b6b7d}"
        "@media(min-width:768px){.pagina{flex-basis:46%}}</style>"
        '<div class="folheavel" role="region" aria-label="Prévia da planilha">'
        + "".join(blocos) + "</div>")
