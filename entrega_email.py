"""Outbox transacional (prévia B2, auditoria 16/12/2026).

Fila persistente em SQLite (sem serviço novo): enqueue idempotente
por dedupe_key, claim com lease, retry com backoff exponencial,
dead-letter após N tentativas + callback de alerta. O payload nunca
é logado (pode conter código do comprador); logs só com dedupe_key
hasheada e tipo do erro.
"""
from __future__ import annotations
import hashlib, hmac, json, os, sqlite3, time

MAX_TENTATIVAS = 8
BACKOFF_BASE_S = 60          # 1min, 2, 4, 8... teto 1h
BACKOFF_TETO_S = 3600

def _conn(caminho):
    c = sqlite3.connect(caminho)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS email_outbox(
        id INTEGER PRIMARY KEY, dedupe_key TEXT UNIQUE NOT NULL,
        destinatario TEXT NOT NULL, assunto TEXT NOT NULL,
        corpo TEXT NOT NULL, tentativas INTEGER NOT NULL DEFAULT 0,
        estado TEXT NOT NULL DEFAULT 'pendente',
        proxima_tentativa REAL NOT NULL DEFAULT 0,
        lease_ate REAL NOT NULL DEFAULT 0,
        ultimo_erro TEXT DEFAULT '', criado_em REAL NOT NULL)""")
    return c

def enqueue(caminho, dedupe_key, destinatario, assunto, corpo, agora=None):
    """Idempotente: mesma dedupe_key não duplica (webhook repetido)."""
    agora = time.time() if agora is None else agora
    with _conn(caminho) as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO email_outbox"
            "(dedupe_key,destinatario,assunto,corpo,proxima_tentativa,criado_em)"
            " VALUES(?,?,?,?,?,?)",
            (dedupe_key, destinatario, assunto, corpo, agora, agora))
        return cur.rowcount == 1

def drenar(caminho, enviar, alerta=None, agora=None, limite=20):
    """enviar(dest, assunto, corpo)->bool. Devolve contadores.
    Falha: backoff; estourou MAX_TENTATIVAS: dead-letter + alerta."""
    agora = time.time() if agora is None else agora
    stats = {"enviados": 0, "reagendados": 0, "mortos": 0}
    with _conn(caminho) as c:
        rows = c.execute(
            "SELECT * FROM email_outbox WHERE estado='pendente'"
            " AND proxima_tentativa<=? AND lease_ate<=?"
            " ORDER BY id LIMIT ?", (agora, agora, limite)).fetchall()
        for r in rows:
            c.execute("UPDATE email_outbox SET lease_ate=? WHERE id=?",
                      (agora + 120, r["id"]))
    for r in rows:
        try:
            ok = bool(enviar(r["destinatario"], r["assunto"], r["corpo"]))
            erro = "" if ok else "envio_recusado"
        except Exception as exc:  # nunca logar corpo/código
            ok, erro = False, type(exc).__name__
        tent = r["tentativas"] + 1
        with _conn(caminho) as c:
            if ok:
                c.execute("UPDATE email_outbox SET estado='enviado',"
                          "tentativas=?,lease_ate=0 WHERE id=?", (tent, r["id"]))
                stats["enviados"] += 1
            elif tent >= MAX_TENTATIVAS:
                c.execute("UPDATE email_outbox SET estado='morto',"
                          "tentativas=?,ultimo_erro=?,lease_ate=0 WHERE id=?",
                          (tent, erro, r["id"]))
                stats["mortos"] += 1
                if alerta:
                    alerta(hashlib.sha256(r["dedupe_key"].encode()).hexdigest()[:12],
                           tent, erro)
            else:
                espera = min(BACKOFF_TETO_S, BACKOFF_BASE_S * 2 ** (tent - 1))
                c.execute("UPDATE email_outbox SET tentativas=?,ultimo_erro=?,"
                          "proxima_tentativa=?,lease_ate=0 WHERE id=?",
                          (tent, erro, agora + espera, r["id"]))
                stats["reagendados"] += 1
    return stats

def pendentes(caminho):
    with _conn(caminho) as c:
        return [dict(r) for r in c.execute(
            "SELECT estado,COUNT(*) n FROM email_outbox GROUP BY estado")]

# --- EBOOK_URL: nunca sumir em silêncio -------------------------------
def verificar_ebook_url(url=None, buscar=None):
    """(ok, motivo). buscar(url)->status HTTP injetável p/ teste.
    Sem URL ou fora do ar: ok=False e quem chama usa fallback
    visível no e-mail + alerta, em vez de omitir o bônus."""
    url = (url if url is not None else os.environ.get("EBOOK_URL", "")).strip()
    if not url:
        return False, "EBOOK_URL nao configurada"
    if not url.startswith("https://"):
        return False, "EBOOK_URL nao e https"
    if buscar is None:
        import urllib.request
        def buscar(u):
            req = urllib.request.Request(u, method="HEAD")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status
    try:
        status = buscar(url)
    except Exception as exc:
        return False, f"falha ao verificar: {type(exc).__name__}"
    return (200 <= status < 400), f"HTTP {status}"

# --- E-book PT auditável (F7, Auditoria Técnica 31/12/2026) ----------
# O PT é entregue por redirect 302 para a EBOOK_URL do ambiente e o
# arquivo integral NÃO estava no repo: verificar_ebook_url() só prova
# alcance (HEAD + status), nunca o CONTEÚDO — uma versão antiga ou
# trocada atrás da URL passava em silêncio. Correção que preserva a
# entrega EXATAMENTE como está (mesmo link assinado de 30 dias, mesma
# rota /bonus/ebook, mesmo redirect): o arquivo canônico passa a ser
# versionado no repo (guia-do-corredor-pt.pdf via .b64, o mesmo padrão
# do manual EN) e esta checagem compara o conteúdo servido atrás da
# EBOOK_URL com o canônico (sha256 + nº de páginas). Quem chama em
# regime é o script verificar_ebook_pt.py (checagem periódica com
# alerta); a rota pública e a emissão do link NÃO mudam.
EBOOK_PT_CANONICO = "guia-do-corredor-pt.pdf"
# sha256 e páginas do canônico vigente: a edição efetivamente servida
# ao comprador atrás da EBOOK_URL, promovida a canônico em 31/12/2026
# com a palavra do Raul ("Publica tudo: COROS+FIT, glossário e
# canônico do e-book") — a primeira checagem real da forma B mostrou
# que o servido era uma edição MAIS NOVA que o candidato de 16/12
# versionado na estreia (35 págs, 642.577 bytes). Trocar o arquivo sem
# atualizar estas constantes faz a checagem falhar alto — é a trava,
# não um acidente.
# PUBLICAÇÃO FINAL DO LOTE 2 (01/01/2027, prévia aprovada pelo Raul
# com o pacote de melhorias da análise crítica): reflow completo do
# miolo (fim do "subseção = página nova"), página "Semana 1 — começo
# rápido", cartão de consulta rápida, FAQ reestruturada, condensações
# C-06/C-07/C-08, correção das "24 semanas finais" + caixa no Cap. 00,
# pacote M-1 a M-8 (WhatsApp wa.me, metadados, sinalização no Cap. 00,
# checklist da véspera, microacabamento), C-11 (somas do exemplo) e
# renumeração 9A/9B -> 10/11 e Aviso -> 12 — 34 págs, 652.276 bytes.
# RODADA DO ESQUELETO (01/01/2027, aprovada pelo Raul com a capa
# Conceito B): sistema Archivo+Inter, capa editorial grafite, tabelas
# híbridas (PSE/Fala/pontos, Total, chips de severidade), constantes
# de acessibilidade e marca d'água fora do miolo — 34 págs, 587694 bytes.
# Fonte de conteúdo: guia-do-corredor-pt.md; fonte de construção
# (layout): guia-do-corredor-pt.html, ambos versionados.
EBOOK_PT_SHA256_ESPERADO = (
    "1cde002a781adc6f66996fefbb14ceb726cb66ade2054b3d9d061e892c74fbeb")
EBOOK_PT_PAGINAS_ESPERADAS = 34


def _paginas_pdf(dados):
    """Nº de páginas de um PDF sem dependência externa: conta os
    objetos /Type /Page (excluindo o /Pages da árvore) no corpo e
    nos streams descomprimidos — o WeasyPrint guarda os objetos em
    streams comprimidos, então o texto claro sozinho não basta.
    Provado contra PyMuPDF nos dois PDFs do repo (PT 35, EN 34).
    Devolve None se nada for encontrado."""
    import re
    import zlib
    dados = dados or b""
    texto = dados
    for m in re.finditer(rb"stream\r?\n", dados):
        ini = m.end()
        fim = dados.find(b"endstream", ini)
        if fim < 0:
            continue
        try:
            texto += zlib.decompress(dados[ini:fim].rstrip(b"\r\n"))
        except Exception:
            pass
    achados = re.findall(rb"/Type\s*/Page(?![sA-Za-z])", texto)
    return len(achados) or None


def conteudo_ebook_pt_canonico(pasta=None):
    """Bytes do e-book PT canônico versionado no repo: o .pdf se
    estiver materializado, senão decodifica o .b64 (padrão do repo
    para binários, o mesmo do manual EN). None se ausente."""
    import base64
    pasta = pasta or os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, EBOOK_PT_CANONICO)
    if os.path.isfile(caminho):
        with open(caminho, "rb") as fh:
            return fh.read()
    if os.path.isfile(caminho + ".b64"):
        with open(caminho + ".b64", "r", encoding="ascii") as fh:
            return base64.b64decode(fh.read())
    return None


def verificar_conteudo_ebook_pt(url=None, buscar_conteudo=None,
                                pasta=None):
    """(ok, motivo, detalhes): o conteúdo atrás da EBOOK_URL é o
    e-book PT canônico do repo? detalhes traz sha256/páginas do
    canônico e do servido (hash de arquivo público, pode registrar);
    a URL em si NUNCA entra no motivo nem nos detalhes (ela não vai
    em log, como já é a regra da rota /bonus/ebook).
    buscar_conteudo(url)->bytes é injetável para teste."""
    detalhes = {"esperado_sha256": EBOOK_PT_SHA256_ESPERADO,
                "esperado_paginas": EBOOK_PT_PAGINAS_ESPERADAS,
                "servido_sha256": None, "servido_paginas": None}
    url = (url if url is not None
           else os.environ.get("EBOOK_URL", "")).strip()
    if not url:
        return False, "EBOOK_URL nao configurada", detalhes
    if not url.startswith("https://"):
        return False, "EBOOK_URL nao e https", detalhes
    canonico = conteudo_ebook_pt_canonico(pasta)
    if canonico is None:
        return False, "e-book PT canonico ausente no repo", detalhes
    if hashlib.sha256(canonico).hexdigest() != EBOOK_PT_SHA256_ESPERADO \
            or _paginas_pdf(canonico) != EBOOK_PT_PAGINAS_ESPERADAS:
        return False, ("canonico do repo diverge do hash/paginas "
                       "registrados"), detalhes
    if buscar_conteudo is None:
        import urllib.request
        def buscar_conteudo(u):
            req = urllib.request.Request(u, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.read()
    try:
        servido = buscar_conteudo(url)
    except Exception as exc:
        return False, f"falha ao baixar o servido: {type(exc).__name__}", \
            detalhes
    if not servido or not servido.startswith(b"%PDF"):
        return False, "conteudo servido nao e PDF", detalhes
    detalhes["servido_sha256"] = hashlib.sha256(servido).hexdigest()
    detalhes["servido_paginas"] = _paginas_pdf(servido)
    if detalhes["servido_sha256"] != EBOOK_PT_SHA256_ESPERADO:
        return False, ("conteudo servido diverge do canonico "
                       "(sha256)"), detalhes
    if detalhes["servido_paginas"] != EBOOK_PT_PAGINAS_ESPERADAS:
        return False, ("conteudo servido diverge do canonico "
                       "(paginas)"), detalhes
    return True, "conteudo servido identico ao canonico", detalhes


FALLBACK_EBOOK = ("Bônus: o link do e-book Guia do Corredor está "
                  "temporariamente indisponível neste e-mail. Chame no "
                  "WhatsApp de suporte que enviamos o arquivo para você "
                  "— seu bônus está garantido.")

# --- Link do e-book assinado com expiração (sem serviço pago) ---------
# Bloco 4 (A-SEG1 v3): a família de segredos fecha. ASSINAR usa só o
# segredo próprio EBOOK_LINK_SECRET — sem ele, nenhum token novo é
# emitido (antes caía para o ADMIN_TOKEN, a senha do painel).
# VERIFICAR aceita o próprio e, na janela de migração, o legado
# (ADMIN_TOKEN): os links já enviados não morrem na troca de chave.
# Dívida D-B4-1: remover a verificação legada 90 dias após a
# publicação do Bloco 4 (quando o último token legado expira).
def _chave():
    v = os.environ.get("EBOOK_LINK_SECRET", "")
    return hashlib.sha256(("ebook:" + v).encode()).digest() if v else None

def _chave_legada():
    # F3: corte por origem — EBOOK_ACEITA_LEGADO_ADMIN=0 aposenta a
    # ponte do e-book sem tocar nas demais superficies.
    if os.environ.get("EBOOK_ACEITA_LEGADO_ADMIN", "").strip() == "0":
        return None
    v = os.environ.get("ADMIN_TOKEN", "")
    return hashlib.sha256(("ebook:" + v).encode()).digest() if v else None

def _chave_anterior():
    """F3 (rotacao): EBOOK_LINK_SECRET_PREVIOUS — so verifica,
    nunca assina."""
    v = os.environ.get("EBOOK_LINK_SECRET_PREVIOUS", "")
    return hashlib.sha256(("ebook:" + v).encode()).digest() if v else None

def token_ebook(dias=30, agora=None):
    chave = _chave()
    if chave is None:
        return None
    expira = int((time.time() if agora is None else agora)) + dias * 86400
    sig = hmac.new(chave, str(expira).encode(), hashlib.sha256).hexdigest()[:32]
    return f"{expira}.{sig}"

def token_ebook_origem(token, agora=None):
    """Lote Correções Potencialização (I-5): devolve QUAL chave
    conferiu o token — 'propria' (EBOOK_LINK_SECRET) ou 'legada'
    (ponte ADMIN_TOKEN, dívida D-B4-1) — ou None se inválido/
    expirado. É o instrumento de contagem das pontes; o
    comportamento de aceitação é o mesmo de token_ebook_valido."""
    partes = (token or "").split(".")
    if len(partes) != 2:
        return None
    for chave, origem in ((_chave(), "propria"),
                          (_chave_anterior(), "propria"),
                          (_chave_legada(), "legada")):
        if chave is None:
            continue
        esperado = hmac.new(chave, partes[0].encode(), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(partes[1], esperado):
            try:
                valido = int(partes[0]) >= int(
                    time.time() if agora is None else agora)
            except ValueError:
                return None
            return origem if valido else None
    return None

def token_ebook_valido(token, agora=None):
    return token_ebook_origem(token, agora=agora) is not None
