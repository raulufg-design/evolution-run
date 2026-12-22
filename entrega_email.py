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
    v = os.environ.get("ADMIN_TOKEN", "")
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
