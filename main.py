from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from types import SimpleNamespace
from typing import Literal
from urllib.parse import quote as _urlquote
from collections import deque
from contextlib import asynccontextmanager
import contextvars
from datetime import datetime, date, timedelta, timezone
from email.message import EmailMessage
import csv
import hashlib
from cerebro_software import (
    snapshot_plano as _snapshot_plano,
    verificar_invariantes as _verificar_invariantes,
    trilha_decisao as _trilha_decisao,
)
import hmac
import html
import io
import math
import os
import random
import re
import secrets
import smtplib
import threading
import traceback
import unicodedata
import uuid
import zipfile
import time
import matplotlib
matplotlib.use('Agg') # Trava o gráfico para não abrir telas no servidor
import matplotlib.pyplot as plt
from fpdf import FPDF
from trava_graficos import TRAVA_PYPLOT
from codigos_store import queimar as _queimar_codigo, validar as _validar_codigo
from codigos_store import validar_exportacao as _validar_exportacao
from exportacao_ciclo import (Passo, Treino, folha_coros,
                              gerar_fit_garmin, gerar_ics)
from codigos_store import contar_disponiveis, popular_se_vazio, reservar_codigo
from codigos_store import (
    buscar_venda_por_transacao,
    inserir_codigos,
    listar_envios_pendentes,
    marcar_email_enviado,
    marcar_email_pendente,
    reivindicar_envio_email,
    registrar_plano_hash,
    revogar_transacao,
    saude_banco,
)
from gerar_codigos import gerar_lote_deterministico
import codigos_store
import fundacao_store
import triagem_saude


@asynccontextmanager
async def lifespan(app):
    # M6a — em produção, sem DATABASE_URL a API NÃO sobe: cair para um
    # SQLite vazio faria o seed recriar os mesmos códigos e ressuscitar
    # códigos já vendidos e queimados. O SQLite só é permitido com
    # PERMITIR_SQLITE=1 explícito (desenvolvimento/testes).
    if not os.environ.get("DATABASE_URL", "").strip():
        if os.environ.get("PERMITIR_SQLITE", "") != "1":
            raise RuntimeError(
                "DATABASE_URL não definida e PERMITIR_SQLITE != 1: "
                "a API se recusa a subir com SQLite vazio em produção. "
                "Defina DATABASE_URL (Supabase) ou PERMITIR_SQLITE=1 "
                "para desenvolvimento local."
            )
    # Seed automático (sem custo, sem Shell): se o banco ainda não tem
    # nenhum código e o segredo CODIGOS_SEED estiver definido no ambiente,
    # gera os 1000 códigos desse seed. A lista de venda é exatamente essa.
    # Se o banco já tem códigos, nada acontece.
    seed = os.environ.get("CODIGOS_SEED", "").strip()
    if seed:
        inseridos = popular_se_vazio(gerar_lote_deterministico(seed))
        print(f"Seed de códigos: {inseridos} código(s) carregado(s); disponíveis: {contar_disponiveis()}.")
    # Cura estrutural B-2 (lote Correções do Funil, 30/12/2026): o
    # schema da fundação é garantido UMA vez por processo, aqui na
    # subida — as escritas (leads, eventos, planos) deixam de pagar
    # a bateria de DDL a cada operação (~7,7 s medidos em produção
    # no /leads). Falha aqui NÃO derruba a API: a garantia se
    # repete na primeira escrita (a chave do banco só é marcada
    # após sucesso) e a falha fica no log.
    if fundacao_store.garantir_schema_no_boot():
        print("Fundação: schema garantido na subida do processo.")
    # C2/A15: worker de reenvio de venda pendente + retenção LGPD,
    # em thread própria (nunca bloqueia requisição). Desligável em
    # teste com DESATIVAR_WORKER_EMAIL=1.
    parar = threading.Event()
    if os.environ.get("DESATIVAR_WORKER_EMAIL", "") != "1":
        threading.Thread(
            target=_worker_reenvio_email, args=(parar,),
            name="reenvio-email", daemon=True).start()
    # Bloco 3: varredura diária do pós-venda — só existe com a
    # flag ligada (POS_VENDA_ATIVO=1); desligada, nem a thread nasce.
    if POS_VENDA_ATIVO:
        threading.Thread(
            target=_worker_pos_venda, args=(parar,),
            name="pos-venda", daemon=True).start()
    try:
        yield
    finally:
        parar.set()


app = FastAPI(
    title="Raul Romão - Motor Científico",
    description="API que gera planilhas de treinamento periodizadas em PDF",
    version="2.0",
    lifespan=lifespan,
    # B3 — documentação interativa desligada: /docs, /redoc e
    # /openapi.json revelavam as rotas de webhook e os schemas.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


# ==========================================
# A1 — RATE LIMITING POR IP (em memória)
# ==========================================
# Sem dependência nova: dict + time.monotonic() com janela deslizante.
# 10/min em /gerar_planilha e /amostra, 30/min em /health, 20/min em /webhook/*;
# acima disso, 429 com Retry-After. O IP vem do X-Forwarded-For (o
# Render é um proxy reverso) ou do peer direto. O registro é limpo a
# cada acesso (chaves vazias são removidas); _limpar_limites_taxa()
# existe para os testes.
_LIMITES_TAXA = {
    "/gerar_planilha": (10, 60),
    "/validar_codigo": (10, 60),
    "/conferir_ficha": (20, 60),  # prévia 16/12: conferência sem código
    "/health": (30, 60),
    # Amostra do quiz embutido: mesmo teto do gerador — é geração real
    # do motor, só que de 1 semana e sem código (ver /amostra).
    "/amostra": (10, 60),
    "/en/sample": (10, 60),  # EN sample: same cap as /amostra
    "/en/generate": (10, 60),  # EN post-purchase generation
    "/en/validate-code": (10, 60),
    "/eventos": (60, 60),
    "/leads": (10, 60),
    # Triagem de saúde (C1, 30/12): avaliação dentro do fluxo de
    # geração — mesmo teto das irmãs de escrita (B-9, Master Dev).
    "/triagem/avaliar": (10, 60),
    "/en/triage/evaluate": (10, 60),
    "/admin/entrar": (10, 60),
}
_LIMITE_WEBHOOK = (20, 60)  # prefixo /webhook/
_REGISTROS_TAXA = {}
_TRAVA_TAXA = threading.Lock()


def _ip_cliente(request: Request):
    """IP para rate limit sem confiar no trecho controlável do XFF.

    O cliente pode forjar o INÍCIO do X-Forwarded-For; o proxy do
    Render acrescenta o IP real no FIM da cadeia. Usamos o último
    item (o que o proxy viu), nunca o primeiro.
    """
    repassado = (request.headers.get("x-forwarded-for") or "").strip()
    if repassado:
        partes = [p.strip() for p in repassado.split(",") if p.strip()]
        if partes:
            return partes[-1]
    return request.client.host if request.client else "desconhecido"


def _limite_para(caminho):
    if caminho in _LIMITES_TAXA:
        return caminho, _LIMITES_TAXA[caminho]
    if caminho.startswith("/webhook/"):
        return "webhook", _LIMITE_WEBHOOK
    if caminho.startswith("/exportar/"):
        # Downloads de entrega do ciclo (calendário/relógio):
        # geração real do motor atrás do código — mesmo teto.
        return "exportar", (10, 60)
    return None, None


def _limpar_limites_taxa():
    """Zera rate limiting e o lockout EM MEMÓRIA (usado nos testes).

    O lockout persistido (L-F/S2) NÃO é tocado aqui: mora no banco
    (isolado por teste na suíte) e, em produção, só o sucesso de
    login ou o fim do prazo o encerram — nunca uma chamada de código.
    """
    with _TRAVA_TAXA:
        _REGISTROS_TAXA.clear()
    falhas = globals().get("_ADMIN_FALHAS")
    if falhas is not None:
        falhas.clear()


@app.middleware("http")
async def _limite_taxa(request: Request, call_next):
    rota, limite = _limite_para(request.url.path)
    if rota is None:
        return await call_next(request)
    max_req, janela = limite
    ip = _ip_cliente(request)
    agora = time.monotonic()
    chave = (ip, rota)
    with _TRAVA_TAXA:
        eventos = _REGISTROS_TAXA.setdefault(chave, deque())
        while eventos and eventos[0] <= agora - janela:
            eventos.popleft()
        if not eventos:
            # Janela expirada: descarta a chave para o registro não
            # crescer para sempre com um item por IP já inativo.
            _REGISTROS_TAXA.pop(chave, None)
            eventos = deque()
            _REGISTROS_TAXA[chave] = eventos
        if len(eventos) >= max_req:
            espera = max(1, int(janela - (agora - eventos[0])) + 1)
            return JSONResponse(
                status_code=429,
                content={"detail": "Muitas requisições. Tente novamente em instantes."},
                headers={"Retry-After": str(espera)},
            )
        eventos.append(agora)
    return await call_next(request)


# ==========================================
# B4 — CABEÇALHOS DE SEGURANÇA
# ==========================================
# Registrado DEPOIS do rate limiting para ser o middleware mais externo
# e incluir os cabeçalhos também nas respostas 429. A CSP permite o
# script inline do formulário (unsafe-inline); ver README. Se o Bubble
# passar a embutir esta página num iframe, o X-Frame-Options DENY
# precisará ser revisto.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://connect.facebook.net; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; "
    "img-src 'self' data: https://www.facebook.com; "
    "connect-src 'self' https://www.facebook.com; "
    "object-src 'none'; base-uri 'self'; form-action 'self' "
    "https://pay.hotmart.com; frame-ancestors 'none'; "
    "upgrade-insecure-requests"
)
# B10 (previa): unsafe-inline de script/style continua porque o
# quiz da /venda e inline. F1 (Fase 3, 2026-12-19): o Tailwind virou
# CSS compilado local (/site.css) e a Inter e auto-hospedada
# (/fonts/), entao cdn.tailwindcss.com, fonts.googleapis.com e
# fonts.gstatic.com sairam da CSP. Endurecimento restante: extrair
# o JS inline p/ arquivo proprio; ai script-src cai p/ 'self' +
# pixel. O que ja fechou sem quebrar: form-action,
# upgrade-insecure-requests.


@app.middleware("http")
async def _cabecalhos_seguranca(request: Request, call_next):
    # HEAD: monitores usam HEAD e recebiam 405 em tudo (neste stack
    # as rotas @app.get registram só GET, sem HEAD automático).
    # Executa como GET e devolve só status/cabeçalhos, sem corpo —
    # mas o método original é RESTAURADO no scope assim que a
    # resposta volta, ANTES de ela ser enviada: o uvicorn confere
    # scope["method"] na hora de enviar o corpo e, sem ver "HEAD",
    # cobrava o Content-Length copiado do GET contra o corpo vazio
    # da resposta refeita → RuntimeError "Response content shorter
    # than Content-Length" (alertas de 29/12/2026, 23h05 e 23h25,
    # com o método falsificado para GET no alerta). Restaurado, o
    # servidor reconhece o HEAD, descarta o corpo e mantém os
    # cabeçalhos do GET — que é a semântica certa do HEAD.
    eh_head = request.method == "HEAD"
    if eh_head:
        request.scope["method"] = "GET"
    resposta = await call_next(request)
    if eh_head:
        request.scope["method"] = "HEAD"
        resposta = Response(
            status_code=resposta.status_code,
            headers=dict(resposta.headers))
    resposta.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    resposta.headers["X-Frame-Options"] = "DENY"
    resposta.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resposta.headers["Content-Security-Policy"] = _CSP
    if request.url.path.endswith((".jpg", ".png")):
        # Performance: imagem estática com cache de 1 dia (antes: sem
        # Cache-Control, hero baixava de novo a cada visita).
        resposta.headers.setdefault(
            "Cache-Control", "public, max-age=86400")
    return resposta


# ==========================================
# B-5 — OBSERVABILIDADE: O ERRO VIRA REGISTRO (30/12/2026)
# ==========================================
# Avaliação Master Dev B-5 + emenda do estudo de confronto
# (§5.2, convergência 3/3): a fonte primária da evidência de erro
# deixa de ser o log do Render e passa a ser a tabela
# `erros_sistema` da fundação, vista na seção "Erros do sistema"
# do painel. O handler global gravava só o TIPO da exceção num
# print e o alerta dizia "detalhes no log do serviço" — um log
# sem os detalhes, como o incidente do HEAD × Content-Length
# (29/12) provou. Agora: cada requisição ganha um ID, cada erro
# vira linha com traceback completo, e o alerta carrega o ID e
# aponta pra página que existe. O log segue como cópia (o print
# do handler inclui o ID); a fonte é a tabela.
#
# O ID nasce NESTE middleware — ASGI puro, por desenho: ele só
# ADICIONA uma chave nova ao scope e o header da resposta. Nunca
# reescreve `method`, nunca lê o corpo: middleware que muta o
# pedido foi a causa do bug de 29/12. Registrado por último, é o
# middleware do usuário mais externo — até o 429 do rate
# limiting e a resposta refeita do HEAD carregam o ID.
_REQ_ID_CONTEXTO = contextvars.ContextVar("evo_req_id", default="")


class _MiddlewareIdRequisicao:
    """ASGI puro: adiciona scope['evo_req_id'] e X-Request-Id."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        req_id = uuid.uuid4().hex[:16]
        scope["evo_req_id"] = req_id
        token = _REQ_ID_CONTEXTO.set(req_id)

        async def _send_com_id(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["x-request-id"] = req_id
            await send(message)

        try:
            await self.app(scope, receive, _send_com_id)
        finally:
            _REQ_ID_CONTEXTO.reset(token)


app.add_middleware(_MiddlewareIdRequisicao)


# Contador de cegueira: se GRAVAR o erro falhar, a falha conta —
# exposta no /health, pra observabilidade quebrada ser visível
# em vez de silenciosa (a diferença deliberada pro silêncio do
# _fundacao_segura, que este lote aposenta).
_ERRO_GRAVACAO_FALHAS = {"total": 0}
_ERRO_GRAVACAO_TRAVA = threading.Lock()
_GRAVANDO_ERRO = threading.local()


def _falhas_gravacao_erro():
    with _ERRO_GRAVACAO_TRAVA:
        return _ERRO_GRAVACAO_FALHAS["total"]


def _limpar_falhas_gravacao_erro():
    """Zera o contador de cegueira (existe para os testes)."""
    with _ERRO_GRAVACAO_TRAVA:
        _ERRO_GRAVACAO_FALHAS["total"] = 0


def _registrar_erro_sistema(exc, req_id="", metodo="", rota="",
                             origem="http500", mensagem=None):
    """Grava o erro na tabela da fundação. NUNCA lança.

    Best-effort com a disciplina do _fundacao_segura — gravar
    jamais derruba a requisição nem muda a resposta — e com a
    diferença do desenho: a falha de gravar CONTA no contador
    exposto no /health. A trava de recursão (thread-local) impede
    que a falha de gravar um erro tente gravar a si mesma em
    laço. Devolve True quando o registro entrou.
    """
    if getattr(_GRAVANDO_ERRO, "ativo", False):
        return False
    _GRAVANDO_ERRO.ativo = True
    try:
        if mensagem is None:
            mensagem = str(exc)
        fundacao_store.registrar_erro_sistema(
            req_id or _REQ_ID_CONTEXTO.get(""),
            metodo, rota, type(exc).__name__, mensagem[:2000],
            "".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__))[:12000],
            origem)
        return True
    except Exception:
        with _ERRO_GRAVACAO_TRAVA:
            _ERRO_GRAVACAO_FALHAS["total"] += 1
        return False
    finally:
        _GRAVANDO_ERRO.ativo = False


@app.get("/health")
def saude():
    # Status + banco respondendo (sem contagem nem dado): monitor
    # externo confirma API e banco. A contagem segue protegida em
    # /admin/codigos_disponiveis. B-5 (30/12/2026): o contador de
    # falhas de GRAVAÇÃO de erro entra aqui — é só um número, e é
    # ele que torna visível a cegueira da observabilidade (se o
    # registro de erros quebrar, este contador sobe e o monitor
    # enxerga). O histórico de erros em si é interno: mora na
    # seção "Erros do sistema" do painel, atrás do login.
    db = saude_banco()
    return {"status": "ok" if db else "degradado", "db": db,
            "erros_gravacao_falhas": _falhas_gravacao_erro()}


@app.exception_handler(RequestValidationError)
async def _erro_validacao_amigavel(request: Request, exc):
    """422 amigável PT/EN, sem ecoar a entrada nem expor schema."""
    _en = request.url.path.startswith("/en")
    mensagens = []
    for erro in exc.errors():
        msg = str(erro.get("msg") or "")
        # Mensagens próprias dos validadores já são amigáveis; as do
        # Pydantic (inglês) viram orientação genérica por campo.
        if msg.startswith("Value error, "):
            # Validador próprio: a mensagem já é amigável e precisa
            # chegar à pessoa (ex.: trava 18+), nunca virar genérico.
            mensagens.append(msg.removeprefix("Value error, "))
        elif msg and not msg.startswith(("Field required", "Input should",
                                       "String should",
                                       "List should", "Input is not")):
            mensagens.append(msg)
        else:
            loc = [str(x) for x in erro.get("loc", ()) if x != "body"]
            # Resíduo das Auditorias Noturnas (nº 2, carregado nas
            # nº 4–7): segmento puramente numérico do loc é ÍNDICE de
            # item de lista, não campo — o rótulo é o campo da lista
            # (antes saía "opção válida para 0"). E sem nenhum campo
            # no erro (corpo que nem é objeto), o fallback é por
            # idioma: no ramo EN saía "Check dados and try again.",
            # híbrido PT/EN; agora "data".
            loc_campos = [x for x in loc if not x.isdigit()]
            campo = loc_campos[-1] if loc_campos else (
                "data" if _en else "dados")
            nomes = ({"access_code":"access code","name":"name",
                     "goal":"goal","race_date":"race date",
                     "current_time":"current time","goal_time":"goal time",
                     "experience":"experience","weekly_miles":"weekly miles",
                     "training_days":"training days","long_day":"long-run day",
                     "age":"age"} if _en else
                     {"nome":"nome","codigo_acesso":"código de acesso",
                     "distancia":"distância","tempo_atual":"tempo atual",
                     "tempo_alvo":"tempo alvo","experiencia":"experiência",
                     "volume_semanal":"volume semanal","data_prova":"data da prova",
                     "dias_treino":"dias de treino","dia_longo":"dia do longo",
                     "idade":"idade","objetivo":"objetivo","nivel":"nível",
                     "rotina":"rotina","dor":"dor","tempo_recente":"tempo recente"})
            rotulo = nomes.get(campo, campo.replace("_"," "))
            tipo = str(erro.get("type") or "")
            if tipo == "missing":
                mensagens.append(f"Please enter {rotulo}." if _en else f"Informe {rotulo}.")
            elif "int" in tipo or "float" in tipo:
                mensagens.append(f"{rotulo.capitalize()} must be a number." if _en else f"{rotulo.capitalize()} deve ser um número.")
            elif "bool" in tipo:
                mensagens.append(f"{rotulo.capitalize()} must be yes or no." if _en else f"{rotulo.capitalize()} deve ser sim ou não.")
            elif "list" in tipo:
                mensagens.append(f"Check {rotulo}: choose from the list." if _en else f"Confira {rotulo}: escolha as opções da lista.")
            elif "literal" in tipo or "enum" in tipo:
                mensagens.append(f"Choose a valid option for {rotulo}." if _en else f"Escolha uma opção válida para {rotulo}.")
            elif "too_long" in tipo:
                mensagens.append(f"{rotulo.capitalize()} is too long." if _en else f"{rotulo.capitalize()} está longo demais.")
            elif "greater" in tipo or "less" in tipo:
                mensagens.append(f"{rotulo.capitalize()} is outside the accepted range." if _en else f"{rotulo.capitalize()} está fora do intervalo aceito.")
            else:
                mensagens.append(f"Check {rotulo} and try again." if _en else f"Confira {rotulo} e tente de novo.")
    detalhe = " ".join(dict.fromkeys(mensagens)) or ("Check the data you sent." if _en else "Confira os dados enviados.")
    return JSONResponse(status_code=422, content={"detail": detalhe})


@app.exception_handler(StarletteHTTPException)
async def _erro_http_amigavel(request: Request, exc):
    """404 amigável para pessoa; JSON para chamadas de API."""
    if exc.status_code == 404:
        aceita_html = "text/html" in (request.headers.get("accept") or "")
        if aceita_html and request.method in ("GET", "HEAD"):
            from fastapi.responses import HTMLResponse as _HR
            # E404 (Bloco 1, pacote v3): o ramo HTML respeita o idioma do
            # caminho, como o ramo JSON abaixo ja fazia — /en... recebe a
            # pagina em ingles, com a identidade da vitrine (navy + token
            # de acao do design system) e links do proprio idioma.
            if request.url.path.startswith("/en"):
                return _HR(
                    "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                    "<title>Page not found — Raul Romão</title></head>"
                    "<body style='font-family:system-ui,sans-serif;max-width:640px;"
                    "margin:48px auto;padding:0 20px;color:#0b2a4a'>"
                    "<h1>Page not found</h1>"
                    "<p>This address does not exist or has moved. "
                    "<a style='color:#0b6fa4' href='/en'>See the Personalized "
                    "Running Plan</a> or "
                    "<a style='color:#0b6fa4' href='/en/quiz'>get your free "
                    "Week 1 sample</a>.</p></body></html>",
                    status_code=404)
            return _HR(
                "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Página não encontrada — Raul Romão</title></head>"
                "<body style='font-family:system-ui,sans-serif;max-width:640px;"
                "margin:48px auto;padding:0 20px;color:#0b2a4a'>"
                "<h1>Página não encontrada</h1>"
                "<p>Este endereço não existe ou mudou. "
                "<a style='color:#0b6fa4' href='/venda'>Ver a Planilha Personalizada</a> ou "
                "<a href='/'>gerar minha planilha</a>.</p></body></html>",
                status_code=404)
        return JSONResponse(
            status_code=404,
            content={"detail": ("Page or resource not found."
                                if request.url.path.startswith("/en")
                                else "Página ou recurso não encontrado.")})
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail if isinstance(exc.detail, str)
                 else "Erro na requisição."},
        headers=getattr(exc, "headers", None) or {})


# ==========================================
# L-ALERTA-ATIVO — OBSERVABILIDADE MÍNIMA ATIVA (N-A1, 23/12/2026)
# ==========================================
# O sistema já alertava venda pendente por e-mail (_alertar_venda_
# pendente, mesmo destino ALERTA_EMAIL_DESTINO e mesmo canal Gmail).
# Faltavam dois sinos: (1) erro 500 em rota — sem alerta, o problema
# só aparecia quando o cliente reclamava; (2) abertura de lockout do
# login do admin (L-F) — o print de log não distingue ataque de erro
# do próprio Raul e ninguém lê log em tempo real. Este bloco soma
# SÓ esses dois sinais, reusando destino e canal: nada de serviço
# novo, nada de flag nova.
#
# ANTI-FLOOD: no máximo 1 alerta por JANELA (900 s = 15 min) por
# TIPO de erro — a chave é "erro500:{metodo} {rota}:{TipoExcecao}"
# ou "lockout:{email}". Alerta que vira spam é pior que silêncio:
# as ocorrências suprimidas são contadas e o próximo alerta que sai
# diz quantas houve. O estado é em memória de propósito: persistir
# o controle de flood na fundação criaria dependência do banco
# justamente quando ele pode ser a causa do 500; restart zera a
# janela (e restart é quando o operador já está olhando).
#
# FAIL-OPEN total, como o resto da fundação: sem ALERTA_EMAIL_
# DESTINO ou sem credencial de e-mail, nada dispara e nada quebra;
# falha de SMTP morre dentro da thread de envio com um print —
# nunca derruba a requisição nem o login. O envio roda em thread
# daemon para o SMTP (timeout de 15 s) não atrasar a resposta 500
# nem a resposta do login; destino e credencial são capturados
# antes da thread partir.
_ALERTA_JANELA_S = 900
_ALERTAS_ATIVOS = {}
_ALERTAS_TRAVA = threading.Lock()


def _limpar_alertas_ativos():
    """Zera o estado do anti-flood (existe para os testes)."""
    with _ALERTAS_TRAVA:
        _ALERTAS_ATIVOS.clear()


def _alerta_libera(chave):
    """True se o alerta desta chave pode sair agora.

    Devolve (pode, suprimidos): ao liberar, `suprimidos` é quantas
    ocorrências a janela conteve desde o último alerta enviado.
    """
    agora = time.monotonic()
    with _ALERTAS_TRAVA:
        estado = _ALERTAS_ATIVOS.setdefault(
            chave, {"ultimo": 0.0, "suprimidos": 0})
        if estado["ultimo"] and agora - estado["ultimo"] < _ALERTA_JANELA_S:
            estado["suprimidos"] += 1
            return False, 0
        suprimidos = estado["suprimidos"]
        estado["ultimo"] = agora
        estado["suprimidos"] = 0
        return True, suprimidos


def _enviar_alerta_email(destino, config, assunto, corpo):
    """Envio do alerta (roda na thread): nunca lança exceção."""
    remetente, senha = config
    mensagem = EmailMessage()
    mensagem["Subject"] = assunto
    mensagem["From"] = remetente
    mensagem["To"] = destino
    mensagem.set_content(corpo)
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        print(f"ERRO ao enviar alerta ativo: {type(exc).__name__}")


def _disparar_alerta(chave, assunto, corpo):
    """Anti-flood + envio em thread. Nunca lança exceção."""
    try:
        destino = os.environ.get("ALERTA_EMAIL_DESTINO", "").strip()
        config = _config_email()
        if not destino or config is None:
            return False
        pode, suprimidos = _alerta_libera(chave)
        if not pode:
            return False
        if suprimidos:
            corpo += (f"\n\n(+{suprimidos} ocorrência(s) do mesmo "
                      "tipo suprimida(s) pelo anti-flood desde o "
                      "último alerta.)")
        threading.Thread(
            target=_enviar_alerta_email,
            args=(destino, config, assunto, corpo),
            daemon=True,
        ).start()
        return True
    except Exception as exc:
        print(f"AVISO alerta ativo: {type(exc).__name__}")
        return False


def _alertar_erro_500(request, exc, req_id=""):
    """Sinal 1: erro 500 em rota — rota, método, exceção e ID.

    B-5 (30/12/2026): o alerta carrega o ID da requisição e
    aponta pra seção "Erros do sistema" do painel, onde o
    registro completo (com traceback) mora — nunca mais pra um
    log vazio. O anti-flood e o canal são os mesmos de sempre.
    """
    rota = request.url.path
    metodo = request.method
    tipo = type(exc).__name__
    if not req_id:
        scope = getattr(request, "scope", None) or {}
        req_id = scope.get("evo_req_id", "")
    print(f"ERRO 500 {metodo} {rota}: {tipo}"
          + (f" [req {req_id}]" if req_id else ""))
    _disparar_alerta(
        f"erro500:{metodo} {rota}:{tipo}",
        f"ALERTA: erro 500 em {metodo} {rota} — Planilha",
        "Uma rota do sistema respondeu erro interno (500).\n\n"
        f"Rota: {metodo} {rota}\n"
        f"Exceção: {tipo}: {str(exc)[:300]}\n"
        + (f"ID da requisição: {req_id}\n" if req_id else "")
        + "\nO visitante viu uma mensagem genérica, sem detalhe "
        "técnico. Se o erro se repetir, o anti-flood segura os "
        "próximos avisos por 15 min e o próximo alerta conta os "
        "suprimidos. Detalhes completos no painel, seção Erros "
        "do sistema (/admin#erros)"
        + (f", buscando pelo ID {req_id}." if req_id else "."))


def _alertar_lockout_admin(email, espera_segundos):
    """Sinal 2: o lockout do admin ACABOU de abrir para este e-mail.

    É o sinal que separa ataque de erro do próprio Raul: se foi ele
    errando a senha, ignora; se não reconhece, alguém está tentando
    entrar — e o bloqueio é a proteção funcionando.
    """
    if not email:
        return
    minutos = max(1, int(espera_segundos) // 60)
    _disparar_alerta(
        f"lockout:{email}",
        "ALERTA: login do painel bloqueado — Planilha",
        "O login do painel acabou de ser bloqueado por falhas "
        "repetidas de senha.\n\n"
        f"E-mail: {email}\n"
        f"Bloqueio: {minutos} min (dobra a cada novo bloqueio)\n\n"
        "Se foi você errando a própria senha, ignore este alerta — "
        "o acesso volta sozinho ao fim do bloqueio. Se NÃO foi "
        "você, alguém está tentando adivinhar a senha do painel: "
        "a senha não foi descoberta (o bloqueio é a proteção "
        "funcionando), mas vale conferir o painel assim que o "
        "bloqueio passar.")


@app.exception_handler(Exception)
async def _erro_interno_com_alerta(request: Request, exc):
    """500 genérico para a pessoa + registro e alerta (sinal 1).

    Sem este handler, exceção não tratada virava o 500 seco do
    Starlette e ninguém ficava sabendo. A resposta segue o padrão
    da API (JSON com detail, PT/EN pelo caminho) e NUNCA ecoa a
    exceção para o visitante. O alerta é fail-open: se ele falhar,
    a resposta 500 sai do mesmo jeito.

    B-5 (30/12/2026): antes do alerta, o erro é GRAVADO na tabela
    da fundação (tipo, mensagem, traceback completo, rota e o ID
    da requisição) — a gravação é best-effort e nunca muda esta
    resposta; se ela falhar, a falha conta no /health.
    """
    req_id = ""
    try:
        scope = getattr(request, "scope", None) or {}
        req_id = scope.get("evo_req_id", "")
        _registrar_erro_sistema(
            exc, req_id=req_id, metodo=request.method,
            rota=request.url.path, origem="http500")
        _alertar_erro_500(request, exc, req_id=req_id)
    except Exception:
        pass
    _en = request.url.path.startswith("/en")
    resposta = JSONResponse(
        status_code=500,
        content={"detail": ("Internal error. Please try again in a "
                            "moment." if _en else
                            "Erro interno. Tente novamente em "
                            "instantes.")})
    # A resposta 500 nasce AQUI (no middleware de erro, fora do
    # middleware do ID) — o header do ID é posto por esta mão,
    # pra resposta carregar o mesmo ID do registro e do alerta.
    if req_id:
        resposta.headers["x-request-id"] = req_id
    return resposta


@app.get("/admin/codigos_disponiveis")
def codigos_disponiveis_admin(request: Request):
    """Contagem de códigos para monitoramento, protegida por token.

    Bloco 4 (A-SEG1 v3): segredo próprio MONITOR_TOKEN e SOMENTE
    header — token em query string (?token=...) não é mais aceito
    (query vaza em log de proxy, histórico e print). Ponte de
    migração: enquanto MONITOR_TOKEN não existir no ambiente, o
    header X-Admin-Token com ADMIN_TOKEN continua aceito; criada a
    variável, o ADMIN_TOKEN para de funcionar aqui automaticamente
    e a família de segredos fecha (senha do painel não é mais
    credencial de monitoramento em nenhum caminho).
    """
    monitor = os.environ.get("MONITOR_TOKEN", "")
    if monitor:
        recebido = request.headers.get("x-monitor-token") or ""
        if not _token_confere(recebido, monitor):
            raise HTTPException(status_code=401,
                                detail="Token inválido.")
    else:
        recebido = request.headers.get("x-admin-token") or ""
        if not _token_confere(recebido,
                               os.environ.get("ADMIN_TOKEN", "")):
            raise HTTPException(status_code=401,
                                detail="Token inválido.")
    return {"status": "ok", "codigos_disponiveis": contar_disponiveis()}



# ==========================================
# ÁREA ADMINISTRATIVA (auditoria, somente leitura)
# ==========================================
# /admin lista planilhas geradas, leads, eventos e desfechos salvos
# na Fase 0, para o Raul auditar quem gerou o quê e conferir
# reclamações. Acesso só com a senha de ADMIN_TOKEN (variável de
# ambiente no Render; nunca no código). Sem a variável, a área fica
# bloqueada. Login gera cookie de sessão assinado (HMAC com a
# própria senha, validade 12h); a senha nunca vai para o navegador.
# Somente leitura: nenhuma rota aqui apaga ou edita dado.

import hashlib as _hashlib
import json as _json
from urllib.parse import parse_qs as _parse_qs

from fastapi.responses import HTMLResponse as _HTMLResponse
from fastapi.responses import RedirectResponse as _RedirectResponse

_ADMIN_COOKIE = "admin_sessao"
_ADMIN_VALIDADE = 12 * 3600


def _admin_senha():
    return os.environ.get("ADMIN_TOKEN", "").strip()


# Papéis futuros: hoje só o administrador total existe. Gerente e
# professor entram depois com recursos limitados, sem mudar o login.
_PAPEIS = {
    "administrador": {"rotulo": "Administrador", "acesso_total": True},
    "gerente": {"rotulo": "Gerente", "acesso_total": False},
    "professor": {"rotulo": "Professor", "acesso_total": False},
}
_ADMIN_EMAIL = "raul.ufg@gmail.com"


def _admin_usuarios():
    """Usuários do painel. Senha vem só de ADMIN_TOKEN (ambiente)."""
    if not _admin_senha():
        return {}
    return {_ADMIN_EMAIL: {"nome": "Raul Romão", "papel": "administrador"}}


def _chave_sessao_admin():
    """Lote F3: chave HMAC da sessao/CSRF do painel.

    Preferencial: ADMIN_SESSION_SECRET (segredo proprio, separado
    da senha de login). Sem ele, cai para ADMIN_TOKEN — o
    comportamento fica bit a bit igual ao anterior ao lote.
    So assina; a verificacao aceita tambem a anterior e a legada
    (ver _chaves_sessao_admin_verificacao)."""
    valor = os.environ.get("ADMIN_SESSION_SECRET", "").strip()
    return valor if valor else _admin_senha()


def _chave_sessao_admin_anterior():
    return os.environ.get("ADMIN_SESSION_SECRET_PREVIOUS", "").strip()


def _chaves_sessao_admin_verificacao():
    """Pares (chave, origem) aceitos na verificacao da sessao.

    'propria': ADMIN_SESSION_SECRET (e a sua anterior, na rotacao).
    'legada': derivada de ADMIN_TOKEN — ponte contada na superficie
    'admin_sessao' do contador de pontes (padrao I-5); as sessoes
    legadas vivem no maximo 12 h. Sem ADMIN_SESSION_SECRET, a unica
    chave e a de sempre (ADMIN_TOKEN), rotulada 'propria' para nao
    gerar contagem nova: comportamento identico ao pre-F3."""
    propria = os.environ.get("ADMIN_SESSION_SECRET", "").strip()
    if not propria:
        senha = _admin_senha()
        return [(senha, "propria")] if senha else []
    chaves = [(propria, "propria")]
    anterior = _chave_sessao_admin_anterior()
    if anterior and anterior != propria:
        chaves.append((anterior, "propria"))
    senha = _admin_senha()
    if senha and senha != propria:
        chaves.append((senha, "legada"))
    return chaves


def _admin_assinatura_com_chave(chave, expira, email, papel):
    return hmac.new(
        chave.encode(), f"admin:{email}:{papel}:{expira}".encode(),
        _hashlib.sha256,
    ).hexdigest()


def _admin_assinatura(expira, email=_ADMIN_EMAIL, papel="administrador"):
    return _admin_assinatura_com_chave(
        _chave_sessao_admin(), expira, email, papel)


def _admin_autenticado(request: Request):
    if not _admin_senha():
        return False
    bruto = request.cookies.get(_ADMIN_COOKIE, "")
    try:
        email, papel, expira_txt, assinatura = bruto.split("|", 3)
        expira = int(expira_txt)
    except (ValueError, AttributeError):
        return False
    usuario = _admin_usuarios().get(email)
    if not usuario or usuario["papel"] != papel or papel not in _PAPEIS:
        return False
    if expira < int(time.time()):
        return False
    for chave, origem in _chaves_sessao_admin_verificacao():
        if hmac.compare_digest(
                assinatura,
                _admin_assinatura_com_chave(chave, expira, email, papel)):
            if origem == "legada":
                _registrar_uso_ponte_seguro("admin_sessao", origem)
            return True
    return False


def _admin_csrf_token(request: Request):
    """Token CSRF dos formulários do painel, derivado da sessão.

    O cookie já é SameSite=Lax; o token é a segunda trava para os
    POSTs que alteram estado (metas, reenvio de PDF): sem ele, um
    site externo não consegue forjar a requisição mesmo que o
    navegador envie o cookie.
    """
    bruto = request.cookies.get(_ADMIN_COOKIE, "")
    return hmac.new(_chave_sessao_admin().encode(),
                    f"csrf:{bruto}".encode(),
                    _hashlib.sha256).hexdigest()


def _admin_csrf_valido(request: Request, campos):
    recebido = (campos.get("csrf") or [""])[0]
    if not recebido:
        return False
    bruto = request.cookies.get(_ADMIN_COOKIE, "")
    # O token emitido assina so com a chave primaria; a verificacao
    # aceita tambem a anterior e a legada (mesma familia da sessao),
    # para um formulario aberto antes de uma troca de chave nao
    # nascer morto.
    for chave, _origem in _chaves_sessao_admin_verificacao():
        esperado = hmac.new(chave.encode(), f"csrf:{bruto}".encode(),
                            _hashlib.sha256).hexdigest()
        if hmac.compare_digest(recebido, esperado):
            return True
    return False


def _admin_campo_csrf(request: Request):
    return (f"<input type='hidden' name='csrf' "
            f"value='{_admin_csrf_token(request)}'>")


# A9 — lockout progressivo do login: 5 falhas seguidas (IP+e-mail)
# bloqueiam por 15 min, dobrando a cada novo bloqueio. Sucesso zera.
# L-F/S2 — a camada em memória segue como primeira linha, mas os
# contadores também são persistidos POR E-MAIL na fundação
# (fundacao_store.admin_bloqueios): sobrevivem a deploy/restart e
# somam todos os IPs do mesmo e-mail. Antes (S2), todo restart
# zerava a proteção e trocar de IP reiniciava a contagem. Falha da
# fundação nunca derruba o login: sem ela, vale a memória.
_ADMIN_FALHAS = {}
_ADMIN_TRAVA = threading.Lock()


def _admin_email_da_chave(chave):
    return chave[1] if isinstance(chave, tuple) and len(chave) > 1 else ""


def _admin_bloqueio_persistido(email):
    """Lockout persistido do e-mail (dict ou None — None também se a
    fundação falhar: nesse caso a camada em memória decide sozinha)."""
    try:
        return fundacao_store.admin_bloqueio(email)
    except Exception as exc:
        print(f"AVISO Fase 0 (lockout admin): {type(exc).__name__}")
        return None


def _admin_bloqueado(chave):
    with _ADMIN_TRAVA:
        reg = _ADMIN_FALHAS.get(chave)
        if reg and reg["bloqueado_ate"] > time.monotonic():
            return True
    reg = _admin_bloqueio_persistido(_admin_email_da_chave(chave))
    return bool(reg and reg["bloqueado_ate"] > time.time())


def _admin_registrar_falha(chave):
    espera = 0
    with _ADMIN_TRAVA:
        reg = _ADMIN_FALHAS.setdefault(
            chave, {"falhas": 0, "bloqueios": 0, "bloqueado_ate": 0})
        reg["falhas"] += 1
        if reg["falhas"] >= 5:
            reg["bloqueios"] += 1
            espera = 900 * (2 ** (reg["bloqueios"] - 1))
            reg["bloqueado_ate"] = time.monotonic() + espera
            reg["falhas"] = 0
    email = _admin_email_da_chave(chave)
    if email:
        try:
            reg = fundacao_store.admin_bloqueio_registrar_falha(email)
            if reg and reg.get("novo_bloqueio"):
                espera = max(
                    espera,
                    max(0, int(reg["bloqueado_ate"] - time.time())))
        except Exception as exc:
            print(f"AVISO Fase 0 (lockout admin): {type(exc).__name__}")
    if espera:
        print(f"ALERTA painel: login bloqueado temporariamente "
              f"({espera // 60} min) apos falhas repetidas.")
        # L-ALERTA-ATIVO (sinal 2): a abertura do bloqueio também
        # avisa por e-mail na hora — é o que separa ataque de erro
        # do próprio Raul. Fail-open: alerta nunca derruba o login.
        try:
            _alertar_lockout_admin(email, espera)
        except Exception:
            pass


def _admin_registrar_sucesso(chave):
    with _ADMIN_TRAVA:
        _ADMIN_FALHAS.pop(chave, None)
    email = _admin_email_da_chave(chave)
    if email:
        try:
            fundacao_store.admin_bloqueio_limpar(email)
        except Exception as exc:
            print(f"AVISO Fase 0 (lockout admin): {type(exc).__name__}")


# Ícones das seções: símbolo clicável na frente do nome (menu e títulos).
_ICONES = {
    "visao": "<rect x='3' y='3' width='7' height='7' rx='1.5'/><rect x='14' y='3' width='7' height='7' rx='1.5'/><rect x='3' y='14' width='7' height='7' rx='1.5'/><rect x='14' y='14' width='7' height='7' rx='1.5'/>",
    "codigos": "<path d='M3 9V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a3 3 0 0 0 0 6v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a3 3 0 0 0 0-6z'/><path d='M13 5v2M13 11v2M13 17v2'/>",
    "vendas": "<circle cx='9' cy='20' r='1.6'/><circle cx='17' cy='20' r='1.6'/><path d='M3 3h2l2.4 12.2a1.5 1.5 0 0 0 1.5 1.2h7.9a1.5 1.5 0 0 0 1.5-1.2L20 7H6'/>",
    "funil": "<path d='M4 4h16l-6.2 7.2V19l-3.6 2v-9.8L4 4z'/>",
    "planilhas": "<path d='M6 2h8l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z'/><path d='M14 2v5h5M8 13h8M8 17h8'/>",
    "leads": "<circle cx='9' cy='8' r='3.5'/><path d='M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5'/><path d='M16 5.2a3.5 3.5 0 0 1 0 5.9M18.5 14.9c1.7.8 2.8 2.5 2.8 5.1'/>",
    "anuncios": "<path d='M3 11v3l4 .8V10.2L3 11z'/><path d='M7 10.2 19 5v13l-12-3.2'/><path d='M9 15.5V19a2 2 0 0 0 4 0v-2.6'/>",
    "parceiros": "<circle cx='8' cy='8' r='3'/><circle cx='16.5' cy='9.5' r='2.5'/><path d='M3 19c.5-3 2.5-4.5 5-4.5s4.5 1.5 5 4.5M14.5 15c2.8-.3 5 1.2 5.5 4'/>",
    "links": "<path d='M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 1 0-5.7-5.7l-1.5 1.5'/><path d='M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 1 0 5.7 5.7l1.5-1.5'/>",
    "sair": "<path d='M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3'/><path d='M16 17l5-5-5-5M21 12H9'/>",
    "grafico": "<path d='M4 20V10M10 20V4M16 20v-7M22 20H2'/>",
    "metas": "<circle cx='12' cy='12' r='9'/><circle cx='12' cy='12' r='5'/><circle cx='12' cy='12' r='1.4' fill='currentColor'/>",
    "evolucao": "<path d='M3 17l6-6 4 4 8-8'/><path d='M15 7h6v6'/>",
    "posvenda": "<rect x='3' y='5' width='18' height='14' rx='2'/><path d='M3 7l9 6 9-6'/>",
    "alertas": "<path d='M12 3 2.5 20h19L12 3z'/><path d='M12 10v4M12 17.2v.3'/>",
    "erros": "<circle cx='12' cy='12' r='9'/><path d='M9.5 9.5l5 5M14.5 9.5l-5 5'/>",
    "acessos": "<circle cx='8' cy='15.5' r='4'/><path d='M11 12.5 20 3.5M15.5 6l3 3M18 3l2.5 2.5'/>",
    "visao2": "",
}


def _icone(nome, tamanho=18):
    desenho = _ICONES.get(nome, "")
    return (
        f"<svg class='ico' width='{tamanho}' height='{tamanho}' "
        "viewBox='0 0 24 24' fill='none' stroke='currentColor' "
        "stroke-width='1.8' stroke-linecap='round' "
        f"stroke-linejoin='round' aria-hidden='true'>{desenho}</svg>"
    )


def _grafico_barras(titulo, serie, chave, cor="#0b6fa4"):
    """Gráfico de barras SVG com dados reais por dia (sem biblioteca)."""
    valores = [int(d.get(chave) or 0) for d in serie]
    total = sum(valores)
    pico = max(valores) if valores else 0
    largura, altura, base_y = 720, 170, 140
    n = max(len(valores), 1)
    passo = largura / n
    barras = []
    for i, (d, v) in enumerate(zip(serie, valores)):
        h = (v / pico * 110) if pico else 0
        x = i * passo + passo * 0.18
        w = passo * 0.64
        rotulo = d["dia"][8:10] + "/" + d["dia"][5:7]
        barras.append(
            f"<rect x='{x:.1f}' y='{base_y - h:.1f}' width='{w:.1f}' "
            f"height='{max(h, 2):.1f}' rx='2' fill='{cor}'>"
            f"<title>{rotulo}: {v}</title></rect>"
        )
        if i % 5 == 0 or i == n - 1:
            barras.append(
                f"<text x='{x + w / 2:.1f}' y='{base_y + 16}' "
                f"text-anchor='middle' font-size='10' fill='#5b6b7d'>"
                f"{rotulo}</text>"
            )
        if v and v == pico:
            barras.append(
                f"<text x='{x + w / 2:.1f}' y='{base_y - h - 5:.1f}' "
                f"text-anchor='middle' font-size='11' font-weight='700' "
                f"fill='#0b2a4a'>{v}</text>"
            )
    nota = (f"{total} no período" if total else
            "Nada registrado ainda neste período. O gráfico enche "
            "sozinho conforme os dados entram.")
    return (
        "<div class='grafico'><div class='grafico-topo'>"
        f"<strong>{_esc(titulo)}</strong><span>{_esc(nota)}</span></div>"
        f"<svg viewBox='0 0 {largura} {altura}' role='img' "
        f"aria-label='{_esc(titulo)}: {total} no período'>"
        f"<line x1='0' y1='{base_y}' x2='{largura}' y2='{base_y}' "
        "stroke='#dde3e8' stroke-width='1'/>"
        + "".join(barras) + "</svg></div>"
    )


def _grafico_duas_series(titulo, serie, chave_a, rotulo_a, cor_a,
                         chave_b, rotulo_b, cor_b):
    """Gráfico SVG server-side de DUAS séries diárias (Bloco 4, PV-1).

    Barras lado a lado por dia, escala pela maior das duas séries,
    legenda em texto com amostras de cor (nunca só a cor distingue).
    Mesmo espírito do _grafico_barras: sem JS, sem biblioteca.
    """
    largura, altura, base = 660, 190, 158
    maximo = max(
        [int(d.get(chave_a, 0) or 0) for d in serie]
        + [int(d.get(chave_b, 0) or 0) for d in serie] + [1])
    total_a = sum(int(d.get(chave_a, 0) or 0) for d in serie)
    total_b = sum(int(d.get(chave_b, 0) or 0) for d in serie)
    n = max(len(serie), 1)
    passo = (largura - 16) / n
    largura_barra = max(3.0, passo / 2 - 1.5)
    barras = []
    for i, dia in enumerate(serie):
        x = 8 + i * passo
        for desloc, chave, cor in ((0, chave_a, cor_a),
                                   (passo / 2, chave_b, cor_b)):
            v = int(dia.get(chave, 0) or 0)
            if v <= 0:
                continue
            h = max(3.0, (v / maximo) * (base - 34))
            barras.append(
                f"<rect x='{x + desloc:.1f}' y='{base - h:.1f}' "
                f"width='{largura_barra:.1f}' height='{h:.1f}' rx='2' "
                f"fill='{cor}'><title>{html.escape(str(dia.get('rotulo', '')))}"
                f" — {v}</title></rect>")
            barras.append(
                f"<text x='{x + desloc + largura_barra / 2:.1f}' "
                f"y='{base - h - 4:.1f}' text-anchor='middle' "
                f"font-size='10' fill='#0b2a4a'>{v}</text>")
    rotulos = "".join(
        f"<text x='{8 + i * passo + passo / 2:.1f}' y='{base + 16}' "
        f"text-anchor='middle' font-size='9' fill='#5b6b7d'>"
        f"{html.escape(str(d.get('rotulo', '')))}</text>"
        for i, d in enumerate(serie) if i % 5 == 0 or i == len(serie) - 1)
    return (
        "<div class='grafico'><div class='grafico-topo'>"
        f"<strong>{html.escape(titulo)}</strong>"
        f"<span>total no período: {total_a} × {total_b}</span></div>"
        f"<div class='legenda'><span><i style='background:{cor_a}'></i>"
        f"{html.escape(rotulo_a)}</span>"
        f"<span><i style='background:{cor_b}'></i>"
        f"{html.escape(rotulo_b)}</span></div>"
        f"<svg viewBox='0 0 {largura} {altura}' role='img' "
        f"aria-label='{html.escape(titulo)}'>"
        f"<line x1='8' y1='{base}' x2='{largura - 8}' y2='{base}' "
        "stroke='#dde3e8'/>"
        + "".join(barras) + rotulos + "</svg></div>"
    )


def _grafico_funil(etapas):
    """Barras horizontais do funil por FUNIS DISTINTOS (L-C/V1).

    Cada etapa é (nome, funis_distintos, eventos_brutos): a barra e
    o número contam visitantes (um funil uma vez por etapa) e a
    conversão contra a etapa anterior tem TETO de 100% — quando os
    funis distintos da etapa superam os da anterior (funis fora da
    ordem linear do quiz), o teto é dito na linha, nunca escondido.
    Os eventos brutos continuam visíveis, rotulados como eventos:
    servem para volume, não para conversão. Antes deste lote a
    conversão saía dos totais brutos e imprimiu 585,4% ao vivo.
    """
    maior = max([d for _, d, _ in etapas] + [1])
    linhas = []
    anterior = None
    for nome, distintos, brutos in etapas:
        pct = distintos / maior * 100
        conv = ""
        if anterior is not None and not anterior:
            # Avaliação 22/12 (P-2): etapa anterior ZERADA não é
            # silêncio — sem base, não há conversão calculável, e a
            # linha precisa DIZER isso (antes o `if anterior:`
            # engolia o caso e a etapa seguinte parecia desconectada
            # do funil, indistinguível de uma etapa sem conversão
            # medida). O número continua sem ser inventado: nenhuma
            # porcentagem nasce de uma divisão por zero.
            conv = (" · sem base na etapa anterior (0): conversão "
                    "não calculável a partir dela")
        elif anterior:
            bruto_pct = distintos / anterior * 100
            if bruto_pct > 100:
                conv = (f" · 100% da etapa anterior (teto — sem teto "
                        f"seriam {bruto_pct:.0f}%: há funis fora da "
                        "ordem linear do funil)")
            else:
                conv = f" · {bruto_pct:.0f}% da etapa anterior"
        if brutos != distintos:
            conv += f" · {brutos} eventos no total"
        linhas.append(
            "<div class='funil-linha'>"
            f"<span class='funil-nome'>{_esc(nome)}</span>"
            "<span class='funil-trilho'>"
            f"<span class='funil-barra' style='width:{max(pct, 1.5):.1f}%'>"
            "</span></span>"
            f"<strong>{distintos}</strong><span class='funil-conv'>"
            f"{_esc(conv)}</span></div>"
        )
        anterior = distintos
    return (
        "<div class='grafico'>" + "".join(linhas)
        + "<p class='sub'>Contagem por funis distintos: cada "
        "visitante conta uma vez por etapa. Os eventos brutos "
        "(com repetições) aparecem rotulados como eventos — servem "
        "para volume, não para conversão.</p></div>")


def _sem_acento(texto):
    """Minúsculas sem acento (L-A/U6): a busca do painel compara os
    dois lados normalizados — 'Raul Romao' encontra 'Raul Romão'."""
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in decomposto
                   if not unicodedata.combining(c)).lower()


def _marcador_secao_falha():
    """L-A/U5: seção cuja consulta falhou aparece MARCADA — nunca
    some em silêncio fingindo zero."""
    return (
        "<div class='alerta' role='alert'><strong>Não foi possível "
        "carregar esta seção agora.</strong> O restante do painel "
        "segue funcionando — recarregue a página para tentar de "
        "novo.</div>")


def _admin_papel(request: Request):
    bruto = request.cookies.get(_ADMIN_COOKIE, "")
    partes = bruto.split("|")
    return partes[1] if len(partes) == 4 else ""


def _admin_email(request: Request):
    """E-mail do administrador da sessão (para a trilha de ações)."""
    bruto = request.cookies.get(_ADMIN_COOKIE, "")
    partes = bruto.split("|")
    return partes[0] if len(partes) == 4 else ""


def _meta_barra(rotulo, icone, atual, meta):
    """Barra de progresso de uma meta mensal (dado real do mês)."""
    if meta and meta > 0:
        pct = min(atual / meta * 100, 100)
        batida = atual >= meta
        selo = ("<span class='selo-batida'>Meta batida ✓</span>"
                if batida else
                f"<span class='meta-falta'>faltam {meta - atual}</span>")
        detalhe = f"{atual} de {meta} · {atual / meta * 100:.0f}%"
    else:
        pct = 0
        selo = "<span class='meta-falta'>sem meta definida</span>"
        detalhe = f"{atual} neste mês · defina a meta abaixo"
    return (
        "<div class='meta'>"
        f"<div class='meta-topo'><span>{_icone(icone, 18)}"
        f"<strong>{_esc(rotulo)}</strong></span>{selo}</div>"
        "<div class='meta-trilho' role='progressbar' "
        f"aria-valuenow='{atual}' aria-valuemax='{max(meta, atual, 1)}' "
        f"aria-label='{_esc(rotulo)}: {_esc(detalhe)}'>"
        f"<div class='meta-barra{' batida' if meta and atual >= meta else ''}'"
        f" style='width:{pct:.1f}%'></div></div>"
        f"<div class='meta-det'>{_esc(detalhe)}</div></div>"
    )


def _projecao(rotulo, total_30d, unidade=""):
    """Projeção honesta: ritmo dos últimos 30 dias projetado p/ 30 dias."""
    ritmo_dia = total_30d / 30 if total_30d else 0
    estimado = round(ritmo_dia * 30)
    if total_30d:
        detalhe = (f"base: {total_30d} nos últimos 30 dias "
                   f"({ritmo_dia:.2f}/dia). Estimativa se o ritmo "
                   "se mantiver, não é promessa.")
    else:
        detalhe = ("sem registro nos últimos 30 dias: projeção só "
                   "aparece quando houver dado real.")
        estimado = "—"
    return _card(rotulo, f"{estimado}{unidade}", detalhe)


_FUSO_BRASILIA = timezone(timedelta(hours=-3))


def _fmt_quando(valor):
    """L-H/V11b: o carimbo do banco (UTC, com microssegundos no
    Postgres) exibido como o painel promete — horário de Brasília,
    sem microssegundos: "22/12/2026 22:30". Carimbo sem fuso é
    tratado como UTC (mesmo critério de fundacao_store._no_mes e de
    admin_series/P-6). Valor irreconhecível volta como veio: a tela
    nunca quebra por causa de um carimbo estranho."""
    if valor in (None, ""):
        return ""
    if isinstance(valor, datetime):
        instante = valor
    else:
        try:
            instante = datetime.fromisoformat(
                str(valor).strip().replace("Z", "+00:00"))
        except ValueError:
            return str(valor)
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante.astimezone(_FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")


def _fmt_duracao_estoque(semanas):
    """L-H/V7: duração estimada do estoque de códigos. Até ~52
    semanas, em semanas (como sempre foi); acima disso, em anos —
    "~1996 semanas" não se explica sozinho (~38 anos)."""
    if semanas is None:
        return None
    if semanas <= 52:
        return f"{semanas} semanas"
    anos = semanas / 52
    if anos >= 9.95:
        texto_anos = f"{round(anos)}"
    else:
        texto_anos = (f"{anos:.1f}".replace(".", ",")
                      .rstrip("0").rstrip(","))
    return (f"{texto_anos} ano" if texto_anos == "1"
            else f"{texto_anos} anos")



_ADMIN_ABAS_JS = """<script>
(function(){
  var main=document.querySelector('main'); if(!main) return;
  var secoes={}, atual=null;
  Array.prototype.slice.call(main.childNodes).forEach(function(no){
    if(no.nodeType===1 && no.tagName==='H2' && no.id){
      atual=document.createElement('section');
      atual.className='aba'; atual.id='aba-'+no.id;
      main.insertBefore(atual,no); secoes[no.id]=atual;
    }
    if(atual){ atual.appendChild(no); }
  });
  // Conteúdo antes do primeiro título (introdução) vai para a visão geral.
  var primeira=secoes['visao'];
  if(primeira){
    Array.prototype.slice.call(main.childNodes).forEach(function(no){
      if(no!==primeira && !(no.nodeType===1 && no.classList.contains('aba'))){
        primeira.insertBefore(no, primeira.firstChild);
      }
    });
  }
  function abrir(id){
    if(!secoes[id]) id='visao';
    Object.keys(secoes).forEach(function(k){
      secoes[k].classList.toggle('aberta', k===id);
    });
    document.querySelectorAll('nav a[data-aba]').forEach(function(a){
      var ativa=a.getAttribute('data-aba')===id;
      a.classList.toggle('ativa', ativa);
      if(ativa){
        var rot=document.querySelector('.perfil-atual');
        if(rot) rot.textContent=a.textContent.trim();
      }
    });
    if(location.hash !== '#'+id) history.replaceState(null,'','#'+id);
    window.scrollTo(0,0);
  }
  var perfil=document.querySelector('.perfil-mobile');
  var lateral=document.querySelector('.lateral');
  function fecharMenu(){
    if(lateral) lateral.classList.remove('menu-aberto');
    if(perfil) perfil.setAttribute('aria-expanded','false');
  }
  if(perfil && lateral){
    perfil.addEventListener('click',function(){
      var aberto=lateral.classList.toggle('menu-aberto');
      perfil.setAttribute('aria-expanded', aberto ? 'true' : 'false');
    });
  }
  document.querySelectorAll('nav a[data-aba]').forEach(function(a){
    a.addEventListener('click',function(ev){
      ev.preventDefault(); abrir(a.getAttribute('data-aba')); fecharMenu();
    });
  });
  var q=new URLSearchParams(location.search).get('q');
  var inicial=(location.hash||'').slice(1);
  abrir(secoes[inicial] ? inicial : (q ? 'planilhas' : 'visao'));
})();
</script>"""

def _admin_pagina(titulo, corpo, nav=False, sem_titulo=False,
                  csrf_html=""):
    menu = ""
    if nav:
        itens = [("visao", "Visão geral"), ("evolucao", "Evolução"),
                 ("metas", "Metas"),
                 ("codigos", "Códigos"),
                 ("vendas", "Vendas"), ("funil", "Funil"),
                 ("planilhas", "Planilhas"), ("leads", "Leads"),
                 ("posvenda", "Pós-venda"),
                 ("alertas", "Alertas do motor"),
                 ("erros", "Erros do sistema"),
                 ("anuncios", "Anúncios"), ("parceiros", "Parceiros"),
                 # L-A/U7: a trilha de ações ganha lugar no menu —
                 # a aba 'acessos' existia sem link que a abrisse.
                 ("acessos", "Acessos e ações"),
                 ("links", "Links")]
        menu = (
            "<aside class='lateral'>"
            "<header class='topo'><img src='/admin/logo-clara.png' "
            "alt='Raul Romão Assessoria Esportiva'>"
            # L-H/V14: o seletor de administrador era decorativo
            # (uma opção só, sem ação) — sai da tela; o nome segue
            # visível como texto até existir um segundo humano.
            "<div class='quem'><span>Administrador</span>"
            "<strong>Raul Romão</strong></div></header>"
            "<button class='perfil-mobile' type='button' "
            "aria-expanded='false' aria-controls='painel-opcoes' "
            "aria-label='Abrir opções do painel'>"
            "<span class='perfil-avatar' aria-hidden='true'>RR</span>"
            "<span class='perfil-texto'><strong>Raul Romão</strong>"
            "<span>Administrador · <span class='perfil-atual'>"
            "Visão geral</span></span></span>"
            "<span class='perfil-seta' aria-hidden='true'>⌄</span></button>"
            "<div class='opcoes' id='painel-opcoes'>"
            "<form class='busca-global' method='get' action='/admin'>"
            "<input name='q' type='search' "
            "placeholder='Buscar aluno, e-mail, venda…' "
            "aria-label='Busca global'>"
            "<button type='submit'>Buscar</button></form>"
            "<nav aria-label='Seções do painel'>" + "".join(
                f"<a class='n-{a}' href='#{a}' data-aba='{a}' "
                f"aria-label='{t}' title='{t}'>"
                f"{_icone(a)}<span>{t}</span></a>"
                for a, t in itens
            ) + (
                # L-A/S5: sair é POST com CSRF — um link GET
                # malicioso não desloga mais o administrador.
                "<form class='sair-form' method='post' "
                "action='/admin/sair'>" + csrf_html
                + "<button class='n-sair' type='submit' "
                "aria-label='Sair' title='Sair'>"
                + _icone('sair') + "<span>Sair</span></button></form>")
                + "</nav>"
            "</div></aside>"
        )
    return _HTMLResponse(
        "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(titulo)} — Painel Raul Romão</title>"
        # Bloco 4 (PV-1): Inter auto-hospedada também no painel,
        # pela mesma rota do Bloco 1 — nenhum host externo novo.
        "<link rel='stylesheet' href='/inter.css'>"
        "<style>"
        "*{box-sizing:border-box}"
        "body{font-family:Inter,system-ui,-apple-system,'Segoe UI',sans-serif;margin:0;line-height:1.5;letter-spacing:-.01em;"
        "background:#f4f6f8;color:#16202b}"
        "main{width:100%;padding:20px clamp(12px,3vw,36px) 56px}"
        "h1{font-size:clamp(22px,4vw,34px);margin:8px 0 4px}"
        "h2{font-size:20px;margin:36px 0 10px;scroll-margin-top:80px}"
        ".sub{color:#5b6b7d;margin:0 0 16px}"
        "nav{position:sticky;top:0;background:#fff;"
        "border-bottom:1px solid #dde3e8;"
        "padding:10px clamp(12px,3vw,36px);display:flex;gap:8px;"
        "flex-wrap:wrap;z-index:5}"
        "nav a{background:#eef3f7;color:#0b2a4a;text-decoration:none;"
        "font-weight:600;padding:8px 12px;border-radius:999px;font-size:14px}"
        ".cards{display:grid;grid-template-columns:"
        "repeat(auto-fit,minmax(170px,1fr));gap:12px}"
        ".card{background:#fff;border:1px solid #dde3e8;border-radius:16px;transition:transform .15s ease,box-shadow .15s ease;"
        "padding:16px;box-shadow:0 1px 4px rgba(20,40,60,.06)}"
        ".card .rot{color:#5b6b7d;font-size:13px;font-weight:600;"
        "text-transform:uppercase;letter-spacing:.04em}"
        ".card .num{font-size:34px;font-weight:800;margin:4px 0}"
        ".card .det{color:#5b6b7d;font-size:13px}"
        ".alerta{background:#fff3cd;border:1px solid #e6c65c;"
        "border-radius:14px;padding:14px 16px;margin:12px 0}"
        ".ok{background:#e7f6ec;border:1px solid #9fd3ae;"
        "border-radius:14px;padding:14px 16px;margin:12px 0}"
        # Avaliação 22/12 (P-1, rolagem horizontal em 1920px): a
        # .rolagem ganha teto e piso de largura em TODAS as telas
        # (antes max-width:100% só existia no recorte <=860px) e a
        # célula de DADO volta a quebrar linha — com nowrap global,
        # fonte escalando até 18px em >=1024px e o carimbo cru do
        # banco (data+hora+microssegundos), a tabela de Vendas media
        # ~1.815px contra ~1.517px úteis em 1920px e a última coluna
        # (Ações) só aparecia rolando a caixa. Cabeçalho segue
        # nowrap; token longo (e-mail, transação) quebra por
        # overflow-wrap em vez de empurrar a tabela.
        ".rolagem{overflow-x:auto;max-width:100%;min-width:0}"
        "table{width:100%;border-collapse:collapse;background:#fff;margin:8px 0}"
        "th,td{border-bottom:1px solid #e3e8ec;padding:9px 10px;"
        "text-align:left;font-size:14px;vertical-align:top}"
        "th{white-space:nowrap}"
        "td{white-space:normal;overflow-wrap:anywhere}"
        "th{background:#0b2a4a;color:#fff}"
        "input,button{font-size:16px;padding:10px 12px;border-radius:10px;"
        "border:1px solid #c4ced6}"
        "button{background:#0b6fa4;color:#fff;border:0;font-weight:700}"
        "pre{background:#fff;border:1px solid #dde3e8;border-radius:12px;"
        "padding:14px;overflow:auto;white-space:pre-wrap;word-break:break-word}"
        "a{color:#0b6fa4}"
        ".links{display:grid;grid-template-columns:"
        "repeat(auto-fit,minmax(210px,1fr));gap:12px}"
        ".links a{display:block;background:#fff;border:1px solid #dde3e8;"
        "border-radius:14px;padding:14px;text-decoration:none;"
        "color:#16202b;font-weight:700}"
        ".links a span{display:block;color:#5b6b7d;font-weight:400;"
        "font-size:13px;margin-top:3px}"
        ".topo{display:flex;align-items:center;gap:16px;flex-wrap:wrap;background:#fff;border-bottom:3px solid #00b0f8;padding:12px clamp(12px,3vw,36px)}.topo img{height:44px;width:auto}.topo .quem{margin-left:auto;display:flex;align-items:center;gap:10px;background:#eaf4f9;border:1px solid #dde3e8;border-radius:999px;padding:6px 8px 6px 16px;font-weight:700;color:#0b2a4a}.topo select{border:0;background:#0b6fa4;color:#fff;font-weight:700;border-radius:999px;padding:8px 12px;font-size:14px}nav a{border:1px solid #dde3e8}nav a:hover{background:#eaf4f9}.n-sair{background:#0b2a4a;color:#fff}h2{display:flex;align-items:center;gap:10px}h2::before{content:'';width:6px;height:26px;border-radius:3px;background:#00b0f8}.card{border-top:3px solid #00b0f8}.login{display:grid;grid-template-columns:minmax(340px,1fr) .95fr;gap:0;border-radius:22px;overflow:hidden;background:#06283f;border:1px solid #0b2a4a;box-shadow:0 12px 36px rgba(11,53,86,.14);min-height:min(74vh,660px)}.login-foto{position:relative;min-height:420px;background:#eaf4f9}.login-foto img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:50% 32%}.login-foto .selo{position:absolute;left:18px;bottom:18px;background:rgba(255,255,255,.94);border-radius:14px;padding:10px 16px;font-weight:800;color:#0b2a4a}.login-foto .selo span{display:block;font-weight:600;color:#5b6b7d;font-size:13px}.login-form{padding:clamp(24px,4vw,48px);display:flex;flex-direction:column;justify-content:center;background:linear-gradient(160deg,#06283f 0%,#0b3d63 55%,#0b2a4a 100%);color:#fff}.login-form .sub{color:#cfe9f7}.login-form h1{color:#fff}.login-form .logo{height:56px;width:auto;align-self:flex-start;margin-bottom:18px}.login-form h1{margin:0 0 6px}.login-form label{font-weight:700;color:#fff;display:block;margin:14px 0 6px}.login-form input{width:100%;padding:14px;background:#fff;color:#16202b;border:1px solid #9fd8f5}.campo-senha{position:relative}.campo-senha input{padding-right:92px}.campo-senha .olho{position:absolute;right:6px;top:50%;transform:translateY(-50%);width:auto;margin:0;padding:8px 10px;background:transparent;color:#0b2a4a;font-size:13px}.login-form .seguro{display:flex;gap:8px;align-items:center;color:#9fd8f5;font-size:13px;margin-top:18px}.login-form .olho:hover{background:#eaf4f9}.login-form button{width:100%;padding:15px;margin-top:16px;background:#0b6fa4;font-size:17px;border-radius:12px;cursor:pointer}.login-form button:hover{background:#095983}.aviso{background:#fde8e8;border:1px solid #f2b8b8;color:#8a1f1f;border-radius:12px;padding:12px 14px;font-weight:600}.card:hover{transform:translateY(-2px);box-shadow:0 8px 22px rgba(11,53,86,.10)}nav a:focus-visible,.login-form button:focus-visible,.login-form input:focus-visible{outline:3px solid #0b6fa4;outline-offset:2px}@media(max-width:820px){.login{grid-template-columns:1fr}.login-foto{min-height:360px;order:-1}.login-foto img{object-position:50% 22%}.topo .quem{margin-left:0}}"
        ".graficos{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin:10px 0}"
        ".grafico{background:#fff;border:1px solid #dde3e8;border-radius:16px;padding:16px;box-shadow:0 1px 4px rgba(20,40,60,.06);margin:10px 0}"
        ".grafico svg{width:100%;height:auto;display:block}"
        ".grafico-topo{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px}"
        ".grafico-topo span{color:#5b6b7d;font-size:13px}"
        ".funil-linha{display:grid;grid-template-columns:minmax(130px,190px) 1fr auto;gap:10px;align-items:center;padding:7px 0;border-bottom:1px solid #eef2f5}"
        ".funil-nome{font-weight:600}.funil-trilho{background:#e8eff5;border-radius:999px;height:16px;overflow:hidden}"
        ".funil-barra{display:block;height:100%;background:linear-gradient(90deg,#0b2a4a,#00b0f8);border-radius:999px}"
        ".funil-conv{color:#5b6b7d;font-size:13px;grid-column:2}"
        "nav a{display:inline-flex;align-items:center;gap:7px}"
        "h2 .ico{color:#0b6fa4}h3{display:flex;align-items:center;gap:8px}"
        ".metas{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin:10px 0}"
        ".meta{background:#fff;border:1px solid #dde3e8;border-top:3px solid #0b6fa4;border-radius:16px;padding:16px;box-shadow:0 1px 4px rgba(20,40,60,.06)}"
        ".meta-topo{display:flex;justify-content:space-between;align-items:center;gap:10px}"
        ".meta-topo span{display:inline-flex;align-items:center;gap:8px}.meta-topo .ico{color:#0b6fa4}"
        ".meta-trilho{background:#e8eff5;border-radius:999px;height:18px;overflow:hidden;margin:12px 0 8px}"
        ".meta-barra{height:100%;background:linear-gradient(90deg,#0b2a4a,#00b0f8);border-radius:999px;min-width:0;transition:width .4s ease}"
        ".meta-barra.batida{background:linear-gradient(90deg,#0e7c6b,#14a085)}"
        ".meta-det{color:#5b6b7d;font-size:13px}.meta-falta{color:#5b6b7d;font-size:13px;font-weight:600}"
        ".selo-batida{background:#e3f4ef;color:#0a5c4f;font-weight:800;font-size:13px;padding:4px 10px;border-radius:999px}"
        ".metas-form{display:flex;gap:12px;flex-wrap:wrap;align-items:end;background:#fff;border:1px solid #dde3e8;border-radius:16px;padding:16px;margin:10px 0}"
        ".metas-form label{font-weight:700;font-size:14px;display:block;margin-bottom:5px;color:#0b2a4a}"
        ".metas-form input{width:130px}.metas-form button{background:#0b6fa4;cursor:pointer}"
        ".metas-form button:hover{background:#095983}"
        "@media(max-width:640px){.funil-linha{grid-template-columns:1fr auto}.funil-trilho{grid-column:1/-1;order:3}.funil-conv{grid-column:1/-1}}"
        ".layout{display:grid;grid-template-columns:248px minmax(0,1fr);min-height:100vh}"
        ".lateral{background:linear-gradient(180deg,#06283f,#0b3d63);color:#fff;padding:18px 14px;display:flex;flex-direction:column;gap:14px;position:sticky;top:0;height:100vh;overflow:auto}"
        ".lateral .topo{background:transparent;border:0;padding:0;flex-direction:column;align-items:flex-start;gap:10px}"
        ".lateral .topo img{height:48px}.lateral .quem{margin:0;background:rgba(255,255,255,.10);border-color:rgba(255,255,255,.25);color:#fff}"
        ".busca-global{display:flex;gap:6px}.busca-global input{min-width:0;flex:1;padding:9px 10px;font-size:14px}"
        ".busca-global button{background:#0b6fa4;padding:9px 12px;font-size:14px;cursor:pointer}"
        ".lateral nav{position:static;background:transparent;border:0;padding:0;display:flex;flex-direction:column;gap:4px;flex-wrap:nowrap}"
        ".lateral nav a{background:transparent;color:#d8ecf7;border:0;border-radius:12px;padding:11px 12px;display:flex;align-items:center;gap:10px}"
        ".lateral nav a:hover{background:rgba(255,255,255,.12)}"
        ".lateral nav a.ativa{background:#0b6fa4;color:#fff}"
        ".lateral nav .n-sair{margin-top:auto;background:rgba(255,255,255,.10);color:#fff}"
        ".lateral nav .sair-form{margin-top:auto}"
        ".lateral nav .sair-form .n-sair{margin-top:0;width:100%;border:0;border-radius:12px;padding:11px 12px;display:flex;align-items:center;gap:10px;font:inherit;font-size:14px;font-weight:600;cursor:pointer;text-align:left}"
        ".lateral nav .sair-form .n-sair:hover{background:rgba(255,255,255,.12)}"
        ".aba{display:none}.aba.aberta{display:block}"
        ".perfil-mobile{display:none}"
        ".opcoes{display:flex;flex-direction:column;gap:14px;flex:1;min-height:0}"
        ".lateral nav{flex:1}"
        ".atencao{background:#fff8e6;border:1px solid #e6c65c;border-left:6px solid #d9a400;border-radius:16px;padding:16px;margin:12px 0}"
        ".atencao ul{margin:8px 0 0;padding-left:20px}.atencao li{margin:5px 0}"
        ".acoes a,.acoes button{display:inline-block;margin:2px 4px 2px 0;padding:7px 11px;border-radius:999px;background:#0b6fa4;color:#fff;text-decoration:none;font-weight:700;font-size:13px;border:0;cursor:pointer}"
        ".acoes form{display:inline}.acoes input{padding:7px 9px;font-size:13px;width:190px}"
        "@media(max-width:860px){html,body{overflow-x:hidden;max-width:100%}.layout{grid-template-columns:minmax(0,1fr)}.lateral{position:sticky;top:0;height:auto;z-index:9;padding:10px 12px;overflow:visible}.lateral .topo{flex-direction:row;align-items:center;justify-content:space-between}.lateral .topo img{height:34px}.lateral .quem{display:none}.perfil-mobile{display:flex;align-items:center;gap:12px;width:100%;text-align:left;background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.28);color:#fff;border-radius:16px;padding:10px 12px;cursor:pointer}.perfil-avatar{flex:0 0 42px;width:42px;height:42px;border-radius:50%;background:#0b6fa4;color:#fff;display:flex;align-items:center;justify-content:center;font-weight:800}.perfil-texto{display:flex;flex-direction:column;min-width:0;flex:1}.perfil-texto strong{font-size:16px}.perfil-texto span{font-size:13px;color:#cfe9f7;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.perfil-seta{font-size:24px;line-height:1;transition:transform .2s ease}.lateral.menu-aberto .perfil-seta{transform:rotate(180deg)}.opcoes{display:none}.lateral.menu-aberto .opcoes{display:flex}.lateral nav{flex-direction:column;overflow:visible}.lateral nav a{white-space:normal;padding:12px;width:100%}.lateral nav .n-sair{margin-top:6px}.busca-global{width:100%}main{min-width:0;max-width:100vw;padding:16px 12px 44px}.cards,.graficos,.metas,.links{grid-template-columns:minmax(0,1fr)}.grafico,.card,.meta{min-width:0}.rolagem{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}table{min-width:560px}img,svg{max-width:100%}input,button,select{max-width:100%}.metas-form input{width:100%}.acoes input{width:100%;margin-bottom:6px}}"
        # P-1: em >=1024px a célula NÃO escala mais até 18px —
        # era o multiplicador que fazia a tela maior gerar a tabela
        # mais larga. Teto de 16px e respiro menor nas células.
        "@media(min-width:1024px){body{font-size:clamp(16px,1.05vw,21px)}.layout{grid-template-columns:clamp(248px,15vw,340px) minmax(0,1fr)}main{padding:28px clamp(24px,3vw,64px) 72px}h2{font-size:clamp(20px,1.4vw,28px)}.card .num{font-size:clamp(34px,2.4vw,48px)}th,td{font-size:clamp(14px,.85vw,16px);padding:10px 12px}}"
        ".legenda{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:#5b6b7d;margin:2px 0 6px}"
        ".legenda i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}"
        # Bloco 4 (PV-1 v3): quem pede menos movimento não recebe
        # transição, animação nem elevação de cartão no painel.
        "@media (prefers-reduced-motion: reduce){"
        "*,*::before,*::after{transition:none!important;animation:none!important}"
        ".card:hover{transform:none}}"
        "</style></head><body>"
        + ("<div class='layout'>" + menu if nav else "")
        + "<main>"
        + ("" if sem_titulo else f"<h1>{html.escape(titulo)}</h1>")
        + corpo + "</main>"
        + ("</div>" + _ADMIN_ABAS_JS if nav else "")
        + "</body></html>",
        # Painel tem dado de aluno/venda: nunca em cache de
        # navegador/proxy compartilhado.
        headers={"Cache-Control": "no-store"},
    )


def _card(rotulo, numero, detalhe="", cor=""):
    return (
        f"<div class='card {cor}'>"
        f"<div class='rot'>{_esc(rotulo)}</div>"
        f"<div class='num'>{_esc(numero)}</div>"
        f"<div class='det'>{_esc(detalhe)}</div></div>"
    )


def _admin_login(erro=""):
    aviso = f"<p class='aviso'>{html.escape(erro)}</p>" if erro else ""
    if not _admin_senha():
        aviso += (
            "<p class='aviso'>Área bloqueada: a variável ADMIN_TOKEN "
            "ainda não foi criada no Render. Crie a variável com uma "
            "senha forte só sua e recarregue esta página.</p>"
        )
    corpo = (
        "<div class='login'>"
        "<div class='login-form'>"
        "<img class='logo' src='/admin/logo-clara.png' "
        "alt='Raul Romão Assessoria Esportiva'>"
        "<h1>Painel do Raul</h1>"
        "<p class='sub'>Área restrita da <strong>Raul Romão Assessoria "
        "Esportiva</strong>: vendas, códigos, funil, planilhas e auditoria "
        "num lugar só. Entre com seu e-mail e senha de administrador.</p>"
        + aviso
        + "<form method='post' action='/admin/entrar'>"
          "<label for='email'>E-mail</label>"
          "<input id='email' type='email' name='email' "
          "autocomplete='username' placeholder='seu@email.com' required>"
          "<label for='senha'>Senha</label><div class='campo-senha'>"
          "<input id='senha' type='password' name='senha' "
          "autocomplete='current-password' placeholder='Sua senha' required>"
          "<button class='olho' type='button' aria-label='Mostrar senha' "
          "onclick=\"var i=document.getElementById('senha');"
          "var v=i.type==='password';i.type=v?'text':'password';"
          "this.textContent=v?'Ocultar':'Mostrar'\">Mostrar</button></div>"
          "<button type='submit'>Entrar</button></form>"
          # Bloco 4 (PV-1 v3): microcopy honesta — a sessão NÃO
          # morre no servidor ao sair (o cookie é apagado neste
          # navegador) e expira sozinha em até 12 horas.
          "<p class='seguro'>🔒 Acesso somente para pessoas autorizadas. "
          "Sair apaga o cookie deste navegador; mesmo sem sair, a "
          "sessão expira sozinha em até 12 horas.</p>"
        "</div>"
        "<div class='login-foto'>"
        "<img src='/admin/foto-corrida.jpg' "
        "alt='Raul Romão na Maratona Internacional de Porto Alegre'>"
        "<div class='selo'>Raul Romão"
        "<span>Treinador de corrida · maratona em 2:56:12</span></div>"
        "</div></div>"
    )
    return _admin_pagina("Painel do Raul", corpo, sem_titulo=True)


def _esc(valor):
    return html.escape("" if valor is None else str(valor))


def _json_seguro(texto):
    try:
        return _json.loads(texto or "{}")
    except (ValueError, TypeError):
        return {}


def _tabela(cabecalhos, linhas, texto_vazio=None):
    th = "".join(f"<th scope='col'>{_esc(c)}</th>" for c in cabecalhos)
    trs = []
    for linha in linhas:
        tds = "".join(f"<td>{celula}</td>" for celula in linha)
        trs.append(f"<tr>{tds}</tr>")
    if not trs:
        # L-A/U6: "nada encontrado para '…'" (busca sem resultado) é
        # frase DIFERENTE de "nada registrado" (banco vazio) — quem
        # busca precisa saber que a busca rodou e não achou.
        trs.append(f"<tr><td colspan='{len(cabecalhos)}'>"
                   f"{texto_vazio or 'Nada registrado ainda.'}</td></tr>")
    return ("<div class='rolagem'><table><tr>" + th + "</tr>" + "".join(trs) + "</table></div>")


@app.get("/admin")
def admin_painel(request: Request, q: str = "", aviso: str = "",
                 erro_q: str = ""):
    if not _admin_autenticado(request):
        return _admin_login()
    from datetime import datetime, timezone, timedelta

    agora = datetime.now(timezone(timedelta(hours=-3)))
    resumo = fundacao_store.admin_resumo()
    cod = codigos_store.estatisticas_codigos()
    eventos = resumo["eventos_por_tipo"]
    eventos7 = resumo["eventos_7d_por_tipo"]

    def ev(nome):
        return eventos.get(nome, 0)

    def ev7(nome):
        return eventos7.get(nome, 0)

    # L-A/U6: busca insensível a acento dos DOIS lados. Planilhas:
    # mantém o alcance da busca SQL com o termo cru e soma o filtro
    # normalizado em Python sobre as 500 mais recentes (o SQL não
    # dobra acento de forma portátil); leads e desfechos já filtravam
    # em Python e ganham a mesma normalização.
    termo = _sem_acento((q or "").strip())

    def _bate(*valores):
        return not termo or any(termo in _sem_acento(v)
                                for v in valores)

    if termo:
        _por_id = {}
        for pl in fundacao_store.admin_planos(q, 100):
            _por_id[pl["id"]] = pl
        for pl in fundacao_store.admin_planos("", 500):
            _ficha_pl = _json_seguro(pl.get("ficha_json"))
            if _bate(pl.get("nome"), _ficha_pl.get("nome"),
                     _ficha_pl.get("email"), pl.get("funil_id")):
                _por_id.setdefault(pl["id"], pl)
        planos = [_por_id[i]
                  for i in sorted(_por_id, reverse=True)][:100]
    else:
        planos = fundacao_store.admin_planos("", 100)
    linhas_planos = []
    for pl in planos:
        ficha = _json_seguro(pl.get("ficha_json"))
        plano = _json_seguro(pl.get("plano_json"))
        semanas = plano.get("semanas_totais") or len(plano.get("semanas") or [])
        linhas_planos.append([
            _esc(_fmt_quando(pl.get("criado_em"))),
            f"<a href='/admin/plano/{int(pl['id'])}'>"
            f"{_esc(pl.get('nome') or ficha.get('nome') or 'sem nome')}</a>",
            _esc(ficha.get("email") or ""),
            _esc(ficha.get("distancia")),
            _esc(ficha.get("experiencia")),
            _esc(semanas),
            _esc(pl.get("versao_motor")),
            "<span class='acoes'>"
            f"<a href='/admin/plano/{int(pl['id'])}'>Detalhe</a>"
            f"<a href='/admin/plano/{int(pl['id'])}/pdf'>Baixar PDF</a>"
            "</span>",
        ])
    leads_filtrados = [l for l in fundacao_store.admin_leads(200)
                       if _bate(l.get("nome"), l.get("email"),
                                l.get("whatsapp"))]
    leads = leads_filtrados[:50]
    linhas_leads = [[
        _esc(_fmt_quando(l.get("criado_em"))), _esc(l.get("nome")),
        _esc(l.get("email")),
        _esc(l.get("whatsapp")), _esc(l.get("origem")),
        # L-I (Higiene de dados): exclusão de lead de TESTE, um por
        # vez, com confirmação explícita na própria linha e trilha
        # de ações (rota /admin/higiene/lead). Sem exclusão em massa.
        "<form method='post' action='/admin/higiene/lead'>"
        + _admin_campo_csrf(request)
        + f"<input type='hidden' name='lead_id' value='{int(l['id'])}'>"
        + "<label><input type='checkbox' name='confirmo' value='sim'>"
          " é teste</label> "
        + "<button type='submit'>Excluir</button></form>",
    ] for l in leads]
    eventos_lista = fundacao_store.admin_eventos(50)
    linhas_eventos = [[
        _esc(_fmt_quando(e.get("criado_em"))), _esc(e.get("evento")),
        _esc(e.get("origem")), _esc(e.get("funil_id")),
    ] for e in eventos_lista]
    desfechos_filtrados = [
        d for d in fundacao_store.admin_desfechos(200)
        if _bate(d.get("nome"), d.get("email"),
                 d.get("transacao"), d.get("evento"))]
    desfechos = desfechos_filtrados[:50]
    def _rotulo_produto(d):
        nome = (d.get("produto") or "").lower()
        if "personalized running plan" in nome:
            return "EN · US$ 39 · 9306927"
        if "planilha" in nome:
            return "BR · R$ 97 · 9177196"
        return _esc(d.get("produto") or "sem produto")
    def _fmt_dinheiro(valor, moeda):
        if valor is None:
            return "—"
        simbolo = {"BRL": "R$", "USD": "US$"}.get(
            (moeda or "").upper(), (moeda or "").upper())
        return (f"{simbolo} {float(valor):,.2f}"
                .replace(",", "v").replace(".", ",").replace("v", "."))
    linhas_desfechos = [[
        _esc(_fmt_quando(d.get("criado_em"))), _rotulo_produto(d),
        _esc(d.get("evento")), _esc(d.get("status")), _esc(d.get("nome")),
        _esc(d.get("email")), _esc(d.get("transacao")),
        # Bloco 4 (A-OP1): valor e afiliado gravados do webhook;
        # "—" no histórico anterior, que não tem valor no banco.
        _esc(_fmt_dinheiro(d.get("valor"), d.get("moeda"))),
        _esc(d.get("afiliado") or "—"),
    ] for d in desfechos]

    # L-A/U6: a faixa da busca diz QUANTOS resultados houve em cada
    # área — e aparece também na aba Planilhas, que é a que abre
    # quando há busca (antes a faixa morava só na Visão geral e quem
    # buscava não via retorno nenhum).
    if termo:
        faixa_busca = (
            f"<div class='ok'><strong>Busca por “{_esc(q)}”:</strong> "
            f"{len(planos)} planilha(s), {len(leads_filtrados)} "
            f"lead(s) e {len(desfechos_filtrados)} venda(s)/"
            "desfecho(s) — planilhas, leads e vendas filtrados por "
            "esse termo. <a href='/admin'>Limpar busca</a></div>")
        texto_vazio_busca = f"Nada encontrado para “{_esc(q)}”."
    else:
        faixa_busca = ""
        texto_vazio_busca = None

    # L-A/U4: o feedback das ações do painel (PRG) chega pelo
    # ?aviso= e aparece como faixa no topo da seção de destino — o
    # padrão que o reenvio de PDF já usava no detalhe da planilha.
    _avisos_secao = {
        "metas": "Metas salvas — as barras e projeções desta seção "
                 "já refletem os novos valores.",
        "codigos": "Lote de códigos gerado — a contagem do estoque "
                   "desta seção já inclui os novos códigos.",
        "anuncios": "Números de anúncios atualizados.",
        "reenvio": "Reenvio do código solicitado — o envio roda em "
                   "segundo plano; a venda sai das pendências "
                   "quando a entrega confirmar.",
        "higiene": "Higiene feita — o registro de teste saiu das "
                   "listas e a exclusão ficou registrada na trilha "
                   "de ações (quem, quando e o quê).",
    }

    def _faixa_aviso(codigo):
        if (aviso or "").strip() != codigo:
            return ""
        return ("<div class='ok'><strong>✓</strong> "
                f"{_esc(_avisos_secao[codigo])}</div>")

    if cod["alerta"]:
        aviso_codigos = (
            "<div class='alerta'><strong>Atenção aos códigos:</strong> "
            f"restam {cod['disponiveis']} válidos"
            + (f", ritmo de {cod['ritmo_semana']}/semana"
               f" (cerca de "
               f"{_fmt_duracao_estoque(cod['semanas_restantes'])})"
               if cod["semanas_restantes"] is not None else "")
            + ". Hora de gerar novos códigos antes de acabar.</div>"
        )
    else:
        aviso_codigos = (
            "<div class='ok'><strong>Códigos saudáveis:</strong> "
            f"{cod['disponiveis']} válidos restantes"
            + (f", ritmo de {cod['ritmo_semana']}/semana"
               f" (cerca de "
               f"{_fmt_duracao_estoque(cod['semanas_restantes'])})"
               if cod["semanas_restantes"] is not None
               else ", sem consumo nos últimos 30 dias")
            + ".</div>"
        )

    links = [
        ("Página de vendas", "https://raulromao.com.br/venda",
         "O que o corredor vê primeiro"),
        ("Quiz", "https://raulromao.com.br/quiz",
         "Quiz completo com amostra"),
        ("Checkout Hotmart BR", "https://pay.hotmart.com/K108837364X?checkoutMode=10",
         "Planilha brasileira · R$ 97 · 9177196"),
        ("Página Hotmart BR", "https://go.hotmart.com/K108837364X",
         "Produto brasileiro no marketplace"),
        ("Página de vendas EN", "https://raulromao.com.br/en",
         "Personalized Running Plan · US$ 39"),
        ("Quiz EN", "https://raulromao.com.br/en/quiz",
         "Free Week 1 sample em milhas"),
        ("Checkout Hotmart EN",
         "https://pay.hotmart.com/D109028906H?off=v4tn6czs&checkoutMode=10",
         "US$ 39 + impostos · garantia 15 dias visível"),
        ("Página Hotmart EN", "https://go.hotmart.com/D109028906H",
         "Produto americano 9306927"),
        ("Afiliados EN (recrutamento)",
         "https://affiliate.hotmart.com/affiliate-recruiting/view/2283P109028927",
         "30% a partir de 20/12/2026 (40% até lá), aprovação manual — não divulgar sem palavra"),
        ("Hotmart (painel)", "https://app.hotmart.com/",
         "Vendas, afiliados e produto"),
        ("Gerenciador de Anúncios",
         "https://business.facebook.com/adsmanager/manage/campaigns"
         "?act=102735150059880",
         "Campanha Quiz (Lead)"),
        ("Instagram", "https://www.instagram.com/raulromao.personal/",
         "@raulromao.personal"),
        ("Site (início)", "https://raulromao.com.br/gerar",
         "Gerador da planilha"),
    ]
    links_html = "<div class='links'>" + "".join(
        f"<a href='{url}' target='_blank' rel='noopener'>{_esc(t)}"
        f"<span>{_esc(d)}</span></a>" for t, url, d in links
    ) + "</div>"
    # I-5 (Lote Correções Potencialização): o uso das pontes legadas
    # (D-B4-1) aparece aqui, na seção de Links — quantas conferências
    # de token usaram a chave própria × a legada, total e 30 dias.
    # É a leitura que sustenta (ou derruba) a remoção em 21/03/2027.
    try:
        _pontes = fundacao_store.resumo_uso_pontes()
    except Exception:
        _pontes = {}
    def _uso_ponte(superficie, tipo):
        item = _pontes.get((superficie, tipo), {})
        return (item.get("total", 0), item.get("ultimos_30d", 0))
    _rd_p, _rd_p30 = _uso_ponte("redownload", "propria")
    _rd_l, _rd_l30 = _uso_ponte("redownload", "legada")
    # F3: origens legadas do re-download separadas (admin x gmail),
    # para aposentar uma sem tocar na outra; o agregado 'legada'
    # acima segue exibido por compatibilidade da serie historica.
    _rd_la, _rd_la30 = _uso_ponte("redownload", "legada_admin")
    _rd_lg, _rd_lg30 = _uso_ponte("redownload", "legada_gmail")
    _as_l, _as_l30 = _uso_ponte("admin_sessao", "legada")
    _eb_p, _eb_p30 = _uso_ponte("ebook", "propria")
    _eb_l, _eb_l30 = _uso_ponte("ebook", "legada")
    links_html += (
        "<p class='sub'>Pontes legadas (D-B4-1, remoção prevista "
        "para 21/03/2027): re-download — chave própria "
        f"{_rd_p} uso(s) ({_rd_p30} em 30 dias) · chave legada "
        f"{_rd_l} uso(s) ({_rd_l30} em 30 dias), sendo legada "
        f"ADMIN_TOKEN {_rd_la} uso(s) ({_rd_la30} em 30 dias) e "
        f"legada Gmail {_rd_lg} uso(s) ({_rd_lg30} em 30 dias); "
        f"e-book — chave própria {_eb_p} uso(s) ({_eb_p30} em 30 "
        f"dias) · chave legada {_eb_l} uso(s) ({_eb_l30} em 30 "
        f"dias); sessão do painel — chave legada {_as_l} uso(s) "
        f"({_as_l30} em 30 dias). Uso legado "
        "zerado por 30 dias seguidos é o sinal de que a remoção é "
        "segura.</p>")

    serie = fundacao_store.admin_series(30)
    graficos = (
        "<h2 id='evolucao'>" + _icone("grafico", 22)
        + "Evolução (últimos 30 dias)</h2>"
        "<p class='sub'>Dados reais do banco, dia a dia. "
        "Passe o mouse ou toque numa barra para ver o número do dia.</p>"
        "<div class='graficos'>"
        + _grafico_barras("Vendas BR aprovadas por dia", serie,
                          "vendas_pt", "#0b6fa4")
        + _grafico_barras("Vendas EN aprovadas por dia", serie,
                          "vendas_en", "#00b0f8")
        + _grafico_barras("Leads do quiz por dia", serie, "leads",
                          "#095983")
        + _grafico_barras("Planilhas geradas por dia", serie, "planos",
                          "#0b2a4a")
        + _grafico_barras("Eventos do funil por dia", serie, "eventos",
                          "#5b6b7d")
        + "</div>"
    )
    metas = fundacao_store.admin_metas()
    mes = fundacao_store.admin_mes_atual()
    tot30 = {chave: sum(int(d.get(chave) or 0) for d in serie)
             for chave in ("vendas", "leads", "planos", "eventos")}
    dias_restantes = max(mes["dias_no_mes"] - mes["dia"], 0)
    if cod["semanas_restantes"] is not None:
        proj_codigos = _card(
            "Códigos: duração estimada",
            f"~{_fmt_duracao_estoque(cod['semanas_restantes'])}",
            f"base: {cod['disponiveis']} válidos e ritmo de "
            f"{cod['ritmo_semana']}/semana nos últimos 30 dias. "
            "Estimativa, não é promessa.")
    else:
        proj_codigos = _card(
            "Códigos: duração estimada", "—",
            f"{cod['disponiveis']} válidos e sem consumo nos últimos "
            "30 dias: sem ritmo para projetar.")
    secao_metas = (
        "<h2 id='metas'>" + _icone("metas", 22)
        + f"Metas e projeções ({mes['mes']})</h2>"
        "<p class='sub'>Progresso com dado real do mês corrente "
        f"(dia {mes['dia']} de {mes['dias_no_mes']}, faltam "
        f"{dias_restantes} dias). Projeção é estimativa pelo ritmo "
        "recente, sempre rotulada com a base: nunca número inventado "
        "como fato.</p>"
        "<div class='metas'>"
        + _meta_barra("Vendas BR no mês", "vendas-br",
                      mes["vendas_pt"], metas["vendas_br_mes"])
        + _meta_barra("Vendas EN no mês", "vendas-en",
                      mes["vendas_en"], metas["vendas_en_mes"])
        + _meta_barra("Leads no mês", "leads",
                      mes["leads"], metas["leads_mes"])
        + _meta_barra("Planilhas no mês", "planilhas",
                      mes["planos"], metas["planilhas_mes"])
        + "</div>"
        "<form class='metas-form' method='post' action='/admin/metas'>"
        + _admin_campo_csrf(request)
        + "<div><label for='meta-vendas-br'>Meta vendas BR/mês</label>"
        f"<input id='meta-vendas-br' type='number' name='vendas_br_mes' "
        f"min='0' max='100000' value='{metas['vendas_br_mes']}'></div>"
        + "<div><label for='meta-vendas-en'>Meta vendas EN/mês</label>"
        f"<input id='meta-vendas-en' type='number' name='vendas_en_mes' "
        f"min='0' max='100000' value='{metas['vendas_en_mes']}'></div>"
        "<div><label for='meta-leads'>Meta de leads/mês</label>"
        f"<input id='meta-leads' type='number' name='leads_mes' min='0' "
        f"max='100000' value='{metas['leads_mes']}'></div>"
        "<div><label for='meta-planilhas'>Meta de planilhas/mês</label>"
        f"<input id='meta-planilhas' type='number' name='planilhas_mes' "
        f"min='0' max='100000' value='{metas['planilhas_mes']}'></div>"
        "<button type='submit'>Salvar metas</button>"
        "<span class='sub'>0 = sem meta. Só o administrador altera.</span>"
        "</form>"
        "<h3>" + _icone("evolucao", 19)
        + "Projeções para os próximos 30 dias (estimativa)</h3>"
        "<div class='cards'>"
        # L-H/P-7: tot30["vendas"] soma BR + EN (contagem) — o
        # cartão é o único que mistura os dois mundos; o rótulo diz.
        + _projecao("Vendas projetadas (BR + EN, em unidades)",
                    tot30["vendas"])
        + _projecao("Leads projetados", tot30["leads"])
        + _projecao("Planilhas projetadas", tot30["planos"])
        + proj_codigos
        + "</div>"
    )
    # L-C/V1: o funil exibido conta FUNIS DISTINTOS por etapa; os
    # eventos brutos seguem visíveis nos detalhes, rotulados.
    funis = resumo.get("funis_por_tipo") or {}
    funis_pt = resumo.get("funis_pt") or {}
    funis_en = resumo.get("funis_en") or {}

    def fv(nome):
        return funis.get(nome, 0)

    funil_visual = _grafico_funil([
        ("Quiz iniciado", fv("quiz_iniciado"), ev("quiz_iniciado")),
        ("Quiz concluído", fv("quiz_concluido"), ev("quiz_concluido")),
        ("Amostra gerada", fv("amostra_gerada"), ev("amostra_gerada")),
        ("Contato deixado", fv("lead_capturado"), ev("lead_capturado")),
        ("Clique no checkout", fv("checkout_clicado"),
         ev("checkout_clicado")),
        ("Planilha gerada", fv("planilha_gerada"),
         ev("planilha_gerada")),
    ])

    atencoes = []
    if cod["alerta"]:
        atencoes.append(
            f"Códigos acabando: restam {cod['disponiveis']} válidos. "
            "<a href='#codigos'>Ver códigos</a>")
    if cod["emails_pendentes"]:
        atencoes.append(
            f"{cod['emails_pendentes']} e-mail(s) de código pendente(s) "
            "de envio. <a href='#vendas'>Ver vendas</a>")
    if cod["reservados"]:
        atencoes.append(
            f"{cod['reservados']} código(s) reservado(s): vendido, "
            "planilha ainda não gerada.")
    if resumo["reembolsos"]:
        atencoes.append(
            f"{resumo['reembolsos']} reembolso(s) registrado(s). "
            "<a href='#vendas'>Conferir</a>")
    # Bloco 4 (G-1): violação de invariante do motor aparece aqui,
    # não só no log do servidor.
    try:
        viol_30d = fundacao_store.contar_violacoes_invariantes(30)
    except Exception:
        viol_30d = 0
    if viol_30d:
        atencoes.append(
            f"{viol_30d} ocorrência(s) de violação de invariante do "
            "motor nos últimos 30 dias. "
            "<a href='#alertas'>Ver alertas do motor</a>")
    if atencoes:
        atencao_html = (
            "<div class='atencao'><strong>⚠ Precisa de atenção</strong>"
            "<ul>" + "".join(f"<li>{a}</li>" for a in atencoes)
            + "</ul></div>")
    else:
        atencao_html = (
            "<div class='ok'><strong>✓ Precisa de atenção:</strong> "
            "nada pendente agora. Códigos, e-mails e reembolsos "
            "sob controle.</div>")

    # C2: pendência de e-mail destacada, com reenvio manual imediato.
    try:
        pendentes = listar_envios_pendentes()
        falha_pendentes = False
    except Exception:
        pendentes = []
        falha_pendentes = True
    if pendentes:
        linhas_pend = []
        for v in pendentes:
            # Bloco 4 (A-SEG2 v3): quando foi o último reenvio
            # manual desta venda, pela trilha de ações do painel.
            try:
                ultimo = fundacao_store.ultimo_reenvio_codigo(
                    str(v.get("transacao") or ""))
            except Exception:
                ultimo = None
            linhas_pend.append([
                _esc(_fmt_quando(v.get("criado_em"))),
                _esc(v.get("nome")),
                _esc(v.get("email")), _esc(v.get("transacao")),
                _esc(v.get("email_tentativas") or 0),
                # Micro-lote L-H (23/12/2026): "Próxima tentativa"
                # em Brasília via _fmt_quando; vazio segue "agora"
                # e valor estranho volta como veio (helper seguro).
                _esc(_fmt_quando(v.get("email_proxima_tentativa"))
                     or "agora"),
                _esc(ultimo if ultimo else "nunca"),
                "<form method='post' action='/admin/venda/"
                + _urlquote(str(v.get("transacao") or ""), safe="")
                + "/reenviar'>" + _admin_campo_csrf(request)
                + "<button type='submit'>Reenviar agora</button></form>",
            ])
        secao_pendentes = (
            "<div class='alerta' role='alert'><strong>⚠ VENDA PENDENTE "
            "DE ENTREGA:</strong> comprador pagou e o e-mail do código "
            "ainda não saiu. O reenvio automático tenta de novo com "
            "espera crescente; aqui dá para forçar agora.</div>"
            + _tabela(["Quando", "Nome", "E-mail", "Transação",
                       "Tentativas", "Próxima tentativa",
                       "Último reenvio", "Ação"],
                      linhas_pend))
    else:
        # L-A/U5: consulta que falhou não finge "sem pendências".
        secao_pendentes = (_marcador_secao_falha()
                           if falha_pendentes else "")
    # A9: últimos acessos ao painel.
    try:
        acessos = fundacao_store.admin_acessos(10)
        falha_acessos = False
    except Exception:
        acessos = []
        falha_acessos = True
    linhas_acessos = [[
        _esc(_fmt_quando(a.get("criado_em"))), _esc(a.get("email")),
        "entrou" if a.get("sucesso") else "falhou", _esc(a.get("ip")),
    ] for a in acessos]
    secao_acessos = (
        "<h2 id='acessos'>" + _icone("acessos", 22)
        + "Acessos ao painel</h2>"
        "<p class='sub'>Últimas tentativas de login (sucesso e falha). "
        "5 falhas seguidas bloqueiam o login por 15 minutos, dobrando "
        "a cada novo bloqueio.</p>"
        + _tabela(["Quando", "E-mail", "Resultado", "IP"], linhas_acessos)
        + (_marcador_secao_falha() if falha_acessos else ""))
    # Bloco 4 (A-SEG2): trilha das ações que alteram estado.
    try:
        acoes = fundacao_store.admin_acoes(15)
        falha_acoes = False
    except Exception:
        acoes = []
        falha_acoes = True
    linhas_acoes = [[
        _esc(_fmt_quando(a.get("criado_em"))), _esc(a.get("email")),
        _esc(a.get("acao")), _esc(a.get("alvo")),
        _esc(a.get("detalhe")),
    ] for a in acoes]
    secao_acoes = (
        "<h3>Ações recentes do painel</h3>"
        "<p class='sub'>Quem fez o quê no painel: metas salvas, "
        "reenvios, lotes de códigos gerados e anúncios atualizados "
        "ficam registrados aqui.</p>"
        + _tabela(["Quando", "Quem", "Ação", "Alvo", "Detalhe"],
                  linhas_acoes)
        + (_marcador_secao_falha() if falha_acoes else ""))
    # Bloco 4 (PV-1): a tela que faltava — estatísticas da cadeia
    # de pós-venda do Bloco 3 (a medição existia; a tela, não).
    try:
        pv = codigos_store.estatisticas_pos_venda()
        falha_pv = False
    except Exception:
        pv = {"enviados": {}, "cliques": {}, "opt_outs": 0}
        falha_pv = True
    pv_enviados = pv.get("enviados") or {}
    pv_cliques = pv.get("cliques") or {}
    _pv_rotulos = {
        "ativacao": "Ativação (D+2 a D+7)",
        "setup": "Setup (D+7 a D+21)",
        "semana_prova": "Semana da prova (D−7 a D−5)",
        "pos_prova": "Pós-prova (D+1 a D+3)",
        "ponte": "Ponte (D+7 a D+10)",
    }
    linhas_pv_env = [[
        _esc(_pv_rotulos.get(c, c)), _esc(n),
    ] for c, n in sorted(pv_enviados.items())]
    linhas_pv_cliques = []
    for chave, n in sorted(pv_cliques.items()):
        contato, _, destino = str(chave).partition(":")
        linhas_pv_cliques.append([
            _esc(_pv_rotulos.get(contato, contato)),
            _esc(destino), _esc(n)])
    secao_posvenda = (
        "<h2 id='posvenda'>" + _icone("posvenda", 22)
        + "Pós-venda (cadeia de relacionamento)</h2>"
        "<p class='sub'>Contatos enviados e cliques medidos pelo "
        "redirecionador próprio (sem pixel de abertura). A cadeia "
        "está <strong>"
        + ("ATIVA" if POS_VENDA_ATIVO else "DESLIGADA")
        + "</strong> neste processo desde o deploy; foi ligada em "
        "21/12/2026. Os números crescem conforme os contatos são "
        "enviados e clicados — medição que roda desde "
        "21/12/2026.</p>"
        "<div class='cards'>"
        + _card("Contatos enviados", sum(pv_enviados.values()),
                "soma dos 5 contatos da cadeia")
        + _card("Cliques medidos", sum(pv_cliques.values()),
                "pelos links /pv/ dos e-mails")
        + _card("Opt-outs", pv.get("opt_outs", 0),
                "quem pediu para não receber mais")
        + "</div>"
        "<h3>Enviados por contato</h3>"
        + _tabela(["Contato", "Enviados"], linhas_pv_env)
        + "<h3>Cliques por contato × destino</h3>"
        + _tabela(["Contato", "Destino", "Cliques"], linhas_pv_cliques)
        + (_marcador_secao_falha() if falha_pv else ""))
    # Bloco 4 (G-1): violações de invariante do motor, visíveis.
    try:
        violacoes_lista = fundacao_store.admin_violacoes_invariantes(20)
        falha_viol = False
    except Exception:
        violacoes_lista = []
        falha_viol = True
    linhas_viol = []
    for v in violacoes_lista:
        try:
            textos = _json.loads(v.get("violacoes_json") or "[]")
        except (ValueError, TypeError):
            textos = []
        linhas_viol.append([
            _esc(_fmt_quando(v.get("criado_em"))),
            _esc(v.get("distancia")),
            _esc(v.get("quantidade")),
            _esc(" · ".join(str(t) for t in textos)[:400]),
        ])
    secao_alertas = (
        "<h2 id='alertas'>" + _icone("alertas", 22)
        + "Alertas do motor</h2>"
        "<p class='sub'>Violações de invariante detectadas na "
        "geração, gravadas desde 21/12/2026 (antes eram só um print "
        "no log do servidor, que ninguém lê). A geração NÃO é "
        "bloqueada: falso positivo não pode travar quem pagou — "
        "mas a violação nunca mais passa em silêncio.</p>"
        + _tabela(["Quando", "Distância", "Violações", "Detalhe"],
                  linhas_viol)
        + (_marcador_secao_falha() if falha_viol else ""))
    # B-5 (30/12/2026): erros do sistema — a fonte primária da
    # evidência de erro. É a página que o alerta de e-mail indica:
    # cada erro 500, cada falha engolida pela fundação e cada erro
    # de geração viram registro com traceback completo, buscável
    # pelo ID da requisição que o alerta carrega.
    try:
        erros_lista = fundacao_store.admin_erros_sistema(30, erro_q)
        erros_24h = fundacao_store.contar_erros_sistema(1)
        erros_7d = fundacao_store.contar_erros_sistema(7)
        falha_erros = False
    except Exception:
        erros_lista = []
        erros_24h = erros_7d = 0
        falha_erros = True
    linhas_erros = []
    for e in erros_lista:
        _tb_erro = (e.get("traceback") or "").strip()
        _msg_erro = (e.get("mensagem") or "")[:300]
        if _tb_erro:
            _detalhe_erro = (
                "<details><summary>" + _esc(_msg_erro)
                + "</summary><pre>" + _esc(_tb_erro)
                + "</pre></details>")
        else:
            _detalhe_erro = _esc(_msg_erro)
        linhas_erros.append([
            _esc(_fmt_quando(e.get("criado_em"))),
            _esc(e.get("req_id") or ""),
            _esc(((e.get("metodo") or "") + " "
                  + (e.get("rota") or "")).strip()),
            _esc(e.get("tipo") or ""),
            _esc(e.get("origem") or ""),
            _detalhe_erro,
        ])
    secao_erros = (
        "<h2 id='erros'>" + _icone("erros", 22)
        + "Erros do sistema</h2>"
        "<p class='sub'>Cada erro interno vira registro aqui, "
        "com o traceback completo — é a página que o alerta de "
        "e-mail indica (busque pelo ID da requisição que ele "
        "carrega). Últimas 24 h: " + str(erros_24h)
        + " · últimos 7 dias: " + str(erros_7d)
        + ". Retenção de 30 dias.</p>"
        "<form method='get' action='/admin#erros' class='busca'>"
        "<input type='search' name='erro_q' value='"
        + _esc(erro_q)
        + "' placeholder='ID da requisição, rota ou tipo de erro'"
        " aria-label='Buscar erro'>"
        " <button type='submit'>Buscar erro</button></form>"
        + _tabela(["Quando", "ID", "Rota", "Tipo", "Origem",
                   "Detalhe"], linhas_erros)
        + (_marcador_secao_falha() if falha_erros else ""))
    # Bloco 4 (A-OP3): Anúncios lê de fonte atualizável e datada.
    try:
        anuncios = fundacao_store.admin_anuncios()
        falha_anuncios = False
    except Exception:
        anuncios = dict(fundacao_store._ANUNCIOS_MIGRACAO,
                        atualizado_em=None)
        falha_anuncios = True
    _anun_quando = (
        # Micro-lote L-H (23/12/2026): carimbo de Anúncios em
        # Brasília via _fmt_quando, como o resto do painel.
        f"Registro do painel atualizado em "
        f"{_esc(_fmt_quando(anuncios.get('atualizado_em')))}."
        if anuncios.get("atualizado_em") else
        "Estes são os últimos números conhecidos, migrados do "
        "registro manual — atualize no formulário abaixo depois de "
        "conferir o Gerenciador.")
    secao_anuncios = (
        "<h2 id='anuncios'>" + _icone("anuncios", 22)
        + "Anúncios Meta</h2>"
        "<p class='sub'>Sem integração ao vivo: os números abaixo "
        "são os últimos registrados neste painel, sempre com a data "
        "da referência. O dado de agora está no Gerenciador de "
        "Anúncios (link na seção Links). " + _anun_quando + "</p>"
        "<div class='cards'>"
        + _card(f"Gasto ({anuncios.get('referencia', '')})",
                anuncios.get("gasto", ""),
                anuncios.get("nota", ""))
        + _card(f"Cliques ({anuncios.get('referencia', '')})",
                anuncios.get("cliques", ""), "")
        + _card("Leads do anúncio", anuncios.get("leads", ""),
                f"referência: {anuncios.get('referencia', '')}")
        + "</div>"
        "<form class='metas-form' method='post' action='/admin/anuncios'>"
        + _admin_campo_csrf(request)
        + "<div><label for='anun-gasto'>Gasto (texto)</label>"
        f"<input id='anun-gasto' name='gasto' "
        f"value='{_esc(anuncios.get('gasto', ''))}'></div>"
        "<div><label for='anun-cliques'>Cliques</label>"
        f"<input id='anun-cliques' name='cliques' "
        f"value='{_esc(anuncios.get('cliques', ''))}'></div>"
        "<div><label for='anun-leads'>Leads</label>"
        f"<input id='anun-leads' name='leads' "
        f"value='{_esc(anuncios.get('leads', ''))}'></div>"
        "<div><label for='anun-ref'>Referência (até quando)</label>"
        f"<input id='anun-ref' name='referencia' "
        f"value='{_esc(anuncios.get('referencia', ''))}'></div>"
        "<div><label for='anun-nota'>Nota</label>"
        f"<input id='anun-nota' name='nota' "
        f"value='{_esc(anuncios.get('nota', ''))}'></div>"
        "<button type='submit'>Atualizar anúncios</button>"
        "</form>"
        # L-A/U5: se a leitura falhou, os números acima são a
        # migração conhecida — a seção diz isso em vez de fingir.
        + (_marcador_secao_falha() if falha_anuncios else ""))
    # Bloco 4 (A-OP1): vendas por afiliado, gravadas do webhook.
    try:
        por_afiliado = fundacao_store.admin_vendas_por_afiliado()
        falha_afiliados = False
    except Exception:
        por_afiliado = []
        falha_afiliados = True
    linhas_afiliados = [[
        _esc(a.get("afiliado")), _esc(a.get("vendas")),
        _esc(_fmt_dinheiro(a.get("valor"), a.get("moeda"))),
        _esc(_fmt_dinheiro(a.get("comissao"), a.get("moeda"))),
    ] for a in por_afiliado]
    secao_parceiros = (
        "<h2 id='parceiros'>" + _icone("parceiros", 22)
        + "Parceiros e afiliados</h2>"
        "<p class='sub'>BR: Corridas da Bahia respondeu em 11/12/2026; "
        "afiliados Hotmart: comissão de 30% decidida em 17/12/2026, "
        "em vigor a partir de 20/12/2026 (40% até lá) nos dois "
        "produtos. EN (9306927): afiliados com "
        "aprovação manual e link de recrutamento pronto, ainda sem "
        "divulgação. Desde 21/12/2026, venda por parceiro grava "
        "afiliado e comissão no banco (tabela abaixo); vendas "
        "anteriores a essa data não têm o dado aqui — ficam na "
        "Hotmart.</p>"
        "<h3>Vendas por afiliado (gravadas)</h3>"
        # L-H/V2b: o corte da tabela se explica — sem a frase, o
        # cartão de dinheiro (todas as vendas) e esta tabela (só
        # com afiliado) pareciam se contradizer.
        "<p class='sub'>Só vendas com afiliado atribuído entram "
        "nesta tabela; a venda direta aparece nos cartões e na "
        "seção de vendas, não aqui.</p>"
        + _tabela(["Afiliado", "Vendas", "Valor", "Comissão"],
                  linhas_afiliados)
        + (_marcador_secao_falha() if falha_afiliados else ""))

    # Bloco 4 (PV-1 + A-OP1): abertura em 10 segundos — comando,
    # dinheiro, tendência. Cartões financeiros com o valor GRAVADO
    # dos webhooks (mês atual × anterior, por moeda, nunca somados).
    try:
        fin = fundacao_store.admin_financeiro()
        falha_fin = False
    except Exception:
        fin = {}
        falha_fin = True
    def _cartao_fin(moeda, rotulo):
        d = fin.get(moeda) or {}
        return _card(
            rotulo,
            _fmt_dinheiro(d.get("atual", 0.0), moeda),
            f"{d.get('vendas_atual', 0)} venda(s) no mês · "
            f"mês anterior: "
            f"{_fmt_dinheiro(d.get('anterior', 0.0), moeda)} "
            f"({d.get('vendas_anterior', 0)} venda(s)) · "
            f"comissão de afiliados no mês: "
            f"{_fmt_dinheiro(d.get('comissao_atual', 0.0), moeda)}")
    secao_comando = (
        "<h2 id='visao'>" + _icone("visao", 22)
        + "Centro de comando</h2>"
        + atencao_html
        + secao_pendentes
        + faixa_busca
        + "<h3>Dinheiro do mês (gravado dos webhooks)</h3>"
        "<div class='cards'>"
        + _cartao_fin("BRL", "Receita BR no mês")
        + _cartao_fin("USD", "Receita EN no mês")
        + "</div>"
        "<p class='sub'>Valores gravados do webhook desde "
        "21/12/2026; vendas anteriores não têm valor no banco (ficam "
        "no extrato da Hotmart). R$ e US$ nunca são somados.</p>"
        + (_marcador_secao_falha() if falha_fin else "")
        + _grafico_duas_series(
            "Vendas × leads por dia (últimos 30 dias)", serie,
            "vendas", "Vendas aprovadas", "#0b6fa4",
            "leads", "Leads do quiz", "#095983")
    )

    corpo = (
        "<p class='sub'>Tudo do negócio num lugar só. Números lidos do "
        f"banco em {agora.strftime('%d/%m/%Y às %H:%M')} (horário de "
        "Brasília). As ações do painel (metas, reenvios, códigos e "
        "anúncios) ficam registradas na trilha de ações. "
        "Recarregue a página para atualizar.</p>"
        + secao_comando
        + "<h3>Visão geral</h3><div class='cards'>"
        + _card("Vendas BR · R$ 97", resumo["compras_pt"],
                f"{cod['vendas_7d_pt']} nos últimos 7 dias · 9177196",
                "c-amarelo")
        + _card("Vendas EN · US$ 39", resumo["compras_en"],
                f"{cod['vendas_7d_en']} nos últimos 7 dias · 9306927",
                "c-amarelo")
        + _card("Planilhas geradas", resumo["planos_total"],
                f"{resumo['planos_7d']} nos últimos 7 dias", "c-verde")
        + _card("Leads do quiz", resumo["leads_total"],
                f"{resumo['leads_7d']} nos últimos 7 dias", "c-rosa")
        + _card("Códigos válidos", cod["disponiveis"],
                f"de {cod['total']} no total", "c-verde")
        + _card("Reembolsos", resumo["reembolsos"],
                "registrados pelos webhooks", "c-laranja")
        + _card("E-mails pendentes", cod["emails_pendentes"],
                "código vendido ainda não enviado", "c-roxo")
        + "</div>"
        + graficos
        + secao_metas.replace(
            "</h2>", "</h2>" + _faixa_aviso("metas"), 1)
        + "<h2 id='codigos'>" + _icone("codigos", 22) + "Controle de códigos</h2>"
        + _faixa_aviso("codigos")
        + aviso_codigos
        + "<div class='cards'>"
        + _card("Válidos restantes", cod["disponiveis"], "prontos para vender")
        + _card("Usados", cod["usados"], f"de {cod['total']} gerados")
        + _card("Usados em venda", cod["usados_venda"],
                "ligados a uma compra")
        + _card("Usados sem venda", cod["usados_sem_venda"],
                "VIP/manual (aproximação: sem compra ligada)")
        + _card("Reservados", cod["reservados"],
                "vendidos, planilha ainda não gerada")
        + _card("Consumo 7 dias", cod["consumo_7d"],
                f"{cod['consumo_30d']} nos últimos 30 dias")
        + "</div>"
        "<p class='sub'>Por segurança, a lista de códigos nunca aparece "
        "neste painel, só os números.</p>"
        # Bloco 4 (A-OP2): códigos nascem no painel.
        "<form class='metas-form' method='post' "
        "action='/admin/codigos/gerar'>"
        + _admin_campo_csrf(request)
        + "<div><label for='qtd-codigos'>Gerar códigos novos</label>"
        "<input id='qtd-codigos' type='number' name='quantidade' "
        "min='1' max='1000' value='100'></div>"
        "<div><label for='conf-codigos'>Confirmo a geração</label>"
        "<input id='conf-codigos' type='checkbox' name='confirmo' "
        "value='sim' required></div>"
        "<button type='submit'>Gerar lote</button>"
        "<span class='sub'>Os códigos gerados não são exibidos: "
        "entram no estoque e só a contagem aparece. A geração fica "
        "na trilha de ações.</span></form>"

        "<h2 id='vendas'>" + _icone("vendas", 22) + "Vendas e desfechos</h2>"
        + _faixa_aviso("reenvio")
        + "<p class='sub'>Fonte: webhooks da Hotmart e do Asaas salvos no "
        "banco, separados por produto/idioma. Desde 21/12/2026, "
        "valor, moeda, comissão e afiliado SÃO gravados do webhook "
        "(colunas "
        "Valor e Afiliado abaixo); o histórico anterior não tem valor "
        "no banco — extrato completo dele fica no painel da Hotmart "
        "(link na seção Links). Imposto segue só na Hotmart. Nunca "
        "somar R$ com US$ sem câmbio rotulado.</p>"
        "<div class='cards'>"
        + _card("Vendas BR registradas", cod["vendas_pt"],
                f"{cod['vendas_7d_pt']} nos últimos 7 dias · R$ 97")
        + _card("Vendas EN registradas", cod["vendas_en"],
                f"{cod['vendas_7d_en']} nos últimos 7 dias · US$ 39")
        + _card("Reembolsos BR / EN",
                f"{resumo['reembolsos_pt']} / {resumo['reembolsos_en']}",
                "via webhook, por produto")
        + _card("E-mails pendentes BR / EN",
                f"{cod['emails_pendentes_pt']} / "
                f"{cod['emails_pendentes_en']}",
                "código vendido ainda não enviado, por idioma")
        + "</div>"
        + _tabela(
            ["Quando", "Produto", "Evento", "Status", "Nome", "E-mail",
             "Transação", "Valor", "Afiliado"],
            linhas_desfechos, texto_vazio=texto_vazio_busca,
        )

        + "<h2 id='funil'>" + _icone("funil", 22) + "Funil</h2>"
        "<p class='sub'>Do clique à planilha. Cartões, gráfico e "
        "tabela contam FUNIS DISTINTOS (cada visitante uma vez por "
        "etapa); os eventos brutos — com repetições — aparecem no "
        "detalhe de cada cartão, rotulados como eventos.</p>"
        "<div class='cards'>"
        + _card("Quiz iniciado", fv("quiz_iniciado"),
                f"{ev('quiz_iniciado')} eventos no total · "
                f"{ev7('quiz_iniciado')} nos últimos 7 dias")
        + _card("Quiz concluído", fv("quiz_concluido"),
                f"{ev('quiz_concluido')} eventos no total · "
                f"{ev7('quiz_concluido')} nos últimos 7 dias")
        + _card("Amostra gerada", fv("amostra_gerada"),
                f"{ev('amostra_gerada')} eventos no total · "
                f"{ev7('amostra_gerada')} nos últimos 7 dias")
        + _card("Contato deixado", fv("lead_capturado"),
                f"{ev('lead_capturado')} eventos no total · "
                f"{ev7('lead_capturado')} nos últimos 7 dias")
        + _card("Clique no checkout", fv("checkout_clicado"),
                f"{ev('checkout_clicado')} eventos no total · "
                f"{ev7('checkout_clicado')} nos últimos 7 dias")
        # L-C/C4: o whatsapp_clicado era capturado e não aparecia
        # em nenhum cartão — é o contato direto, fora da ordem
        # linear do funil (não entra no gráfico de conversão).
        + _card("Clique no WhatsApp", fv("whatsapp_clicado"),
                f"{ev('whatsapp_clicado')} eventos no total · "
                f"{ev7('whatsapp_clicado')} nos últimos 7 dias")
        + _card("Planilha gerada", fv("planilha_gerada"),
                f"{ev('planilha_gerada')} eventos no total · "
                f"{ev7('planilha_gerada')} nos últimos 7 dias")
        + "</div>"
        + funil_visual
        + "<h3>Funil por idioma (funis distintos, total)</h3>"
        + _tabela(
            ["Etapa", "Português (BR)", "English (EN)", "Total"],
            [[rotulo, str(funis_pt.get(chave, 0)),
              str(funis_en.get(chave, 0)),
              str(fv(chave))]
             for rotulo, chave in (
                 ("Quiz iniciado", "quiz_iniciado"),
                 ("Quiz concluído", "quiz_concluido"),
                 ("Amostra gerada", "amostra_gerada"),
                 ("Contato deixado", "lead_capturado"),
                 ("Clique no checkout", "checkout_clicado"),
                 ("Clique no WhatsApp", "whatsapp_clicado"),
                 ("Planilha gerada", "planilha_gerada"))])
        + "<p class='sub'>Eventos EN só contam a partir da "
          "instrumentação em inglês; antes disso, zero aqui é ausência "
          "de registro, não prova de zero visita.</p>"
        + "<h3>Eventos recentes</h3>"
        + _tabela(["Quando", "Evento", "Origem", "Funil"], linhas_eventos)
        + _faixa_aviso("higiene")
        # L-I: eventos de verificação (funis "verif-…") contam no
        # funil histórico; a exclusão é por funil_id EXATO, com
        # confirmação e trilha — não desfaz, confira antes de enviar.
        + "<h4>Higiene: eventos de teste</h4>"
          "<p class='sub'>Excluir TODOS os eventos de um funil de "
          "verificação (ex.: verif-…), ou só um tipo dele. A exclusão "
          "é definitiva e fica na trilha de ações — confira o "
          "funil_id antes de confirmar.</p>"
          "<form method='post' action='/admin/higiene/eventos'>"
        + _admin_campo_csrf(request)
        + "<input name='funil_id' placeholder='funil_id exato' "
          "required> "
          "<input name='evento' placeholder='tipo de evento "
          "(opcional)'> "
          "<label><input type='checkbox' name='confirmo' "
          "value='sim'> confirmo a exclusão</label> "
          "<button type='submit'>Excluir eventos do funil</button>"
          "</form>"

        + "<h2 id='planilhas'>" + _icone("planilhas", 22) + "Planilhas geradas (auditoria)</h2>"
        "<p class='sub'>Clique no nome para ver a ficha completa e o "
        "plano que o motor gerou. É aqui que se confere qualquer "
        "reclamação e se recupera a planilha de quem perdeu: baixe o "
        "PDF ou reenvie pelo detalhe.</p>"
        "<form method='get' action='/admin#planilhas'>"
        f"<input name='q' value='{_esc(q)}' "
        "placeholder='Buscar por nome ou e-mail'>"
        " <button type='submit'>Buscar</button></form>"
        # L-A/U6: a aba que abre com a busca mostra a própria faixa
        # de resultado (antes ela morava só na Visão geral).
        + faixa_busca
        # Bloco 4 (A-OP4): exportação CSV das planilhas.
        + "<p class='acoes'><a href='/admin/exportar/planilhas.csv'>"
        "Exportar planilhas (CSV)</a></p>"
        + _tabela(
            ["Quando", "Nome", "E-mail", "Objetivo", "Nível", "Semanas",
             "Motor", "Ações"],
            linhas_planos, texto_vazio=texto_vazio_busca,
        )

        + "<h2 id='leads'>" + _icone("leads", 22) + "Leads do quiz</h2>"
        + _faixa_aviso("higiene")
        # Bloco 4 (A-OP4): exportação CSV dos leads.
        + "<p class='acoes'><a href='/admin/exportar/leads.csv'>"
        "Exportar leads (CSV)</a></p>"
        # L-I: a exclusão é só para registro de TESTE — um por vez,
        # com confirmação e trilha; lead de verdade não se apaga.
        + "<p class='sub'>Lead de teste? Marque “é teste” na linha e "
        "exclua — um por vez, com confirmação; a exclusão fica na "
        "trilha de ações. Lead de verdade não se apaga por aqui.</p>"
        + _tabela(["Quando", "Nome", "E-mail", "WhatsApp", "Origem",
                   "Ações"],
                  linhas_leads, texto_vazio=texto_vazio_busca)

        + secao_posvenda
        + secao_alertas
        + secao_erros
        + secao_anuncios.replace(
            "</h2>", "</h2>" + _faixa_aviso("anuncios"), 1)
        + secao_parceiros

        + secao_acessos
        + secao_acoes
        + "<h2 id='links'>" + _icone("links", 22) + "Links operacionais</h2>"
        + links_html
        + "<p class='sub'>Os demais links importantes ficam no espaço "
          "Links Importantes do Muse.</p>"
    )
    return _admin_pagina("Painel do Raul", corpo, nav=True,
                         csrf_html=_admin_campo_csrf(request))


@app.post("/admin/metas")
async def admin_metas_salvar(request: Request):
    """Salva metas mensais. Só administrador autenticado altera."""
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para alterar as metas.")
        resposta.status_code = 401
        return resposta
    corpo = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo para alterar as metas.")
        resposta.status_code = 403
        return resposta
    valores = {chave: (campos.get(chave) or [""])[0]
               for chave in fundacao_store.METAS_CHAVES}
    fundacao_store.salvar_metas(valores)
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "salvar_metas", "metas",
        ", ".join(f"{k}={v}" for k, v in valores.items()))
    # L-A/U4: o PRG leva o ?aviso= — a seção de destino confirma.
    return _RedirectResponse("/admin?aviso=metas#metas",
                             status_code=303)


@app.post("/admin/codigos/gerar")
async def admin_codigos_gerar(request: Request):
    """Bloco 4 (A-OP2): gera um lote de códigos direto no painel.

    Administrador + CSRF + confirmação explícita. Os códigos NÃO
    são exibidos (a regra do painel é só contagem); a geração fica
    na trilha de ações. PRG: responde 303 para a seção de códigos.
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para gerar códigos.")
        resposta.status_code = 401
        return resposta
    corpo_req = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo_req)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo.")
        resposta.status_code = 403
        return resposta
    if (campos.get("confirmo") or [""])[0] != "sim":
        raise HTTPException(
            status_code=400,
            detail="Confirme a geração do lote para continuar.")
    try:
        quantidade = int((campos.get("quantidade") or ["0"])[0])
    except ValueError:
        quantidade = 0
    if not 1 <= quantidade <= 1000:
        raise HTTPException(
            status_code=400,
            detail="Quantidade fora do intervalo (1 a 1000).")
    from gerar_codigos import gerar_codigo
    novos = [gerar_codigo() for _ in range(quantidade)]
    inseridos = await run_in_threadpool(inserir_codigos, novos)
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "gerar_codigos", "codigos",
        f"{inseridos} código(s) novo(s) no estoque")
    # L-A/U4: idem metas — confirmação visível na seção de destino.
    return _RedirectResponse("/admin?aviso=codigos#codigos",
                             status_code=303)


@app.post("/admin/anuncios")
async def admin_anuncios_salvar(request: Request):
    """Bloco 4 (A-OP3): atualiza os números exibidos em Anúncios.

    Administrador + CSRF; os valores são texto livre datado (a
    referência diz até quando valem). PRG: 303 para a seção.
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para atualizar os anúncios.")
        resposta.status_code = 401
        return resposta
    corpo_req = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo_req)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo.")
        resposta.status_code = 403
        return resposta
    valores = {chave: (campos.get(chave) or [""])[0]
               for chave in ("gasto", "cliques", "leads",
                             "referencia", "nota")}
    fundacao_store.salvar_anuncios(valores)
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "salvar_anuncios", "anuncios",
        f"referência: {valores.get('referencia', '')}")
    return _RedirectResponse("/admin?aviso=anuncios#anuncios",
                             status_code=303)


@app.post("/admin/higiene/lead")
async def admin_higiene_excluir_lead(request: Request):
    """L-I (Higiene de dados): exclui UM lead de teste, com trilha.

    Administrador + CSRF + confirmação explícita (confirmo=sim), o
    mesmo portão da geração de códigos. A exclusão é por id exato —
    sem exclusão em massa de leads. O que saiu (nome, e-mail, funil)
    fica registrado na trilha de ações. PRG: 303 para a seção Leads.
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para excluir um lead de teste.")
        resposta.status_code = 401
        return resposta
    corpo = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo.")
        resposta.status_code = 403
        return resposta
    if (campos.get("confirmo") or [""])[0] != "sim":
        raise HTTPException(
            status_code=400,
            detail="Confirme que o lead é de teste para excluir.")
    try:
        lead_id = int((campos.get("lead_id") or ["0"])[0])
    except ValueError:
        lead_id = 0
    resumo = fundacao_store.excluir_lead(lead_id) if lead_id else None
    if not resumo:
        raise HTTPException(status_code=404, detail="Lead não encontrado.")
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "excluir_lead_teste",
        f"lead {resumo['id']}",
        f"{resumo['nome']} · {resumo['email']} · "
        f"funil {resumo['funil_id']}")
    return _RedirectResponse("/admin?aviso=higiene#leads",
                             status_code=303)


@app.post("/admin/higiene/eventos")
async def admin_higiene_excluir_eventos(request: Request):
    """L-I (Higiene de dados): exclui os eventos de um funil de teste.

    Administrador + CSRF + confirmação explícita. O alvo é o
    funil_id EXATO (os funis de verificação "verif-…"), com tipo de
    evento opcional para fatiar. A contagem do que saiu fica na
    trilha de ações. PRG: 303 para a seção Funil.
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para excluir eventos de teste.")
        resposta.status_code = 401
        return resposta
    corpo = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo.")
        resposta.status_code = 403
        return resposta
    if (campos.get("confirmo") or [""])[0] != "sim":
        raise HTTPException(
            status_code=400,
            detail="Confirme a exclusão dos eventos para continuar.")
    funil_id = (campos.get("funil_id") or [""])[0].strip()
    if not funil_id:
        raise HTTPException(
            status_code=400,
            detail="Informe o funil_id exato dos eventos de teste.")
    evento = (campos.get("evento") or [""])[0].strip()
    excluidos = fundacao_store.excluir_eventos_do_funil(funil_id, evento)
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "excluir_eventos_teste", funil_id,
        f"{excluidos} evento(s) excluído(s)"
        + (f" do tipo {evento}" if evento else ""))
    return _RedirectResponse("/admin?aviso=higiene#funil",
                             status_code=303)


def _resposta_csv(nome_arquivo, cabecalho, linhas):
    buf = io.StringIO()
    escritor = csv.writer(buf)
    escritor.writerow(cabecalho)
    escritor.writerows(linhas)
    return Response(
        content="﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="{nome_arquivo}"',
                 "Cache-Control": "no-store"})


@app.get("/admin/exportar/leads.csv")
def admin_exportar_leads(request: Request):
    """Bloco 4 (A-OP4): CSV dos leads do quiz, atrás do login.

    Pacote Painel: S1 — a exportação entra na trilha de ações
    (quem, quando, quantas linhas), como todas as outras ações;
    L-C — UTMs e consentimento, capturados desde a fundação,
    ganham coluna (eram invisíveis em tela e em CSV).
    """
    if not _admin_autenticado(request):
        resposta = _admin_login()
        resposta.status_code = 401
        return resposta
    leads = fundacao_store.admin_leads(500)
    linhas = []
    for l in leads:
        utms = l.get("utms_json")
        if not isinstance(utms, dict):
            utms = _json_seguro(utms)
        linhas.append([
            l.get("criado_em") or "", l.get("nome") or "",
            l.get("email") or "", l.get("whatsapp") or "",
            l.get("origem") or "", l.get("funil_id") or "",
            "sim" if l.get("consentimento") else "não",
            l.get("consentimento_em") or "",
            utms.get("utm_source") or "",
            utms.get("utm_medium") or "",
            utms.get("utm_campaign") or "",
            utms.get("utm_content") or "",
            utms.get("utm_term") or "",
            l.get("consentimento_texto") or "",
        ])
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "exportar_csv", "leads.csv",
        f"{len(linhas)} linha(s) exportada(s)")
    return _resposta_csv(
        "leads.csv",
        ["criado_em", "nome", "email", "whatsapp", "origem",
         "funil_id", "consentimento", "consentimento_em",
         "utm_source", "utm_medium", "utm_campaign", "utm_content",
         "utm_term", "consentimento_texto"], linhas)


@app.get("/admin/exportar/planilhas.csv")
def admin_exportar_planilhas(request: Request):
    """Bloco 4 (A-OP4): CSV das planilhas geradas, atrás do login."""
    if not _admin_autenticado(request):
        resposta = _admin_login()
        resposta.status_code = 401
        return resposta
    planos = fundacao_store.admin_planos("", 500)
    linhas = []
    for pl in planos:
        ficha = _json_seguro(pl.get("ficha_json"))
        plano = _json_seguro(pl.get("plano_json"))
        semanas = (plano.get("semanas_totais")
                   or len(plano.get("semanas") or []))
        linhas.append([
            pl.get("criado_em") or "", pl.get("nome") or "",
            ficha.get("email") or "", ficha.get("distancia") or "",
            ficha.get("experiencia") or "", semanas,
            pl.get("versao_motor") or ""])
    # Pacote Painel (S1): a exportação entra na trilha de ações.
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "exportar_csv", "planilhas.csv",
        f"{len(linhas)} linha(s) exportada(s)")
    return _resposta_csv(
        "planilhas.csv",
        ["criado_em", "nome", "email", "distancia", "experiencia",
         "semanas", "versao_motor"], linhas)


@app.post("/admin/entrar")
async def admin_entrar(request: Request):
    corpo = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo)
    email = (campos.get("email") or [""])[0].strip().lower()
    senha = (campos.get("senha") or [""])[0]
    ip = _ip_cliente(request)
    chave = (ip, email)
    if _admin_bloqueado(chave):
        _fundacao_segura("acesso admin", fundacao_store.registrar_acesso_admin,
                         email, False, ip)
        resposta = _admin_login(
            "Muitas tentativas. Aguarde alguns minutos e tente de novo.")
        resposta.status_code = 429
        return resposta
    usuario = _admin_usuarios().get(email)
    if not usuario or not _token_confere(senha, _admin_senha()):
        _admin_registrar_falha(chave)
        _fundacao_segura("acesso admin", fundacao_store.registrar_acesso_admin,
                         email, False, ip)
        resposta = _admin_login("E-mail ou senha incorretos.")
        resposta.status_code = 401
        return resposta
    _admin_registrar_sucesso(chave)
    _fundacao_segura("acesso admin", fundacao_store.registrar_acesso_admin,
                     email, True, ip)
    papel = usuario["papel"]
    expira = int(time.time()) + _ADMIN_VALIDADE
    resposta = _RedirectResponse("/admin", status_code=303)
    resposta.set_cookie(
        _ADMIN_COOKIE,
        f"{email}|{papel}|{expira}|{_admin_assinatura(expira, email, papel)}",
        max_age=_ADMIN_VALIDADE, httponly=True, secure=True,
        samesite="lax", path="/admin",
    )
    return resposta


@app.post("/admin/venda/{transacao}/reenviar")
async def admin_venda_reenviar(request: Request, transacao: str,
                               background: BackgroundTasks):
    """Força o reenvio do código de uma venda pendente (C2).

    Roda em background: SMTP lento não trava o painel (A1).
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login("Entre como administrador para reenviar.")
        resposta.status_code = 401
        return resposta
    corpo_req = (await request.body()).decode("utf-8", "ignore")
    if not _admin_csrf_valido(request, _parse_qs(corpo_req)):
        resposta = _admin_login("Sessão expirada. Entre de novo.")
        resposta.status_code = 403
        return resposta
    venda = await run_in_threadpool(buscar_venda_por_transacao, transacao)
    if not venda or venda.get("revogado"):
        raise HTTPException(status_code=404, detail="Venda não encontrada.")
    background.add_task(
        _entregar_codigo, venda.get("email") or "", venda.get("nome") or "",
        venda.get("codigo") or "", transacao, True)
    # Bloco 4 (A-SEG2): o reenvio entra na trilha de ações — é ele
    # que alimenta a coluna "Último reenvio" das pendências.
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "reenvio_codigo", transacao,
        f"para {venda.get('email') or ''}")
    # Bloco 4 (PRG-1): POST não responde página — redireciona
    # (303) para a seção de vendas; F5 não reenvia o e-mail.
    # Pacote Painel (L-A/U4): o destino ganha o ?aviso= — antes o
    # reenvio voltava sem mensagem nenhuma e o operador só sabia
    # pelo efeito indireto na tabela de pendências.
    return _RedirectResponse("/admin?aviso=reenvio#vendas",
                             status_code=303)


@app.post("/admin/sair")
async def admin_sair(request: Request):
    """L-A/S5: sair é POST com CSRF, como toda ação do painel.

    Antes, GET sem token bastava: um link malicioso em navegação
    de topo podia deslogar o administrador. GET agora é 405 e um
    POST sem CSRF é 403 SEM encerrar a sessão.
    """
    if _admin_autenticado(request):
        corpo_req = (await request.body()).decode("utf-8", "ignore")
        if not _admin_csrf_valido(request, _parse_qs(corpo_req)):
            resposta = _admin_login(
                "Sessão expirada. Entre de novo.")
            resposta.status_code = 403
            return resposta
    resposta = _RedirectResponse("/admin", status_code=303)
    resposta.delete_cookie(_ADMIN_COOKIE, path="/admin")
    return resposta


@app.get("/admin/plano/{plano_id}")
def admin_plano_detalhe(request: Request, plano_id: int):
    if not _admin_autenticado(request):
        return _admin_login()
    plano = fundacao_store.admin_plano(plano_id)
    if not plano:
        raise HTTPException(status_code=404, detail="Planilha não encontrada.")
    ficha = _json_seguro(plano.get("ficha_json"))
    dados = _json_seguro(plano.get("plano_json"))
    email_ficha = _esc(ficha.get("email") or "")
    # Bloco 4 (PRG-1): o aviso do reenvio chega pelo ?aviso= do
    # redirect 303 — o feedback não se perde com o PRG.
    aviso_q = request.query_params.get("aviso") or ""
    aviso_html = {
        "ok": ("<div class='ok'><strong>Planilha reenviada</strong> "
               "para o e-mail informado.</div>"),
        "falha": ("<div class='alerta'><strong>Não consegui enviar "
                  "agora</strong> (e-mail de envio não configurado ou "
                  "falha no servidor). Baixe o PDF pelo botão abaixo "
                  "e envie manualmente.</div>"),
        "invalido": ("<p class='aviso'>E-mail inválido no reenvio. "
                     "Confira e tente de novo.</p>"),
    }.get(aviso_q, "")
    corpo = (
        aviso_html
        + "<p><a href='/admin#planilhas'>← Voltar às planilhas</a></p>"
        "<div class='acoes'>"
        f"<a href='/admin/plano/{plano_id}/pdf'>Baixar PDF da planilha</a>"
        "</div>"
        "<h2>Recuperar para o aluno</h2>"
        "<p class='sub'>Quem comprou não perde a planilha: reenvie o "
        "PDF salvo para o e-mail do aluno.</p>"
        f"<form class='acoes' method='post' "
        f"action='/admin/plano/{plano_id}/reenviar'>"
        + _admin_campo_csrf(request)
        + f"<input type='email' name='email' value='{email_ficha}' "
        "placeholder='e-mail do aluno' required> "
        "<button type='submit'>Reenviar PDF por e-mail</button></form>"
        # Micro-lote L-H (23/12/2026): "Gerada em" da TELA do
        # detalhe também em Brasília via _fmt_quando (o "Gerada
        # em" do PDF de recuperação é documento, fora deste lote).
        f"<p><strong>Gerada em:</strong> "
        f"{_esc(_fmt_quando(plano.get('criado_em')))}<br>"
        f"<strong>Nome:</strong> {_esc(plano.get('nome'))}<br>"
        f"<strong>Versão do motor:</strong> {_esc(plano.get('versao_motor'))}<br>"
        f"<strong>Funil:</strong> {_esc(plano.get('funil_id'))}</p>"
        "<h2>Ficha completa (o que a pessoa informou)</h2>"
        f"<pre>{_esc(_json.dumps(ficha, ensure_ascii=False, indent=2))}</pre>"
        "<h2>Plano salvo (o que o motor gerou)</h2>"
        f"<pre>{_esc(_json.dumps(dados, ensure_ascii=False, indent=2))}</pre>"
    )
    return _admin_pagina(f"Planilha #{plano_id}", corpo)


def _pdf_recuperacao(plano):
    """Reconstrói o PDF a partir do plano salvo (recuperação do aluno).

    Não usa código de acesso (nunca salvo) nem regenera treino: imprime
    exatamente as semanas salvas na geração, para auditoria/recuperação.
    """
    ficha = _json_seguro(plano.get("ficha_json"))
    dados = _json_seguro(plano.get("plano_json"))
    _fonts_dir = _garantir_fontes()
    pdf = FPDF()
    pdf.add_font("DejaVu", "", os.path.join(_fonts_dir, "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B",
                 os.path.join(_fonts_dir, "DejaVuSans-Bold.ttf"))
    pdf.add_font("Inter", "", os.path.join(_fonts_dir, "Inter-Regular.ttf"))
    pdf.add_font("Inter", "B", os.path.join(_fonts_dir, "Inter-Bold.ttf"))
    pdf.add_font("Archivo", "", os.path.join(_fonts_dir, "Archivo-Bold.ttf"))
    pdf.add_font("Archivo", "B", os.path.join(_fonts_dir, "Archivo-ExtraBold.ttf"))
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()
    pdf.set_fill_color(6, 40, 63)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_y(8)
    pdf.set_font("Archivo", "B", 17)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, "Planilha Personalizada de Corrida de Rua", new_x="LMARGIN", new_y="NEXT",
             align="C")
    pdf.set_font("Inter", "", 11)
    pdf.set_text_color(159, 216, 245)
    pdf.cell(0, 7, "Raul Romão Assessoria Esportiva · cópia de recuperação",
             new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_y(42)
    pdf.set_text_color(23, 32, 42)
    pdf.set_font("Archivo", "B", 13)
    pdf.cell(0, 8, str(plano.get("nome") or ficha.get("nome") or "Aluno"),
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Inter", "", 10.5)
    detalhes = [
        ("Objetivo", ficha.get("distancia")),
        ("Tempo atual", _tempo_legivel(ficha.get("tempo_atual"))),
        ("Tempo alvo", _tempo_legivel(ficha.get("tempo_alvo"))),
        ("Nível", ficha.get("experiencia")),
        ("Data da prova", ficha.get("data_prova")),
        ("Gerada em", plano.get("criado_em")),
        ("Versão do motor", plano.get("versao_motor")),
    ]
    for rotulo, valor in detalhes:
        if valor not in (None, ""):
            pdf.cell(0, 6, f"{rotulo}: {valor}", new_x="LMARGIN", new_y="NEXT")
    zonas = dados.get("zonas") or {}
    if zonas:
        pdf.ln(3)
        pdf.set_font("Inter", "B", 11.5)
        pdf.cell(0, 7, "Zonas de ritmo (pace · velocidade p/ esteira)", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Inter", "", 10.5)
        for nome_zona in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Alvo"):
            if zonas.get(nome_zona):
                pdf.cell(0, 6, f"{nome_zona}: "
                         f"{_pace_velocidade_texto(zonas[nome_zona])}",
                         new_x="LMARGIN", new_y="NEXT")
    for semana in dados.get("semanas") or []:
        pdf.ln(4)
        pdf.set_font("Archivo", "B", 12.5)
        titulo_sem = f"Semana {semana.get('semana', '')}"
        if semana.get("fase"):
            titulo_sem += f" · {semana['fase']}"
        if semana.get("volume") is not None:
            titulo_sem += f" · {semana['volume']} km"
        pdf.cell(0, 8, titulo_sem, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Inter", "", 10.5)
        treinos = semana.get("treinos") or []
        if isinstance(treinos, dict):
            itens = list(treinos.items())
        else:
            itens = [(f"Treino {i + 1}", t) for i, t in enumerate(treinos)]
        for dia, treino in itens:
            if isinstance(treino, dict) and treino.get("Estrutura"):
                # Mesma leitura do PDF original: blocos enxutos com
                # Pace/Velocidade; 0 km vira Descanso (P0).
                vol = str(treino.get("Treino") or "")
                cab = ("Descanso" if vol.strip().startswith("0")
                       else vol.replace("km", " km"))
                pdf.set_font("Inter", "B", 10.5)
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(
                    0, 6, f"{treino.get('Dia') or dia} — {cab}")
                pdf.set_font("Inter", "", 10.5)
                for linha in _blocos_enxutos(
                        treino["Estrutura"], vol,
                        zonas.get("Z2") or "", p_z6=zonas.get("Z6"),
                        fase=semana.get("fase"), p_z5=zonas.get("Z5")):
                    pdf.set_x(pdf.l_margin)
                    pdf.multi_cell(0, 5.5, f"  {linha}")
                continue
            if isinstance(treino, dict):
                texto = " · ".join(
                    f"{k}: {v}" for k, v in treino.items()
                    if v not in (None, ""))
            elif isinstance(treino, (list, tuple)):
                texto = " · ".join(str(x) for x in treino if x)
            else:
                texto = str(treino)
            pdf.multi_cell(0, 6, f"{dia}: {texto}")
    pdf.ln(6)
    pdf.set_font("Inter", "", 9.5)
    pdf.set_text_color(91, 107, 122)
    pdf.multi_cell(
        0, 5.5,
        "Cópia reconstruída do plano salvo no sistema, idêntica às "
        "semanas geradas na compra. Dúvidas: WhatsApp de suporte da "
        "Raul Romão Assessoria Esportiva.")
    return bytes(pdf.output())


@app.get("/admin/plano/{plano_id}/pdf")
def admin_plano_pdf(request: Request, plano_id: int):
    """Download da planilha salva (auditoria/recuperação). Só logado."""
    if not _admin_autenticado(request):
        return _admin_login()
    plano = fundacao_store.admin_plano(plano_id)
    if not plano:
        raise HTTPException(status_code=404,
                            detail="Planilha não encontrada.")
    conteudo = _pdf_recuperacao(plano)
    nome_arquivo = re.sub(
        r"[^A-Za-z0-9_-]+", "-",
        str(plano.get("nome") or "aluno")).strip("-") or "aluno"
    return Response(
        content=conteudo, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="planilha-{nome_arquivo}-'
                 f'{plano_id}.pdf"'})


def _enviar_pdf_recuperacao(plano, email, plano_id):
    """PDF + SMTP síncronos — chamar via threadpool (A1)."""
    config = _config_email()
    if config is None:
        return False
    remetente, senha_app = config
    mensagem = EmailMessage()
    mensagem["Subject"] = ("Sua Planilha Personalizada — "
                           "cópia de recuperação")
    mensagem["From"] = _from_email(remetente)
    mensagem["To"] = email
    nome_aluno = plano.get("nome") or "corredor(a)"
    mensagem.set_content(
        f"Olá, {nome_aluno}!\n\n"
        "Conforme solicitado, segue em anexo a cópia da sua "
        "Planilha Personalizada de Corrida de Rua, exatamente como "
        "foi gerada.\n\nBons treinos!\n"
        "Raul Romão Assessoria Esportiva")
    mensagem.add_attachment(
        _pdf_recuperacao(plano), maintype="application",
        subtype="pdf", filename=f"planilha-{plano_id}.pdf")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha_app)
            smtp.send_message(mensagem)
        return True
    except Exception as exc:
        print(f"ERRO reenvio planilha {plano_id}: {type(exc).__name__}")
        return False


@app.post("/admin/plano/{plano_id}/reenviar")
async def admin_plano_reenviar(request: Request, plano_id: int):
    """Reenvia o PDF salvo ao aluno. Só administrador; nunca código.

    Banco, PDF e SMTP rodam em threadpool: nada bloqueia o servidor
    inteiro esperando o Gmail (A1).
    """
    if not _admin_autenticado(request) or \
            _admin_papel(request) != "administrador":
        resposta = _admin_login(
            "Entre como administrador para reenviar a planilha.")
        resposta.status_code = 401
        return resposta
    plano = await run_in_threadpool(fundacao_store.admin_plano, plano_id)
    if not plano:
        raise HTTPException(status_code=404,
                            detail="Planilha não encontrada.")
    corpo_req = (await request.body()).decode("utf-8", "ignore")
    campos = _parse_qs(corpo_req)
    if not _admin_csrf_valido(request, campos):
        resposta = _admin_login("Sessão expirada. Entre de novo para reenviar.")
        resposta.status_code = 403
        return resposta
    email = (campos.get("email") or [""])[0].strip()
    # Bloco 4 (PRG-1, o segundo POST que respondia 200): nenhum
    # POST do painel devolve página — os três desfechos viram 303
    # para o detalhe, que mostra o aviso pelo parâmetro ?aviso=.
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return _RedirectResponse(
            f"/admin/plano/{plano_id}?aviso=invalido",
            status_code=303)
    enviado = await run_in_threadpool(
        _enviar_pdf_recuperacao, plano, email, plano_id)
    _fundacao_segura(
        "ação admin", fundacao_store.registrar_acao_admin,
        _admin_email(request), "reenvio_planilha", str(plano_id),
        f"para {email} · {'enviado' if enviado else 'falhou'}")
    return _RedirectResponse(
        f"/admin/plano/{plano_id}?aviso="
        f"{'ok' if enviado else 'falha'}",
        status_code=303)


# ==========================================
# FASE 0 — FUNDAÇÃO SILENCIOSA (roadmap além da planilha)
# ==========================================
# Memória e ouvido: plano gerado salvo, lead opcional com
# consentimento, eventos do funil ligados por funil_id e desfechos
# dos webhooks. Nada aqui bloqueia entrega: toda escrita em caminho
# de aluno/comprador é envolvida em try/except (ver _fundacao_segura).

import uuid as _uuid

_CONSENTIMENTO_TEXTO = (
    "Autorizo Raul Romão Assessoria Esportiva a usar meu nome, e-mail "
    "e/ou WhatsApp para falar comigo sobre minha amostra e a Planilha "
    "Personalizada. Posso pedir a exclusão dos meus dados a qualquer "
    "momento pelo WhatsApp de suporte."
)

# Item 5 do Pacote de Marketing v2 (prévia 23/12/2026): o lead EN
# marcava a caixinha em inglês e o banco gravava o consentimento em
# português (provado em teste local). Tradução fiel do texto gravado
# acima, usada quando a origem é uma superfície EN (item 5-B/B2);
# o PT segue com _CONSENTIMENTO_TEXTO, sem mudar uma letra.
LEAD_CONSENTIMENTO_TEXTO_EN = (
    "I authorize Raul Romão Assessoria Esportiva to use my name, "
    "email and/or WhatsApp to contact me about my sample and the "
    "Personalized Running Plan. I can request deletion of my data "
    "at any time through the support WhatsApp."
)
_ORIGENS_EN = {"quiz_en", "venda_en"}

# LEAD-1 (Bloco 1, pacote v3) — amostra por e-mail ao lead do quiz.
# O mecanismo esta construido, mas o ENVIO nasce DESATIVADO: so liga
# com a variavel de ambiente LEAD_AMOSTRA_EMAIL_ATIVO=1 E a aprovacao
# expressa do Raul sobre a redacao abaixo (consentimento + e-mail),
# registrada no relatorio da previa do Bloco 1. Sem a flag, o /leads
# se comporta exatamente como antes desta mudanca.
LEAD1_ENVIO_ATIVO = os.environ.get("LEAD_AMOSTRA_EMAIL_ATIVO") == "1"
LEAD1_CONSENTIMENTO_TEXTO = (
    "Autorizo Raul Romão Assessoria Esportiva a me enviar, uma única "
    "vez, a minha amostra da semana 1 neste e-mail e a falar comigo "
    "sobre a Planilha Personalizada. Posso pedir a exclusão dos meus "
    "dados a qualquer momento pelo WhatsApp de suporte."
)
LEAD1_ASSUNTO = "Seu Desafio Semana 1 chegou — Planilha Personalizada de Corrida"

# BLOCO 3 (Pacote v3) — pós-venda E-1 v2: a cadeia de 5 contatos
# (cadeia_pos_venda.py) nasce DESATIVADA. Só roda com
# POS_VENDA_ATIVO=1 no ambiente E a aprovação expressa do Raul
# sobre os textos dos 5 e-mails (relatório da prévia do Bloco 3).
# Sem a flag: nenhuma varredura dispara, nenhum e-mail de
# relacionamento sai, e as rotas /pv/* e /arquivos/* apenas
# respondem aos links já assinados (medição e pacote E-3).
POS_VENDA_ATIVO = os.environ.get("POS_VENDA_ATIVO") == "1"
try:
    POS_VENDA_TETO_DIARIO = int(
        os.environ.get("POS_VENDA_TETO_DIARIO", "200"))
except ValueError:
    POS_VENDA_TETO_DIARIO = 200

_EVENTOS_FUNIL = {
    "quiz_iniciado", "quiz_concluido", "amostra_gerada",
    "lead_capturado", "checkout_clicado", "whatsapp_clicado",
    "planilha_gerada",
    # L-F3-2 (Rodada 1 da Ofensiva, 23/12/2026): clique no CTA da
    # calculadora (PT "calculadora" / EN "calculadora_en") — a perna
    # calculadora→quiz, antes cega, passa a ser mensurável. O evento
    # nasce no funil_id da sessão do visitante, o mesmo que o quiz
    # usa ao abrir (sessionStorage), então a perna encadeia.
    "calculadora_cta",
    # L-F3-1 (Rodada 1 da Ofensiva, 27/12/2026): clique no botão de
    # compartilhar a Semana 1 no WhatsApp (PT "quiz_embutido" / EN
    # "venda_en") — o PT já disparava e o servidor descartava (422);
    # o EN nem disparava. O gesto viral do funil passa a ser medido,
    # no mesmo funil_id da sessão nos dois idiomas.
    "compartilhar_semana1",
    # Vertente de Serviços (21/12/2026): funil próprio da casa,
    # sempre com origem "servicos" — sem colidir com os eventos
    # do funil da Planilha (checkout_clicado e whatsapp_clicado
    # são reusados, separados pela origem).
    "servicos_quiz_clique", "servicos_venda_clique",
    "servicos_objetivo", "servicos_configurador",
}


def _funil_id_valido(valor):
    """Aceita UUID ou token curto seguro; qualquer outra coisa vira novo id."""
    valor = (valor or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{8,64}", valor):
        return valor
    return str(_uuid.uuid4())


def _utms_limpos(utms):
    """Só chaves utm_* conhecidas, valores curtos — nada de lixo no banco."""
    if not isinstance(utms, dict):
        return {}
    permitidas = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"}
    return {
        k: str(v)[:120]
        for k, v in utms.items()
        if k in permitidas and v not in (None, "")
    }


def _utm_checkout(utms, funil_id):
    """Query de UTMs da URL do checkout (lote Correções do Funil,
    30/12/2026, brecha B-5 do Teste do Funil como Comprador).

    Propaga a origem REAL capturada na chegada — utm_source,
    utm_medium e utm_campaign das UTMs do funil — para a venda
    nascer atribuída à campanha de verdade nos relatórios da
    Hotmart e do Meta: antes, TODA venda nascia "site/
    quiz_embutido" e a campanha real só existia nos eventos
    internos, recuperável cruzando pelo funil_id. Sem origem
    capturada, caem os defaults históricos por campo
    (site/venda/quiz_embutido) e a URL fica byte a byte a de
    antes. O utm_content continua sendo o funil_id — a costura
    interna que liga a venda aos eventos do funil.
    """
    limpos = _utms_limpos(utms)
    return (
        "utm_source=" + _urlquote(limpos.get("utm_source") or "site",
                                  safe="")
        + "&utm_medium=" + _urlquote(limpos.get("utm_medium") or "venda",
                                     safe="")
        + "&utm_campaign=" + _urlquote(
            limpos.get("utm_campaign") or "quiz_embutido", safe="")
        + "&utm_content=" + _urlquote(str(funil_id or ""), safe="")
    )


def _fundacao_segura(descricao, funcao, *args, **kwargs):
    """Executa uma escrita da Fase 0 sem nunca bloquear a entrega.

    B-5 (30/12/2026): a falha não é mais só um print de uma
    linha — vira registro na tabela de erros (origem "fundacao",
    com a descrição da operação e o traceback), pela mesma via
    best-effort que nunca lança. Se nem o registro couber, a
    falha conta no contador do /health.
    """
    try:
        return funcao(*args, **kwargs)
    except Exception as exc:
        print(f"AVISO Fase 0 ({descricao}): {type(exc).__name__}")
        _registrar_erro_sistema(
            exc, origem="fundacao",
            mensagem=f"{descricao}: {exc}")
        return None


class EventoFunil(BaseModel):
    funil_id: str = Field(default="", max_length=64)
    evento: str = Field(max_length=40)
    origem: str = Field(default="", max_length=40)
    dados: dict = Field(default_factory=dict)
    utms: dict = Field(default_factory=dict)


@app.post("/eventos")
def registrar_evento_funil(evento: EventoFunil):
    """Evento do funil (quiz, amostra, checkout) ligado pelo funil_id."""
    if evento.evento not in _EVENTOS_FUNIL:
        raise HTTPException(status_code=422, detail="Evento desconhecido.")
    funil_id = _funil_id_valido(evento.funil_id)
    dados = {
        k: str(v)[:120]
        for k, v in (evento.dados or {}).items()
        if isinstance(k, str) and len(k) <= 40
    }
    utms = _utms_limpos(evento.utms)
    # L-I/PV-B (Higiene de dados): dedupe na borda. O reenvio idêntico
    # do cliente (retry, duplo clique, beacon repetido) dentro da
    # janela é a mesma ocorrência chegando duas vezes — responde ok
    # sem gravar a segunda linha. A conferência é fail-open: se ela
    # falhar, o evento grava (nunca perder ocorrência por causa do
    # dedupe). As gravações do próprio servidor não passam por aqui.
    duplicado = _fundacao_segura(
        "conferir duplicata de evento",
        fundacao_store.evento_recente_identico,
        funil_id, evento.evento, evento.origem, dados, utms)
    if not duplicado:
        _fundacao_segura(
            "evento", fundacao_store.registrar_evento,
            funil_id, evento.evento, evento.origem, dados, utms,
        )
    return {"status": "ok", "funil_id": funil_id}


class LeadQuiz(BaseModel):
    funil_id: str = Field(default="", max_length=64)
    nome: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=120)
    whatsapp: str = Field(default="", max_length=30)
    origem: str = Field(default="", max_length=40)
    respostas: dict = Field(default_factory=dict)
    utms: dict = Field(default_factory=dict)
    consentimento: bool = False

    @model_validator(mode="after")
    def _contato_e_consentimento(self):
        if not self.consentimento:
            raise ValueError(
                "Para salvar seu contato, confirme a autorização de uso."
            )
        email = (self.email or "").strip()
        whats = re.sub(r"\D", "", self.whatsapp or "")
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("E-mail inválido.")
        if whats and not 10 <= len(whats) <= 13:
            raise ValueError("WhatsApp inválido. Use DDD + número.")
        if not email and not whats:
            raise ValueError("Informe e-mail ou WhatsApp.")
        return self


@app.post("/leads")
def capturar_lead(lead: LeadQuiz):
    """Contato opcional do quiz/amostra, só com consentimento (LGPD)."""
    funil_id = _funil_id_valido(lead.funil_id)
    respostas = {
        k: str(v)[:80]
        for k, v in (lead.respostas or {}).items()
        if isinstance(k, str) and len(k) <= 40
    }
    texto_consentimento = (
        LEAD_CONSENTIMENTO_TEXTO_EN if lead.origem in _ORIGENS_EN
        else _CONSENTIMENTO_TEXTO)
    try:
        lead_id = fundacao_store.salvar_lead(
            lead.nome, lead.email, lead.whatsapp, lead.origem,
            respostas, _utms_limpos(lead.utms), True,
            texto_consentimento, funil_id,
        )
    except Exception as exc:
        print(f"ERRO ao salvar lead: {type(exc).__name__}")
        raise HTTPException(
            status_code=503,
            detail="Não consegui salvar agora. Tente de novo em instantes.",
        )
    _fundacao_segura(
        "evento lead", fundacao_store.registrar_evento,
        funil_id, "lead_capturado", lead.origem, {}, _utms_limpos(lead.utms),
    )
    # LEAD-1: no-op enquanto a flag estiver desligada (padrao).
    _lead1_talvez_enviar_amostra(lead, lead_id)
    return {"status": "ok", "funil_id": funil_id, "lead_id": lead_id}


_SEM_CACHE_HTML = {"Cache-Control": "no-cache, must-revalidate"}

@app.get("/")
def carregar_site():
    # Vertente de Serviços (prévia de implementação, 21/12/2026):
    # a raiz vira a CASA (site principal) e o gerador pós-compra
    # migra para /gerar (alternativa A do P8 — ver desenho da
    # vertente). E-mails antigos que apontam para a raiz encontram
    # o acesso "Já comprei — gerar minha planilha" no bloco S7 da
    # casa, a um clique do gerador.
    return FileResponse("vertente.html", headers=_SEM_CACHE_HTML)


@app.get("/gerar")
def carregar_gerador():
    # Página de geração pós-compra (a antiga raiz, conteúdo
    # idêntico): formulário em 4 etapas, rascunho e downloads.
    # Ferramenta pós-compra: fora do sitemap e do índice (robots).
    return FileResponse("gerar.html", headers=_SEM_CACHE_HTML)


@app.get("/sitemap.xml")
def sitemap_xml():
    """Sitemap bilingue com alternates hreflang (SEO, 17/12/2026)."""
    return FileResponse("sitemap.xml", media_type="application/xml",
                        headers=_SEM_CACHE_HTML)


@app.get("/robots.txt")
def robots_txt():
    """Robots: libera o site, bloqueia admin/bonus, declara o sitemap."""
    return FileResponse("robots.txt", media_type="text/plain",
                        headers=_SEM_CACHE_HTML)

@app.get("/admin/foto-corrida.jpg")
def admin_foto_corrida():
    """Foto do Raul correndo, usada na tela de login do painel.

    O binário não vai para o Git pelo conector; o repo guarda o .b64
    e a foto é gerada na primeira requisição (mesmo padrão do PDF
    de amostra). Foto pública de prova, sem dado de aluno.
    """
    import base64

    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, "admin-corrida.jpg")
    if not os.path.exists(caminho):
        with open(caminho + ".b64", "r", encoding="ascii") as f:
            dados = base64.b64decode(f.read())
        with open(caminho, "wb") as f:
            f.write(dados)
    return FileResponse(caminho, media_type="image/jpeg")

@app.get("/admin/foto-quem-monta.jpg")
def admin_foto_quem_monta():
    """Segunda foto limpa da /venda (sem repetir a do hero)."""
    import base64
    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, "foto-quem-monta.jpg")
    if not os.path.exists(caminho):
        with open(caminho + ".b64", "r", encoding="ascii") as f:
            dados = base64.b64decode(f.read())
        with open(caminho, "wb") as f:
            f.write(dados)
    return FileResponse(caminho, media_type="image/jpeg")


@app.get("/admin/logo-clara.png")
def admin_logo_clara():
    """Versão clara da logo para o fundo azul-marinho do login."""
    import base64

    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, "logo-admin.png")
    if not os.path.exists(caminho):
        with open(caminho + ".b64", "r", encoding="ascii") as f:
            dados = base64.b64decode(f.read())
        with open(caminho, "wb") as f:
            f.write(dados)
    return FileResponse(caminho, media_type="image/png")

@app.get("/logo.png")
def carregar_logo():
    return FileResponse("RAUL ROMÃO PNG 2.png")


@app.get("/og-venda.jpg")
def og_venda():
    """Imagem de compartilhamento da /venda (b64 no repo, como as miniaturas)."""
    import base64
    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, "og-venda.jpg")
    if not os.path.exists(caminho):
        with open(caminho + ".b64", "r", encoding="ascii") as f:
            dados = base64.b64decode(f.read())
        with open(caminho, "wb") as f:
            f.write(dados)
    return FileResponse(caminho, media_type="image/jpeg")

@app.get("/og-en.jpg")
def og_en():
    """English sharing image 1200x630 (b64 in repo, like og-venda)."""
    import base64
    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, "og-en.jpg")
    if not os.path.exists(caminho):
        with open(caminho + ".b64", "r", encoding="ascii") as f:
            dados = base64.b64decode(f.read())
        with open(caminho, "wb") as f:
            f.write(dados)
    return FileResponse(caminho, media_type="image/jpeg")

def _garantir_arquivo_b64(nome):
    """Materializa um ativo guardado como .b64 no repo, sem sombra.

    Item 3 (18/12/2026): o padrão antigo ("se o arquivo existe,
    serve ele") fazia um binário velho já materializado sombrear o
    .b64 novo para sempre — atualizar o exemplo público no repo não
    mudava o que a rota servia. Agora o arquivo em disco é conferido
    contra o .b64 a cada chamada e redecodificado se divergir.
    """
    import base64

    pasta = os.path.dirname(os.path.abspath(__file__))
    caminho = os.path.join(pasta, nome)
    with open(caminho + ".b64", "r", encoding="ascii") as f:
        dados = base64.b64decode(f.read())
    atual = None
    if os.path.exists(caminho):
        with open(caminho, "rb") as f:
            atual = f.read()
    if atual != dados:
        with open(caminho, "wb") as f:
            f.write(dados)
    return caminho


@app.get("/miniatura-pdf.jpg")
@app.get("/miniatura-ebook.jpg")
def miniatura_produto(request: Request):
    """Miniatura real do PDF/e-book para a /venda (b64 no repo)."""
    nome = "miniatura-ebook.jpg" if "ebook" in request.url.path else "miniatura-pdf.jpg"
    return FileResponse(_garantir_arquivo_b64(nome),
                        media_type="image/jpeg")


@app.get("/admin/foto-corrida.avif")
@app.get("/admin/foto-corrida.webp")
def admin_foto_corrida_moderna(request: Request):
    """Versões AVIF/WebP da foto do herói da /venda (Lote MC-A, 23/12/2026).

    A foto é o elemento LCP mobile da /venda: o JPEG de 204.220 B fazia a
    fase de carga do LCP estourar em rede lenta simulada. Mesma foto,
    mesmas dimensões (850x630), codificações modernas servidas via
    <picture> na venda.html: AVIF 81.624 B (libaom crf30, PSNR 33,6 dB)
    e WebP 126.636 B (q80, PSNR 34,8 dB); o JPEG original segue como
    fallback e continua servindo o login do painel. B64 no repo, padrão
    _garantir_arquivo_b64.
    """
    nome = ("foto-corrida.avif" if request.url.path.endswith(".avif")
            else "foto-corrida.webp")
    return FileResponse(_garantir_arquivo_b64(nome),
                        media_type="image/avif" if nome.endswith(".avif")
                        else "image/webp")


@app.get("/logo-vertente.png")
def logo_vertente():
    """Logo branca oficial da vertente (cabeçalho/bloco do Ciclo/
    rodapé da casa). B64 no repo, padrão _garantir_arquivo_b64."""
    return FileResponse(_garantir_arquivo_b64("logo-vertente.png"),
                        media_type="image/png")


@app.get("/foto-heroi.jpg")
def foto_heroi():
    """Foto oficial do herói da vertente: corpo inteiro com a
    medalha da maratona de São Paulo (PB 2:56:12)."""
    return FileResponse(_garantir_arquivo_b64("foto-heroi.jpg"),
                        media_type="image/jpeg")


@app.get("/foto-bio.jpg")
def foto_bio():
    """Foto oficial da bio da vertente: medalha dos 42 km de perto."""
    return FileResponse(_garantir_arquivo_b64("foto-bio.jpg"),
                        media_type="image/jpeg")

@app.get("/anuncio-demo-v5.mp4")
def anuncio_demo_v5():
    """Pacote da Virada (prévia 23/12/2026, publicado 23/12/2026):
    vídeo do anúncio-demo v5 (o produto se demonstrando em tela,
    30 s, com trilha), servido sob demanda — a /venda e a /en só o
    referenciam atrás da fachada com poster, então o arquivo NÃO
    entra no carregamento inicial. Decisão D1 do Raul (23/12/2026):
    o arquivo SERVIDO no toque é o encode web 720p
    (anuncio-demo-v5-web.mp4, 4.450.245 bytes, ~1,19 Mbps, H.264
    CRF 26 + AAC 96k, faststart) — o master aprovado de 22.367.028
    bytes (~5,96 Mbps) travava em rede lenta (0,6–0,7 s tocados em
    6 s no perfil Slow 4G medido na prévia) e segue como
    arquivo-mestre, intocado, fora do repo."""
    return FileResponse(
        "anuncio-demo-v5-web.mp4", media_type="video/mp4",
        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/poster-demo-v5.jpg")
def poster_demo_v5():
    """Poster do anúncio-demo v5: o quadro de 0,5 s do próprio vídeo
    (a página no celular, do quiz à Semana 1), 720 px de largura —
    é a imagem que a fachada mostra antes do toque."""
    return FileResponse(
        "poster-demo-v5.jpg", media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/inter.css")
def css_inter():
    """B-DS3 (Bloco 1, pacote v3): @font-face da Inter auto-hospedada
    para as paginas publicas fora do site.css (en, quiz-en,
    calculadoras, comparativo) — tipografia unica na vitrine.
    Os faces sao os mesmos do site.src.css (trava confere)."""
    return FileResponse(
        "inter.css", media_type="text/css",
        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/site.css")
def css_vitrine():
    """F1 (Fase 3, 2026-12-19): CSS compilado local da vitrine PT.

    Gerado por build_site_css.py (Tailwind CLI sobre venda.html +
    gerar.html + vertente.html); as paginas referenciam
    /site.css?v=<hash do arquivo>, entao o cache de 1 dia nunca
    serve CSS velho com nome novo.
    """
    return FileResponse(
        "site.css", media_type="text/css",
        headers={"Cache-Control": "public, max-age=86400"})


_FONTES_WEB = {"inter-latin.woff2", "inter-latin-ext.woff2"}


@app.get("/fonts/{nome}")
def fonte_web(nome: str):
    """F1: Inter variavel auto-hospedada (os mesmos woff2 do Google).

    Lista branca fechada: so os dois subsets versionados como .b64
    (padrao da casa, materializados por _garantir_arquivo_b64, sem
    sombra). Qualquer outro nome e 404.
    """
    if nome not in _FONTES_WEB:
        raise HTTPException(status_code=404)
    return FileResponse(
        _garantir_arquivo_b64(f"fonts/{nome}"), media_type="font/woff2",
        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/venda")
def pagina_venda():
    # Página de vendas reformulada (Fase 0): promessa estreita, mecanismo
    # de personalização e CTA principal para o quiz — não mais checkout frio.
    return FileResponse("venda.html", headers=_SEM_CACHE_HTML)


@app.get("/quiz")
def pagina_quiz(request: Request):
    # Caminho único (auditoria 12/12): existiam dois quizzes com
    # experiências diferentes (o /quiz de 7 perguntas e o embutido
    # da /venda com amostra real). O /quiz agora leva ao quiz
    # embutido, preservando UTMs para a medição não quebrar.
    destino = "/venda"
    if request.url.query:
        destino += "?" + request.url.query
    destino += "#quiz-embutido"
    return _RedirectResponse(destino, status_code=307,
                             headers=_SEM_CACHE_HTML)


def _garantir_amostra_pdf():
    """Garante o PDF de exemplo a partir do .b64 do repo.

    O .pdf é binário e não vai para o Git pelo conector; o repositório
    guarda só o .b64 (como as fontes DejaVu). Sem sombra (item 3):
    um .pdf velho em disco não vence o .b64 atual — ver
    _garantir_arquivo_b64. A frescor do conteúdo é travada por
    tests/test_item3_frescor_pdf_publico.py; a correção, quando ela
    falhar, é rodar gerar_exemplo_publico.py.
    """
    return _garantir_arquivo_b64("amostra-planilha.pdf")


@app.get("/amostra-planilha.pdf")
def amostra_planilha():
    return FileResponse(_garantir_amostra_pdf(), media_type="application/pdf")


@app.get("/comparativo")
def pagina_comparativo():
    """Comparativo honesto: planilha x app x assessoria (sem prova inventada)."""
    return FileResponse("comparativo.html", headers=_SEM_CACHE_HTML)


@app.get("/base-cientifica")
def pagina_base_cientifica():
    """Hub de referências científicas (lote SEO técnico, 22/12/2026):
    a base do motor + o conteúdo publicado com a fonte + o banco de
    temas em estudo, gerado por gerar_base_cientifica.py."""
    return FileResponse("base-cientifica.html", headers=_SEM_CACHE_HTML)


@app.get("/en/scientific-basis")
def pagina_scientific_basis_en():
    """EN mirror of /base-cientifica (same reference set, parity)."""
    _en_ou_404()
    return FileResponse("scientific-basis-en.html", headers=_SEM_CACHE_HTML)


@app.get("/calculadora")
def pagina_calculadora():
    """Calculadora pública pace <-> km/h (isca gratuita, sem cadastro)."""
    return FileResponse("calculadora.html", headers=_SEM_CACHE_HTML)


# ==========================================
# ENGLISH EDITION (live 17/12/2026, authorized by Raul; generation fixed)
# ==========================================
# Rebuilt directly in the official repo from the approved previews
# (17/12/2026), parity rule: same product/quality, only language and
# units change. Post-purchase generation form + real EN PDF wired
# and proven locally (17/12). EN is on by default (render.yaml
# EN_ENABLED=1); EN_ENABLED=0 reverses every /en route to 404.
def _en_ativo():
    return os.environ.get("EN_ENABLED", "1").strip() != "0"


def _en_ou_404():
    if not _en_ativo():
        raise HTTPException(status_code=404, detail="Not found")


@app.get("/en")
def pagina_en():
    _en_ou_404()
    return FileResponse("en.html", headers=_SEM_CACHE_HTML)


@app.get("/en/quiz")
def pagina_quiz_en(request: Request):
    # Item 5/C7 (prévia 23/12/2026): caminho único, espelho do /quiz
    # PT — existiam duas superfícies de quiz EN vivas com o mesmo
    # QUESTIONS duplicado em dois arquivos (en.html e quiz-en.html)
    # e elas já divergiam no resultado ("Week 1 Challenge" x
    # "Week 1 sample"). O /en/quiz leva ao quiz embutido do /en,
    # preservando a query (UTMs) para a medição não quebrar. O
    # arquivo quiz-en.html fica no repo como legado sem rota.
    _en_ou_404()
    destino = "/en"
    if request.url.query:
        destino += "?" + request.url.query
    destino += "#quiz"
    return _RedirectResponse(destino, status_code=307,
                             headers=_SEM_CACHE_HTML)


# F5 (Auditoria Técnica 31/12/2026): URLs EN montadas por analogia
# com os slugs PT — /en/venda e /en/calculadora — caíam em 404
# (JSON cru para quem não pede HTML; página 404 amigável para o
# navegador, mas beco sem saída nos dois casos). Os destinos reais
# são /en (a venda EN, com o quiz embutido) e /en/calculator.
# Correção no MESMO padrão dos aliases que já existem (/quiz e
# /en/quiz acima): redirect 307 temporário, query preservada
# (UTMs/medição não quebram) e _en_ou_404() — com EN_ENABLED=0 os
# aliases revertem a 404 como toda rota /en. A página 404 amigável
# bilíngue (E404) NÃO muda: ela já cobre as rotas que não existem;
# o que faltava era estas duas formas terem destino.
@app.get("/en/venda")
def pagina_venda_alias_en(request: Request):
    _en_ou_404()
    destino = "/en"
    if request.url.query:
        destino += "?" + request.url.query
    return _RedirectResponse(destino, status_code=307,
                             headers=_SEM_CACHE_HTML)


@app.get("/en/calculadora")
def pagina_calculadora_alias_en(request: Request):
    _en_ou_404()
    destino = "/en/calculator"
    if request.url.query:
        destino += "?" + request.url.query
    return _RedirectResponse(destino, status_code=307,
                             headers=_SEM_CACHE_HTML)


# Bloco 4: páginas legais completas PT×EN (privacidade e termos).
# Redação factual do que o sistema faz, candidata à palavra do
# Raul — os resumos que já existiam nos rodapés viram o resumo
# destas páginas, ligadas daqui.
@app.get("/privacidade")
def pagina_privacidade():
    return FileResponse("privacidade.html", headers=_SEM_CACHE_HTML)


@app.get("/termos")
def pagina_termos():
    return FileResponse("termos.html", headers=_SEM_CACHE_HTML)


@app.get("/en/privacy")
def pagina_privacidade_en():
    _en_ou_404()
    return FileResponse("privacy-en.html", headers=_SEM_CACHE_HTML)


@app.get("/en/terms")
def pagina_termos_en():
    _en_ou_404()
    return FileResponse("terms-en.html", headers=_SEM_CACHE_HTML)


@app.get("/en/calculator")
def pagina_calculadora_en():
    _en_ou_404()
    return FileResponse("calculadora-en.html", headers=_SEM_CACHE_HTML)


_EN_GOAL = {"5k": "5 km", "10k": "10 km", "15k": "15 km",
            "half": "21 km", "marathon": "42 km"}
_EN_LEVEL = {"beginner": "iniciante", "intermediate": "intermediario",
             "advanced": "avancado"}
_EN_ROUTINE = {"returning": "parado", "light": "leve",
               "moderate": "moderada", "strong": "forte",
               "intense": "intensa", "six": "alta6", "seven": "alta7"}
_EN_DAY = {"Mon": "Segunda", "Tue": "Terça", "Wed": "Quarta",
           "Thu": "Quinta", "Fri": "Sexta", "Sat": "Sábado",
           "Sun": "Domingo"}
_EN_PAIN = {"none": "nenhuma", "past": "passada", "current": "atual"}
_EN_YEARS = {"starting": "comecando", "under_6m": "menos_6m",
             "6m_2y": "6m_2a", "2y_5y": "2a_5a", "over_5y": "mais_5a"}
_EN_STRENGTH = {"none": "nao", "sometimes": "vezes", "once": "1x",
                "twice_plus": "2x_mais"}


@app.post("/en/sample")
async def amostra_en(request: Request):
    """Free Week 1 sample in English, same engine as POST /amostra."""
    _en_ou_404()
    try:
        dados = await request.json()
    except Exception:
        raise HTTPException(status_code=422,
                            detail="Invalid request body.")
    if not isinstance(dados, dict):
        raise HTTPException(status_code=422,
                            detail="Invalid request body.")
    idade = dados.get("age")
    if idade == "under_18":
        raise HTTPException(
            status_code=422,
            detail="The Personalized Running Plan is for runners "
                   "18 and over.")
    if idade not in ("18_29", "30_39", "40_49", "50_59", "60_plus"):
        raise HTTPException(
            status_code=422,
            detail="Please tell us your age range: the plan is for "
                   "runners 18 and over.")
    try:
        respostas = RespostasQuizCurto(
            objetivo=_EN_GOAL[dados["goal"]],
            nivel=_EN_LEVEL[dados["level"]],
            rotina=_EN_ROUTINE[dados["routine"]],
            dias_treino=[_EN_DAY[d] for d in dados.get("days") or []],
            dor=_EN_PAIN[dados["pain"]],
            idade_faixa="60_mais" if idade == "60_plus" else idade,
            anos_corrida=_EN_YEARS.get(dados.get("years") or ""),
            fortalecimento=_EN_STRENGTH.get(dados.get("strength") or ""),
            tempo_distancia=_EN_GOAL.get(dados.get("time_distance") or ""),
            tempo_recente=dados.get("time_recent"),
            # F-1 (Avaliação Funil 22/12): o funil do VISITANTE entra
            # na amostra — sem isto gerar_amostra cunhava um UUID
            # aleatório por amostra e o evento/checkout EN nunca
            # encadeavam com quiz_iniciado/quiz_concluido do mesmo
            # visitante (checkout saía com utm_content=en-sem-funil).
            funil_id=_funil_id_valido(dados.get("funil_id")),
            idioma="en",
            # Item 5/A3 (23/12/2026): as UTMs do visitante EN chegam
            # no corpo e entram no modelo — sem isto o evento
            # amostra_gerada EN nascia sempre sem origem de campanha
            # (o cliente nem enviava e o handler nem repassava).
            utms=_utms_limpos(dados.get("utms") or {}),
        )
    except (KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=422,
            detail="Please check your answers: training days must "
                   "match your routine, and a recent time needs its "
                   "distance (or leave both blank).")
    from i18n_en import km_to_mi, localize
    amostra = gerar_amostra(respostas)
    resultado = localize(amostra)

    def _km_para_mi(obj):
        if isinstance(obj, dict):
            novo = {}
            for chave, valor in obj.items():
                if chave.endswith("_km") and isinstance(
                        valor, (int, float)):
                    novo[chave[:-3] + "_mi"] = round(
                        km_to_mi(float(valor)), 2)
                else:
                    novo[chave] = _km_para_mi(valor)
            return novo
        if isinstance(obj, list):
            return [_km_para_mi(v) for v in obj]
        return obj

    resultado = _km_para_mi(resultado)
    semana = resultado.get("semana") or {}
    if "volume_visivel_mi" in semana:
        semana["volume_visible_mi"] = semana.pop("volume_visivel_mi")
    elif "volume_visivel_km" in semana:
        semana["volume_visible_mi"] = round(
            km_to_mi(float(semana.pop("volume_visivel_km"))), 2)
    # Official EN checkout (Hotmart EN, US$39, checkoutMode=10 shows
    # the 15-day guarantee seal). EN never falls into the BR checkout.
    # MED-EN (Bloco 1, pacote v3): UTM no checkout da amostra EN,
    # espelhando o PT (utm_campaign=quiz_embutido + funil no content).
    # Lote Correções do Funil (30/12/2026): a origem real capturada
    # é propagada como no PT (_utm_checkout) — sem origem, os
    # defaults históricos permanecem.
    resultado["checkout_url"] = (
        "https://pay.hotmart.com/D109028906H?off=v4tn6czs&checkoutMode=10&"
        + _utm_checkout(dados.get("utms"),
                        str(resultado.get("funil_id")
                            or "en-sem-funil")[:64]))
    resultado["checkout_status"] = "hotmart_en_active"
    # Item 5/B3 (23/12/2026): o motor monta a whatsapp_url com a
    # mensagem em PT; a amostra EN removia a URL e o resultado EN
    # perdia o botão de dúvida que o PT tem. Agora ela substitui a
    # URL pela mesma conversa com a mensagem em inglês.
    resultado["whatsapp_url"] = (
        "https://wa.me/5562981045600?text=" + _urlquote(
            "Hi, Raul! I took the quiz on the Personalized Running "
            "Plan page, saw my sample week and I have a question."))
    # Lote Correções Potencialização (C-4/R-2): o evento
    # amostra_gerada NÃO é registrado aqui — gerar_amostra já o
    # grava uma vez via _registrar_evento_amostra (com o funil_id
    # resolvido pela sessão), e este handler gravava uma SEGUNDA
    # vez com o id cru (ou "en-sem-funil"), duplicando toda amostra
    # EN no funil e no painel. Fica só o registro do gerador
    # compartilhado, como no PT.
    return resultado


@app.get("/exemplo")
@app.get("/exemplo.pdf")
def exemplo_planilha():
    """PDF de exemplo compartilhável (mesmo arquivo da amostra pública)."""
    return FileResponse(
        _garantir_amostra_pdf(), media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="Exemplo_Planilha_RaulRomao.pdf"'})


# Exemplo público EN (item 3 da nova fila, 18/12/2026): espelho das
# rotas PT acima — mesmo caso canônico, mesmo mecanismo
# anti-sombreamento, guarda _en_ou_404() das demais rotas EN. A
# frescor é travada por tests/test_item3_frescor_pdf_publico.py; a
# correção, quando ela falhar, é rodar gerar_exemplo_publico.py
# (regenera PT e EN juntos, fonte única do caso).
@app.get("/en/example")
@app.get("/en/example.pdf")
def exemplo_planilha_en():
    """Full example plan PDF (EN mirror of /exemplo)."""
    _en_ou_404()
    return FileResponse(
        _garantir_arquivo_b64("sample-plan-en.pdf"),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="Sample_Plan_RaulRomao.pdf"'})


@app.get("/sample-plan-en.pdf")
def amostra_planilha_en():
    _en_ou_404()
    return FileResponse(
        _garantir_arquivo_b64("sample-plan-en.pdf"),
        media_type="application/pdf")


@app.get("/miniatura-pdf-en.jpg")
def miniatura_pdf_en():
    """Real first-page thumbnail of the EN example PDF (for /en)."""
    _en_ou_404()
    return FileResponse(
        _garantir_arquivo_b64("miniatura-pdf-en.jpg"),
        media_type="image/jpeg")

# ==========================================
# CONSTANTES DO MOTOR (decisões de treino)
# ==========================================
# Valores conservadores, documentados no README para validação do
# treinador. Manter sincronizado com calculadora-paces/app.py, que tem
# as mesmas constantes (o motor é duplicado nos dois apps; a unificação
# num pacote evolution_core é um próximo passo — ver README).
# Pace plausível por distância (min/km): 2:30 (próximo do recorde
# mundial) a 12:00 (trote lento). Fora disso o tempo é rejeitado (F5).
PACE_MIN_SEG_KM = 150   # 2:30 min/km
PACE_MAX_SEG_KM = 720   # 12:00 min/km
# Prazo mínimo (semanas) entre hoje e a prova, por distância (F9).
# Maratona 13 (auditoria 16/12): declarado 12, mas o ciclo exibido
# (ceil dias/7, alinhado a semana da prova) virava 13 conforme o dia
# da semana -- declaracao e validacao agora dizem o mesmo numero.
PRAZO_MINIMO_SEMANAS = {"3 km": 4, "5 km": 4, "10 km": 4, "15 km": 8, "21 km": 8, "42 km": 13}
# Teto de volume semanal (km/sem) por nível — a progressão nunca
# passa disso, mesmo com a multiplicação de 1,15/1,25 (F4).
TETO_VOLUME_SEMANAL = {"Iniciante": 80, "Intermediário": 120, "Avançado": 160}
# Teto do treino longo num único dia (km), por distância da prova (F4).
TETO_LONGAO_KM = {"3 km": 10, "5 km": 12, "10 km": 18, "15 km": 22, "21 km": 24, "42 km": 34}
# Dor atual / pausa recente reduzem o longo em TODAS as distancias
# (auditoria 16/12: meia performance com dor mantinha 24 km, igual
# sem dor, porque o teto so era aplicado na maratona). Geracao
# unica nao acompanha a dor: o teto nasce menor e o aviso diz.
TETO_LONGAO_DOR_KM = {"3 km": 7, "5 km": 10, "10 km": 15, "15 km": 18, "21 km": 20, "42 km": 18}
TETO_LONGAO_PAUSA_KM = {"3 km": 8, "5 km": 11, "10 km": 16, "15 km": 19, "21 km": 21, "42 km": 24}
# Teto de uma sessão de qualidade (km no dia): sem isso, em semanas de
# volume alto o dia de qualidade vira um segundo longão disfarçado
# (teste do motor 11/12: segunda de 21 km + terça de 18 km).
TETO_SESSAO_QUALIDADE_KM = {"3 km": 9, "5 km": 10, "10 km": 12, "15 km": 14, "21 km": 15, "42 km": 18}
# Metodologia 80/20 (regra do Raul, 11/12): no máximo 20% do volume
# semanal em intensidade de qualidade — parte principal dos estímulos
# + bloco em pace de prova do longo específico. Aquecimento,
# desaquecimento, rodagens e longão leve contam nos 80% leves.
# Frequência: 2 estímulos/semana só com 5+ dias de treino; com 4 dias
# ou menos, UM estímulo, dimensionado dentro do orçamento de 20%.
FRACAO_QUALIDADE_MAXIMA = 0.20
# Tetos Daniels por zona (% do volume semanal): T limiar, I VO2, R repetição.
TETO_DOSE_ZONA = {"T": 0.10, "I": 0.08, "R": 0.05}
FRACAO_LONGAO_MAXIMA = 0.30
DURACAO_LONGAO_MAX_MIN = 165  # 2h45 no pace leve da pessoa
DIAS_MINIMOS_DOIS_ESTIMULOS = 5
# A planilha exibe no máximo 24 semanas; ciclos mais longos mostram as
# 24 primeiras e avisam que uma nova planilha deve ser gerada quando
# faltarem 24 semanas para a prova. O polimento é sempre relativo à
# data real da prova, nunca à 24ª semana exibida (F1).
MAX_SEMANAS_EXIBIDAS = 24
# Níveis de experiência aceitos (comparação EXATA — sem substring, para
# que "Não sou Iniciante" não passe; inclui os rótulos com sufixo que o
# formulário do site e a calculadora enviam) (F11).
NIVEIS_EXPERIENCIA = (
    "Iniciante", "Iniciante (Completar a Prova)", "Iniciante (Foco em Concluir)",
    "Intermediário", "Intermediário (Melhorar Tempo)",
    "Avançado", "Avançado (Alta Performance)",
)

distancias = {"3 km": 3, "5 km": 5, "10 km": 10, "15 km": 15, "21 km": 21.097, "42 km": 42.195}
dias_semana_ordem = {"Segunda": 0, "Terça": 1, "Quarta": 2, "Quinta": 3, "Sexta": 4, "Sábado": 5, "Domingo": 6}

# ==========================================
# FUNÇÕES MATEMÁTICAS
# ==========================================
def converter_para_minutos(tempo_str):
    """Converte um tempo para minutos (float).

    Formatos aceitos (F6 — validação estrita):
    - "MM:SS" (ex.: "50:00") e "HH:MM:SS" (ex.: "1:23:45");
    - só dígitos, no formato compacto do app ("5000" = 50:00,
      "12345" = 1:23:45, "50" = 50 min).
    Regras: segundos e minutos de 00 a 59, sem sinal de menos, sem
    ponto/vírgula decimal (nada de "50.5" virando 50:05) e sem partes
    vazias. Qualquer outra coisa levanta ValueError.
    """
    t = str(tempo_str).strip()
    if not t or "-" in t or "." in t or "," in t:
        raise ValueError(f"Tempo inválido: {tempo_str!r}")
    if ":" in t:
        partes = t.split(":")
        if len(partes) not in (2, 3) or not all(p.isdigit() for p in partes):
            raise ValueError(f"Tempo inválido: {tempo_str!r}")
        nums = [int(p) for p in partes]
        if len(nums) == 2:
            # MM:SS — os minutos não têm teto (ex.: "600:00" = 600 min);
            # só os segundos vão de 00 a 59.
            horas, minutos, segundos = 0, nums[0], nums[1]
            if not 0 <= segundos <= 59:
                raise ValueError(f"Tempo inválido: {tempo_str!r}")
        else:
            # HH:MM:SS — minutos e segundos de 00 a 59.
            horas, minutos, segundos = nums
            if not (0 <= segundos <= 59 and 0 <= minutos <= 59):
                raise ValueError(f"Tempo inválido: {tempo_str!r}")
        return horas * 60 + minutos + segundos / 60
    if not t.isdigit() or len(t) > 6:
        raise ValueError(f"Tempo inválido: {tempo_str!r}")
    if len(t) <= 2:
        return float(t)
    if len(t) == 3:
        partes = [t[0], t[1:]]            # M:SS
    elif len(t) == 4:
        partes = [t[:2], t[2:]]           # MM:SS
    elif len(t) == 5:
        partes = [t[0], t[1:3], t[3:]]    # H:MM:SS
    else:
        partes = [t[:2], t[2:4], t[4:]]   # HH:MM:SS
    nums = [int(p) for p in partes]
    if len(nums) == 2:
        horas, minutos, segundos = 0, nums[0], nums[1]
        if not 0 <= segundos <= 59:
            raise ValueError(f"Tempo inválido: {tempo_str!r}")
    else:
        horas, minutos, segundos = nums
        if not (0 <= segundos <= 59 and 0 <= minutos <= 59):
            raise ValueError(f"Tempo inválido: {tempo_str!r}")
    return horas * 60 + minutos + segundos / 60


def _tempo_legivel(valor):
    """Tempo de prova legível: 91:00/5460 -> 1:31:00; 28:30 fica 28:30."""
    if valor in (None, ""):
        return valor
    txt=str(valor).strip()
    try:
        if ":" not in txt:
            total=int(round(float(txt.replace(",","."))))
        else:
            partes=[int(x) for x in txt.split(":")]
            if len(partes)==3:
                total=partes[0]*3600+partes[1]*60+partes[2]
            elif len(partes)==2:
                total=partes[0]*60+partes[1]
            else:
                return txt
    except Exception:
        return txt
    h, resto=divmod(total,3600); m, seg=divmod(resto,60)
    return f"{h}:{m:02d}:{seg:02d}" if h else f"{m}:{seg:02d}"

def formatar_pace(segundos_totais):
    """Formata segundos como MM:SS (ou H:MM:SS a partir de 60 min).

    Pace negativo é erro de cálculo e levanta ValueError (F5/F10).
    """
    if segundos_totais < 0:
        raise ValueError("Pace negativo — tempo alvo/atual inválido.")
    s_int = int(round(segundos_totais))
    h, resto = divmod(s_int, 3600)
    m, s = divmod(resto, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

def fmt_km(valor):
    """Km para exibição: no máximo 1 casa, vírgula decimal, sem
    resíduo de float (o defeito "1.2000000000000002km" da auditoria
    de 12/12). Inteiro sai sem casa: 3 -> "3"; 1.25 -> "1,3"."""
    v = round(float(valor), 1)
    if v == int(v):
        return str(int(v))
    return f"{v:.1f}".replace(".", ",")


def erro_tempo(tempo_str, dist_nome, rotulo):
    """Devolve a mensagem de erro se o tempo for inválido para a
    distância, ou None se estiver válido.

    Valida o formato (converter_para_minutos) e a plausibilidade do
    pace: entre 2:30 e 12:00 min/km (F5). Sem distância conhecida, usa
    o intervalo global antigo (3–600 min) como fallback.
    """
    try:
        minutos = converter_para_minutos(tempo_str)
    except (ValueError, TypeError):
        return f"{rotulo} inválido. Use o formato MM:SS (ex.: 50:00)."
    dist_km = distancias.get(dist_nome)
    if dist_km is None:
        if not 3 <= minutos <= 600:
            return f"{rotulo} deve estar entre 3 e 600 minutos."
        return None
    pace = (minutos / dist_km) * 60
    if pace < PACE_MIN_SEG_KM or pace > PACE_MAX_SEG_KM:
        return (
            f"{rotulo} fora do plausível para {dist_nome}: pace de "
            f"{formatar_pace(pace)} min/km "
            f"(aceito entre 2:30 e 12:00 min/km)."
        )
    return None

# O Formulário que o Bubble vai mandar pra gente
class FichaAluno(BaseModel):
    # B1 — limites máximos (o nome também alimenta o cabeçalho
    # Content-Disposition; o código nunca passa de 32 caracteres).
    codigo_acesso: str = Field(max_length=32)
    nome: str = Field(max_length=80)
    distancia: str
    tempo_atual: str
    tempo_alvo: str
    experiencia: str
    volume_semanal: int
    data_prova: str
    dias_treino: list[str]
    dia_longo: str
    dor_atual: bool = False  # dor hoje: progressão conservadora no motor
    funil_id: str = Field(default="", max_length=64)  # Fase 0: liga quiz/amostra/checkout/plano
    # Lastro/perfil (11/12): opcionais p/ compatibilidade; alimentam
    # perfil, metodologia indicada e ajuste conservador por idade.
    idade: int | None = Field(default=None, ge=10, le=90)  # trava 18+ no validador; obrigatória nas portas (conferir/gerar)
    anos_corrida: Literal["comecando", "menos_6m", "6m_2a", "2a_5a", "mais_5a"] | None = None
    fortalecimento: Literal["nao", "vezes", "1x", "2x_mais"] | None = None
    lesao_12m: Literal["nao", "voltou", "com_dor"] | None = None
    maior_distancia: Literal["ate_5km", "10km", "15_21km", "maratona_mais"] | None = None
    regularidade: Literal["parado", "metade", "quase_todas"] | None = None
    metodologia_escolhida: Literal["base", "evolucao", "experiente"] | None = None
    # Enriquecimento do cérebro (16/12): opcionais, compatíveis com
    # fichas antigas. Alimentam trava de pico, dor diferenciada,
    # calor, retorno pós-pausa e aderência — sem bloquear a geração.
    maior_sessao_30d_km: float | None = Field(default=None, ge=1, le=60)
    tipo_dor: Literal["nenhuma", "tendinea", "ossea_focal", "muscular", "outra"] | None = None
    dor_escala: int | None = Field(default=None, ge=0, le=10)
    calor_prova: Literal["ameno", "quente", "muito_quente"] | None = None
    # Fase 1, Lote 2 (L6/L7, prévia 17/12): opcionais, padrão None =
    # comportamento legado idêntico. Terreno predominante declarado
    # (sem altimetria real: efeito conservador em tempo estimado,
    # estímulo textual de subida e orientação — nunca dose/pace).
    terreno: Literal["plano", "ondulado", "montanhoso", "esteira"] | None = None
    # Tempo máximo por sessão (min): trava sobre a duração ESTIMADA
    # do exibido; o do longo, se ausente, herda o geral.
    tempo_max_sessao_min: int | None = Field(default=None, ge=20, le=300)
    tempo_max_longo_min: int | None = Field(default=None, ge=20, le=400)
    pausa_recente: Literal["nenhuma", "ate_7d", "7_14d", "mais_14d", "doenca"] | None = None
    horario_treino: str = Field(default="06:00", max_length=5)  # hora do calendário .ics
    # Triagem de saúde C1 (publicada em 30/12/2026): opcional no
    # modelo; quem exige é a porta de geração, e só quando
    # TRIAGEM_GERACAO_MODO está ligada. Sem a flag, a ficha sem
    # triagem gera exatamente como sempre gerou.
    triagem: triagem_saude.RespostasTriagem | None = None

    @field_validator("idade")
    @classmethod
    def _idade_maioridade(cls, v):
        # B1 (auditoria 16/12): produto para maiores de 18 anos.
        # Menor não gera planilha nem amostra paga; mensagem clara em
        # vez de erro genérico de faixa.
        if v is not None and v < 18:
            raise ValueError(
                "A Planilha Personalizada é para maiores de 18 anos. "
                "Se você tem menos de 18, peça a um responsável para "
                "falar com o Raul no WhatsApp antes de comprar.")
        if v is not None and v > 90:
            raise ValueError("Confira a idade informada.")
        return v

    @field_validator("horario_treino")
    @classmethod
    def _horario_valido(cls, v):
        import re as _re
        v = (v or "06:00").strip()
        if not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("Horário de treino inválido. Use HH:MM, ex.: 06:00.")
        return v

    @field_validator("codigo_acesso")
    @classmethod
    def _codigo_nao_vazio(cls, v):
        if not (v or "").strip():
            raise ValueError("Informe o código de acesso recebido na compra.")
        return v.strip()

    @field_validator("nome")
    @classmethod
    def _nome_minimo(cls, v):
        if len((v or "").strip()) < 2:
            raise ValueError("Informe o nome do atleta (ao menos 2 caracteres).")
        return (v or "").strip()

    @field_validator("distancia")
    @classmethod
    def _distancia_valida(cls, v):
        if v not in distancias:
            raise ValueError(
                "Distância inválida. Escolha uma de: " + ", ".join(distancias) + "."
            )
        return v

    @field_validator("tempo_atual", "tempo_alvo")
    @classmethod
    def _tempo_valido(cls, v, info):
        rotulo = "Tempo atual" if info.field_name == "tempo_atual" else "Tempo alvo"
        erro = erro_tempo(v, (info.data or {}).get("distancia"), rotulo)
        if erro:
            raise ValueError(erro)
        return v

    @field_validator("experiencia")
    @classmethod
    def _experiencia_valida(cls, v):
        if v not in NIVEIS_EXPERIENCIA:
            raise ValueError(
                "Experiência inválida. Escolha Iniciante, Intermediário ou Avançado."
            )
        return v

    @field_validator("volume_semanal")
    @classmethod
    def _volume_valido(cls, v):
        if not 5 <= v <= 200:
            raise ValueError("Volume semanal deve estar entre 5 e 200 km/sem.")
        return v

    @field_validator("dias_treino")
    @classmethod
    def _dias_validos(cls, v):
        if not isinstance(v, list) or not 2 <= len(v) <= 7:
            raise ValueError("Escolha de 2 a 7 dias de treino por semana.")
        invalidos = [d for d in v if d not in dias_semana_ordem]
        if invalidos:
            raise ValueError(
                "Dia(s) de treino inválido(s): " + ", ".join(invalidos)
                + ". Use Segunda a Domingo."
            )
        if len(set(v)) != len(v):
            raise ValueError("Os dias de treino não podem se repetir.")
        return v

    @field_validator("data_prova")
    @classmethod
    def _data_valida(cls, v, info):
        try:
            data = datetime.strptime(v, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            raise ValueError(
                "Data da prova inválida. Use o formato AAAA-MM-DD (ex.: 2027-03-07)."
            )
        if data < date.today() + timedelta(days=7):
            raise ValueError("A data da prova deve ser ao menos 7 dias a partir de hoje.")
        # Prazo mínimo por distância (F9): maratona exige mais semanas
        # de preparação que uma prova curta.
        dist_nome = (info.data or {}).get("distancia")
        if dist_nome in PRAZO_MINIMO_SEMANAS:
            minimo = date.today() + timedelta(weeks=PRAZO_MINIMO_SEMANAS[dist_nome])
            if data < minimo:
                raise ValueError(
                    f"Para {dist_nome} a prova precisa ser daqui a pelo menos "
                    f"{PRAZO_MINIMO_SEMANAS[dist_nome]} semanas."
                )
        return v

    @model_validator(mode="after")
    def _dia_longo_em_dias(self):
        if self.dia_longo not in (self.dias_treino or []):
            raise ValueError(
                "O dia do treino longo deve estar entre os dias de treino escolhidos."
            )
        return self

    @model_validator(mode="after")
    def _regras_cruzadas(self):
        # Cada dia de treino precisa de ao menos 1 km: sem isso a soma
        # dos dias não fecha com o volume semanal (F2).
        n_dias = len(self.dias_treino or [])
        if self.volume_semanal < n_dias:
            raise ValueError(
                f"Volume semanal ({self.volume_semanal} km) insuficiente para "
                f"{n_dias} dias de treino (mínimo de 1 km/dia)."
            )
        # O alvo precisa ser mais rápido que o atual (F5).
        try:
            atual = converter_para_minutos(self.tempo_atual)
            alvo = converter_para_minutos(self.tempo_alvo)
        except (ValueError, TypeError):
            return self
        if alvo >= atual:
            raise ValueError(
                "O tempo alvo precisa ser mais rápido que o tempo atual "
                "(um alvo mais lento não gera progressão)."
            )
        return self

# (As constantes distancias/dias_semana_ordem e as funções
# converter_para_minutos/formatar_pace/erro_tempo ficam ANTES da classe
# FichaAluno, pois os validadores usam-nas — ver F11.)

# ==========================================
# FUNÇÕES MATEMÁTICAS (continuação)
# ==========================================
def limpa_texto(texto):
    """Mantida por compatibilidade e para o nome do arquivo do PDF.

    Com o fpdf2 + fonte DejaVu (Unicode), os acentos vão direto para o
    PDF e não precisam mais ser removidos dos textos. O único uso
    restante é o nome do arquivo no cabeçalho Content-Disposition, que
    precisa ser ASCII.
    """
    trocas = {
        "é": "e", "á": "a", "í": "i", "ó": "o", "ú": "u", "ç": "c", "ã": "a", "õ": "o", "ê": "e", "â": "a", "ô": "o",
        "É": "E", "Á": "A", "Í": "I", "Ó": "O", "Ú": "U", "Ç": "C", "Ã": "A", "Õ": "O", "Ê": "E", "Â": "A", "Ô": "O", "–": "-", "—": "-"
    }
    for k, v in trocas.items():
        texto = texto.replace(k, v)
    return texto.encode("latin-1", "replace").decode("latin-1")

def obter_recomendacao_dias(dist_nome, experiencia):
    """Recomendação de frequência semanal — mesmos textos da calculadora.

    Mantida idêntica à `obter_recomendacao_dias` de calculadora-paces/app.py.
    Ver README, seção "Unificação do motor de cálculo", para as
    divergências entre os dois motores e o plano de extrair um pacote
    compartilhado (evolution_core).
    """
    if dist_nome in ["3 km", "5 km", "10 km"]:
        if "Iniciante" in experiencia:
            return "3 dias/semana (base sólida e recuperação articular; referência de volume ~20–35 km/sem)"
        elif "Intermediário" in experiencia:
            return "3 a 4 dias/semana (bom equilíbrio entre estímulo de velocidade e recuperação; referência ~35–55 km/sem)"
        else:
            return "4 a 6 dias/semana (maior frequência para sustentar estímulos de VO2/ritmo sem sobrecarga isolada; referência ~55–80+ km/sem)"
    elif dist_nome in ["15 km", "21 km"]:
        if "Iniciante" in experiencia:
            return "3 a 4 dias/semana (foco em concluir com segurança e progressão gradual do longo; referência ~25–45 km/sem)"
        elif "Intermediário" in experiencia:
            return "4 a 5 dias/semana (melhor distribuição de limiar e longos; referência ~45–70 km/sem)"
        else:
            return "5 a 7 dias/semana (sustentação de volume e ritmo de prova; referência ~70–95+ km/sem)"
    else:
        if "Iniciante" in experiencia:
            return "4 dias/semana (prioridade absoluta em concluir com margem de segurança; referência ~35–55 km/sem)"
        elif "Intermediário" in experiencia:
            return "4 a 5 dias/semana (suporte ao volume de longos e blocos de ritmo; referência ~55–80 km/sem)"
        else:
            return "5 a 7 dias/semana (essencial para metas de performance alta, como buscar sub-3h com volume elevado; referência ~80–110+ km/sem)"

def semanas_polimento_por_distancia(dist_nome):
    # Raul 16/12: meia e maratona tem 4 semanas de polimento
    # JA CONTANDO a semana da prova (pre-requisito, nao encurtar).
    # 5/10/15 km: 2 semanas contando a prova (1 de reducao + prova),
    # que e o taper curto sustentado para distancia curta.
    if dist_nome in ["3 km", "5 km", "10 km", "15 km"]: return 2
    else: return 4

def _recuperacao_km(desc_parte):
    """Km de recuperação leve ENTRE repetições (auditoria 12/12:
    recuperação fora da conta inflava o dia real). Estimativa
    explícita e conservadora a partir do formato escrito:
    distância citada (300m leves) vale como está; retorno/descida
    leve = distância da repetição; recuperação por tempo = trote
    de ~200m (1') a ~400m (2'30"). Contínuo = 0."""
    m = re.search(r"(\d+)x (\d+)m", desc_parte)
    if not m:
        return 0.0
    reps, rep_m = int(m.group(1)), int(m.group(2))
    if reps <= 1:
        return 0.0
    m_rec = re.search(r"c/ (\d+)m (?:leves|leve)", desc_parte)
    if m_rec:
        por_rep = int(m_rec.group(1))
    elif "retorno leve" in desc_parte or "descida leve" in desc_parte:
        por_rep = rep_m
    elif "rec" in desc_parte or "leves entre" in desc_parte or "leve entre" in desc_parte:
        por_rep = 200 if rep_m <= 400 else 300 if rep_m <= 800 else 400
    else:
        return 0.0
    return round((reps - 1) * por_rep / 1000, 2)


_EVIDENCIA_OBJETIVO = {
    "vo2": "Rosenblat et al. (2020); Seiler et al. (2013)",
    "limiar": "Londeree (1997); Haugen et al. (2022); Casado et al. (2023)",
    "ritmo": "Haugen et al. (2022); Daniels (2022)",
    "durabilidade": "Jones (2024); Zanini et al. (2025)",
    "velocidade": "Daniels (2022)",
    "aerobico": "Seiler; Haugen et al. (2022)",
    "forca": "Haugen et al. (2022)",
    "coordenacao": "Daniels (2022)",
    "reatividade": "Daniels (2022)",
    "ativacao": "Daniels (2022)",
}


def _etiqueta_estimulo(objetivo, dist_parte, desc_parte):
    """Etiqueta auditável do banco de estímulos (cérebro especialista).

    Cada estímulo sabe objetivo, nível mínimo, risco, dose e a
    evidência que o sustenta — decisão de carga nunca é caixa-preta.
    """
    risco = 3 if objetivo in ("vo2", "velocidade") and dist_parte >= 4 else \
        2 if objetivo in ("vo2", "limiar", "ritmo", "durabilidade") else 1
    nivel_min = "Intermediário" if objetivo in ("vo2", "velocidade") else "Iniciante"
    return {"objetivo": objetivo, "dose_km": dist_parte, "risco": risco,
            "nivel_minimo": nivel_min,
            "evidencia": _EVIDENCIA_OBJETIVO.get(objetivo, "Daniels (2022)")}


def _estimulo(objetivo, dist_parte, desc_parte, rec_km=None):
    return {"objetivo": objetivo, "dist_parte": dist_parte,
            "desc_parte": desc_parte,
            "etiqueta": _etiqueta_estimulo(objetivo, dist_parte, desc_parte),
            "rec_km": _recuperacao_km(desc_parte) if rec_km is None else rec_km}


# ==========================================
# PERFIL DO CORREDOR + METODOLOGIA (11/12)
# Um motor só, uma régua só (VDOT + 80/20 em faixa + tetos Daniels);
# o perfil muda parâmetros dentro dela. Travas de segurança valem
# mais que pontuação e mais que a preferência da pessoa.
# ==========================================
PERFIS_CORREDOR = {
    "base": {"nome": "Construindo base",
             "metodologia": "Base gradual (lógica Lydiard), com run-walk quando fizer sentido",
             "fracao_qualidade": 0.15, "teto_pico_relativo": 1.5},
    "evolucao": {"nome": "Corredor em evolução",
                 "metodologia": "80/20 com faixa (piramidal na base, polarizado no específico), ritmos e tetos Daniels",
                 "fracao_qualidade": 0.20, "teto_pico_relativo": 1.6},
    "experiente": {"nome": "Corredor experiente",
                   "metodologia": "Experiente: limiar fracionado, bloco específico seguro em ritmo de prova, mais qualidade dentro da faixa",
                   "fracao_qualidade": 0.20, "teto_pico_relativo": 1.5},
}
_ORDEM_PERFIL = ["base", "evolucao", "experiente"]
_PONTOS_ANOS = {"comecando": 0, "menos_6m": 0, "6m_2a": 1, "2a_5a": 2, "mais_5a": 3}
_PONTOS_FORCA = {"nao": 0, "vezes": 1, "1x": 1, "2x_mais": 2}
_PONTOS_MAIOR = {"ate_5km": 0, "10km": 1, "15_21km": 2, "maratona_mais": 3}
_PONTOS_REG = {"parado": 0, "metade": 1, "quase_todas": 2}


def _pontos_volume(volume):
    return 0 if volume <= 15 else 1 if volume <= 30 else 2 if volume <= 50 else 3


def calcular_perfil_corredor(ficha):
    """Perfil transparente por lastro + travas + escolha limitada.

    Pontuação (máx. 16): anos 0-3, volume 0-3, dias 0-3,
    fortalecimento 0-2, maior distância 0-3, regularidade 0-2.
    Cortes: <=5 base, 6-12 evolução, >=13 experiente E conjunto
    obrigatório (anos>=2a, volume>30, 5+ dias, regularidade alta)
    E algum fortalecimento — recalibração 12/12 (noite): com o
    corte 14 o perfil experiente era inalcançável na amostra, que
    não pergunta maior distância/regularidade (derivadas das
    respostas existentes em mapear_quiz_para_ficha); 13 com o
    conjunto completo continua sendo lastro forte real, e as
    travas abaixo seguem valendo mais que a pontuação. Sem
    respostas de lastro,
    estima pela experiência declarada/volume/dias (compatibilidade).
    Idade é ajuste conservador, nunca ponto a favor de carga:
    50+ progressão mais lenta; 60+ teto evolução e qualidade <=15%;
    70+ qualidade <=12%. Menor de 18: teto evolução.
    Troca: mais leve sempre livre; mais forte só um degrau e nunca
    pulando trava (dor/lesão com dor/<6 meses/idade).
    """
    volume = getattr(ficha, "volume_semanal", 0) or 0
    dias = len(getattr(ficha, "dias_treino", []) or [])
    anos = getattr(ficha, "anos_corrida", None)
    forca = getattr(ficha, "fortalecimento", None)
    maior = getattr(ficha, "maior_distancia", None)
    reg = getattr(ficha, "regularidade", None)
    idade = getattr(ficha, "idade", None)
    dor = bool(getattr(ficha, "dor_atual", False)) or getattr(ficha, "lesao_12m", None) == "com_dor"
    if anos is None and forca is None and maior is None and reg is None:
        nivel = _nivel(getattr(ficha, "experiencia", "Intermediário"))
        p_anos = {"Iniciante": 0, "Intermediário": 2, "Avançado": 3}[nivel]
        p_forca = 1 if nivel != "Iniciante" else 0
        p_maior = {"Iniciante": 0, "Intermediário": 2, "Avançado": 3}[nivel]
        p_reg = 2 if nivel == "Avançado" else 1
    else:
        p_anos = _PONTOS_ANOS.get(anos, 0)
        p_forca = _PONTOS_FORCA.get(forca, 0)
        p_maior = _PONTOS_MAIOR.get(maior, 0)
        p_reg = _PONTOS_REG.get(reg, 0)
    p_vol = _pontos_volume(volume)
    p_dias = 0 if dias <= 2 else 1 if dias == 3 else 2 if dias == 4 else 3
    pontos = p_anos + p_vol + p_dias + p_forca + p_maior + p_reg
    conjunto = p_anos >= 2 and p_vol >= 2 and p_dias == 3 and p_reg == 2
    if pontos <= 5:
        indicado = "base"
    elif pontos >= 13 and conjunto and p_forca >= 1:
        indicado = "experiente"
    else:
        indicado = "evolucao"
    travas = []
    teto = "experiente"
    if dor:
        teto = "base"; travas.append("dor hoje: carga conservadora e progressão gradual neste ciclo")
    if anos in ("comecando", "menos_6m"):
        teto = "evolucao" if _ORDEM_PERFIL.index(teto) > 1 else teto
        travas.append("menos de 6 meses correndo: progressão gradual neste ciclo")
    if idade is not None and idade >= 60:
        teto = "evolucao" if _ORDEM_PERFIL.index(teto) > 1 else teto
        travas.append("idade 60+: progressão e qualidade mais conservadoras")
    if _nivel(getattr(ficha, "experiencia", "Intermediário")) == "Iniciante":
        teto = "evolucao" if _ORDEM_PERFIL.index(teto) > 1 else teto
        travas.append("começando agora: base primeiro, qualidade na dose certa")
    if reg == "parado":
        teto = "evolucao" if _ORDEM_PERFIL.index(teto) > 1 else teto
        travas.append("retomando agora: rampa gradual, sem atalho")
    if idade is not None and idade < 18:
        teto = "evolucao" if _ORDEM_PERFIL.index(teto) > 1 else teto
        travas.append("menor de 18 anos: progressão conservadora")
    if _ORDEM_PERFIL.index(indicado) > _ORDEM_PERFIL.index(teto):
        indicado = teto
    escolhida = getattr(ficha, "metodologia_escolhida", None)
    efetivo, troca = indicado, None
    if escolhida in PERFIS_CORREDOR and escolhida != indicado:
        if _ORDEM_PERFIL.index(escolhida) < _ORDEM_PERFIL.index(indicado):
            efetivo, troca = escolhida, "mais_leve"
        elif (_ORDEM_PERFIL.index(escolhida) == _ORDEM_PERFIL.index(indicado) + 1
              and _ORDEM_PERFIL.index(escolhida) <= _ORDEM_PERFIL.index(teto)):
            efetivo, troca = escolhida, "um_degrau_acima"
        else:
            troca = "bloqueada_por_trava"
    fracao_q = PERFIS_CORREDOR[efetivo]["fracao_qualidade"]
    if dor:
        fracao_q = min(fracao_q, 0.15)
    if idade is not None and idade >= 70:
        fracao_q = min(fracao_q, 0.12)
    elif idade is not None and idade >= 60:
        fracao_q = min(fracao_q, 0.15)
    return {
        "perfil": efetivo, "perfil_nome": PERFIS_CORREDOR[efetivo]["nome"],
        "metodologia": PERFIS_CORREDOR[efetivo]["metodologia"],
        "indicado": indicado, "indicado_nome": PERFIS_CORREDOR[indicado]["nome"],
        "pontos": pontos, "conjunto_lastro": conjunto, "travas": travas,
        "troca": troca, "fracao_qualidade": fracao_q,
        "teto_pico_relativo": PERFIS_CORREDOR[efetivo]["teto_pico_relativo"],
        "idade": idade,
    }


def construcao_primeira_maratona(ficha, semanas_totais=None):
    """Construcao distancia-primeiro da primeira maratona (Raul 16/12).

    Piso-alvo 28 km e meta 30 km cheios: o ciclo se organiza para
    construir a pessoa ate la (volume-pico, concentracao no longo,
    vespera/dias comuns aliviados, marcos graduais), em vez de
    entregar longo de 19-24 km com aviso. So trava real de
    seguranca/prontidão reduz a meta -- e ai o aviso diz, sem
    maquiar, que a bagagem para 42 km fica incompleta.
    """
    base = {"aplicavel": False, "alvo_km": 0, "piso_km": 0,
            "duracao_max_min": 200, "travas": [], "bloqueado": False,
            "aviso": ""}
    if getattr(ficha, "distancia", "") != "42 km":
        return base
    perfil = calcular_perfil_corredor(ficha)["perfil"]
    experiencia = getattr(ficha, "experiencia", "") or ""
    # Performance aqui e experiencia avancada; intermediario com
    # perfil experiente pelos pontos, mas sem maratona no lastro,
    # continua sendo primeira maratona em construcao.
    performance = "Avançado" in experiencia
    # Sem maior distancia informada (auditoria 16/12): intermediario
    # nao entrava na construcao e ficava com longo de 28 km sem
    # aviso. Dado ausente nao e lastro de maratona: entra com a
    # ancora estimada pelo volume, respeitando as travas.
    primeira = ("Iniciante" in experiencia
                or getattr(ficha, "maior_distancia", None) is None
                or getattr(ficha, "maior_distancia", None)
                in ("ate_5km", "10km", "15_21km"))
    if performance or not primeira:
        return base
    alvo, piso, duracao, travas = 30, 28, 230, []
    dor = bool(getattr(ficha, "dor_atual", False)) or \
        getattr(ficha, "lesao_12m", None) == "com_dor"
    pausa = getattr(ficha, "pausa_recente", None) in ("7_14d", "mais_14d", "doenca") \
        or getattr(ficha, "regularidade", None) == "parado"
    idade = getattr(ficha, "idade", None) or 0
    volume = getattr(ficha, "volume_semanal", 0) or 0
    if dor:
        alvo, piso, duracao = 18, 0, 120
        travas.append("dor atual")
    elif pausa:
        alvo, piso, duracao = 24, 0, 200
        travas.append("pausa/retorno recente")
    if idade >= 70:
        alvo, piso = min(alvo, 26), 0
        travas.append("idade 70+")
    elif idade >= 60:
        alvo = min(alvo, 28)
        travas.append("idade 60+: meta de 28 km, sem forçar 30")
    if volume and volume < 35:
        alvo, piso = min(alvo, 26), 0
        travas.append("volume inicial abaixo de 35 km/semana")
    if semanas_totais and semanas_totais < 14:
        alvo = min(alvo, 28)
        travas.append("ciclo curto para construir sem salto brusco")
        if semanas_totais <= 13 and volume < 50:
            alvo, piso = min(alvo, 26), 0
    if duracao == 230:
        # Fase 1, V1 (auditoria Fase 0): o teto de DURACAO do longo
        # entra na construcao ANTES do aviso. Quem e lento no pace
        # leve nao alcanca 28 km dentro de 3h50 (duracao maxima da
        # construcao); antes o alvo de 30 km era promulgado aqui e
        # cortado depois, em administracao_longao_cerebro, sem
        # revisar o aviso -- o texto prometia 28-30 km e o plano
        # entregava 22-26 km. Agora: alvo viavel por duracao < 28
        # vira bloqueado com o aviso honesto; entre 28 e 29, a meta
        # promulgada e a viavel. O teto de duracao (seguranca) nao
        # se move: longo mais longo nao se compra com mais tempo.
        try:
            _pace_longo_seg = (converter_para_minutos(
                getattr(ficha, "tempo_atual", "")) * 60
                / distancias["42 km"] * 1.15)
        except Exception:
            _pace_longo_seg = None
        if _pace_longo_seg:
            _alvo_duracao = int(duracao * 60 // _pace_longo_seg)
            if _alvo_duracao < alvo:
                alvo = _alvo_duracao
                if alvo >= 28:
                    piso = 28
                    travas.append(
                        "duração máxima do longo (3h50) no seu ritmo "
                        f"leve: meta ajustada para {alvo} km")
                else:
                    piso = 0
                    travas.append(
                        "o ritmo leve atual (28 km de longo passariam "
                        "de 3h50 de duração segura)")
    bloqueado = alvo < 28 or (volume and volume < 35)
    aviso = ""
    if bloqueado:
        aviso = (
            "Prontidão para a maratona incompleta neste desenho: com "
            + ", ".join(travas)
            + f", o maior longo construível com segurança fica em torno de {alvo} km, "
            "abaixo da faixa de 28-30 km que dá bagagem para os 42 km "
            "(resistência, fadiga e teste de gel). Não trate este ciclo como "
            "prontidão completa: alongue o ciclo, adicione um dia de treino "
            "ou suba o volume antes de mirar a prova.")
    elif travas:
        aviso = (
            "Construção da primeira maratona ajustada (" + ", ".join(travas)
            + f"): o ciclo mira {alvo} km de longo por marcos graduais, "
            "com véspera protegida e dias comuns aliviados.")
    else:
        aviso = (
            "Construção da primeira maratona: este ciclo se organiza para "
            "chegar a 28-30 km de longo por marcos graduais (piso de 28 km, "
            "meta de 30 km), concentrando a semana-pico no longo e aliviando "
            "véspera e dias comuns. É essa bagagem que sustenta os 42 km: "
            "resistência, fadiga e teste de gel no longo grande.")
    return {"aplicavel": True, "alvo_km": alvo, "piso_km": piso,
            "duracao_max_min": duracao, "travas": travas,
            "bloqueado": bloqueado, "aviso": aviso}


# ==========================================
# FASE 1, LOTE 2 — L6 TERRENO + L7 TEMPO MÁXIMO POR SESSÃO (prévia)
# ==========================================
# Desenho (relatório do lote): terreno declarado NÃO é altimetria
# real — sem percurso/GPX, o efeito seguro é (a) fator sobre o
# TEMPO estimado da sessão, (b) estímulo textual de subida em 1
# sessão leve/semana, (c) orientação. Nunca altera dose, volume,
# qualidade nem pace-alvo. L7 é trava verificável sobre a duração
# ESTIMADA do exibido, no padrão V1 (reduz/bloqueia com aviso).
FATOR_TERRENO_TEMPO = {"plano": 1.0, "esteira": 1.0,
                       "ondulado": 1.05, "montanhoso": 1.10}

AVISOS_TERRENO = {
    "ondulado": (
        "Terreno ondulado considerado: nos treinos leves e no "
        "longo, o esforço manda e o pace varia nas subidas — não "
        "force para segurar o ritmo na subida; nas descidas, "
        "passos curtos e controlados."),
    "montanhoso": (
        "Terreno montanhoso considerado: nos treinos leves e no "
        "longo, o esforço manda e o pace varia bastante nas "
        "subidas; faça os treinos de qualidade no trecho mais "
        "plano que encontrar e desça com passos curtos e "
        "controlados."),
    "esteira": (
        "Treinos em esteira considerados: use inclinação de 0,5% "
        "a 1% para simular a corrida ao ar livre; o pace da "
        "esteira pode divergir um pouco do pace de rua e do GPS."),
}

ESTIMULO_SUBIDA = {
    "ondulado": (" + Subidas no percurso: suba em esforço leve, "
                 "sem buscar pace; desça com passos curtos e "
                 "controlados."),
    "montanhoso": (" + Subidas no percurso: inclua subidas neste "
                   "treino, sempre em esforço leve; desça com "
                   "passos curtos e controlados."),
}


def _fator_terreno(ficha):
    return FATOR_TERRENO_TEMPO.get(
        getattr(ficha, "terreno", None) or "plano", 1.0)


def _parse_km_treino(treino):
    import re as _re
    m = _re.match(r"([\d.,]+)\s*km", str(treino.get("Treino", "")))
    return float(m.group(1).replace(",", ".")) if m else None


def _descansos_em_pe_min(estrutura):
    """Descansos em pé impressos na Estrutura ("c/ X' rec" x
    repetições do bloco). Mesma leitura da estimativa de duração:
    paradas e descansos sem tempo impresso não entram."""
    import re as _re
    descansos = 0.0
    for dm in _re.finditer(r"c/\s*(\d+(?:[.,]\d+)?)'\s*rec",
                           str(estrutura)):
        janela = str(estrutura)[max(0, dm.start() - 80):dm.start()]
        reps = _re.findall(r"(\d+)\s*x\b", janela)
        n = int(reps[-1]) if reps else 1
        descansos += n * float(dm.group(1).replace(",", "."))
    return descansos


def _pace_lento_seg_km(texto):
    """Maior pace (seg/km) impresso num texto de pace/estrutura —
    o mesmo que a estimativa de duração enxerga como teto."""
    import re as _re
    paces = [int(a) * 60 + int(b) for a, b in
             _re.findall(r"(\d{1,2}):(\d{2})/km", str(texto))]
    return max(paces) if paces else 0


def _duracao_estimada_sessao_min(treino, ficha, fator_terreno=None,
                                 pace_fallback_seg_km=None):
    """Duração ESTIMADA (min) de uma sessão exibida.

    Fórmula documentada: km exibido (que já inclui aquecimento,
    desaquecimento e recuperações leves) x pace MAIS LENTO
    impresso na Estrutura (teto conservador: a duração real tende
    a ser menor ou igual) + descansos em pé impressos
    ("c/ X' rec" x repetições do bloco), tudo x fator do terreno.
    Sem pace impresso, usa o pace de fallback (pace atual x 1,15,
    o mesmo do longo). Limite declarado: paradas e descansos sem
    tempo impresso não entram na estimativa.
    """
    import re as _re
    texto_km = str(treino.get("Treino", ""))
    m = _re.match(r"([\d.,]+)\s*km", texto_km)
    if not m:
        return 0.0
    km = float(m.group(1).replace(",", "."))
    estrutura = str(treino.get("Estrutura", ""))
    paces = [int(a) * 60 + int(b) for a, b in
             _re.findall(r"(\d{1,2}):(\d{2})/km", estrutura)]
    pace_lento = max(paces) if paces else pace_fallback_seg_km
    if not pace_lento:
        return 0.0
    descansos = _descansos_em_pe_min(estrutura)
    fator = _fator_terreno(ficha) if fator_terreno is None \
        else fator_terreno
    return (km * pace_lento / 60.0 + descansos) * fator


def _violacoes_tempo_sessao(tabela, ficha, teto_geral, teto_longo,
                            fator_terreno, pace_fallback_seg_km):
    """Sessões exibidas acima do teto de tempo: [(treino, teto, est)]."""
    viol = []
    for tr in tabela:
        if str(tr.get("Estrutura", "")).startswith("Descanso") \
                or "PROVA" in str(tr.get("Treino", "")):
            continue
        teto = teto_longo if tr.get("Dia") == ficha.dia_longo \
            else teto_geral
        if not teto:
            continue
        est = _duracao_estimada_sessao_min(
            tr, ficha, fator_terreno, pace_fallback_seg_km)
        if est > teto:
            viol.append((tr, teto, est))
    return viol


def avisos_do_plano(ficha, semanas_totais=None):
    """Avisos explícitos antes de gerar (calibração 11/12): meta
    agressiva, volume baixo para a distância, ciclo longo, poucos
    dias, experiente sem fortalecimento. Aviso não bloqueia; ele
    protege aluno e produto de expectativa errada."""
    avisos = []
    try:
        atual = converter_para_minutos(ficha.tempo_atual)
        alvo = converter_para_minutos(ficha.tempo_alvo)
        if atual > 0 and (atual - alvo) / atual > 0.08:
            avisos.append("Meta agressiva para um ciclo (mais de 8%): o plano progride com segurança; considere meta intermediária ou ciclo mais longo.")
    except Exception:
        pass
    volume = getattr(ficha, "volume_semanal", 0) or 0
    dist = getattr(ficha, "distancia", "")
    if dist == "42 km" and volume < 25:
        avisos.append("Volume atual baixo para maratona: pico limitado pela sua base; considere uma prova intermediária.")
    elif dist == "21 km" and volume < 15:
        avisos.append("Volume atual baixo para meia maratona: pico limitado pela sua base neste ciclo.")
    if semanas_totais and semanas_totais > MAX_SEMANAS_EXIBIDAS:
        avisos.append("Ciclo maior que 24 semanas: esta planilha cobre as 24 primeiras; gere uma nova quando faltarem 24 semanas para a prova.")
    if len(getattr(ficha, "dias_treino", []) or []) < 3:
        avisos.append("Com menos de 3 dias/semana, o longão concentra uma fatia maior do volume (perto de metade da semana) e a evolução é mais lenta.")
    _construcao = construcao_primeira_maratona(ficha, semanas_totais)
    if _construcao["aplicavel"]:
        avisos.append(_construcao["aviso"])
        if len(getattr(ficha, "dias_treino", []) or []) == 3 and not _construcao["bloqueado"]:
            avisos.append(
                "Maratona em 3 dias/semana: para construir o longo de "
                "28-30 km, ele concentra perto de metade da semana-pico e "
                "os outros dois dias ficam aliviados. Um quarto dia "
                "distribuiria melhor a mesma bagagem.")
    elif dist == "42 km" and len(getattr(ficha, "dias_treino", []) or []) == 3:
        avisos.append(
            "Maratona em 3 dias/semana tem teto real de durabilidade: "
            "neste formato o longão fica em torno de até 26 km, porque "
            "não há dias suficientes para distribuir um longo maior sem "
            "concentrar a semana. Para longos de 30-34 km, o formato "
            "precisa de 4 ou mais dias/semana e volume que sustente.")
    # Limite do formato 4 dias (auditoria 16/12): performance em
    # 4 dias constroi ate ~32 km; 32-34 km pede 5+ dias. Explicito
    # na ficha, sem prometer o que o formato nao distribui.
    if dist == "42 km" and len(getattr(ficha, "dias_treino", []) or []) == 4 \
            and not _construcao["aplicavel"]:
        avisos.append(
            "Maratona em 4 dias/semana: com volume que sustente, o "
            "formato constrói longos de 32-34 km, mas a semana-pico "
            "concentra mais no longo (perto de 37% dela) e a véspera "
            "fica maior que com 5+ dias. Sem volume para sustentar, "
            "o longo para antes -- o teto é do formato, não da forma.")
    # Dor/pausa: longo reduzido em qualquer distancia, dito na ficha.
    _dor_aviso = bool(getattr(ficha, "dor_atual", False)) or \
        getattr(ficha, "lesao_12m", None) == "com_dor"
    _pausa_aviso = getattr(ficha, "pausa_recente", None) in \
        ("7_14d", "mais_14d", "doenca")
    if _dor_aviso and dist in TETO_LONGAO_DOR_KM:
        avisos.append(
            f"Com dor atual, o treino longo fica limitado a "
            f"{TETO_LONGAO_DOR_KM[dist]} km neste ciclo (abaixo do teto "
            f"de {TETO_LONGAO_KM[dist]} km sem dor) e sem tiro forte: "
            "geração única não acompanha a dor, então a dose nasce "
            "conservadora. Dor que altera a passada ou não melhora "
            "pede avaliação presencial.")
    elif _pausa_aviso and dist in TETO_LONGAO_PAUSA_KM:
        avisos.append(
            f"Retorno de pausa: o treino longo fica limitado a "
            f"{TETO_LONGAO_PAUSA_KM[dist]} km neste ciclo, com rampa "
            "gradual de volume, para não transformar o retorno em salto.")
    # Lote Correções Potencialização (C-1c): o aviso de capacidade
    # NÃO nasce mais aqui. Ele citava a capacidade estimada ANTES do
    # plano existir (~117 km/sem no caso P4 da auditoria) quando o
    # pico exibido real era 92 — o teto nunca se aplicava e o número
    # não era conferido contra nada entregue. O aviso agora nasce em
    # _montar_dados_plano, DEPOIS da montagem, só quando o pico
    # exibido encosta na capacidade, citando o pico exibido.
    perfil = calcular_perfil_corredor(ficha)
    if perfil["perfil"] == "experiente" and getattr(ficha, "fortalecimento", None) in (None, "nao"):
        avisos.append("Sem fortalecimento declarado: inclua força 1-2x/semana, longe do dia de qualidade.")
    if getattr(ficha, "idade", None) is not None and ficha.idade >= 50:
        avisos.append("Idade considerada: progressão gradual e recuperação priorizada.")
    # Enriquecimento 16/12: avisos que protegem sem bloquear.
    _dor = dor_diferenciada_cerebro(ficha)
    if _dor["nivel"] != "nenhuma":
        avisos.append(_dor["texto"])
    if getattr(ficha, "maior_sessao_30d_km", None):
        avisos.append(
            "Progressão do longo: o plano sobe por marcos dentro do "
            "ciclo, sem salto brusco de uma semana para outra.")
    if getattr(ficha, "calor_prova", None) in ("quente", "muito_quente"):
        avisos.append(ajuste_calor_cerebro(ficha)["texto"])
    # Fase 1, Lote 2 (L6): orientação do terreno declarado.
    _aviso_terreno = AVISOS_TERRENO.get(getattr(ficha, "terreno", None))
    if _aviso_terreno:
        avisos.append(_aviso_terreno)
    _ret = retorno_e_aderencia_cerebro(ficha)
    if getattr(ficha, "pausa_recente", None) in ("7_14d", "mais_14d", "doenca"):
        avisos.append(_ret["retorno"])
    if dist == "42 km":
        avisos.append(predicao_e_pacing_cerebro(ficha)["texto"])
    return avisos



# --- Melhorias Heleno Fortes + Valdir (13/12/2026) ---
# Descanso proporcional ao esforço: descanso = tempo do tiro x fator
# da intensidade, com piso/teto (Daniels/Seiler). Descanso fixo por
# distância falha: 1000m a 3:30/km dura 3min30; a 6:00/km, 6min.
_FATORES_DESCANSO = {
    # tipo: (fator, piso_seg, teto_seg)
    "repeticao": (2.0, 90, 180),   # 200-400m forte/velocidade
    "vo2": (0.6, 90, 180),         # 400-1200m VO2
    "limiar": (0.2, 60, 180),      # limiar fracionado/cruzeiro
    "ritmo_prova": (0.3, 90, 240),
    "fartlek": (0.5, 60, 180),     # moderado Z3 / fartlek
}

def _pace_medio_seg_km(texto):
    m = re.search(r"(\d+):(\d{2}) a (\d+):(\d{2})/km", texto or "")
    if not m:
        return None
    return ((int(m.group(1))*60+int(m.group(2))) + (int(m.group(3))*60+int(m.group(4)))) / 2

def descanso_proporcional_seg(dist_m, pace_seg_km, tipo, perfil=None, dor=False):
    """Segundos de descanso proporcional ao tempo do tiro/bloco."""
    if tipo == "strides":
        seg = 75  # 60-90s caminhando, pausa completa
    else:
        fator, piso, teto = _FATORES_DESCANSO.get(tipo, _FATORES_DESCANSO["vo2"])
        tempo_tiro = (dist_m / 1000.0) * (pace_seg_km or 300)
        seg = tempo_tiro * fator
        if perfil == "base":
            seg += 30
        elif perfil == "experiente":
            seg -= 15
        if dor:
            seg += 30
        seg = max(piso, min(teto, seg))
    return int(round(seg / 15.0) * 15)

def _fmt_descanso_motor(seg):
    m, r = divmod(int(seg), 60)
    return f"{m}'{r:02d}\"" if r else f"{m}'"

def _tipo_descanso_segmento(seg, dist_m):
    baixo = seg.lower()
    if any(k in baixo for k in ("strides", "educativos", "progressivos", "reatividade", "coordenação")):
        return "strides"
    if any(k in baixo for k in ("limiar", "cruzeiro", "z4")):
        return "limiar"
    if "ritmo de prova" in baixo:
        return "ritmo_prova"
    if any(k in baixo for k in ("z6", "velocidade")) and dist_m <= 400:
        return "repeticao"
    if any(k in baixo for k in ("z3", "moderado", "fartlek")):
        return "fartlek"
    if dist_m <= 400 and any(k in baixo for k in ("forte", "tiros")):
        return "repeticao"
    return "vo2"

def aplicar_descanso_proporcional(estrutura, perfil=None, dor=False):
    """Reescreve o descanso planejado (c/ X' rec, c/ X' leves entre...)
    pelo descanso proporcional ao pace do atleta. Dose e pace não
    mudam; PDF, amostra e relógio leem o mesmo texto."""
    if not estrutura:
        return estrutura
    def _troca(m):
        reps, dist_txt, unidade, meio, pace_txt = m.groups()
        dist_m = float(dist_txt.replace(",", ".")) * (1000 if unidade == "km" else 1)
        tipo = _tipo_descanso_segmento(estrutura[max(0, m.start()-48):m.end()], dist_m)
        seg = descanso_proporcional_seg(dist_m, _pace_medio_seg_km(pace_txt), tipo, perfil, dor)
        return f"{reps}x {dist_txt}{unidade}{meio}({pace_txt}) c/ {_fmt_descanso_motor(seg)} rec"
    padrao = re.compile(
        r"(\d+)x\s+(\d+(?:,\d+)?)(km|m)([^+()]*?)\((\d+:\d{2} a \d+:\d{2}/km[^)]*)\)"
        r'\s+c/\s+(?:\d+\'(?:\d+")?\s*(?:rec|leves?\s+entre\s+(?:blocos|trechos|repetições))|retorno leve(?: completo)?)')
    estrutura = padrao.sub(_troca, estrutura)
    # Descanso em distância (c/ 200m leves) vira tempo proporcional:
    # o atleta lento leva mais tempo nos mesmos 200m.
    def _troca_dist(m):
        reps, dist_txt, unidade, meio, pace_txt = m.groups()
        dist_m = float(dist_txt.replace(",", ".")) * (1000 if unidade == "km" else 1)
        tipo = _tipo_descanso_segmento(estrutura[max(0, m.start()-48):m.end()], dist_m)
        seg = descanso_proporcional_seg(dist_m, _pace_medio_seg_km(pace_txt), tipo, perfil, dor)
        return f"{reps}x {dist_txt}{unidade}{meio}({pace_txt}) c/ {_fmt_descanso_motor(seg)} rec"
    estrutura = re.sub(
        r"(\d+)x\s+(\d+(?:,\d+)?)(km|m)([^+()]*?)\((\d+:\d{2} a \d+:\d{2}/km[^)]*)\)"
        r"\s+c/\s+\d+m\s+leves?\s+entre\s+(?:repetições|trechos|blocos)",
        _troca_dist, estrutura)
    # Fartlek "c/ 300m leves Z2 (pace) entre trechos": idem, sem distancia.
    estrutura = re.sub(
        r"(\d+)x\s+(\d+(?:,\d+)?)(km|m)([^+()]*?)\((\d+:\d{2} a \d+:\d{2}/km[^)]*)\)"
        r"\s+c/\s+\d+m\s+leves?\s+Z\d\s+\([^)]*\)\s+entre\s+(?:repetições|trechos|blocos)",
        _troca_dist, estrutura)
    # Blocos sem repetições escritas ("5km em blocos de ritmo Z4 (pace),
    # com pausas leves curtas"): bloco de referência de 1km no limiar.
    def _troca_blocos(m):
        dose, rotulo, pace_txt = m.groups()
        tipo = "limiar" if "Z4" in rotulo or "limiar" in rotulo.lower() else "fartlek"
        seg = descanso_proporcional_seg(1000, _pace_medio_seg_km(pace_txt), tipo, perfil, dor)
        return f"{dose}km {rotulo} ({pace_txt}) c/ {_fmt_descanso_motor(seg)} rec"
    estrutura = re.sub(
        r"(\d+(?:,\d+)?)km\s+(em blocos de ritmo Z4|moderados em Z3)\s+\((\d+:\d{2} a \d+:\d{2}/km[^)]*)\),?\s+(?:em blocos\s+)?com pausas leves curtas(?: entre blocos)?",
        _troca_blocos, estrutura)
    return estrutura

def intencao_semana(fase, descarga=False, semana_prova=False):
    """Intencionalidade em 1 linha, linguagem do atleta (HF)."""
    if semana_prova:
        return "Objetivo da semana: chegar descansado e executar a prova."
    if "Polimento" in (fase or ""):
        return "Objetivo da semana: polimento — menos volume, ritmo vivo, sono em dia."
    if descarga:
        return "Objetivo da semana: descarga — absorver o bloco anterior, sem forçar."
    if "Específica" in (fase or ""):
        return "Objetivo da semana: fase específica — ritmo de prova e longão com intenção."
    return "Objetivo da semana: construir base — volume leve, strides e constância."


# --- Enriquecimento do cérebro especialista (16/12/2026) ---
# Literatura adicional triada (só o que melhora sem conflitar):
# Frandsen et al. 2025 (pico de sessão), Rosenblat et al. 2025
# (piramidal p/ amador), Llanos-Lagos et al. 2024 (força),
# consenso de combustível/calor, Vickers & Vertosick 2016
# (predição corrigida por volume), dor tendínea vs. óssea,
# talk test/PSE, iniciante flexível, retorno e aderência.
# Fora como regra: double-threshold, train-low, ACWR, 180 spm,
# sauna e block periodization p/ amador.
def teto_pico_sessao_km(maior_sessao_30d_km, semana_prova=False):
    """Teto de uma sessão: maior dos últimos 30 dias +10%.

    Frandsen et al. (BJSM 2025, 5.205 corredores): pico >10-30%
    sobre a maior sessão de 30 dias associou-se a HRR 1,64 de
    lesão por overuse; >100%, 2,28. Prova é exceção planejada.
    """
    if semana_prova or not maior_sessao_30d_km:
        return None
    return max(1, math.floor(float(maior_sessao_30d_km) * 1.10))


def aplicar_trava_pico_sessao(vols_dias, maior_sessao_30d_km,
                              semana_prova=False):
    """Corta qualquer sessão acima do teto de pico e redistribui.

    O excedente só migra para dias abaixo do teto; o que não cabe
    NÃO entra na semana — nasce a semana-ponte (repetir o patamar
    em vez de saltar o longo). Devolve (vols, info).
    """
    teto = teto_pico_sessao_km(maior_sessao_30d_km, semana_prova)
    info = {"teto_km": teto, "maior_30d_km": maior_sessao_30d_km,
            "cortado_km": 0, "redistribuido_km": 0, "semana_ponte": False}
    if teto is None:
        return vols_dias, info
    vols = dict(vols_dias)
    excedente = 0
    for dia, vol in list(vols.items()):
        if vol > teto:
            excedente += vol - teto
            vols[dia] = teto
    info["cortado_km"] = excedente
    # Correcao de distribuicao (16/12): o excedente cortado do
    # longo NAO migra para os dias comuns. Redistribuir inchava
    # vespera e dias leves ate igualarem o longo (meia iniciante
    # 5 dias: todos os dias com 9 km) e sobrecarregava a semana
    # que a trava devia proteger. Semana-ponte honesta: o volume
    # exibido fica abaixo do planejado ate o longo alcancar.
    info["semana_ponte"] = excedente > 0
    info["nao_entrou_km"] = excedente
    return vols, info


def maior_sessao_inicial_estimada(ficha):
    """Ancora inicial da progressao interna do longo.

    Reavaliacao da trava de pico (Raul 16/12): vendemos uma
    planilha automatizada de geracao unica, nao acompanhamento
    personalizado; a maior sessao declarada nao e verificavel.
    Como trava personalizada ela NAO vale: dado baixo/errado
    subdosificava o ciclo e dado inflado autorizava salto.
    O que fica e protecao contra salto absurdo DENTRO do ciclo:
    a ancora e a estimativa pelo volume/dias declarados e o
    dado declarado so a move dentro de uma faixa plausivel
    (90-110% da estimativa). A partir dai, quem manda e a
    progressao interna (marcos + teto de +10% sobre o maior
    ja exibido no plano), coerente com volume/dias/objetivo.
    """
    volume = getattr(ficha, "volume_semanal", 0) or 0
    n_dias = len(getattr(ficha, "dias_treino", []) or []) or 4
    # Ancora considera a distancia-alvo (residuo 16/12): na
    # maratona a fracao NAO cai quando os dias sobem de 4 para
    # 5-7, senao mais dias sustentava longo menor (paradoxo).
    _fracao_dist = {"42 km": 0.35, "21 km": 0.34, "15 km": 0.34}.get(
        getattr(ficha, "distancia", ""))
    fracao = {2: 0.45, 3: 0.38}.get(n_dias, _fracao_dist or 0.33)
    _construcao = construcao_primeira_maratona(ficha)
    if _construcao["aplicavel"] and not _construcao["bloqueado"]:
        # Quem ja corre 40-55 km/semana rumo a primeira maratona
        # parte de um longo em torno de 40% do volume; ancora
        # menor obrigava salto tardio para chegar a 28-30 km.
        fracao = max(fracao, 0.40)
    estimativa = max(3.0, round(volume * fracao, 1)) if volume else 3.0
    declarada = getattr(ficha, "maior_sessao_30d_km", None)
    if not declarada:
        return estimativa, "estimada do volume atual"
    if _construcao["aplicavel"] and not _construcao["bloqueado"]:
        # Dado declarado baixo/errado nao rebaixa a construcao:
        # a ancora nasce da estimativa pelo volume; declarado
        # maior so move ate +10% dela.
        ancora = min(max(float(declarada), estimativa), 1.10 * estimativa)
    else:
        ancora = min(max(float(declarada), 0.90 * estimativa),
                     1.10 * estimativa)
    if ancora != float(declarada):
        return round(ancora, 1), "declarada limitada a faixa plausivel pelo volume"
    return float(declarada), "declarada"


# ==========================================================
# PRÉVIA 16/12 (não publicada): plausibilidade cruzada dos
# dados declarados. O comprador gera UMA vez (janela de
# 30 min); dado inconsistente não pode virar prescrição
# absurda nem bloquear a compra. Três saídas: (1) achados
# claros para a tela de conferência ANTES de gerar;
# (2) âncora conservadora (volume/maior sessao) quando ha
# inconsistência grave; (3) aviso impresso no plano.
# Nenhum achado é diagnóstico nem acusa o comprador: a
# linguagem é "confira", porque erro de digitação é a
# causa mais comum (ex.: volume 100 em vez de 10).
# ==========================================================
def avaliar_plausibilidade(ficha, semanas_totais=None):
    """Valida cruzamentos volume x dias x maior sessao x
    tempo/VDOT x objetivo x lastro. Devolve dict serializável:
    nível (ok|atencao|inconsistente), achados, âncora
    conservadora e resumo de conferência. Função pura."""
    achados = []

    def add(codigo, severidade, mensagem, acao):
        achados.append({"codigo": codigo, "severidade": severidade,
                        "mensagem": mensagem, "acao": acao})

    volume = getattr(ficha, "volume_semanal", 0) or 0
    dias = getattr(ficha, "dias_treino", []) or []
    n_dias = len(dias) or 4
    experiencia = getattr(ficha, "experiencia", "") or ""
    anos = getattr(ficha, "anos_corrida", None)
    maior_sessao = getattr(ficha, "maior_sessao_30d_km", None)
    maior_dist = getattr(ficha, "maior_distancia", None)
    regularidade = getattr(ficha, "regularidade", None)
    dist = getattr(ficha, "distancia", "")

    # Volume x dias: média por dia irreal concentra a semana.
    if volume and n_dias and volume / n_dias > 22:
        add("volume_por_dia", "inconsistente",
            f"Volume de {volume} km/sem em {n_dias} dia(s) dá "
            f"{volume / n_dias:.0f} km por dia de treino, em média.",
            "Confira o volume ou marque mais dias; sem isso o plano "
            "parte de uma âncora conservadora.")
    elif volume and n_dias and volume / n_dias > 16:
        add("volume_por_dia", "atencao",
            f"Volume alto para {n_dias} dia(s) ({volume} km/sem).",
            "Se puder, marque mais um dia para distribuir a semana.")

    # Volume x experiencia/lastro.
    teto_volume = None
    if "Iniciante" in experiencia and volume > 55:
        teto_volume = 55
        add("volume_experiencia", "inconsistente",
            f"Iniciante com {volume} km/sem declarados foge do padrão "
            "de quem está começando.",
            "Confira se o volume é semanal (não mensal) e se o nível "
            "declarado está certo.")
    if anos == "comecando" and volume > 40:
        teto_volume = min(teto_volume or 40, 40)
        add("volume_lastro", "inconsistente",
            f"Quem está começando agora raramente sustenta {volume} km/sem.",
            "Confira o volume atual real das últimas 4 semanas.")
    if regularidade == "parado" and volume >= 40:
        add("regularidade_volume", "inconsistente",
            f"Regularidade 'parado' com {volume} km/sem não combina.",
            "Confira a regularidade ou o volume: um dos dois está errado.")
    if regularidade == "quase_todas" and 0 < volume <= 10:
        add("regularidade_volume", "atencao",
            "Treina quase todas as semanas, mas o volume declarado é baixo.",
            "Confira se o volume semanal está completo.")

    # Maior sessao x volume / maior distancia ja feita.
    if maior_sessao:
        if volume and maior_sessao > volume:
            add("maior_sessao_volume", "inconsistente",
                f"A maior sessao ({maior_sessao:g} km) passa do volume "
                f"semanal inteiro ({volume} km).",
                "Confira os dois números; a âncora usa a faixa plausível "
                "pelo volume.")
        elif volume >= 40 and maior_sessao < 0.15 * volume:
            add("maior_sessao_baixa", "atencao",
                f"Maior sessao de {maior_sessao:g} km é pequena para "
                f"{volume} km/sem.",
                "Se o longo real é maior, corrija: ele ancora a progressão.")
        teto_maior_dist = {"ate_5km": 8, "10km": 14, "15_21km": 26}.get(maior_dist)
        if teto_maior_dist and maior_sessao > teto_maior_dist:
            add("maior_sessao_distancia", "inconsistente",
                f"Maior sessao de {maior_sessao:g} km não combina com "
                "a maior distância já feita declarada.",
                "Confira a maior distância já corrida e a maior sessão recente.")

    # Tempo atual (VDOT) x experiencia declarada.
    vdot = None
    try:
        vdot = round(_calcular_vdot(distancias[dist],
                     converter_para_minutos(ficha.tempo_atual)), 1)
    except Exception:
        vdot = None
    if vdot is not None:
        if "Iniciante" in experiencia and vdot >= 45:
            add("vdot_experiencia", "inconsistente",
                f"O tempo atual equivale a VDOT {vdot} "
                f"({_classificar_vdot(vdot)}), mas o nível declarado "
                "é Iniciante.",
                "Confira o tempo atual (distância e formato) ou o nível: "
                "os ritmos nascem do tempo informado.")
        elif "Avançado" in experiencia and vdot < 35:
            add("vdot_experiencia", "atencao",
                f"O tempo atual equivale a VDOT {vdot} "
                f"({_classificar_vdot(vdot)}), abaixo do padrão avançado.",
                "Se você está voltando de pausa, o plano parte do tempo "
                "atual mesmo; confira se ele está certo.")
        elif "Intermediário" in experiencia and (vdot >= 55 or vdot < 30):
            add("vdot_experiencia", "atencao",
                f"O tempo atual equivale a VDOT {vdot} "
                f"({_classificar_vdot(vdot)}), fora da faixa intermediária.",
                "Confira tempo atual e nível declarado.")

    # Meta x prazo: melhoria percentual num único ciclo.
    try:
        atual = converter_para_minutos(ficha.tempo_atual)
        alvo = converter_para_minutos(ficha.tempo_alvo)
        melhoria = (atual - alvo) / atual if atual else 0
    except Exception:
        melhoria = 0
    if melhoria > 0.12:
        add("meta_prazo", "inconsistente",
            f"A meta pede {melhoria * 100:.0f}% de melhoria num único ciclo.",
            "Considere uma meta intermediária: o plano progride com "
            "segurança e não promete esse salto.")
    elif melhoria > 0.08:
        add("meta_prazo", "atencao",
            f"Meta agressiva para um ciclo ({melhoria * 100:.0f}% de melhoria).",
            "O plano progride com segurança; meta intermediária rende mais.")

    # Objetivo x bagagem declarada.
    if dist == "42 km" and maior_dist == "ate_5km" and volume < 35:
        add("objetivo_bagagem", "atencao",
            "Maratona com maior distância de até 5 km e volume baixo "
            "pede construção longa.",
            "Confira se o prazo até a prova comporta construir o longo "
            "de 28-30 km; senão, prova intermediária primeiro.")

    # Dor declarada x campos de dor.
    if getattr(ficha, "dor_atual", False):
        if getattr(ficha, "lesao_12m", None) == "nao" or \
                getattr(ficha, "tipo_dor", None) == "nenhuma" or \
                getattr(ficha, "dor_escala", None) == 0:
            add("dor_campos", "atencao",
                "Dor atual marcada, mas os campos de lesão/dor dizem o contrário.",
                "Confira os campos de dor: eles definem as travas do plano.")
        if (getattr(ficha, "dor_escala", None) or 0) >= 7:
            add("dor_escala_alta", "atencao",
                "Dor em escala alta declarada.",
                "Planilha não trata dor: dor forte, focal no osso ou que "
                "altera a passada pede avaliação presencial.")

    graves = [a for a in achados if a["severidade"] == "inconsistente"]
    nivel = "inconsistente" if graves else ("atencao" if achados else "ok")

    # Âncora conservadora: só morde com inconsistência grave.
    # Volume âncora = menor entre declarado, teto por
    # experiência/lastro e 16 km/dia; piso de 60% do declarado
    # para não punir quem declarou certo e foi mal lido.
    volume_ancora = volume
    if graves and volume:
        tetos = [16 * n_dias]
        if teto_volume:
            tetos.append(teto_volume)
        volume_ancora = max(round(0.6 * volume), min(volume, min(tetos)))
    fator = round(volume_ancora / volume, 3) if volume else 1.0
    # Maior sessão âncora: faixa plausível 90-110% da estimativa
    # pelo volume âncora (mesma lógica da âncora atual).
    fracao = {2: 0.45, 3: 0.38}.get(n_dias, 0.34)
    estimativa = max(3.0, round(volume_ancora * fracao, 1)) if volume_ancora else 3.0
    maior_ancora = estimativa
    if maior_sessao:
        maior_ancora = round(min(max(float(maior_sessao), 0.9 * estimativa),
                                 1.1 * estimativa), 1)

    resumo = [
        f"Prova: {dist} em {getattr(ficha, 'data_prova', '')}",
        f"Tempo atual {getattr(ficha, 'tempo_atual', '')} -> alvo "
        f"{getattr(ficha, 'tempo_alvo', '')}"
        + (f" (VDOT {vdot}, {_classificar_vdot(vdot)})" if vdot else ""),
        f"Volume declarado: {volume} km/sem em {n_dias} dia(s)"
        + (f"; âncora conservadora: {volume_ancora} km/sem"
           if volume_ancora != volume else ""),
        f"Nível: {experiencia}"
        + (f"; maior sessão recente: {maior_sessao:g} km" if maior_sessao else ""),
    ]
    return {
        "nivel": nivel,
        "achados": achados,
        "vdot": vdot,
        "ancora": {
            "volume_semanal_km": volume_ancora,
            "maior_sessao_km": maior_ancora,
            "fator_volume_inicial": fator,
            "aplicada": bool(graves and volume_ancora != volume),
        },
        "resumo_conferencia": resumo,
        "aviso": (
            "Confira os dados acima antes de gerar: a planilha é gerada "
            "uma única vez (janela de correção de 30 minutos) e os ritmos "
            "nascem do tempo e do volume que você declarou."
            if achados else
            "Dados coerentes entre si. Confira mesmo assim: a planilha é "
            "gerada uma única vez (janela de correção de 30 minutos)."),
    }

def distribuicao_padrao_cerebro(ficha, perfil=None):
    """Piramidal é o padrão do amador; polarizado é variante.

    Rosenblat et al. (Sports Med 2025, meta-análise em rede):
    polarizado vs. piramidal sem diferença em VO2máx/contrarrelógio;
    recreativos tenderam a responder melhor ao piramidal. Só
    experiente de alto volume recebe a variante polarizada como
    opção — nunca como dogma que apaga o moderado/limiar.
    """
    volume = getattr(ficha, "volume_semanal", 0) or 0
    if perfil == "experiente" and volume >= 70:
        return {"modelo": "piramidal com variante polarizada opcional",
                "texto": "Base piramidal; pelo seu volume, blocos curtos mais polarizados são opção, sem apagar o limiar."}
    return {"modelo": "piramidal",
            "texto": "Distribuição piramidal: muito leve, moderado/limiar controlado e pouco forte — o padrão com melhor suporte para amador."}


def administracao_longao_cerebro(ficha, fase="", semanas_faltando=None,
                                 descarga=False, pace_longo_seg_km=None,
                                 maior_sessao_30d_km=None, volume_semana=None,
                                 semanas_totais=None):
    """Administra o longão de maratona pelo menor limite aplicável.

    Primeira maratona/iniciante mira 30-32 km; performance mira até
    34 km (regra do Raul, 16/12). Correção de distribuição
    (16/12, auditoria sub-3h): alvo do ciclo e teto da semana são
    coisas diferentes. Antes, alvo era cortado pelo teto-ponte
    inicial (maior30d+10%) e o piso era fixo (28 performance /
    26 iniciante): o piso virava teto de fato, o longo ficava
    travado em 28 km e o excedente inchava os dias comuns.
    Agora o piso sobe por marcos espaçados rumo ao alvo
    (maior -> +2 -> +4 -> alvo nas semanas de pico), sempre pelo
    menor limite entre teto-ponte rolante (+10% sobre o maior já
    alcançado), suporte de volume da semana, tempo, dor e pausa.
    Longo grande no pico alivia os outros dias em vez de
    sobrecarregar a semana inteira.
    """
    dist = getattr(ficha, "distancia", "")
    perfil = calcular_perfil_corredor(ficha)["perfil"]
    experiencia = getattr(ficha, "experiencia", "") or ""
    performance = perfil == "experiente" or "Avançado" in experiencia
    iniciante = perfil == "base" or "Iniciante" in experiencia
    construcao = construcao_primeira_maratona(ficha, semanas_totais)
    alvo = 34 if performance else 32
    if construcao["aplicavel"]:
        # Primeira maratona (Raul 16/12, Opcao C): piso 28, meta
        # 30 cheios; performance segue 32-34.
        alvo = construcao["alvo_km"]
    if dist in TETO_LONGAO_KM and dist != "42 km":
        alvo = min(alvo, TETO_LONGAO_KM[dist])  # marcos tb 15/21 km
    duracao_max = 180 if performance else 200
    if construcao["aplicavel"]:
        # Quem e lento precisa de tempo para a distancia: teto
        # de 3h50 so nas exposicoes de pico da construcao.
        duracao_max = construcao["duracao_max_min"]
    dor = bool(getattr(ficha, "dor_atual", False)) or getattr(ficha, "lesao_12m", None) == "com_dor"
    pausa = getattr(ficha, "pausa_recente", None) in ("7_14d", "mais_14d", "doenca")
    freios = list(construcao["travas"]) if construcao["aplicavel"] else []
    teto_dor_pausa = None
    if dor:
        teto_dor_pausa = TETO_LONGAO_DOR_KM.get(dist, 18)
        alvo = min(alvo, teto_dor_pausa); duracao_max = min(duracao_max, 120)
        if "dor" not in freios: freios.append("dor")
    elif pausa:
        teto_dor_pausa = TETO_LONGAO_PAUSA_KM.get(dist, 24)
        alvo = min(alvo, teto_dor_pausa)
        if "retorno de pausa" not in freios: freios.append("retorno de pausa")
    if (getattr(ficha, "idade", None) or 0) >= 60 and not construcao["aplicavel"]:
        alvo = min(alvo, 30); freios.append("idade/recuperação")
    if pace_longo_seg_km:
        alvo = min(alvo, max(1, int(duracao_max * 60 // pace_longo_seg_km)))
    volume = volume_semana or getattr(ficha, "volume_semanal", 0) or 0
    n_dias = len(getattr(ficha, "dias_treino", []) or [])
    # Suporte de volume: fração máxima do longo na semana de pico
    # por dias de treino. Com 6-7 dias, 34 km em ~105 km = 32% —
    # cabe sem concentrar; com volume baixo, o suporte segura o
    # longo (30-32 km de primeira maratona exige semana que
    # sustente, não é meta automática).
    fracao_suporte = {3: 0.42, 4: 0.38 if dist == "42 km" else 0.34, 5: 0.38, 6: 0.36}.get(n_dias, 0.35)  # 4d maratona 0,38: constroi 32 km sem concentrar (16/12)
    if dist in ("15 km", "21 km") and n_dias >= 4:
        fracao_suporte = 0.38
    if construcao["aplicavel"] and not construcao["bloqueado"]:
        # Custo honesto da Opcao C: o longo de 28-30 km concentra
        # ate ~50% da semana-pico de quem parte de 40-45 km/sem;
        # vespera e dias comuns sao aliviados para compensar.
        fracao_suporte = 0.50
    suporte_km = int(volume * fracao_suporte) if volume else alvo
    teto_ponte = None
    if maior_sessao_30d_km:
        if construcao["aplicavel"] and not construcao["bloqueado"]:
            # Marco de construcao: +2 km por exposicao sobre o
            # maior ja exibido (10% puro travava a chegada a 30).
            teto_ponte = int(float(maior_sessao_30d_km)) + 2
        else:
            teto_ponte = max(1, int(float(maior_sessao_30d_km) * 1.10))
    teto_semana = min(alvo, teto_ponte) if teto_ponte else alvo
    # Marcos progressivos do piso (exposições espaçadas, não
    # rotina): mantém o maior já feito na base, +2, +4 e o alvo
    # só nas semanas de pico (3-4 semanas antes da prova).
    piso = 0
    if (dist in ("42 km", "21 km", "15 km") and not dor and descarga
            and maior_sessao_30d_km and semanas_faltando is not None
            and semanas_faltando >= 3):
        # Descarga reduz, nao colapsa: longo ~85% do maior ja
        # alcancado (antes caia de 27 para 13-16 km e o retorno
        # virava salto).
        piso = int(min(0.85 * float(maior_sessao_30d_km), alvo,
                       teto_semana, suporte_km))
    if (dist in ("42 km", "21 km", "15 km") and not dor and not descarga
            and "Polimento" not in (fase or "")
            and semanas_faltando is not None and semanas_faltando >= 3
            and maior_sessao_30d_km):
        # Marco ancorado na maior sessao INICIAL declarada (nao
        # na rolante, que sobe a cada exposicao e faria o marco
        # fugir para frente: 30 -> marco 34 uma semana depois).
        # Ancora limitada (16/12): declarado nao verificavel nao
        # congela nem autoriza salto; ver maior_sessao_inicial_estimada.
        maior = maior_sessao_inicial_estimada(ficha)[0]
        if construcao["aplicavel"] and not construcao["bloqueado"] and semanas_totais:
            # Marcos desde cedo, por semana do ciclo: ancora ->
            # alvo na semana-pico (5 antes da prova), exposicoes
            # de +1 a +2 km; descarga (85%) nao colapsa.
            semana_atual = semanas_totais - semanas_faltando
            semana_pico = max(2, semanas_totais - 5)
            progresso = min(1.0, max(0.0, (semana_atual - 1) / (semana_pico - 1)))
            marco = maior + (alvo - maior) * progresso
            piso = int(min(marco, alvo, teto_semana, suporte_km))
            if piso < marco:
                freios.append("suporte de volume/ponte")
            return {"alvo_km": alvo, "teto_semana_km": teto_semana,
                    "suporte_km": suporte_km, "piso_km": piso,
                    "duracao_max_min": duracao_max,
                    "performance": performance, "iniciante": iniciante,
                    "freios": freios, "teto_ponte_km": teto_ponte,
                    "teto_dor_pausa_km": teto_dor_pausa,
                    "construcao": construcao,
                    "texto": ("Longão de primeira maratona em construção por "
                              "marcos graduais rumo a 28-30 km, com véspera "
                              "protegida e dias comuns aliviados; prontidão "
                              "ruim (sono, dor, PSE ou aderência) segura a "
                              "progressão.")}
        # Marcos interpolam da ancora ao alvo em tercos: com
        # ancora 28 e alvo 34 da 28->30->32->34; com ancora
        # baixa (dado errado) o ciclo ainda chega ao pico sem
        # salto unico, porque as exposicoes sao espacadas e o
        # teto de +10% sobre o maior exibido continua valendo.
        if semanas_faltando >= 10:
            marco = maior
        elif semanas_faltando >= 8:
            marco = maior + (alvo - maior) / 3
        elif semanas_faltando >= 6:
            marco = maior + 2 * (alvo - maior) / 3
        else:
            marco = alvo
        piso = int(min(marco, alvo, teto_semana, suporte_km))
        if piso < marco:
            freios.append("suporte de volume/ponte")
    return {"alvo_km": alvo, "teto_semana_km": teto_semana,
            "suporte_km": suporte_km, "piso_km": piso,
            "duracao_max_min": duracao_max,
            "performance": performance, "iniciante": iniciante,
            "freios": freios, "teto_ponte_km": teto_ponte,
                    "teto_dor_pausa_km": teto_dor_pausa,
            "construcao": construcao,
            "texto": ("Longão administrado pelo menor limite entre perfil, tempo, "
                      "volume, dias, histórico, dor e combustível; prontidão ruim "
                      "(sono, dor, PSE ou aderência) segura a progressão.")}


def modulo_forca_cerebro(ficha, fase="", semanas_faltando=None):
    """Força como módulo separado da corrida (Llanos-Lagos 2024).

    Carga alta + pliometria/combinado melhoraram economia; força
    submáxima/isométrica, não. Iniciante/dor começa técnico e
    submáximo por segurança e progride; força não conta como
    qualidade de corrida nem promete prevenção de lesão.
    """
    dor = bool(getattr(ficha, "dor_atual", False)) or \
        getattr(ficha, "tipo_dor", None) in ("tendinea", "ossea_focal")
    iniciante = "Iniciante" in (getattr(ficha, "experiencia", "") or "")
    if "Polimento" in (fase or "") or semanas_faltando == 0:
        return {"frequencia": "1x leve", "texto": "Força no polimento: 1x leve, só gesto e ativação, sem carga nova nem dor muscular para a prova."}
    if dor:
        return {"frequencia": "2x adaptada",
                "texto": "Força adaptada à dor: sem pliometria nem salto; carga progressiva tolerada e, se for tendão, trabalho lento e pesado orientado (HSR) fora do dia de qualidade."}
    if iniciante:
        return {"frequencia": "2x progressiva",
                "texto": "Força 2x/semana como módulo separado: comece técnico e submáximo nas primeiras semanas e progrida a carga com orientação; o ganho de economia pede carga alta depois da aprendizagem, não no primeiro dia."}
    return {"frequencia": "2x",
            "texto": "Força 2x/semana como módulo separado (não conta como qualidade de corrida): multiarticulares pesados progressivos (rumo a 80% ou mais de 1RM com técnica) + pliometria de baixo volume se tolerar, longe da véspera do longo; bloco mínimo de 8-10 semanas."}


def combustivel_longo_cerebro(duracao_min, distancia="", semana=1):
    """Combustível treinável por duração, com progressão nos longos."""
    if not duracao_min or duracao_min < 60:
        return {"alvo_g_h": 0, "texto": "Longo abaixo de 1h: água conforme sede; combustível vira treino quando o longo passar de ~1h30."}
    if duracao_min < 90:
        alvo = 30
    elif duracao_min < 150:
        alvo = 45 if semana <= 4 else 60
    else:
        alvo = 60 if semana <= 6 else 75
    return {"alvo_g_h": alvo,
            "texto": (f"Combustível do longo: mire ~{alvo} g/h de carboidrato neste longo, "
                      "subindo 10-15 g/h a cada 1-2 longos até o alvo tolerado (60-90 g/h em >2h30), "
                      "registrando desconforto gastrointestinal; na prova, só o que foi treinado.")}


def ajuste_calor_cerebro(ficha):
    """Ajuste de ritmo por calor + aclimatação (consenso IOC 2023)."""
    calor = getattr(ficha, "calor_prova", None)
    dist = getattr(ficha, "distancia", "")
    if calor == "muito_quente":
        pct = 4 if dist in ("21 km", "42 km") else 3
        return {"ajuste_pct": -pct,
                "texto": (f"Calor forte previsto: ritmo-alvo ~{pct}% mais lento que o de clima ameno, "
                          "qualidade guiada por PSE/talk test e bloco de aclimatação de 10-14 dias antes da prova, sem roubar o polimento.")}
    if calor == "quente":
        pct = 3 if dist in ("21 km", "42 km") else 2
        return {"ajuste_pct": -pct,
                "texto": f"Calor previsto: ajuste o ritmo-alvo em ~{pct}% e aclimate por 10-14 dias; no treino quente, PSE e talk test mandam mais que o pace do relógio."}
    return {"ajuste_pct": 0,
            "texto": "Se a prova cair em calor, reduza o ritmo-alvo em 2-4% (mais em prova longa) e guie a qualidade por PSE/talk test."}


def predicao_e_pacing_cerebro(ficha):
    """Meta corrigida por volume + pacing controlado (Vickers 2016)."""
    dist = getattr(ficha, "distancia", "")
    volume = getattr(ficha, "volume_semanal", 0) or 0
    try:
        alvo_min = converter_para_minutos(ficha.tempo_alvo)
    except Exception:
        alvo_min = None
    if dist == "42 km" and alvo_min:
        if volume < 40:
            correcao = 0.06
        elif volume < 55:
            correcao = 0.04
        elif volume < 70:
            correcao = 0.025
        else:
            correcao = 0.015
        centro = alvo_min * (1 + correcao)
        return {"correcao_pct": round(correcao * 100, 1),
                "faixa_min": [round(centro * 0.99, 1), round(centro * 1.02, 1)],
                "texto": (f"Meta de maratona: tempo-alvo é teto otimista; centro realista "
                          f"~{round(correcao*100,1)}% acima até o volume sustentar. "
                          "Pacing: primeiros 5 km no máximo 2% acima do ritmo-alvo; acelerar só depois dos 30 km, se sobrar.")}
    if dist == "21 km":
        return {"correcao_pct": 0, "faixa_min": None,
                "texto": "Pacing da meia: primeiros 5 km controlados, nunca mais de 2% acima do ritmo-alvo; permissão para acelerar só depois dos 15 km."}
    return {"correcao_pct": 0, "faixa_min": None,
            "texto": "Pacing: largue no ritmo-alvo ou um pouco abaixo; quem sai forte demais paga no final."}


def dor_diferenciada_cerebro(ficha):
    """Tendão monitorado não é dor óssea focal: travas diferentes."""
    tipo = getattr(ficha, "tipo_dor", None)
    escala = getattr(ficha, "dor_escala", None)
    dor = bool(getattr(ficha, "dor_atual", False)) or \
        getattr(ficha, "lesao_12m", None) == "com_dor"
    if tipo == "ossea_focal":
        return {"nivel": "trava_dura", "bloqueia_qualidade": True,
                "texto": "Dor óssea focal é trava dura: sem testar correndo, sem qualidade nem salto; procure avaliação médica/fisioterapêutica antes de progredir."}
    if tipo == "tendinea":
        if escala is not None and escala > 5:
            return {"nivel": "reduzir_e_encaminhar", "bloqueia_qualidade": True,
                    "texto": "Dor tendínea acima de 5/10: reduza carga e velocidade e procure avaliação; não force o ciclo por cima da dor."}
        return {"nivel": "monitorada", "bloqueia_qualidade": True,
                "texto": "Dor tendínea monitorada: só siga leve se ficar ≤5/10, voltar ao basal na manhã seguinte e não piorar semana a semana; corte velocidade/subida/salto e inclua força lenta orientada."}
    if dor:
        return {"nivel": "conservadora", "bloqueia_qualidade": True,
                "texto": "Com dor atual, o plano fica conservador e sem tiro forte; dor que altera a passada, é focal no osso ou acorda à noite pede avaliação presencial."}
    return {"nivel": "nenhuma", "bloqueia_qualidade": False,
            "texto": "Sem dor declarada: qualquer dor focal no osso, noturna ou que altere a passada interrompe a progressão e pede avaliação."}


def ancoras_campo_cerebro():
    """Talk test/PSE como trava barata do leve e do limiar."""
    return {"leve": "fala frases completas com conforto (PSE 2-3/10)",
            "limiar": "fala só frases curtas, esforço controlado (PSE 6-7/10)",
            "texto": "Âncoras de campo: leve é conseguir falar frases completas (PSE 2-3/10); limiar é só frases curtas (PSE 6-7/10). Em calor, cansaço ou pace velho, a âncora manda mais que o relógio."}


def retorno_e_aderencia_cerebro(ficha):
    """Retorno pós-pausa, iniciante flexível e aderência."""
    pausa = getattr(ficha, "pausa_recente", None)
    iniciante = "Iniciante" in (getattr(ficha, "experiencia", "") or "")
    if pausa in ("mais_14d", "doenca"):
        retorno = "Retorno pós-pausa/doença: recomece perto de 50-70% do volume anterior, volume antes de intensidade; cross-training mantém aeróbio, mas não substitui tolerância ao impacto."
        fator = 0.65
    elif pausa == "7_14d":
        retorno = "Retorno de pausa de 7-14 dias: volte uma semana no ciclo e retome a progressão sem compensar o que faltou."
        fator = 0.85
    elif pausa == "ate_7d":
        retorno = "Pausa curta (até 7 dias): retome o ciclo sem dobrar treino para compensar."
        fator = 1.0
    else:
        retorno = "Perdeu um treino, não compense dobrando o seguinte: siga o ciclo."
        fator = 1.0
    aderência = ("Aderência: uma meta de processo por semana (ex.: cumprir os dias leves) + registro simples "
                 "de feito/PSE/dor/sono; plano B de 20 min vale mais que semana zerada.")
    if iniciante:
        aderência += " Iniciante pode repetir a semana sem punição: concluir o ciclo vale mais que o ritmo."
    return {"fator_volume_inicial": fator, "retorno": retorno,
            "aderencia": aderência, "texto": retorno + " " + aderência}

def _itens_estrategia_finais(ficha):
    """Itens rotulados do bloco de estratégia dos avisos finais.

    Fonte única PT×EN (Bloco 2, F-ED1/F-ED2): o PDF PT renderiza
    estes itens e o PDF EN traduz os mesmos corpos — paridade de
    conteúdo por construção, não por manutenção dupla. Cada corpo
    passa pela deduplicação rótulo×corpo (F-ED1): os textos do
    cérebro começam com o próprio rótulo ("Combustível do longo:
    mire...", "Âncoras de campo: leve é...") e a junção antiga
    imprimia "- Combustível: Combustível do longo: ...".
    """
    from i18n_en import corpo_sem_rotulo_repetido
    itens = [
        ("Prova", predicao_e_pacing_cerebro(ficha)["texto"]),
        ("Sono e rotina",
         "nas semanas de polimento, sono e horário regular valem "
         "mais que um treino extra."),
        ("Combustível",
         combustivel_longo_cerebro(180, ficha.distancia, 8)["texto"]),
        ("Calor", ajuste_calor_cerebro(ficha)["texto"]),
        ("Âncoras", ancoras_campo_cerebro()["texto"]),
        ("Contingência", retorno_e_aderencia_cerebro(ficha)["texto"]),
    ]
    return [(rotulo, corpo_sem_rotulo_repetido(rotulo, texto))
            for rotulo, texto in itens]

def _banco_estimulos(fase, dist_nome, experiencia, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6, perfil=None):
    """Banco de estímulos EQUIVALENTES por objetivo fisiológico e fase.

    Variação controlada (pedido do Raul, 11/12): dois alunos com a
    mesma ficha não podem receber planilhas gêmeas — isso queimaria
    a credibilidade de "personalizada". Cada pool reúne formatos
    diferentes do MESMO objetivo (VO2: 400/800/1000 m, fartlek,
    subidas; limiar: contínuo, cruzeiros, blocos; ritmo: fartlek de
    prova, blocos), todos nas mesmas zonas VDOT e com dist_parte na
    mesma faixa, então trocar o formato não muda a carga planejada:
    volume semanal, tetos de sessão, espaçamento e progressão vêm
    de planejar_semanas/distribuir_volumes e não são tocados aqui.
    Devolve (pool_primario, pool_secundario).
    """
    is_curta_media = dist_nome in ["3 km", "5 km", "10 km"]
    is_iniciante = "Iniciante" in experiencia
    # Trava do iniciante (P3, auditoria literatura 16/12): nenhum
    # estímulo específico em Z5/Z6 — VO2 e ritmo forte nascem no
    # teto do limiar (Z4) e velocidade vira ativação controlada.
    z_vo2 = p_Z4 if is_iniciante else p_Z5
    z_vel = p_Z5 if is_iniciante else p_Z6
    # Nomenclatura honesta do iniciante: pace de limiar não se
    # chama VO2/Z5 no texto que o aluno lê.
    rot_vo2 = "Ritmo/Sustentação" if is_iniciante else "VO2/Ritmo"
    rot_vo2_curto = "Sustentação" if is_iniciante else "VO2"
    zona_vo2_txt = "Z4" if is_iniciante else "Z5"

    if "Polimento" in fase:
        primario = [
            _estimulo("ativacao", 2.8, f"Ativação de Ritmo: 2km Limiar ({p_Z4}) + 4x 200m Velocidade ({z_vel}) c/ 1' rec"),
            _estimulo("ativacao", 3, f"Ativação Progressiva: 3km começando em Z2 ({p_Z2}) e terminando em Z4 ({p_Z4}) + 4x 80m strides"),
            _estimulo("ativacao", 2, f"Ativação Curta: 6x 200m em ritmo de prova ({z_vo2}) c/ 1' rec, sem forçar"),
            _estimulo("ativacao", 2.4, f"Ativação em Blocos: 3x 800m em Z4 ({p_Z4}) c/ 400m leves entre blocos"),
            _estimulo("ativacao", 1.5, f"Ativação Progressiva Curta: 5x 300m progressivos até Z4 ({p_Z4}) c/ retorno leve"),
        ]
        secundario = [
            _estimulo("reatividade", 1.2, f"Fartlek Leve de Reatividade: 4x 300m Z5 ({z_vo2}) c/ 300m leves Z2 ({p_Z2}) entre trechos"),
            _estimulo("reatividade", 0.9, f"Reatividade: 6x 150m progressivos até Z5 ({z_vo2}) c/ retorno leve"),
            _estimulo("reatividade", 0.5, "Rampa Leve de Ativação: 6x 80m subida controlada c/ descida leve"),
            _estimulo("reatividade", 0.8, f"Strides de Polimento: 8x 100m progressivos até Z4 ({p_Z4}) c/ retorno leve"),
            _estimulo("reatividade", 1.0, f"Fartlek de Toque: 5x 200m Z4 ({p_Z4}) c/ 200m leves entre trechos"),
        ]
        return primario, secundario

    if "Base" in fase:
        # Fundação: quase só leve (Lydiard/Daniels). Nada de tiro
        # forte Z5/Z6 na base; strides curtos e subidas controladas.
        primario = [
            _estimulo("aerobico", 4, f"Fartlek Aeróbico: 4x 1km Moderado ({p_Z3}) c/ 2' leves entre trechos"),
            _estimulo("forca", 1, "Rampa de Força: 10x 100m subida firme (esforço forte) c/ descida leve"),
            _estimulo("coordenacao", 0.8, f"Strides de Coordenação: 8x 100m progressivos até Z4 ({p_Z4}) c/ retorno leve"),
            _estimulo("aerobico", 4, f"Fartlek Progressivo: 8x 500m em Z3 ({p_Z3}), cada trecho um pouco mais firme, c/ 1' leve entre trechos"),
            _estimulo("aerobico", 4, f"Rodagem Moderada Progressiva: 4km moderados, cada km um pouco mais rápido, terminando em Z3 ({p_Z3})"),
            _estimulo("forca", 1.2, "Subidas Longas: 6x 200m subida firme c/ descida leve (força específica sem impacto de tiro)"),
            _estimulo("coordenacao", 1.6, f"Fartlek Curto Leve: 8x 200m Z3 ({p_Z3}) c/ 200m leves Z2 ({p_Z2}) entre trechos"),
            _estimulo("aerobico", 4, f"Blocos Moderados: 4x 1km em Z3 ({p_Z3}) c/ 1' leve entre blocos"),
            _estimulo("aerobico", 4, f"Tempo Aeróbico Contínuo: 4km firmes e controlados em Z3 ({p_Z3}), respiração ainda conversável"),
            _estimulo("aerobico", 4, f"Fartlek de Blocos Crescentes: 1km + 1,5km + 1,5km em Z3 ({p_Z3}) c/ 2' leves entre blocos"),
            _estimulo("aerobico", 3.75, f"Blocos Moderados de 750m: 5x 750m em Z3 ({p_Z3}) c/ 250m leves entre blocos"),
            _estimulo("aerobico", 4.2, f"Fartlek Ondulado: 6x 700m em Z3 ({p_Z3}) c/ 300m leves entre trechos"),
            _estimulo("aerobico", 4, f"Moderado em Terços: 4km em Z3 ({p_Z3}), cada terço um pouco mais firme, sem passar do limiar"),
            _estimulo("aerobico", 4.5, f"Cruzeiros Aeróbicos: 3x 1500m em Z3 ({p_Z3}) c/ 500m leves entre blocos"),
        ]
        secundario = [
            _estimulo("forca", 0.8, "Rampa Curta: 8x 100m subida controlada c/ descida leve"),
            _estimulo("coordenacao", 0.6, f"Strides Curtos: 6x 100m progressivos até Z4 ({p_Z4}) c/ retorno leve"),
            _estimulo("aerobico", 3, f"Fartlek Leve: 6x 500m em Z3 ({p_Z3}) c/ 1' leve entre trechos"),
            _estimulo("forca", 0.8, "Rampa Progressiva: 8x 100m subida, cada repetição um pouco mais firme, descida leve"),
            _estimulo("aerobico", 3, f"Blocos Moderados Curtos: 3x 1km em Z3 ({p_Z3}) c/ 1' leve entre blocos"),
            _estimulo("aerobico", 3, f"Rodagem Moderada Curta: 3km moderados em Z3 ({p_Z3}), sem forçar"),
            _estimulo("aerobico", 3, f"Progressivo Curto: 3km moderados terminando em Z3 ({p_Z3})"),
            _estimulo("aerobico", 3, f"Fartlek Aeróbico Curto: 3x 1km em Z3 ({p_Z3}) c/ 2' leves entre trechos"),
            _estimulo("aerobico", 3, f"Rodagem Moderada em Blocos: 2x 1,5km em Z3 ({p_Z3}) c/ 2' leves entre blocos"),
            _estimulo("aerobico", 3, f"Blocos Curtos Moderados: 6x 500m em Z3 ({p_Z3}) c/ 250m leves entre blocos"),
            _estimulo("aerobico", 3, f"Fartlek de Minutos: 6x 500m firmes em Z3 ({p_Z3}) c/ 500m leves entre trechos"),
            _estimulo("coordenacao", 1.2, f"Strides Estendidos Leves: 6x 200m progressivos até Z4 ({p_Z4}) c/ retorno leve"),
        ]
        return primario, secundario

    if is_curta_media:
        primario = [
            _estimulo("vo2", 4, f"Tiros 400m ({rot_vo2}): 8x 400m ({z_vo2}) c/ 1' rec"),
            _estimulo("limiar", 4, f"Limiar de Lactato: 4km contínuos em Ritmo de Limiar ({p_Z4})"),
            _estimulo("velocidade", 2.2, f"Tiros 200m + Rampa: 8x 200m ({z_vel}) c/ 1'30\" rec + 6x 100m subida"),
            _estimulo("vo2", 5, f"Tiros 1000m (Sustentação): 4x 1000m ({z_vo2}) c/ 2' rec"),
            _estimulo("ritmo", 4, f"Fartlek Específico: 8x 500m {zona_vo2_txt} ({z_vo2}) c/ 1' leve entre trechos"),
            _estimulo("vo2", 4, f"Tiros 800m ({rot_vo2_curto}): 5x 800m ({z_vo2}) c/ 2' rec"),
            _estimulo("limiar", 4, f"Cruzeiros de Limiar: 4x 1000m ({p_Z4}) c/ 1' rec"),
            _estimulo("velocidade", 2, f"Tiros 200m (Velocidade): 10x 200m ({z_vel}) c/ retorno leve completo"),
            _estimulo("ritmo", 4, f"Blocos de Ritmo: 3x (1km Z4 [{p_Z4}] + 400m {zona_vo2_txt} [{z_vo2}]) c/ 2' rec"),
            _estimulo("vo2", 3.6, f"Tiros 600m ({rot_vo2}): 6x 600m ({z_vo2}) c/ 300m leves entre repetições"),
            _estimulo("limiar", 4.5, f"Cruzeiros de 1500m: 3x 1500m em Ritmo de Limiar ({p_Z4}) c/ 300m leves entre repetições"),
            _estimulo("ritmo", 4, f"Blocos de 800m em Z4: 5x 800m ({p_Z4}) c/ 200m leves entre blocos"),
            _estimulo("vo2", 3, f"Tiros 300m ({rot_vo2_curto}): 10x 300m ({z_vo2}) c/ 200m leves entre repetições"),
            _estimulo("limiar", 4, f"Limiar Progressivo: 4km começando em Z3 ({p_Z3}) e terminando em Ritmo de Limiar ({p_Z4})"),
            _estimulo("ritmo", 3.6, f"Fartlek de 600m: 6x 600m Z4 ({p_Z4}) c/ 200m leves entre trechos"),
        ]
        secundario = [
            _estimulo("velocidade", 3, f"Tiros Curtos 200m: 10x 200m ({z_vel}) c/ 1'30\" rec"),
            _estimulo("limiar", 3, f"Limiar Fracionado: 3x 1000m ({p_Z4}) c/ 1'30\" rec"),
            _estimulo("velocidade", 3, f"Tiros 300m: 8x 300m ({z_vel}) c/ 1'30\" rec"),
            _estimulo("ritmo", 3, f"Fartlek de Ritmo: 6x 500m Z4 ({p_Z4}) c/ 1' leve entre trechos"),
            _estimulo("vo2", 3.2, f"Tiros 800m Curtos ({rot_vo2_curto}): 4x 800m ({z_vo2}) c/ 300m leves entre repetições"),
            _estimulo("limiar", 3, f"Cruzeiros Curtos: 6x 500m em Ritmo de Limiar ({p_Z4}) c/ 200m leves entre repetições"),
            _estimulo("velocidade", 2.4, f"Tiros 150m (Velocidade): 12x 150m ({z_vel}) c/ retorno leve completo"),
            _estimulo("ritmo", 3, f"Blocos de 1000m em Z4: 3x 1000m ({p_Z4}) c/ 200m leves entre blocos"),
        ]
    else:
        primario = [
            _estimulo("limiar", 6, f"Limiar Fracionado: 3x 2000m ({p_Z4}) c/ 2'30\" rec"),
            _estimulo("vo2", 5, f"Tiros 1000m ({rot_vo2_curto}/Limiar): 5x 1000m ({z_vo2}) c/ 2' rec"),
            _estimulo("limiar", 6, f"Tempo Run (Limiar Contínuo): 6km em Ritmo de Limiar ({p_Z4})"),
            _estimulo("vo2", 3, f"Tiros 400m + Rampa: 6x 400m ({z_vo2}) c/ 1' rec + 6x 100m subida"),
            _estimulo("ritmo", 5, f"Fartlek de Prova: 5x 1km Z4 ({p_Z4}) c/ 2' leves entre trechos"),
            _estimulo("vo2", 5, f"Tiros 800m ({rot_vo2_curto}): 6x 800m ({z_vo2}) c/ 2' rec"),
            _estimulo("limiar", 6, f"Cruzeiros Estendidos: 2x 3000m ({p_Z4}) c/ 3' rec"),
            _estimulo("ritmo", 6, f"Blocos de Ritmo de Prova: 3x 2km em Z4 ({p_Z4}) c/ 2' leves entre blocos"),
            _estimulo("vo2", 2.5, f"Subidas de {rot_vo2_curto}: 10x 250m subida forte c/ descida leve (mesmo esforço dos tiros, sem impacto)"),
            _estimulo("limiar", 6, f"Cruzeiros de 1500m: 4x 1500m em Ritmo de Limiar ({p_Z4}) c/ 300m leves entre repetições"),
            _estimulo("ritmo", 6, f"Blocos Estendidos de Ritmo: 2x 3000m em Z4 ({p_Z4}) c/ 500m leves entre blocos"),
            _estimulo("vo2", 4.8, f"Tiros 1200m ({rot_vo2_curto}): 4x 1200m ({z_vo2}) c/ 400m leves entre repetições"),
            _estimulo("limiar", 6, f"Limiar Progressivo Estendido: 6km começando em Z3 ({p_Z3}) e terminando em Ritmo de Limiar ({p_Z4})"),
            _estimulo("ritmo", 6, f"Fartlek de 1500m: 4x 1500m Z4 ({p_Z4}) c/ 500m leves entre trechos"),
            _estimulo("vo2", 3.6, f"Tiros 600m ({rot_vo2}): 6x 600m ({z_vo2}) c/ 300m leves entre repetições"),
        ]
        secundario = [
            _estimulo("vo2", 4, f"Tiros 400m (Economia/{rot_vo2_curto}): 8x 400m ({z_vo2}) c/ 1' rec"),
            _estimulo("velocidade", 1.8, f"Tiros 200m + Rampa: 6x 200m ({z_vel}) c/ 1'30\" rec + 6x 100m subida"),
            _estimulo("limiar", 4, f"Limiar Curto Fracionado: 4x 1000m ({p_Z4}) c/ 1' rec"),
            _estimulo("ritmo", 4, f"Fartlek Controlado: 8x 500m Z4 ({p_Z4}) c/ 1' leve entre trechos"),
            _estimulo("limiar", 4, f"Cruzeiros de 800m: 5x 800m em Ritmo de Limiar ({p_Z4}) c/ 200m leves entre repetições"),
            _estimulo("ritmo", 4.5, f"Blocos de 1500m em Z4: 3x 1500m ({p_Z4}) c/ 300m leves entre blocos"),
            _estimulo("vo2", 4, f"Tiros 1000m Curtos ({rot_vo2_curto}): 4x 1000m ({z_vo2}) c/ 300m leves entre repetições"),
            _estimulo("limiar", 4, f"Tempo Progressivo: 4km começando em Z3 ({p_Z3}) e terminando em Ritmo de Limiar ({p_Z4})"),
        ]
    return primario, secundario


_ZONA_DOSE_OBJETIVO = {"limiar": "T", "ritmo": "T", "vo2": "I",
                       "velocidade": "R", "coordenacao": "R", "reatividade": "R",
                       "ativacao": "R", "aerobico": "T", "forca": "R"}


# Teto absoluto de dose por objetivo (km de qualidade numa sessão):
# percentual sozinho vira dose extrema em volume alto (auditoria
# 12/12: 11 km de limiar + 22x400 m no experiente de ~110 km/sem).
TETO_DOSE_ABSOLUTO_KM = {"limiar": 9.0, "ritmo": 9.0, "vo2": 6.0,
                         "aerobico": 8.0, "velocidade": 2.5,
                         "coordenacao": 2.5, "reatividade": 1.2,
                         "ativacao": 1.6, "forca": 2.5}


def _dose_maxima_estimulo(est, volume_semana, unico=False,
                          descarga=False, conservador=False, dist_nome=None):
    """Teto de dose (km de qualidade) de um estímulo numa semana.

    Tetos Daniels por zona (T 10%, I 8%, R 5% do volume) E teto
    absoluto por objetivo. Com UM estímulo só na semana (<=4 dias,
    regra 80/20 do Raul), a fração de zona sobe (T 15%, I 12%) para
    a semana alcançar a faixa sem segunda exposição — o teto
    absoluto continua valendo. Descarga e dor/conservador cortam
    a dose de verdade: no máximo ~7-8% da semana e 6 km.
    """
    if not volume_semana:
        return None
    zona = _ZONA_DOSE_OBJETIVO.get(est["objetivo"], "T")
    if unico:
        fracao = {"T": 0.15,
                  "I": 0.15 if dist_nome in ("3 km", "5 km", "10 km") else 0.12,
                  "R": 0.06}[zona]
    else:
        fracao = TETO_DOSE_ZONA[zona]
    teto = volume_semana * fracao
    teto = min(teto, TETO_DOSE_ABSOLUTO_KM.get(est["objetivo"], 9.0))
    if est["objetivo"] == "limiar" and "contínuo" in est["desc_parte"].lower():
        teto = min(teto, 8.0)  # limiar contínuo longo demais vira prova
    if "subida" in est["desc_parte"] and est["objetivo"] == "vo2":
        teto = min(teto, 3.0)
    if descarga:
        teto = min(teto, 6.0, max(2.0, volume_semana * 0.07))
    if conservador:
        teto = min(teto, 6.0, max(2.0, volume_semana * 0.08))
    return teto


def _reescrever_dose(est, dose_alvo, p_Z3, p_Z4, p_Z5, p_Z6):
    """Reescreve o estímulo na dose alvo (km de qualidade).

    Texto igual à dose contada, nos dois sentidos: escala para
    baixo quando o formato passa do teto e para cima até a
    alocação da semana quando o formato é pequeno demais para o
    orçamento 80/20 (auditoria 12/12: qualidade em 5-7% com
    orçamento de 15-20% sobrando). A dose final nunca passa do
    alvo: repetições arredondam para baixo.
    """
    if dose_alvo is None:
        return est
    if abs(est["dist_parte"] - dose_alvo) < 0.05:
        return est
    obj = est["objetivo"]
    titulo = est["desc_parte"].split(":")[0].strip()
    # "Contínuo" no título só sobrevive se o formato final for
    # contínuo de verdade (auditoria 12/12: "Tempo Contínuo: ...
    # em blocos" é contraditório). Formato em repetições/blocos
    # perde o "Contínuo" do nome.
    titulo_sem_continuo = (titulo.replace(" Contínuo", "")
                           .replace("Contínuo ", "").strip(" -"))
    # Formato de repetições: mantém a distância da repetição do
    # formato original (400/800/1000m, cruzeiros, subidas...).
    m = re.search(r"(\d+)x (\d+)m", est["desc_parte"])
    if m and obj in ("vo2", "velocidade", "coordenacao", "reatividade",
                     "forca", "limiar", "ritmo", "aerobico") \
            and int(dose_alvo * 1000 // int(m.group(2))) >= 1:
        rep_m = int(m.group(2))
        reps = max(1, int(dose_alvo * 1000 // rep_m))
        if obj in ("reatividade", "ativacao"):
            reps = min(reps, 6)  # taper: toque de ritmo, não sessão
        dose = round(reps * rep_m / 1000, 2)
        titulo = titulo_sem_continuo
        # Recuperação em DISTÂNCIA, contada no total do dia.
        rec_m = 200 if rep_m <= 400 else 300 if rep_m <= 800 else 400
        if obj == "vo2":
            desc = f"{titulo}: {reps}x {rep_m}m ({p_Z5}) c/ {rec_m}m leves entre repetições"
            if "subida" in est["desc_parte"]:
                desc = f"{titulo}: {reps}x {rep_m}m subida forte c/ descida leve"
        elif obj == "velocidade":
            desc = f"{titulo}: {reps}x {rep_m}m ({p_Z6}) c/ {rec_m}m leves entre repetições"
        elif obj == "forca":
            desc = f"{titulo}: {reps}x {rep_m}m subida firme c/ descida leve"
        elif obj == "coordenacao":
            desc = f"{titulo}: {reps}x {rep_m}m progressivos até Z4 ({p_Z4}) c/ retorno leve"
        elif obj == "reatividade":
            desc = f"{titulo}: {reps}x {rep_m}m progressivos até Z5 ({p_Z5}) c/ retorno leve"
        elif obj == "limiar":
            desc = f"{titulo}: {reps}x {rep_m}m em Ritmo de Limiar ({p_Z4}) c/ 200m leves entre repetições"
        elif obj == "ritmo":
            desc = f"{titulo}: {reps}x {rep_m}m em Z4 ({p_Z4}) c/ 200m leves entre trechos"
        else:  # aerobico
            desc = f"{titulo}: {reps}x {rep_m}m moderados em Z3 ({p_Z3}) c/ 200m leves entre trechos"
        if reps == 1:
            # 1 repetição não tem "entre repetições": vira contínuo
            # (limiar/ritmo/aeróbico) ou perde a frase de recuperação.
            if obj == "limiar":
                desc = f"Limiar: {fmt_km(dose)}km contínuos em Ritmo de Limiar ({p_Z4})"
            elif obj == "ritmo":
                desc = f"Ritmo: {fmt_km(dose)}km contínuos em Z4 ({p_Z4})"
            elif obj == "aerobico":
                desc = f"Moderado: {fmt_km(dose)}km contínuos em Z3 ({p_Z3})"
            else:
                desc = re.sub(r" c/ [^+]*$", "", desc)
        return _estimulo(obj, dose, desc)
    dose = max(0.5, math.floor(dose_alvo * 2) / 2)
    if obj == "limiar":
        desc = f"{titulo}: {fmt_km(dose)}km contínuos em Ritmo de Limiar ({p_Z4})"
    elif obj in ("ritmo", "aerobico"):
        # Texto explícito (P3): bloco sempre com tamanho escrito —
        # "4,5km em blocos" não diz ao atleta como fracionar.
        # Tamanho de bloco que melhor encaixa na dose alvo sem
        # passar dela (3x1500=4,5 desperdiçaria alocação de 5,7).
        opcoes = []
        for rep_cand in (1000, 1500, 2000, 3000):
            reps_cand = int(dose * 1000 // rep_cand)
            if reps_cand >= 2:
                opcoes.append((reps_cand * rep_cand, reps_cand, rep_cand))
        _, reps, rep_m = max(opcoes) if opcoes else (1000, 2, 500)
        dose = round(reps * rep_m / 1000, 2)
        if obj == "ritmo":
            desc = (f"{titulo_sem_continuo}: {reps}x {rep_m}m em Z4 ({p_Z4}) "
                    "c/ 200m leves entre blocos")
        else:
            desc = (f"{titulo_sem_continuo}: {reps}x {rep_m}m moderados em Z3 "
                    f"({p_Z3}) c/ 200m leves entre blocos")
    elif obj == "vo2":
        reps = max(2, int(dose / 0.4))
        dose = round(reps * 0.4, 2)
        desc = f"{titulo_sem_continuo}: {reps}x 400m ({p_Z5}) c/ 200m leves entre repetições"
    elif obj in ("velocidade", "coordenacao", "reatividade", "ativacao"):
        reps = max(4, int(dose / 0.2))
        if obj in ("reatividade", "ativacao"):
            # Taper mais leve (P3): ativação é toque de ritmo, no
            # máximo 6x200m — nunca 7+ repetições toda semana.
            reps = min(reps, 6)
        dose = round(reps * 0.2, 2)
        desc = f"{titulo_sem_continuo}: {reps}x 200m ({p_Z6}) c/ 200m leves entre repetições"
    elif obj == "forca":
        reps = max(4, int(dose / 0.2))
        dose = round(reps * 0.2, 2)
        desc = f"{titulo}: {reps}x 200m subida firme c/ descida leve"
    return _estimulo(obj, dose, desc)


def _escalar_estimulo(est, teto_km, p_Z3, p_Z4, p_Z5, p_Z6):
    """Compatibilidade: só reduz a dose até o teto, se passar."""
    if teto_km is None or est["dist_parte"] <= teto_km:
        return est
    return _reescrever_dose(est, teto_km, p_Z3, p_Z4, p_Z5, p_Z6)


def _aplicar_tetos_dose(primario, secundario, volume_semana, max_p, max_s, p_Z3, p_Z4, p_Z5, p_Z6, unico=False, descarga=False, conservador=False, dist_nome=None):
    """Ajusta as doses ao orçamento da semana e aos tetos Daniels.

    max_p/max_s são as alocações (km) de cada estímulo dentro do
    orçamento de qualidade. Cada estímulo sobe até a sua alocação
    (sem passar do teto da zona/formato) ou desce até ela; se um
    formato não alcança a alocação (ex.: strides), a sobra é
    redistribuída para o outro estímulo, até o teto dele. Sem
    alocação (None), vale só o teto de zona — e só reduz.
    """
    def ajustar(est, aloc, sobra=0.0):
        teto = _dose_maxima_estimulo(est, volume_semana, unico=unico, descarga=descarga, conservador=conservador, dist_nome=dist_nome)
        if aloc is None:
            return _escalar_estimulo(est, teto, p_Z3, p_Z4, p_Z5, p_Z6), 0.0
        alvo = aloc + sobra
        if teto is not None:
            alvo = min(alvo, teto)
        novo = _reescrever_dose(est, alvo, p_Z3, p_Z4, p_Z5, p_Z6)
        return novo, max(0.0, aloc - novo["dist_parte"])

    primario, sobra_p = ajustar(primario, max_p)
    secundario, sobra_s = ajustar(secundario, max_s, sobra=sobra_p if max_s else 0.0)
    if sobra_s > 0 and max_p:
        # O secundário não alcançou a alocação: devolve a sobra ao
        # primário, até o teto dele.
        teto_p = _dose_maxima_estimulo(primario, volume_semana, unico=unico, descarga=descarga, conservador=conservador, dist_nome=dist_nome)
        alvo_p = primario["dist_parte"] + sobra_s
        if teto_p is not None:
            alvo_p = min(alvo_p, teto_p)
        if alvo_p > primario["dist_parte"] + 0.05:
            primario = _reescrever_dose(primario, alvo_p, p_Z3, p_Z4, p_Z5, p_Z6)
    return primario, secundario


# Rotação por objetivo com memória de bloco (P1/P2, auditoria
# literatura 16/12): o OBJETIVO da semana específica é determinístico
# por distância (ciclo de 4 semanas), garantindo exposição a VO2,
# limiar e ritmo ao longo do bloco — o sorteio escolhe só o FORMATO
# dentro do objetivo. Sem isso, ciclos inteiros de 3/5 km saíam sem
# nenhuma sessão de VO2máx. Sequências calibradas para o amador:
# 3/5 km alternam VO2 longo e limiar; 10 km tem limiar como centro
# com VO2 a cada 2 semanas; 15 km limiar/ritmo com VO2 de manutenção;
# 21/42 km limiar/ritmo (durabilidade entra pelo bloco do longo).
# Cérebro especialista (16/12): matriz de prioridades por distância
# na fase específica (% alvo das exposições de qualidade). Pesos são
# julgamento informado pela literatura, visíveis e ajustáveis —
# nunca "a IA decidiu". Durabilidade entra pelo bloco do longo.
MATRIZ_PRIORIDADES_CEREBRO = {
    "3 km": {"vo2": 45, "limiar": 25, "ritmo": 20, "durabilidade": 0},
    "5 km": {"vo2": 40, "limiar": 30, "ritmo": 20, "durabilidade": 0},
    "10 km": {"vo2": 20, "limiar": 45, "ritmo": 30, "durabilidade": 0},
    "15 km": {"vo2": 10, "limiar": 40, "ritmo": 30, "durabilidade": 15},
    "21 km": {"vo2": 10, "limiar": 35, "ritmo": 25, "durabilidade": 25},
    "42 km": {"vo2": 5, "limiar": 25, "ritmo": 20, "durabilidade": 45},
}

_ROTACAO_OBJETIVO = {
    "3 km": ("vo2", "limiar", "vo2", "ritmo"),
    "5 km": ("vo2", "limiar", "ritmo", "vo2"),
    "10 km": ("limiar", "vo2", "limiar", "ritmo"),
    "15 km": ("vo2", "limiar", "ritmo", "limiar"),
    "21 km": ("limiar", "ritmo", "limiar", "vo2"),
    "42 km": ("limiar", "ritmo", "limiar", "ritmo"),
}

# Pesos por distância dentro do pool (P2): identidade metodológica
# por prova sem seis bancos separados. Peso multiplica a chance do
# formato; a rotação acima continua mandando no objetivo.
_PESOS_OBJETIVO_DISTANCIA = {
    "3 km": {"vo2": 3.0, "velocidade": 2.0, "limiar": 1.5, "ritmo": 1.5},
    "5 km": {"vo2": 2.5, "limiar": 2.0, "ritmo": 1.5, "velocidade": 1.0},
    "10 km": {"limiar": 3.0, "vo2": 2.0, "ritmo": 1.5, "velocidade": 0.5},
    "15 km": {"limiar": 3.0, "ritmo": 2.5, "vo2": 1.0, "velocidade": 0.3},
    "21 km": {"limiar": 3.0, "ritmo": 2.5, "vo2": 0.8, "velocidade": 0.3},
    "42 km": {"limiar": 2.5, "ritmo": 3.0, "vo2": 0.4, "velocidade": 0.2},
}


def _objetivo_por_deficit(dist_nome, historico_objetivos, experiencia):
    """Otimizador por déficit: objetivo mais atrasado vs. matriz.

    Determinístico (desempate por ordem fixa), com travas: iniciante
    tem VO2 zerado. Durabilidade fica fora porque entra pelo bloco
    do longo, que consome a exposição da semana.
    """
    pesos = dict(MATRIZ_PRIORIDADES_CEREBRO.get(dist_nome, {}))
    pesos.pop("durabilidade", None)
    if "Iniciante" in (experiencia or ""):
        pesos["vo2"] = 0
    total_peso = sum(pesos.values()) or 1
    n = len([o for o in historico_objetivos if o in pesos])
    ordem = ("limiar", "vo2", "ritmo")
    melhor, melhor_deficit = None, None
    for obj in ordem:
        if pesos.get(obj, 0) <= 0:
            continue
        alvo = pesos[obj] / total_peso * (n + 1)
        deficit = alvo - historico_objetivos.count(obj)
        if melhor_deficit is None or deficit > melhor_deficit + 1e-9:
            melhor, melhor_deficit = obj, deficit
    return melhor


def _objetivo_da_semana(sem, fase, dist_nome, experiencia, perfil,
                        descarga=False, conservador=False):
    """Objetivo fisiológico garantido da semana específica, ou None
    quando a rotação não se aplica (base, polimento, descarga, dor/
    conservador, perfil base ou iniciante — travas mandam)."""
    if "Específica" not in fase or descarga or conservador:
        return None
    if perfil not in ("evolucao", "experiente"):
        return None
    if "Iniciante" in (experiencia or ""):
        return None
    seq = _ROTACAO_OBJETIVO.get(dist_nome)
    if not seq:
        return None
    return seq[(sem - 1) % len(seq)]


def _peso_estimulo(est, dist_nome):
    peso = _PESOS_OBJETIVO_DISTANCIA.get(dist_nome, {}).get(
        est["objetivo"], 1.0)
    desc = est["desc_parte"]
    # Intervalado longo (800/1000m) é o formato de VO2 com melhor
    # evidência para endurance (Rosenblat 2020): pesa mais que 400m.
    if est["objetivo"] == "vo2" and ("800m" in desc or "1000m" in desc):
        peso *= 2.0
    # Limiar fracionado acumula mais tempo de limiar com menos custo
    # que o contínuo longo (Haugen et al.): pesa mais nas longas.
    if est["objetivo"] == "limiar" and dist_nome in ("15 km", "21 km", "42 km"):
        peso *= 0.6 if "contínuo" in desc else 1.6
    return peso


def _escolher_ponderado(pool, dist_nome, rng, objetivo=None):
    candidatos = pool
    if objetivo:
        do_objetivo = [e for e in pool if e["objetivo"] == objetivo]
        if do_objetivo:
            candidatos = do_objetivo
    if rng is None:
        return candidatos[0]
    return rng.choices(
        candidatos,
        weights=[_peso_estimulo(e, dist_nome) for e in candidatos],
        k=1)[0]


_RE_MODERADO_GENERICO_O7 = re.compile(
    r"Moderado: ([\d,]+)km contínuos em Z3 (\(.+?km/h\))")


def _o7_aplicar_semana(tabela, sem, rng):
    """O7 (Bateria nº 4, 22/12/2026): rotação da REDAÇÃO da forma
    genérica de micro-dose, aplicada sobre a tabela FINAL da semana
    (é na reescrita de dose do dia — _estimulo_no_dia — que as
    formas variadas do banco colapsam para esta forma única).

    Medido em escala (baterias nº 3 e nº 4): o resíduo de repetição
    de qualidade em 3+ semanas seguidas é 100% a forma colapsada
    "Moderado: Xkm contínuos em Z3" com dose de qualidade ≤ 1,5 km
    em sessão total ≤ 5 km — em dia de 2–5 km, aquecimento +
    desaquecimento deixam ≤1,5 km e o conjunto de formas
    entregáveis naquela dose tem tamanho 1, então variar a DOSE é
    impossível sem desonestidade. O O7 varia só a redação da
    execução (contínuo × progressivo dentro da mesma zona Z3),
    alternando SEMANA a semana quando a forma genérica se repete
    em semanas seguidas: dose, zona, volume e pace NÃO mudam, e um
    plano sem repetição seguida sai byte a byte igual ao de antes.

    A decisão é POR SEMANA (não por linha): com 2 sessões moderadas
    na mesma semana, a segunda não pode "roubar" a alternância da
    primeira (medido na re-medição da bateria nº 4). E é idempotente
    por semana: remontagens da mesma semana (V2/V3) reaplicam a
    decisão gravada em vez de avançar o estado de novo.

    ENDURECIMENTO (micro-lote companheiro do F-2, 23/12/2026 —
    decisão (ii) do Raul): a alternância NÃO é mais uma máquina de
    estados sequencial sobre o rng ("última semana/última forma" +
    regra de adjacência de calendário). Aquela regra resetava a
    cadeia para a forma A em qualquer semana sem a forma genérica
    no meio: na ficha 210377 (semanas de micro-dose 1, 2, 3, 5, 6,
    7 — a 4 não tem) as formas entregues saíam A, B, A, A, B, A e,
    com 2 sessões na mesma semana partilhando a forma da semana, o
    atleta recebia a MESMA sessão colapsada 3 vezes seguidas
    (semanas 3, 5 e 5) — a monotonia que o O7 existe para quebrar,
    exposta por qualquer troca de semente. Agora a forma é FUNÇÃO
    PURA DA POSIÇÃO da semana entre as semanas de micro-dose do
    plano: posição ímpar = A, par = B, registradas num registro
    chaveado pelo número da semana (o mesmo padrão das variantes
    de rodagem leve do Bloco 5/O3). Semana sem a forma genérica
    APAGA o próprio registro (a última montagem da semana é a
    entregue), lacuna de calendário não reseta nada, e remontagem
    da mesma semana reaplica a decisão gravada sem tocar nas
    outras. Sem variável global; sem depender da ordem de sorteio
    do rng.
    """
    if rng is None:
        return

    def _eh_micro(tr):
        if "Moderado" not in (tr.get("Estrutura") or ""):
            return None
        m = _RE_MODERADO_GENERICO_O7.search(tr["Estrutura"])
        if not m:
            return None
        try:
            dose = float(m.group(1).replace(",", "."))
            km = float((tr.get("Treino") or "").replace("km", "")
                       .strip().replace(",", "."))
        except ValueError:
            return None
        return m if (dose <= 1.5 and km <= 5.0) else None

    decisoes = getattr(rng, "_o7_decisoes_semana", None)
    if decisoes is None:
        decisoes = {}
        try:
            rng._o7_decisoes_semana = decisoes
        except Exception:
            decisoes = {}
    alvos = [(tr, _eh_micro(tr)) for tr in tabela]
    alvos = [(tr, m) for tr, m in alvos if m is not None]
    if not alvos:
        # A montagem entregue desta semana não tem a forma genérica:
        # apaga o registro dela (remontagem V2/V3 pode ter trocado
        # o sorteio) para a posição das próximas semanas contar só
        # semanas de micro-dose entregues.
        decisoes.pop(sem, None)
        return
    if sem in decisoes:
        forma = decisoes[sem]
    else:
        # Posição desta semana entre as semanas de micro-dose já
        # registradas (1 = primeira): ímpar = A, par = B. Lacuna de
        # calendário não entra na conta — só semanas com a forma.
        posicao = 1 + sum(1 for s in decisoes if s < sem)
        forma = "B" if posicao % 2 == 0 else "A"
        decisoes[sem] = forma
    if forma == "A":
        return
    for tr, m in alvos:
        novo = (f"Moderado progressivo: {m.group(1)}km dentro da zona "
                f"Z3 {m.group(2)}, terminando no teto da zona")
        tr["Estrutura"] = (tr["Estrutura"][:m.start()] + novo
                           + tr["Estrutura"][m.end():])


def escolher_estimulos_qualidade(sem, fase, dist_nome, experiencia, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6, rng=None, max_dist_parte_primario=None, max_dist_parte_secundario=None, volume_semana=None, perfil=None, descarga=False, unico=False, conservador=False, registrar_historico=True):
    """Estímulos de qualidade da semana.

    Sem rng: rotação determinística pelos pools (compatibilidade e
    testes). Com rng (random.Random semeado por plano): escolha
    pseudoaleatória dentro do banco de equivalentes da fase, com
    anti-duplicata — o secundário nunca repete o primário nem o
    mesmo formato. Repetir um formato em semanas diferentes pode
    acontecer e não é problema; o que a semente por aluno evita é
    dois planos idênticos para fichas idênticas.
    """
    pool_primario, pool_secundario = _banco_estimulos(
        fase, dist_nome, experiencia, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6, perfil=perfil)
    if perfil == "base" and volume_semana and volume_semana >= 25:
        # Base/dor em volume alto: o estímulo único precisa ser
        # aeróbico/limiar/ritmo — strides/subidas têm dose pequena
        # demais para ser a qualidade da semana inteira.
        pool_primario = [e for e in pool_primario
                         if e["objetivo"] in ("limiar", "ritmo", "aerobico")] or pool_primario
        pool_secundario = [e for e in pool_secundario
                           if e["objetivo"] in ("limiar", "ritmo", "aerobico")] or pool_secundario
    if perfil == "base" and "Específica" in fase:
        # Base: sem VO2/velocidade forte nem no específico; limiar
        # leve, ritmo controlado e força.
        pool_primario = [e for e in pool_primario if e["objetivo"] in ("limiar", "ritmo", "forca", "aerobico")] or pool_primario
        pool_secundario = [e for e in pool_secundario if e["objetivo"] in ("limiar", "ritmo", "forca", "aerobico")] or pool_secundario
    elif perfil in ("evolucao", "experiente") and volume_semana:
        # Faixa 80/20 de verdade (auditoria 12/12): para quem tem
        # lastro, os dois estímulos precisam ser formatos cuja dose
        # alcança o orçamento — strides/subidas/velocidade têm dose
        # pequena por natureza e derrubavam a qualidade para 5-7%.
        # Na base, qualidade é moderada (Z3 aeróbico, piramidal);
        # no específico, limiar/VO2/ritmo. A variedade continua
        # dentro desses objetivos equivalentes.
        if "Base" in fase:
            pool_primario = [e for e in pool_primario if e["objetivo"] == "aerobico"] or pool_primario
            pool_secundario = [e for e in pool_secundario if e["objetivo"] == "aerobico"] or pool_secundario
        elif "Específica" in fase:
            pool_primario = [e for e in pool_primario
                             if e["objetivo"] in ("limiar", "vo2", "ritmo")
                             and "subida" not in e["desc_parte"]] or pool_primario
            pool_secundario = [e for e in pool_secundario
                               if e["objetivo"] in ("limiar", "vo2", "ritmo")] or pool_secundario
    objetivo_semana = _objetivo_da_semana(
        sem, fase, dist_nome, experiencia, perfil,
        descarga=descarga, conservador=conservador)
    if "Iniciante" in (experiencia or "") and "Específica" in fase:
        # Trava do iniciante (P3): sem velocidade/Z6 no específico;
        # VO2 já nasce no teto do limiar pelo banco de estímulos.
        pool_primario = [e for e in pool_primario
                         if e["objetivo"] != "velocidade"] or pool_primario
        pool_secundario = [e for e in pool_secundario
                           if e["objetivo"] != "velocidade"] or pool_secundario
    if unico and "Específica" in fase and not descarga:
        # Um estímulo só (<=4 dias): a rotação garante VO2 longo
        # alternado com limiar/ritmo em 3/5/10 km (P1) — antes o
        # filtro excluía VO2 e o ciclo curto saía sem o estímulo de
        # melhor evidência. VO2 do estímulo único é só formato longo
        # (800/1000m); nas distâncias longas e perfis conservadores,
        # segue limiar/ritmo/aeróbico.
        if objetivo_semana == "vo2":
            pool_primario = [e for e in pool_primario
                             if e["objetivo"] in ("limiar", "ritmo", "aerobico")
                             or (e["objetivo"] == "vo2"
                                 and ("800m" in e["desc_parte"]
                                      or "1000m" in e["desc_parte"]))] or pool_primario
        elif dist_nome in ("3 km", "5 km", "10 km") and objetivo_semana:
            pool_primario = [e for e in pool_primario
                             if e["objetivo"] in ("limiar", "ritmo", "aerobico", "vo2")] or pool_primario
        else:
            pool_primario = [e for e in pool_primario
                             if e["objetivo"] in ("limiar", "ritmo", "aerobico")] or pool_primario
    if descarga and volume_semana:
        # Descarga: estímulo único moderado (limiar/ritmo/aeróbico),
        # nunca VO2/velocidade — descarregar de verdade.
        pool_primario = [e for e in pool_primario
                         if e["objetivo"] in ("limiar", "ritmo", "aerobico")] or pool_primario
    # Iniciante: reescrita de dose também respeita o teto de
    # intensidade (VO2 no pace do limiar, velocidade no do VO2).
    p_z5_dose = p_Z4 if "Iniciante" in (experiencia or "") else p_Z5
    p_z6_dose = p_Z5 if "Iniciante" in (experiencia or "") else p_Z6
    if rng is None:
        # Sem rng: rotação determinística — objetivo da semana manda
        # no primário; o secundário gira pelo pool complementar.
        do_objetivo = [e for e in pool_primario
                       if e["objetivo"] == objetivo_semana]
        base_pool = do_objetivo or pool_primario
        primario = base_pool[(sem - 1) % len(base_pool)]
        candidatos = [e for e in pool_secundario
                      if e["desc_parte"] != primario["desc_parte"]
                      and e["objetivo"] != primario["objetivo"]] or pool_secundario
        secundario = candidatos[(sem - 1) % len(candidatos)]
        return _aplicar_tetos_dose(primario, secundario, volume_semana,
                                   max_dist_parte_primario, max_dist_parte_secundario,
                                   p_Z3, p_Z4, p_z5_dose, p_z6_dose, unico=unico,
                                   descarga=descarga, conservador=conservador,
                                   dist_nome=dist_nome)
    # Memória de formato do plano (refinamento 16/12): o mesmo
    # estímulo nomeado não repete 3+ vezes na específica nem em
    # semanas seguidas quando há alternativa equivalente.
    historico = getattr(rng, "_historico_formatos", None)
    if historico is None:
        historico = []
        try:
            rng._historico_formatos = historico
        except Exception:
            historico = []

    def _titulo(est):
        return est["desc_parte"].split(":")[0].strip()

    def _chave_formato(est):
        # PRÉVIA 16/12: memória anti-monotonia por FAMÍLIA do
        # formato (objetivo + tamanho da repetição), não só pelo
        # título: a reescrita de dose muda o título ("Tempo
        # Aerobico Continuo" vira "Tempo Aerobico") e o mesmo
        # formato escapava da memória. Vale em TODAS as fases,
        # não só na específica: base repetida também cansa.
        m = re.search(r"(\d+)x (\d+)m", est["desc_parte"])
        rep = int(m.group(2)) if m else 0
        return (est["objetivo"], rep, _titulo(est).replace(" Contínuo", ""))

    def _sem_repetir(pool):
        if not historico:
            return pool
        recentes = historico[-3:]
        filtrado = [e for e in pool
                    if historico.count(_chave_formato(e)) < 3
                    and _chave_formato(e) not in recentes]
        return filtrado or pool

    pool_primario = _sem_repetir(pool_primario)
    pool_secundario = _sem_repetir(pool_secundario)
    # Bloco 5 (monotonia, O2): filtro pelo formato ENTREGUE. A
    # memória acima compara a chave do estímulo do BANCO (pré-dose),
    # mas o histórico registra a chave PÓS-dose — formatos que a
    # reescrita de dose colapsa para a mesma forma entregue
    # ("Limiar: Xkm contínuos", "Moderado: Xkm contínuos em Z3")
    # escapavam do filtro e a mesma forma se repetia em semanas
    # seguidas (estudo de monotonia 20/12, camada 1+2). Aqui cada
    # candidato do pool primário é pré-ajustado com os mesmos tetos
    # da semana e filtrado pela chave da forma que ele ENTREGARIA;
    # colisão com as 2 últimas formas entregues exclui o candidato
    # (fallback: pool original, comportamento anterior preservado
    # no limite). Seleção apenas: dose, volume e regras não mudam.
    _hist_entregue = getattr(rng, "_historico_entregue_prim", None)
    if _hist_entregue is None:
        _hist_entregue = []
        try:
            rng._historico_entregue_prim = _hist_entregue
        except Exception:
            _hist_entregue = []

    def _chave_entregue(cand):
        try:
            ajustado, _sobra = _aplicar_tetos_dose(
                cand, cand, volume_semana,
                max_dist_parte_primario, None,
                p_Z3, p_Z4, p_z5_dose, p_z6_dose, unico=unico,
                descarga=descarga, conservador=conservador,
                dist_nome=dist_nome)
            return _chave_formato(ajustado)
        except Exception:
            return None

    if _hist_entregue:
        _recentes_ent = set(_hist_entregue[-2:])
        _filtrado_ent = [e for e in pool_primario
                         if _chave_entregue(e) not in _recentes_ent]
        if _filtrado_ent:
            pool_primario = _filtrado_ent
    # Cérebro especialista: objetivo primário pelo maior déficit
    # em relação à matriz da distância (determinístico).
    historico_objetivos = getattr(rng, "_historico_objetivos", None)
    if historico_objetivos is None:
        historico_objetivos = []
        try:
            rng._historico_objetivos = historico_objetivos
        except Exception:
            historico_objetivos = []
    if objetivo_semana:
        objetivo_semana = _objetivo_por_deficit(
            dist_nome, historico_objetivos, experiencia) or objetivo_semana
    primario = _escolher_ponderado(pool_primario, dist_nome, rng,
                                   objetivo=objetivo_semana)
    candidatos = [e for e in pool_secundario if e["desc_parte"] != primario["desc_parte"]]
    if perfil in ("evolucao", "experiente") and "Específica" in fase:
        # Objetivos complementares (T+I): dois VO2 batem no teto I
        # dos dois lados e a semana sai abaixo da faixa.
        complementares = [e for e in candidatos if e["objetivo"] != primario["objetivo"]]
        if complementares:
            candidatos = complementares
    secundario = _escolher_ponderado(candidatos or pool_secundario,
                                     dist_nome, rng)
    primario, secundario = _aplicar_tetos_dose(
        primario, secundario, volume_semana,
        max_dist_parte_primario, max_dist_parte_secundario,
        p_Z3, p_Z4, p_z5_dose, p_z6_dose, unico=unico,
        descarga=descarga, conservador=conservador,
        dist_nome=dist_nome)
    if registrar_historico:
        historico.append(_chave_formato(primario))
        # Bloco 5 (O2): registra a forma ENTREGUE do primário
        # (pós-teto — a mesma base da chave do filtro acima) para
        # as próximas semanas.
        _hist_entregue.append(_chave_formato(primario))
        if "Específica" in fase:
            historico_objetivos.append(primario["objetivo"])
        if max_dist_parte_secundario:
            historico.append(_chave_formato(secundario))
            # Secundário não entra no déficit: o otimizador decide
            # o objetivo primário da semana.
    return primario, secundario


def encontrar_dia_pre_longo(dias_ordenados, dia_longo):
    if len(dias_ordenados) < 3 or dia_longo not in dias_ordenados: return None
    idx = dias_ordenados.index(dia_longo)
    candidato = dias_ordenados[(idx - 1) % len(dias_ordenados)]
    # Pré-longo é a VÉSPERA no calendário (auditoria 12/12: soltura
    # rotulada pré-longo dois dias antes do longo). Treino anterior
    # com folga de 2+ dias é rodagem leve comum.
    if (dias_semana_ordem[dia_longo] - dias_semana_ordem[candidato]) % 7 != 1:
        return None
    outros = [d for d in dias_ordenados if d != dia_longo]
    # Devolve o candidato mesmo quando ele é o dia forte (outros[0]):
    # a precedência é decidida na montagem da tabela, onde o ramo do
    # dia forte vem antes do pré-longo (F8).
    return candidato if len(outros) >= 2 else None

def escolher_dia_qualidade_2(outros_dias, dia_pre_longo):
    """Segundo dia de qualidade: nunca o dia pré-longo (F8) e nunca o
    dia forte (outros_dias[0]). Devolve None se não houver dia livre.

    Mantida por compatibilidade; a montagem da semana usa
    escolher_dias_qualidade, que escolhe o PAR de dias de qualidade.
    """
    candidatos = [d for d in outros_dias[1:] if d != dia_pre_longo]
    return candidatos[0] if candidatos else None


def _distancia_circular_semana(dia_a, dia_b):
    """Distância em dias entre dois dias da semana, com volta
    domingo→segunda (0 = mesmo dia, 1 = dias consecutivos)."""
    diff = abs(dias_semana_ordem[dia_a] - dias_semana_ordem[dia_b])
    return min(diff, 7 - diff)


def escolher_dias_qualidade(dias_ordenados, dia_longo):
    """Escolhe (dia_forte, dia_qualidade_2) da semana.

    Regras (teste do motor 11/12 — antes, com 6 dias, os dois
    estímulos caíam segunda e terça, toda semana):
    - qualidade NUNCA em dias consecutivos (inclui domingo→segunda);
    - qualidade nunca na véspera do longo nem no dia seguinte a ele;
    - entre os pares válidos, prefere o mais espaçado e mais cedo
      na semana (ex.: Ter/Qui com longo no domingo);
    - sem par válido, fica UM estímulo só — melhor um bem colocado
      do que dois colados.
    Devolve (None, None) se só houver o dia do longo.
    """
    outros = [d for d in dias_ordenados if d != dia_longo]
    if not outros:
        return None, None

    def longe_do_longo(dia):
        return _distancia_circular_semana(dia, dia_longo) >= 2

    candidatos = [d for d in outros if longe_do_longo(d)] or list(outros)
    if len(dias_ordenados) < DIAS_MINIMOS_DOIS_ESTIMULOS:
        # 80/20 (regra do Raul): com 4 dias ou menos, UM estímulo de
        # qualidade por semana — dois em 4 dias seria metade da
        # semana em qualidade. O volume dele é dimensionado dentro
        # do orçamento de 20% na montagem da semana.
        # Dia mais cedo bem espaçado do longo (ex.: terça com longo
        # no domingo), não o mais perto do fim de semana.
        unico = min(candidatos, key=lambda d: dias_semana_ordem[d])
        return unico, None
    pares = []
    for i, d1 in enumerate(candidatos):
        for d2 in candidatos[i + 1:]:
            espaco = _distancia_circular_semana(d1, d2)
            if espaco < 2:
                continue  # dias consecutivos: proibido
            # Pontuação: espaçamento entre estímulos e distância do
            # longo contam a favor; começar cedo na semana desempata.
            pontos = (
                min(espaco, 2) * 10
                + min(_distancia_circular_semana(d1, dia_longo), 3)
                + min(_distancia_circular_semana(d2, dia_longo), 3)
                - dias_semana_ordem[d1] * 0.1
                - dias_semana_ordem[d2] * 0.01
            )
            pares.append((pontos, d1, d2))
    if pares:
        pares.sort(reverse=True)
        return pares[0][1], pares[0][2]
    # Sem par válido: um estímulo, o mais longe do longo e mais cedo.
    unico = max(
        candidatos,
        key=lambda d: (_distancia_circular_semana(d, dia_longo), -dias_semana_ordem[d]),
    )
    return unico, None

def _desaq_km(vol_dia):
    return 1 if vol_dia <= 11 else 2


def _parte_qualidade_km(vol_dia, dist_parte, max_parte=None):
    """Km de intensidade da sessão (parte principal), já com tetos.

    Reserva aquecimento (>=1 km) e desaquecimento: nunca "0 km Aq"
    (auditoria 12/12)."""
    if vol_dia >= 3:
        parte = min(dist_parte, vol_dia - 1 - _desaq_km(vol_dia))
    elif vol_dia == 2:
        parte = min(dist_parte, 1)
    else:
        parte = min(dist_parte, vol_dia)
    if max_parte is not None:
        parte = min(parte, max_parte)
    return round(max(0, parte), 2)


def montar_estrutura_qualidade(vol_dia, dist_parte, desc_parte, p_Z2, p_Z1, max_parte=None, rec_km=0.0):
    """Monta "aq + parte (+ recuperações) + desaq" somando
    EXATAMENTE vol_dia — recuperação entre repetições entra na
    conta do dia (auditoria 12/12), não por fora.

    Estrutura EXATAMENTE em 3 partes (Raul 16/12): aquecimento,
    parte principal e desaquecimento. O excedente leve de dias
    volumosos é dividido entre aquecimento e desaquecimento —
    nunca vira sub-bloco interno ("3,2 km leves" dentro da parte
    principal foi removido de vez). Nunca exibe "0 km Aq": sem
    espaço para aquecer, o segmento some em vez de sair zerado.
    """
    parte = round(_parte_qualidade_km(vol_dia, dist_parte, max_parte), 2)
    rec = round(min(rec_km or 0.0, max(0.0, vol_dia - parte - 1)), 2) \
        if vol_dia >= 3 else 0.0
    if vol_dia >= 3:
        desaq = _desaq_km(vol_dia)
        resto = round(vol_dia - parte - rec - desaq, 2)
        if resto < 1:  # garante aq >= 1 km cortando o desaq p/ 1
            desaq = 1
            resto = round(vol_dia - parte - rec - desaq, 2)
        aq = round(min(3, max(0.0, resto)), 2)
        excedente = round(resto - aq, 2)
        if excedente > 0:
            # Sem sub-bloco leve e sem enchimento (16/12): aq ate
            # 3,5 km e desaq ate 2,5 km; o que passar vira
            # recuperacao leve entre repeticoes da parte
            # principal, nao aquecimento de 5-7 km.
            sobe_aq = min(0.5, excedente)
            aq = round(aq + sobe_aq, 2); excedente = round(excedente - sobe_aq, 2)
            sobe_desaq = min(max(0.0, 2.5 - desaq), excedente)
            desaq = round(desaq + sobe_desaq, 2); excedente = round(excedente - sobe_desaq, 2)
            if excedente > 0:
                rec = round(rec + excedente, 2)
        segmentos = []
        if aq > 0:
            segmentos.append(f"{fmt_km(aq)}km Aq progressivo ({p_Z1})")
        segmentos.append(desc_parte)
        if rec > 0:
            segmentos.append(
                f"recuperações leves somam {fmt_km(rec)}km, já contadas "
                f"nos {fmt_km(vol_dia)}km do dia")
        segmentos.append(f"{fmt_km(desaq)}km Desaq ({p_Z1})")
        return vol_dia, " + ".join(segmentos)
    if vol_dia == 2:
        # Ativação curta também tem desaquecimento e recuperações
        # contadas no dia (refinamento 16/12): aq + parte + rec +
        # desaq somam os 2 km.
        rec2 = round(min(rec_km or 0.0, 0.4), 2)
        parte2 = round(min(parte, max(0.4, vol_dia - rec2 - 1.0)), 2)
        resto = round(vol_dia - parte2 - rec2, 2)
        aq2 = round(max(0.4, resto - 0.5), 2)
        desaq2 = round(resto - aq2, 2)
        segmentos = [f"{fmt_km(aq2)}km Aq progressivo ({p_Z1})", desc_parte]
        if rec2 > 0:
            segmentos.append(
                f"recuperações leves somam {fmt_km(rec2)}km, já contadas "
                f"nos {fmt_km(vol_dia)}km do dia")
        segmentos.append(f"{fmt_km(desaq2)}km Desaq ({p_Z1})")
        return vol_dia, " + ".join(segmentos)
    return vol_dia, desc_parte

def _nivel(experiencia):
    if "Iniciante" in experiencia:
        return "Iniciante"
    if "Avançado" in experiencia:
        return "Avançado"
    return "Intermediário"

# Volume de pico de referência por distância e nível (km/semana):
# o ciclo progride do volume atual até esse pico de forma gradual.
# Quem já treina acima da referência progride até 15% sobre o atual.
PICO_VOLUME_REFERENCIA = {
    "3 km": {"Iniciante": 28, "Intermediário": 50, "Avançado": 75},
    "5 km": {"Iniciante": 28, "Intermediário": 55, "Avançado": 80},
    "10 km": {"Iniciante": 38, "Intermediário": 60, "Avançado": 85},
    "15 km": {"Iniciante": 45, "Intermediário": 62, "Avançado": 90},
    # Meia do intermediário: 70 km/sem era dobrar o volume de quem
    # parte de 35 (teste 11/12); 60 é o teto de referência.
    "21 km": {"Iniciante": 48, "Intermediário": 60, "Avançado": 95},
    "42 km": {"Iniciante": 70, "Intermediário": 90, "Avançado": 110},
}


def _crescimento_semanal(dist_nome, nivel, dor_atual=False):
    """Taxa de crescimento do volume por semana de construção.

    Teste do motor 11/12: 7% para todo mundo dobrava o volume da
    meia do intermediário (35→70) e pesava no iniciante de 5 km.
    Curta/iniciante e meia/intermediário sobem mais devagar; a
    maratona mantém fôlego porque o ciclo é longo e o pico de
    referência exige. Com dor, sempre o ritmo mais conservador.
    """
    if dor_atual:
        return 1.04
    if nivel == "Iniciante" and dist_nome in ("3 km", "5 km", "10 km"):
        return 1.05
    if dist_nome == "21 km" and nivel == "Intermediário":
        return 1.06
    if nivel == "Iniciante" and dist_nome != "42 km":
        return 1.06
    return 1.07


def planejar_semanas(volume_semanal, semanas_totais, dist_nome, experiencia, dor_atual=False, perfil=None, idade=None, n_dias=None, pace_longo_seg_km=None, construcao_longo_km=0):
    """Calcula fase e volume de cada semana do ciclo (1..semanas_totais).

    Progressão (auditoria + teste do motor, 11/12):
    - crescimento semanal por distância/nível (_crescimento_semanal)
      até o pico de referência;
    - descarga a cada 4 semanas a 88% do patamar, com o longão
      reduzido de verdade (fator_longao 0,65 — antes a descarga de
      94 km mantinha longão de 32 km);
    - semana de retorno pós-descarga sobe só metade do crescimento
      (antes o salto era de ~26% sobre a semana de descarga);
    - o longão progride dentro do bloco de 4 semanas (fator_longao
      0,85→0,92→1,00 na específica), então o teto do longão não se
      repete toda semana: pico de longão é exposição, não rotina;
    - iniciante tem base mais longa (60% do ciclo sem polimento,
      contra 45% dos demais);
    - polimento relativo à data real da prova, nunca acima do pico
      alcançado; a última semana é marcada semana_prova.
    Cada semana traz também descarga/semana_prova/fator_longao para
    a montagem da tabela.
    """
    polimento_semanas = semanas_polimento_por_distancia(dist_nome)
    if n_dias:
        # Volume declarado acima da capacidade coerente dos dias/
        # distância (ex.: 35 km em 3 dias para prova de 3 km): o
        # planejado nasce limitado à capacidade, para o exibido
        # fechar o planejado em vez de colapsar na distribuição.
        # avisos_do_plano explica isso ao aluno.
        volume_semanal = min(volume_semanal,
                             capacidade_semana_coerente(
                                 n_dias, dist_nome, pace_longo_seg_km,
                                 longo_alvo_km=construcao_longo_km or None))
    nivel = _nivel(experiencia)
    teto = TETO_VOLUME_SEMANAL[nivel]
    referencia = PICO_VOLUME_REFERENCIA.get(dist_nome, {}).get(nivel, volume_semanal)
    pico = min(teto, max(referencia, round(volume_semanal * 1.15)))
    # Teto relativo de pico (auditoria 12/12: experiente 65->110 km,
    # +69% num ciclo): base/experiente 1,5x, evolução 1,6x o volume
    # inicial — quem já treina muito sobe menos em percentual.
    teto_rel = PERFIS_CORREDOR.get(perfil or "", {}).get("teto_pico_relativo", 1.6)
    if perfil is None and nivel == "Iniciante":
        teto_rel = 1.5
    pico = min(pico, max(volume_semanal, round(volume_semanal * teto_rel)))
    if n_dias:
        pico = min(pico, capacidade_semana_coerente(
            n_dias, dist_nome, pace_longo_seg_km,
            longo_alvo_km=construcao_longo_km or None))
    if construcao_longo_km and volume_semanal >= 35 and not dor_atual:
        # Volume-pico que sustenta o longo de 28-30 km sem passar
        # de ~50% da semana: o ciclo cresce o necessario.
        pico = max(pico, min(teto, math.ceil(construcao_longo_km / 0.50) + 2))
    if dor_atual:
        # Com dor, o ciclo quase não sobe volume: no máximo +10%
        # sobre o atual até a dor resolver (progressão conservadora
        # de verdade, não só 15% abaixo do pico sem dor).
        pico = min(pico, max(volume_semanal, round(volume_semanal * 1.10)))
    crescimento = _crescimento_semanal(dist_nome, nivel, dor_atual)
    # Volume alto cresce devagar em percentual: 7%/semana sobre
    # 65 km são +4,5 km/semana, salto de carga disfarçado.
    if volume_semanal >= 60:
        crescimento = min(crescimento, 1.03)
    elif volume_semanal >= 40:
        crescimento = min(crescimento, 1.05)
    if perfil == "base":
        crescimento = min(crescimento, 1.05)
    if construcao_longo_km and volume_semanal < 45 and not dor_atual:
        # Partindo de 40 km/sem, 5%/semana nao alcanca o pico que
        # sustenta 30 km em 16 semanas; 6,5% com descarga a cada
        # 4 e qualidade reduzida e o custo da construcao.
        crescimento = max(crescimento, 1.065)
    if idade is not None and idade >= 60:
        crescimento = min(crescimento, 1.045 if construcao_longo_km else 1.03)
    elif idade is not None and idade >= 50:
        crescimento = min(crescimento, 1.05)
    retorno = 1 + (crescimento - 1) / 2  # volta suave pós-descarga
    fracao_base = 0.60 if (nivel == "Iniciante" or perfil == "base") else 0.45
    base_fim = max(1, math.floor((semanas_totais - polimento_semanas) * fracao_base))
    semanas = []
    patamar = float(volume_semanal)  # volume da última semana de construção
    pico_alcancado = volume_semanal
    for sem in range(1, semanas_totais + 1):
        semanas_faltando = semanas_totais - sem
        descarga = False
        if semanas_faltando < polimento_semanas:
            fase = "Polimento (Tapering)"
            # Taper gradual (auditoria 12/12: 60->23->13->6 exibidos
            # era colapso, não polimento). Fração do pico por
            # semanas que faltam; a semana da prova conta só o
            # TREINO (a prova entra fora da soma): ~25% do pico de
            # treino + a distância da prova fecha ~60% do pico.
            f_pol = {0: 0.16, 1: 0.52, 2: 0.70, 3: 0.82}.get(semanas_faltando, 0.85)
            fator_longao = {0: 0.35, 1: 0.50, 2: 0.65}.get(semanas_faltando, 0.80)
            if n_dias and n_dias <= 3 and dist_nome in ("21 km", "42 km"):
                # Polimento 3 dias (auditoria 16/12): longos de
                # 21/18/14 km apos pico de 30 eram pesados para quem
                # so tem 3 dias -- cada sessao concentra a semana.
                # Mantem 4 semanas contando a prova (Raul), alivia
                # volume e longo: ~74/60/42% do pico.
                f_pol = {0: 0.16, 1: 0.42, 2: 0.60, 3: 0.74}.get(semanas_faltando, 0.78)
                fator_longao = {0: 0.35, 1: 0.42, 2: 0.55}.get(semanas_faltando, 0.68)
            v_sem = min(max(3, round(pico_alcancado * f_pol)), pico_alcancado, teto)
        else:
            fase = "Base Aeróbica" if sem <= base_fim else "Fase Específica"
            if sem == 1:
                v_sem = min(volume_semanal, teto)
                patamar = float(v_sem)
            elif sem % 4 == 0:
                descarga = True
                v_sem = max(3, round(patamar * 0.90))  # descarga menos profunda (16/12)
            elif sem % 4 == 1:
                # Retorno da descarga: metade do crescimento, sem o
                # salto de ~26% sobre a semana descarregada.
                patamar = min(float(pico), patamar * retorno)
                v_sem = min(round(patamar), teto)
            else:
                patamar = min(float(pico), patamar * crescimento)
                v_sem = min(round(patamar), teto)
            pico_alcancado = max(pico_alcancado, v_sem)
            if descarga:
                fator_longao = 0.85  # descarga reduz, nao colapsa (16/12)
            elif fase == "Base Aeróbica":
                fator_longao = {1: 0.80, 2: 0.88, 3: 0.95}.get(sem % 4, 0.88)
            else:
                fator_longao = {1: 0.85, 2: 0.92, 3: 1.00}.get(sem % 4, 0.92)
        semanas.append({
            "semana": sem,
            "fase": fase,
            "volume": v_sem,
            "semanas_faltando": semanas_faltando,
            "descarga": descarga,
            "semana_prova": semanas_faltando == 0,
            "fator_longao": fator_longao,
        })
    # Retorno pos-descarga sem salto (auditoria 16/12): em ciclo
    # longo de iniciante o arredondamento fazia 22 -> 26 km
    # (+18,2%). Teto de +14% sobre a descarga, fora do polimento.
    for i in range(1, len(semanas)):
        if semanas[i - 1]["descarga"] and \
                "Polimento" not in semanas[i]["fase"]:
            teto_retorno = int(semanas[i - 1]["volume"] * 1.14)
            if semanas[i]["volume"] > teto_retorno:
                semanas[i]["volume"] = max(3, teto_retorno)
    return semanas

def capacidade_semana_coerente(n_dias, dist_nome, pace_longo_seg_km=None, longo_alvo_km=None):
    """Capacidade semanal (km) que cabe com hierarquia entre dias:
    longo no teto da distância (e no teto de duração 2h45 no pace
    leve da pessoa), qualidade no teto da sessão, leve comum até
    80% do longo e pré-longo até 60% do longo."""
    longo = TETO_LONGAO_KM.get(dist_nome, 24)
    if longo_alvo_km:
        longo = max(longo, int(longo_alvo_km))
    elif pace_longo_seg_km:
        longo = min(longo, max(1, math.floor(
            DURACAO_LONGAO_MAX_MIN * 60 / pace_longo_seg_km)))
    qual = TETO_SESSAO_QUALIDADE_KM.get(dist_nome, 15)
    n_qual = 2 if n_dias >= DIAS_MINIMOS_DOIS_ESTIMULOS else 1
    n_pre = 1 if n_dias >= 3 else 0
    n_leve = max(0, n_dias - 1 - n_qual - n_pre)
    return (longo + n_qual * min(qual, longo)
            + n_leve * math.floor(0.80 * longo)
            + n_pre * math.floor(0.60 * longo))


def distribuir_volumes_proporcionais(v_sem, dias_ordenados, dia_longo, dia_forte, dia_qualidade_2, dia_pre_longo, experiencia, fase, dist_nome=None, fator_longao=1.0, descarga=False, pace_longo_seg_km=None, teto_longao_km=None, duracao_longao_max_min=None, piso_longao_km=0, fracao_longao_maxima=None, piso_longao_exato=False, vespera_fracao_maxima=None, teto_qualidade_km=None, leve_fracao_maxima=None):
    """Distribui o volume semanal com HIERARQUIA DURA entre dias
    (correção 12/12, teste do Raul: pré-longo de 22 km na véspera de
    longo de 20 km).

    Regras, fora da semana da prova:
    - pré-longo <= 60% do longo e nunca maior que o menor dia leve;
    - nenhum dia leve ou de qualidade maior que o longo (em
      volume alto, nem empatado: longo é o maior dia, sozinho);
    - leve comum <= 80% do longo; qualidade <= teto da sessão e
      <= longo (descarga: teto 15% menor);
    - excedente NUNCA vai para o pré-longo;
    - a soma exibida fecha v_sem sempre que a hierarquia permite
      (o longo sobe dentro dos tetos para a semana caber); só fica
      abaixo quando a capacidade é impossível de verdade (volume
      alto demais para os dias/teto do longo) — aí v_sem é teto e
      o aviso de capacidade (avisos_do_plano) explica ao aluno.
    Longo: peso ~0,29, teto duro 30% da semana, teto absoluto por
    distância x fator_longao e teto de duração 2h45 no pace leve.
    """
    n = len(dias_ordenados)
    if n == 1:
        return {dia_longo: v_sem}
    # Com poucos dias, o longo é naturalmente uma fatia maior da
    # semana; manter 30% com 3 dias + hierarquia colapsaria o
    # volume de quem já corre. Tetos absoluto/duração seguem valendo.
    peso_longo = {2: 0.45, 3: 0.36}.get(n, 0.36)  # >=4d igual: sem paradoxo dos dias (16/12)
    if fracao_longao_maxima and fracao_longao_maxima >= 0.50:
        peso_longo = 0.44  # construcao 28-30: concentra no longo
    if v_sem >= 35 and n == 5 and "Polimento" not in fase:
        # Volume alto (auditoria 12/12): com o fator de progressão
        # do bloco, o longo da semana 1 empatava com os dias de
        # qualidade (13/13/13 km em 55 km). Peso maior + teto
        # estrito abaixo devolvem a hierarquia sem furar os 30%.
        peso_longo += 0.02
    if "Polimento" in fase:
        peso_longo -= 0.02
    fracao_maxima = {2: 0.50, 3: 0.38}.get(n, 0.38)  # >=4d igual (16/12)
    if fracao_longao_maxima:
        fracao_maxima = max(fracao_maxima, fracao_longao_maxima)
    outros = [d for d in dias_ordenados if d != dia_longo]

    def tetos_para(longo):
        """Tetos dos outros dias dado o longo (hierarquia dura)."""
        # Com 3 dias e longo limitado a 38% da semana, o pré-longo
        # pode chegar a 80% do longo para a semana fechar sem
        # concentrar volume num dia só (refinamento 16/12).
        # Vespara protegida (16/12): soltura de verdade, nao dia
        # comum disfarcado. 21/42 km com 5+ dias: <=45% do longo;
        # demais casos <=50% (3 dias mantem 80% p/ a semana caber).
        _frac_pre = 0.80 if n <= 3 and not descarga and "Polimento" not in fase else \
            (0.35 if descarga or "Polimento" in fase else
             0.42 if n == 4 else 0.38 if n == 5 else 0.45) if dist_nome in ("21 km", "42 km") and n >= 4 else \
            0.60 if descarga or "Polimento" in fase else 0.45
        if vespera_fracao_maxima:
            _frac_pre = min(_frac_pre, vespera_fracao_maxima)
        teto_pre = math.floor(_frac_pre * longo)
        # Com 3 dias, leve <= 80% do longo colapsa a semana de quem
        # já corre (15 km declarados exibiam 13): leve pode empatar
        # com o longo, nunca passar. Com 4+ dias, 80% vale.
        teto_leve = longo if n <= 3 else math.floor(0.80 * longo)
        if leve_fracao_maxima and n >= 4:
            # Construcao: dia leve comum nao vira segundo longao.
            teto_leve = min(teto_leve, math.floor(leve_fracao_maxima * longo))
        if descarga or "Polimento" in fase:
            # Longo reduzido na descarga/polimento nao pode
            # derrubar todos os tetos derivados e colapsar o
            # volume exibido (retorno pos-descarga virava +33%).
            teto_leve = longo if n <= 4 else math.floor(0.82 * longo)
        if dist_nome in TETO_SESSAO_QUALIDADE_KM:
            teto_qualidade = max(3, min(TETO_SESSAO_QUALIDADE_KM[dist_nome],
                                        math.ceil(v_sem * 0.30)))
            if descarga:
                # Descarga: dia de qualidade encolhe de verdade
                # (antes ficava no teto e o excedente virava
                # aquecimento/desaquecimento de enchimento).
                teto_qualidade = max(3, round(
                    TETO_SESSAO_QUALIDADE_KM[dist_nome] * 0.90))
                if fracao_longao_maxima:
                    # Construcao: descarga nao pode colapsar o
                    # exibido e transformar o retorno em salto.
                    teto_qualidade = TETO_SESSAO_QUALIDADE_KM[dist_nome]
                if n >= 5:
                    teto_qualidade = max(3, min(teto_qualidade,
                                                max(6, round(v_sem * 0.17))))
            if "Polimento" in fase:
                # Polimento: ativacao curta, nao deposito de volume
                # (semana de 86 km tinha dia de 16 km com 1,2 km de
                # parte principal).
                teto_qualidade = max(3, round(teto_qualidade * 0.60))
                if n >= 4:
                    teto_qualidade = max(3, min(teto_qualidade,
                                                max(5, round(v_sem * 0.15))))
        else:
            teto_qualidade = longo
        if n <= 3 and not descarga and "Polimento" not in fase:
            # Redistribui o excedente do longo: dia de qualidade
            # pode acompanhar o longo (sem passar dele).
            teto_qualidade = max(teto_qualidade, min(longo, math.floor(v_sem * 0.36)))
        teto_qualidade = min(teto_qualidade, longo)
        if teto_qualidade_km:
            teto_qualidade = min(teto_qualidade, teto_qualidade_km)
        if v_sem >= 35 and longo >= 10 and "Polimento" not in fase:
            # Hierarquia estrita em volume alto: nenhum outro dia
            # empata com o longo.
            teto_qualidade = min(teto_qualidade, longo - 1)
            teto_leve = min(teto_leve, longo - 1)
        tetos = {}
        for d in outros:
            if d in (dia_forte, dia_qualidade_2):
                tetos[d] = teto_qualidade
            elif d == dia_pre_longo:
                tetos[d] = teto_pre
            else:
                tetos[d] = teto_leve
        return tetos

    # Longo desejado pela progressão do bloco (fator_longao reduz na
    # descarga/polimento), mas NUNCA tão pequeno que os tetos
    # derivados dele colapsem a semana exibida (auditoria 12/12:
    # descarga planejada 40 exibida 30, retorno +40-58%; semana 1
    # abaixo do declarado; taper 60->6). Se a capacidade com o
    # longo desejado não alcança v_sem, o longo sobe — dentro do
    # teto de fração da semana, do teto absoluto da distância e do
    # teto de duração — até a semana caber. fator_longao é alvo de
    # progressão, não teto duro: o longo da descarga continua
    # menor que o do pico porque v_sem da descarga é menor.
    # Descarga/polimento: fração do longo um pouco maior como teto
    # (o volume da semana já caiu; sem isso os tetos derivados
    # colapsam o exibido em distância curta/poucos dias).
    fracao_teto = fracao_maxima + (0.08 if descarga or "Polimento" in fase
                                   or v_sem < 15 else 0.0)
    if n == 3 and not fracao_longao_maxima:
        # Teto proporcional duro também na descarga/polimento:
        # longo de quem treina 3 dias não passa de ~38% da semana.
        # Volume bem baixo: 38% de 10 km arredonda o longo p/ 3 km
        # e a semana nao fecha sem dia maior que o longo; 42% aqui
        # e arredondamento inteiro, nao concentracao de desenho.
        fracao_teto = min(fracao_teto, 0.42 if v_sem < 15 else 0.38)
    teto_longao = max(2 if v_sem >= 4 else 1, math.floor(v_sem * fracao_teto))
    if piso_longao_km:
        # Exposição específica de maratona: piso de durabilidade pode
        # passar da fração usual, sem passar de 42% da semana
        # (50% na construcao da primeira maratona).
        _frac_piso = fracao_longao_maxima or 0.42
        teto_longao = max(teto_longao, min(int(piso_longao_km), math.floor(v_sem * _frac_piso)))
    if dist_nome in TETO_LONGAO_KM:
        teto_abs = teto_longao_km or TETO_LONGAO_KM[dist_nome]
        if descarga:
            # Descarga perto da capacidade: longo não pode ficar no
            # teto absoluto igual ao da construção.
            teto_abs = round(teto_abs * 0.95)
        teto_longao = min(teto_longao, teto_abs)
    if pace_longo_seg_km:
        teto_duracao = max(1, math.floor((duracao_longao_max_min or DURACAO_LONGAO_MAX_MIN) * 60 / pace_longo_seg_km))
        teto_longao = min(teto_longao, teto_duracao)
    desejado = round(v_sem * peso_longo * (fator_longao if fator_longao < 1 else 1.0))
    if piso_longao_km:
        desejado = max(desejado, min(int(piso_longao_km), teto_longao))
        # Marco progressivo tambem e teto suave: sem isso a
        # capacidade empurrava o longo +3 km numa semana so
        # (30 -> 33) e o marco seguinte virava salto.
        teto_longao = min(teto_longao, int(piso_longao_km) if piso_longao_exato else int(piso_longao_km) + (3 if descarga else 0) if piso_longao_km >= 28 else int(piso_longao_km) + (3 if descarga else 1))
    vol_longo = max(1, min(desejado, teto_longao,
                           v_sem - (n - 1) if v_sem >= n else v_sem))
    while vol_longo < teto_longao and \
            vol_longo + sum(tetos_para(vol_longo).values()) < v_sem:
        vol_longo += 1
    tetos = tetos_para(vol_longo)

    pesos = {}
    for idx, d in enumerate(outros):
        if d == dia_forte:
            # Específica: dia de qualidade maior para a dose caber
            # com aq/recuperações/desaq sem encolher abaixo da faixa.
            pesos[d] = 1.0 if "Polimento" in fase else \
                1.35 if "Específica" in fase else 1.22
        elif d == dia_qualidade_2:
            pesos[d] = 1.15 if "Específica" in fase else 1.02
        elif d == dia_pre_longo:
            pesos[d] = 0.45 if descarga or "Polimento" in fase else 0.55  # soltura protegida tb 4-5d, sem virar treino-token
        else:
            # Descarga/polimento: dia leve nao absorve o volume
            # que saiu do longo/qualidade (senao a descarga fica
            # maior que a construcao no dia leve).
            pesos[d] = 0.72 if descarga or "Polimento" in fase else 0.90

    vols = {dia_longo: vol_longo}
    vols.update({d: 0 for d in outros})
    restante = v_sem - vol_longo
    # Alocação km a km pelo menor vols/peso entre dias abaixo do
    # teto: proporcional aos pesos, sem nunca furar a hierarquia.
    # Se todos batem no teto, o resto simplesmente não entra
    # (volume semanal como teto — capacidade impossível de verdade,
    # ex.: volume alto demais para os dias; aviso explica).
    while restante > 0:
        candidatos = [d for d in outros if vols[d] < tetos[d]]
        if not candidatos:
            break
        destino = min(candidatos, key=lambda d: vols[d] / pesos[d])
        vols[destino] += 1
        restante -= 1

    # Pré-longo nunca maior que o menor dia leve comum: se ficou,
    # devolve a diferença para os dias com folga (nunca para o
    # próprio pré-longo) e completa a semana até v_sem se couber.
    leves = [d for d in outros if d not in (dia_forte, dia_qualidade_2, dia_pre_longo)]
    if dia_pre_longo and dia_pre_longo in vols and leves:
        menor_leve = min(vols[d] for d in leves)
        if vols[dia_pre_longo] > menor_leve:
            diff = vols[dia_pre_longo] - menor_leve
            vols[dia_pre_longo] -= diff
            restante += diff
    while restante > 0:
        candidatos = [d for d in outros
                      if vols[d] < tetos[d]
                      and not (d == dia_pre_longo and leves
                               and vols[d] >= min(vols[x] for x in leves))]
        if not candidatos:
            break
        destino = min(candidatos, key=lambda d: vols[d] / pesos[d])
        vols[destino] += 1
        restante -= 1
    # Teto proporcional sobre o total EXIBIDO (refinamento 16/12):
    # quando a capacidade fecha abaixo do planejado, o longo não
    # pode passar de ~38% do que o aluno realmente vê na semana.
    if n == 3:
        _frac_exibida = (fracao_longao_maxima + 0.005) if fracao_longao_maxima else 0.385
        while vols[dia_longo] >= 5 and sum(vols.values()) > 0 and \
                vols[dia_longo] - 1 >= max(vols[d] for d in outros) and \
                vols[dia_longo] / sum(vols.values()) > _frac_exibida:
            candidatos = [d for d in outros
                          if vols[d] + 1 <= vols[dia_longo] - 2
                          and not (d == dia_pre_longo and
                                   vols[d] + 1 > 0.80 * (vols[dia_longo] - 1))]
            if not candidatos:
                break
            destino = min(candidatos, key=lambda d: vols[d])
            vols[dia_longo] -= 1
            vols[destino] += 1
        # Reduzir o longo não pode deixar o pré-longo acima de
        # 80% dele: excedente migra para o dia forte, se couber.
        if dia_pre_longo and dia_pre_longo in vols:
            while vols[dia_pre_longo] > 0.80 * vols[dia_longo] + 0.01:
                destinos = [d for d in outros
                            if d != dia_pre_longo
                            and vols[d] + 1 <= vols[dia_longo] - 1]
                if not destinos:
                    break
                destino = min(destinos, key=lambda d: vols[d])
                vols[dia_pre_longo] -= 1
                vols[destino] += 1
    return vols

def _garantir_fontes():
    """Garante os arquivos .ttf das fontes DejaVu, decodificando o .b64 do repo.

    Os .ttf são binários e não vão para o Git pelo conector; o repositório
    guarda só o .b64 (fonte recortada para latim/pontuação) e o .ttf é
    gerado na primeira execução. Se o .ttf já existir, não faz nada.
    Devolve o diretório das fontes.
    """
    import base64

    pasta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    for nome in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf",
                 "Inter-Regular.ttf", "Inter-Bold.ttf",
                 "Archivo-Bold.ttf", "Archivo-ExtraBold.ttf"):
        caminho = os.path.join(pasta, nome)
        if not os.path.exists(caminho):
            with open(caminho + ".b64", "r", encoding="ascii") as f:
                dados = base64.b64decode(f.read())
            with open(caminho, "wb") as f:
                f.write(dados)
    return pasta


def gerar_grafico_bytes(dados_pdf):
    """Gráfico de evolução semanal em memória (BytesIO), sem arquivo em
    /tmp — mesma abordagem da calculadora (evita I/O em disco e a
    limpeza em finally). Devolve um BytesIO posicionado no início."""
    with TRAVA_PYPLOT:  # B-1: pyplot global nao e thread-safe
        semanas = [f"S{d['semana']}" for d in dados_pdf]
        volumes = [d['volume'] for d in dados_pdf]
        fases = [d['fase'] for d in dados_pdf]
    
        fig, ax = plt.subplots(figsize=(8.5, 3.0), dpi=180)
        try:
            fig.patch.set_facecolor("#ffffff")
            ax.set_facecolor("#f8fafc")
    
            x = list(range(len(semanas)))
            # Faixa de fases atrás da curva: leitura macro do ciclo.
            _cores_fase = {"Base": "#dbeafe", "Específica": "#fef3c7", "Polimento": "#ffedd5"}
            _inicio = 0
            for _i in range(1, len(fases) + 1):
                if _i == len(fases) or fases[_i] != fases[_inicio]:
                    _rotulo = ("Base" if "Base" in fases[_inicio] else
                               "Específica" if "Específica" in fases[_inicio] else "Polimento")
                    ax.axvspan(_inicio - .5, _i - .5, color=_cores_fase[_rotulo], alpha=.55, zorder=0)
                    ax.text((_inicio + _i - 1) / 2, max(volumes) * 1.13 if volumes else 1,
                            _rotulo, ha="center", fontsize=7.5, fontweight="bold", color="#475569")
                    _inicio = _i
            # Bloco 2: linha e preenchimento no token de ação do design
            # system (decisão D-01) — os cianos antigos foram banidos da
            # vitrine no Bloco 1 e saem do gráfico.
            ax.plot(x, volumes, color="#0b6fa4", linewidth=3.2, marker="o", markersize=6.5, zorder=3)
            ax.fill_between(x, volumes, color="#0b6fa4", alpha=0.38, zorder=2)
            # Folga lateral (Fase 2, Lote 2 — E8): o rotulo do primeiro/ultimo
            # ponto nao encosta na borda da area de plotagem.
            ax.set_xlim(-0.7, max(len(semanas) - 0.3, 0.7))
    
            for idx, fase in enumerate(fases):
                if "Polimento" in fase: ax.scatter([x[idx]], [volumes[idx]], color="#e07a00", s=45, zorder=4)
        
            for idx, vol in enumerate(volumes):
                ax.annotate(f"{vol}k", (x[idx], volumes[idx]), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=7.5, fontweight="bold", color="#1e293b")
        
            ax.set_title("EVOLUÇÃO SEMANAL DE VOLUME (KM / SEMANA)", fontsize=9.5, fontweight="bold", color="#0f172a", loc="left", pad=10)
            ax.set_xticks(x)
            ax.set_xticklabels(semanas, fontsize=7.5, color="#334155")
            ax.set_ylabel("Volume (km)", fontsize=8, color="#334155")
            ax.tick_params(axis="y", labelsize=7.5, colors="#475569")
            ax.set_ylim(0, max(volumes) * 1.22 if volumes else 10)
            ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5, color="#cbd5e1", zorder=1)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#cbd5e1")
            ax.spines["bottom"].set_color("#cbd5e1")
            plt.tight_layout()
            buf = io.BytesIO()
            plt.savefig(buf, format="png", dpi=180)
        finally:
            plt.close(fig)
        buf.seek(0)
        return buf

# ==========================================
# ROTA PRINCIPAL: GERADOR DE PLANILHA
# ==========================================
# Os códigos de venda (EVO-...) vivem no banco (codigos_store.py). Nada de JSON no repo.
# Os códigos VIP vivem na variável de ambiente CODIGOS_VIP (mesma lista da
# calculadora-paces) e NÃO queimam: valem para quantas planilhas forem geradas.

def _carregar_codigos_vip():
    """Códigos VIP reutilizáveis, lidos de CODIGOS_VIP (separados por vírgula)."""
    valores = os.environ.get("CODIGOS_VIP", "")
    return {c.strip().upper() for c in valores.split(",") if c.strip()}


def _eh_vip(codigo: str):
    return (codigo or "").strip().upper() in _carregar_codigos_vip()


def validar_codigo_acesso(codigo: str, nome_atleta: str = None):
    codigo_limpo = (codigo or "").strip().upper()
    if _eh_vip(codigo_limpo):
        return codigo_limpo
    # M1 — a regeneração dentro da janela de 30 min só vale para o
    # mesmo atleta; outro nome recebe 401 aqui (e em queimar()).
    codigo_limpo = _validar_codigo(codigo, nome_atleta)
    if codigo_limpo is None:
        raise HTTPException(
            status_code=401,
            detail="Código de acesso inválido ou já utilizado. Verifique o código recebido na compra.",
        )
    return codigo_limpo


def queimar_codigo_acesso(cod_limpo: str, nome_atleta: str, plano_hash=None):
    # Códigos VIP não queimam: valem para quantas planilhas forem geradas.
    if _eh_vip(cod_limpo):
        return
    # A queima é atômica no banco: se outro pedido usar o mesmo código
    # ao mesmo tempo, só um consegue; o outro recebe 401 — exceto dentro
    # da janela de regeneração de 30 min, em que o mesmo código pode
    # gerar o PDF de novo sem gastar outro código (ver codigos_store).
    if not _queimar_codigo(cod_limpo, nome_atleta, plano_hash):
        raise HTTPException(
            status_code=401,
            detail=("Este código já foi utilizado para gerar uma planilha. "
                    "A regeneração de 30 minutos vale para a mesma ficha; "
                    "ficha diferente pede um novo código."),
        )


def _nome_arquivo_seguro(nome):
    """Nome seguro para o cabeçalho Content-Disposition (B1).

    Só [A-Za-z0-9_-], no máximo 60 caracteres, usado entre aspas no
    cabeçalho — aspas, ponto-e-vírgula, CR/LF, barras e barra invertida
    não sobrevivem.
    """
    base = limpa_texto((nome or "").replace(" ", "_"))
    base = re.sub(r"[^A-Za-z0-9_-]", "_", base)
    base = base.strip("_") or "Atleta"
    return base[:60]


def _token_confere(recebido, esperado):
    """Compara tokens sem vazar por timing; sem token configurado, rejeita."""
    esperado = (esperado or "").strip()
    if not esperado:
        return False
    return hmac.compare_digest((recebido or "").strip(), esperado)


async def _payload_json(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


# ==========================================
# WEBHOOKS DE VENDA AUTOMÁTICA
# ==========================================
# A cada compra aprovada, um código EVO ainda não usado é reservado e
# registrado na tabela `vendas` (codigos_store.reservar_codigo), e o
# código é enviado ao comprador por e-mail (ver _entregar_codigo
# abaixo). O código NUNCA volta em nenhuma resposta do webhook.
# Sem o token configurado no ambiente, o webhook rejeita tudo (401).


# ==========================================
# ENTREGA DO CÓDIGO POR E-MAIL (Gmail SMTP)
# ==========================================
# Configuração no Render (ver README):
#   EMAIL_REMETENTE — o Gmail da loja que envia o código.
#   GMAIL_APP_PASSWORD — senha de app de 16 caracteres do Google
#     (exige verificação em duas etapas na conta; nunca commite).
#   EBOOK_URL — (opcional) link de download do e-book "Guia do
#     Corredor"; sem ela, o e-mail sai sem o link do e-book.
# Se o envio falhar (ou não houver configuração/e-mail do comprador),
# a venda fica marcada como envio pendente e o webhook continua
# devolvendo 200: o código já está reservado e nada se perde.

_URL_GERADOR = "https://raulromao.com.br/gerar"
_FALLBACK_EBOOK = ("o link do e-book Guia do Corredor está temporariamente "
                   "indisponível neste e-mail. Chame no WhatsApp de suporte "
                   "que enviamos o arquivo para você — seu bônus está garantido.")
_WHATSAPP_SUPORTE = "5562981045600"


def _config_email():
    """Credenciais de envio (remetente, senha de app), ou None se incompletas."""
    remetente = os.environ.get("EMAIL_REMETENTE", "").strip()
    senha = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    if not remetente or not senha:
        return None
    return remetente, senha


# A11: assuntos exatos aprovados + remetente nomeado.
_REMETENTE_NOME = "Raul Romão — Corrida"
_RODAPE_EMAIL_TEXTO = (
    "Raul Romão Assessoria Esportiva · CREF 12582-G/GO\n"
    "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO\n"
    "Você recebeu este e-mail porque comprou a Planilha "
    "Personalizada; seus dados são usados só para entregar "
    "seu produto (LGPD).")
# A10: hash do último PDF enviado por código (regeneração na janela
# de 30 min com PDF diferente = "versão atualizada"; igual = não
# reenvia). Em memória: restart só pode gerar um reenvio a mais.
_PDF_EMAIL_ENVIADO = {}


def _from_email(remetente):
    return f"{_REMETENTE_NOME} <{remetente}>"


def _assunto_codigo(nome):
    primeiro = ((nome or "").strip().split() or ["corredor(a)"])[0]
    return f"Seu código chegou — gere sua planilha, {primeiro}"


def _assunto_pdf(distancia, data_prova, atualizada=False):
    data_txt = (data_prova.strftime("%d/%m/%Y")
                if hasattr(data_prova, "strftime") else str(data_prova))
    assunto = (f"Sua planilha está pronta (PDF anexo) — "
               f"{distancia} até {data_txt}")
    return assunto + (" (versão atualizada)" if atualizada else "")


# A10: link de re-download assinado (30 dias), sem provedor pago.
# Bloco 4 (A-SEG1 v3): ASSINAR usa só o segredo próprio
# REDOWNLOAD_SECRET — sem ele, nenhum link novo é emitido (o e-mail
# sai só com anexo, como já previsto). Antes a assinatura caía para
# ADMIN_TOKEN (a senha do painel) ou até para a senha de app do
# Gmail. VERIFICAR aceita a chave própria e, na janela de migração,
# as derivadas legadas: os links já emitidos (re-download 30 dias;
# pós-venda até 90) não morrem na troca. Dívida D-B4-1: remover a
# verificação legada 90 dias após a publicação do Bloco 4.
def _chave_redownload():
    valor = os.environ.get("REDOWNLOAD_SECRET", "").strip()
    if valor:
        return hashlib.sha256(
            ("redownload:" + valor).encode("utf-8")).digest()
    return None


def _chave_redownload_anterior():
    """Lote F3 (rotacao): REDOWNLOAD_SECRET_PREVIOUS — so verifica,
    nunca assina (quem assina e sempre _chave_redownload)."""
    valor = os.environ.get("REDOWNLOAD_SECRET_PREVIOUS", "").strip()
    if valor:
        return hashlib.sha256(
            ("redownload:" + valor).encode("utf-8")).digest()
    return None


def _aceita_legado(nome_corte):
    """Chave de corte por origem (F3): padrao aceita; '0' corta."""
    return os.environ.get(nome_corte, "").strip() != "0"


def _chaves_redownload_verificacao():
    """Chaves de verificação COM ORIGEM (I-5 + F3): pares
    (chave, tipo) — 'propria' (REDOWNLOAD_SECRET e, na rotação, a
    anterior REDOWNLOAD_SECRET_PREVIOUS), 'legada_admin' (ponte
    ADMIN_TOKEN) e 'legada_gmail' (ponte GMAIL_APP_PASSWORD), as
    duas últimas separadas e com corte próprio
    (REDOWNLOAD_ACEITA_LEGADO_ADMIN / REDOWNLOAD_ACEITA_LEGADO_GMAIL;
    padrão aceita, '0' corta só aquela origem). A origem é o que o
    contador de pontes registra a cada conferência."""
    chaves = []
    propria = _chave_redownload()
    if propria:
        chaves.append((propria, "propria"))
    anterior = _chave_redownload_anterior()
    if anterior and anterior != propria:
        chaves.append((anterior, "propria"))
    for nome, origem, corte in (
            ("ADMIN_TOKEN", "legada_admin",
             "REDOWNLOAD_ACEITA_LEGADO_ADMIN"),
            ("GMAIL_APP_PASSWORD", "legada_gmail",
             "REDOWNLOAD_ACEITA_LEGADO_GMAIL")):
        if not _aceita_legado(corte):
            continue
        valor = os.environ.get(nome, "").strip()
        if valor:
            chaves.append((hashlib.sha256(
                ("redownload:" + valor).encode("utf-8")).digest(),
                origem))
    return chaves


def _registrar_uso_redownload(origem):
    """F3: registra a origem separada e, para as legadas, tambem o
    agregado historico 'legada' — a serie I-5 (e o teste que a
    trava) segue continua; a separacao por origem nasce ao lado.
    DIVERGENCIA registrada em EVIDENCIAS-F3.md: o desenho pedia a
    troca do rotulo; a troca pura quebraria o contrato travado do
    contador agregado, entao os dois rotulos coexistem."""
    _registrar_uso_ponte_seguro("redownload", origem)
    if origem in ("legada_admin", "legada_gmail"):
        _registrar_uso_ponte_seguro("redownload", "legada")


def _registrar_uso_ponte_seguro(superficie, tipo):
    """I-5: grava o uso da ponte pela via que nunca bloqueia —
    falha de registro jamais derruba a conferência do token."""
    _fundacao_segura("uso ponte " + superficie,
                     fundacao_store.registrar_uso_ponte,
                     superficie, tipo)


def _token_redownload(plano_id, dias=30):
    chave = _chave_redownload()
    if chave is None or not plano_id:
        return None
    expira = int(time.time()) + dias * 86400
    base = f"{int(plano_id)}.{expira}"
    sig = hmac.new(chave, base.encode("utf-8"),
                   hashlib.sha256).hexdigest()[:32]
    return f"{base}.{sig}"


def _plano_id_do_token(token):
    partes = (token or "").strip().split(".")
    if len(partes) != 3:
        return None
    base = f"{partes[0]}.{partes[1]}"
    for chave, origem in _chaves_redownload_verificacao():
        esperado = hmac.new(chave, base.encode("utf-8"),
                            hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(partes[2], esperado):
            try:
                if int(partes[1]) < int(time.time()):
                    return None
                _registrar_uso_redownload(origem)
                return int(partes[0])
            except ValueError:
                return None
    return None


@app.get("/re-download/{token}")
def redownload_planilha(token: str):
    """Re-download da planilha gerada (A10): link assinado do e-mail.

    Não gera ciclo novo nem usa código: devolve a cópia do plano
    salvo na geração, até o link expirar (30 dias).
    """
    plano_id = _plano_id_do_token(token)
    plano = fundacao_store.admin_plano(plano_id) if plano_id else None
    if not plano:
        raise HTTPException(
            status_code=404,
            detail=("Link de re-download inválido ou expirado. "
                    "Chame no WhatsApp de suporte para recuperar "
                    "sua planilha."))
    return Response(
        content=_pdf_recuperacao(plano),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="Planilha_RaulRomao.pdf"'})


# ==========================================
# BLOCO 3 (Pacote v3) — PÓS-VENDA: tokens, medição, pacote E-3
# ==========================================
# Tokens assinados com a mesma chave derivada do re-download, mas
# com bases com propósito ("pv|", "desc|", "pacote|"): um token de
# uma finalidade não serve em outra rota.

def _assinar_pos_venda(base):
    chave = _chave_redownload()
    if chave is None:
        return None
    sig = hmac.new(chave, base.encode("utf-8"),
                   hashlib.sha256).hexdigest()[:32]
    return f"{base}.{sig}"


def _conferir_pos_venda(token, prefixo):
    """Devolve as partes da base se assinatura e validade batem.

    Bloco 4: verifica contra a chave própria e as legadas (ponte
    D-B4-1) — link de pós-venda já enviado não morre na troca de
    segredo; link novo só nasce da chave própria (_assinar_*).
    """
    if not token or "." not in token:
        return None
    base, sig = token.rsplit(".", 1)
    confere = False
    for chave, origem in _chaves_redownload_verificacao():
        esperado = hmac.new(chave, base.encode("utf-8"),
                            hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(sig, esperado):
            confere = True
            # I-5: a conferência de pós-venda usa a mesma família de
            # chaves do re-download — conta na mesma superfície.
            _registrar_uso_redownload(origem)
            break
    if not confere:
        return None
    partes = base.split("|")
    if not partes or partes[0] != prefixo:
        return None
    try:
        if int(partes[-1]) < int(time.time()):
            return None
    except (ValueError, IndexError):
        return None
    return partes


def _token_link_pos_venda(codigo, contato, destino, dias=45):
    expira = int(time.time()) + dias * 86400
    return _assinar_pos_venda(
        f"pv|{codigo}|{contato}|{destino}|{expira}")


def _token_descadastro_pos_venda(codigo, dias=90):
    expira = int(time.time()) + dias * 86400
    return _assinar_pos_venda(f"desc|{codigo}|{expira}")


def _token_pacote_pos_venda(plano_id, idioma="pt", dias=45):
    expira = int(time.time()) + dias * 86400
    return _assinar_pos_venda(
        f"pacote|{int(plano_id)}|{idioma}|{expira}")


class _LinksPosVenda:
    """URLs que a cadeia injeta nos e-mails (redirect + descadastro)."""

    def redirect(self, codigo, contato, destino):
        token = _token_link_pos_venda(codigo, contato, destino)
        if not token:
            return "https://raulromao.com.br/"
        return f"https://raulromao.com.br/pv/{token}"

    def descadastro(self, codigo):
        token = _token_descadastro_pos_venda(codigo)
        if not token:
            return "https://raulromao.com.br/"
        return f"https://raulromao.com.br/pv/descadastrar/{token}"


def _enviar_email_relacionamento(email, nome, assunto, texto, html):
    """Envio SMTP dos contatos da cadeia (o mesmo Gmail da entrega).

    Nunca lança; devolve True só se o servidor aceitou. `nome` não
    entra no corpo aqui — quem monta o texto é a cadeia.
    """
    email = (email or "").strip()
    if not email or "@" not in email:
        return False
    config = _config_email()
    if config is None:
        return False
    remetente, senha = config
    mensagem = EmailMessage()
    mensagem["Subject"] = assunto
    mensagem["From"] = _from_email(remetente)
    mensagem["To"] = email
    mensagem.set_content(texto)
    mensagem.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        print(f"ERRO ao enviar e-mail de pós-venda: "
              f"{type(exc).__name__}")
        return False
    return True


def _rodar_varredura_pos_venda(agora=None):
    """Uma passada da cadeia — SÓ com a flag POS_VENDA_ATIVO ligada.

    Desligada, devolve o contador de desativado sem tocar em
    banco, SMTP ou comprador: é a prova de que a cadeia nasce
    desligada e a publicação não a ativa sem a palavra do Raul.
    """
    if not POS_VENDA_ATIVO:
        return {"enviados": {}, "suprimidos": {"desativado": 1},
                "erros": 0}
    import cadeia_pos_venda
    if agora is None:
        from zoneinfo import ZoneInfo
        agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    resultado = cadeia_pos_venda.varrer(
        agora, _enviar_email_relacionamento, _LinksPosVenda(),
        teto_diario=POS_VENDA_TETO_DIARIO)
    # Lote PV-A (V-1): o resultado da varredura NÃO é mais descartado
    # pelo worker — fica persistido na trilha do painel (admin_acoes,
    # visível em "Acessos e ações") e no log do processo.
    print(f"POS-VENDA varredura: {resultado}")
    _fundacao_segura(
        "trilha pos-venda", fundacao_store.registrar_acao_admin,
        "sistema", "pos_venda_varredura", "",
        str(resultado)[:400])
    return resultado


def _worker_pos_venda(parar):
    """Varredura diária em thread própria (1x por dia civil, BRT).

    A varredura é idempotente e deduplicada no banco: rodar de
    novo no mesmo dia (restart) não manda nada duas vezes.
    """
    from zoneinfo import ZoneInfo
    ultimo_dia = None
    while not parar.is_set():
        try:
            agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
            if ultimo_dia != agora.date():
                ultimo_dia = agora.date()
                _rodar_varredura_pos_venda(agora)
        except Exception as exc:
            print(f"AVISO worker pós-venda: {type(exc).__name__}")
        parar.wait(3600)


def _url_pacote_do_codigo(codigo, idioma):
    plano = fundacao_store.plano_por_codigo_hash(
        hashlib.sha256((codigo or "").encode("utf-8")).hexdigest())
    if not plano:
        return None
    token = _token_pacote_pos_venda(plano["id"], idioma)
    if not token:
        return None
    return f"https://raulromao.com.br/arquivos/{token}"


@app.get("/pv/{token}")
def redirect_pos_venda(token: str):
    """Medição por clique do pós-venda: registra e redireciona.

    O destino é resolvido no servidor a partir de uma chave
    fechada (gerador/arquivos/whatsapp/novo_ciclo) — nunca é
    redirect aberto para URL vinda do token.
    """
    partes = _conferir_pos_venda(token, "pv")
    if not partes or len(partes) != 5:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    _prefixo, codigo, contato, destino, _expira = partes
    codigos_store.registrar_evento_pos_venda(
        codigo, contato, destino,
        datetime.now().astimezone().isoformat(timespec="seconds"))
    venda = codigos_store.buscar_venda_por_codigo(codigo) or {}
    idioma = (venda.get("idioma") or "pt").lower()
    if destino == "gerador":
        url = ("https://raulromao.com.br/en" if idioma == "en"
               else _URL_GERADOR)
    elif destino == "novo_ciclo":
        url = ("https://raulromao.com.br/en" if idioma == "en"
               else "https://raulromao.com.br/venda")
    elif destino == "whatsapp":
        texto = (
            "Hi Raul! I raced with my plan and want to hear about "
            "the ongoing online coaching."
            if idioma == "en" else
            "Oi, Raul! Corri minha prova com a planilha e quero "
            "saber da assessoria online recorrente.")
        url = (f"https://wa.me/{_WHATSAPP_SUPORTE}"
               f"?text={_urlquote(texto)}")
    elif destino == "arquivos":
        url = (_url_pacote_do_codigo(codigo, idioma)
               or _URL_GERADOR)
    else:
        raise HTTPException(
            status_code=404, detail="Link inválido ou expirado.")
    return _RedirectResponse(url, status_code=302)


@app.get("/pv/descadastrar/{token}")
def descadastrar_pos_venda(token: str):
    """Descadastro em 1 clique dos contatos de relacionamento.

    Só mexe na flag de relacionamento: os e-mails transacionais
    (código e PDF) não são marketing e não são afetados.
    """
    partes = _conferir_pos_venda(token, "desc")
    if not partes or len(partes) != 3:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    codigo = partes[1]
    codigos_store.definir_opt_out_relacionamento(codigo)
    venda = codigos_store.buscar_venda_por_codigo(codigo) or {}
    if (venda.get("idioma") or "pt").lower() == "en":
        titulo, corpo = (
            "You are unsubscribed",
            "You will no longer receive the follow-up emails "
            "(activation, setup, race week, post-race and next "
            "steps). Your plan, your files and the delivery "
            "emails (code and PDF) are not affected.")
    else:
        titulo, corpo = (
            "Descadastro feito",
            "Você não recebe mais os e-mails de acompanhamento "
            "(ativação, setup, semana da prova, pós-prova e "
            "próximo passo). Sua planilha, seus arquivos e os "
            "e-mails de entrega (código e PDF) não são afetados.")
    return Response(
        content=("<html><body style=\"margin:0;background:#f7f8fa;"
                 "font-family:Arial,sans-serif;color:#223\">"
                 "<div style=\"max-width:600px;margin:40px auto;"
                 "background:#fff;border-radius:16px;"
                 "padding:32px\">"
                 f"<h1>{titulo}</h1><p>{corpo}</p>"
                 "<p>Raul Romão Assessoria Esportiva</p>"
                 "</div></body></html>"),
        media_type="text/html; charset=utf-8")


# --- E-3: pacote completo regenerado do plano gravado ----------------

def _pacote_plano_salvo(plano, idioma="pt"):
    """Os 4 arquivos do comprador, regenerados do plano GRAVADO.

    Nenhum blob é salvo: PDF pela recuperação (o mesmo do
    re-download), ICS/FIT/COROS pelo mesmo `_treinos_do_plano`
    das rotas /exportar/*, a partir da ficha e das semanas
    salvas na geração. Devolve dict de bytes/str.
    """
    from types import SimpleNamespace
    ficha_salva = _json_seguro(plano.get("ficha_json")) or {}
    dados = _json_seguro(plano.get("plano_json")) or {}
    data_prova = datetime.strptime(
        ficha_salva["data_prova"], "%Y-%m-%d").date()
    semanas = dados.get("semanas") or []
    semanas_totais = int(dados.get("semanas_totais")
                         or len(semanas) or 1)
    segunda_prova = data_prova - timedelta(days=data_prova.weekday())
    inicio_ciclo = segunda_prova - timedelta(weeks=semanas_totais - 1)
    plano_dict = {
        "zonas": dados.get("zonas") or {},
        "data_prova": data_prova,
        "inicio_ciclo": inicio_ciclo,
        "fim_exibicao": (inicio_ciclo
                         + timedelta(weeks=len(semanas))
                         - timedelta(days=1)),
        "data_novo_ciclo": data_prova - timedelta(
            weeks=MAX_SEMANAS_EXIBIDAS),
        "semanas_totais": semanas_totais,
        "aviso_ciclo_longo": semanas_totais > MAX_SEMANAS_EXIBIDAS,
        "dados_pdf": semanas,
    }
    ficha = SimpleNamespace(
        nome=ficha_salva.get("nome") or plano.get("nome") or "Aluno",
        tempo_atual=ficha_salva.get("tempo_atual") or "0:30:00",
        distancia=ficha_salva.get("distancia") or "10 km",
        horario_treino=ficha_salva.get("horario_treino") or "06:00",
    )
    treinos = _treinos_do_plano(ficha, plano_dict, idioma)
    _h, _m = ficha.horario_treino.split(":")
    from datetime import time as _time
    if idioma == "en":
        ics = gerar_ics(
            treinos, hora_inicio=_time(int(_h), int(_m)),
            nome_calendario="Running Plan — Raul Romão",
            prodid="-//Raul Romao//Running Plan//EN")
    else:
        ics = gerar_ics(treinos, hora_inicio=_time(int(_h), int(_m)))
    return {
        "pdf": _pdf_recuperacao(plano),
        "ics": ics,
        "garmin_zip": _zip_garmin_de_treinos(
            treinos, plano_dict, idioma),
        "coros": _folha_coros_de_treinos(
            treinos, plano_dict, idioma),
    }


@app.get("/arquivos/{token}")
def pagina_pacote_pos_venda(token: str):
    """Página do pacote E-3: os 4 downloads do plano gravado."""
    partes = _conferir_pos_venda(token, "pacote")
    if not partes or len(partes) != 4:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    plano = fundacao_store.admin_plano(int(partes[1]))
    if not plano:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    idioma = partes[2] if partes[2] in ("pt", "en") else "pt"
    ficha = _json_seguro(plano.get("ficha_json")) or {}
    nome = (ficha.get("nome") or plano.get("nome") or "").split()
    primeiro = nome[0] if nome else ""
    if idioma == "en":
        titulo = "Your plan files"
        intro = (f"Hi, {primeiro} — everything from your saved "
                 "plan, regenerated on download:")
        rotulos = [("pdf", "Plan PDF"),
                   ("calendario.ics", "Cycle calendar (.ics)"),
                   ("garmin.zip", "Garmin files (.FIT, .zip)"),
                   ("coros.txt", "COROS guided sheet (.txt)")]
    else:
        titulo = "Arquivos da sua planilha"
        intro = (f"Olá, {primeiro} — tudo do seu plano salvo, "
                 "regenerado na hora do download:")
        rotulos = [("pdf", "PDF da planilha"),
                   ("calendario.ics", "Calendário do ciclo (.ics)"),
                   ("garmin.zip", "Arquivos Garmin (.FIT, .zip)"),
                   ("coros.txt", "Folha guiada COROS (.txt)")]
    itens = "".join(
        f'<p><a href="/arquivos/{token}/{arq}" '
        'style="display:block;text-align:center;'
        'background:#0b6fa4;color:#fff;padding:14px;'
        'border-radius:999px;text-decoration:none;'
        f'font-weight:bold">{rotulo}</a></p>'
        for arq, rotulo in rotulos)
    return Response(
        content=("<html><body style=\"margin:0;background:#f7f8fa;"
                 "font-family:Arial,sans-serif;color:#223\">"
                 "<div style=\"max-width:600px;margin:40px auto;"
                 "background:#fff;border-radius:16px;"
                 "padding:32px\">"
                 f"<h1>{titulo}</h1><p>{intro}</p>{itens}"
                 "<p>Raul Romão Assessoria Esportiva</p>"
                 "</div></body></html>"),
        media_type="text/html; charset=utf-8")


@app.get("/arquivos/{token}/{arquivo}")
def baixar_pacote_pos_venda(token: str, arquivo: str):
    """Download de um arquivo do pacote E-3 (regenerado na hora)."""
    partes = _conferir_pos_venda(token, "pacote")
    if not partes or len(partes) != 4:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    plano = fundacao_store.admin_plano(int(partes[1]))
    if not plano:
        raise HTTPException(
            status_code=404,
            detail="Link inválido ou expirado.")
    idioma = partes[2] if partes[2] in ("pt", "en") else "pt"
    ficha = _json_seguro(plano.get("ficha_json")) or {}
    nome_seguro = _nome_arquivo_seguro(
        ficha.get("nome") or plano.get("nome") or "Aluno")
    pacote = _pacote_plano_salvo(plano, idioma)
    if arquivo == "pdf":
        nome_arq = (f"Personalized_Running_Plan_{nome_seguro}.pdf"
                    if idioma == "en" else
                    f"Planilha_RaulRomao_{nome_seguro}.pdf")
        return Response(
            content=pacote["pdf"], media_type="application/pdf",
            headers={"Content-Disposition":
                     f'attachment; filename="{nome_arq}"'})
    if arquivo == "calendario.ics":
        nome_arq = (f"Personalized_Running_Plan_{nome_seguro}.ics"
                    if idioma == "en" else
                    f"Planilha_RaulRomao_{nome_seguro}.ics")
        return Response(
            content=pacote["ics"],
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="{nome_arq}"'})
    if arquivo == "garmin.zip":
        nome_arq = (f"Personalized_Running_Plan_Garmin_"
                    f"{nome_seguro}.zip" if idioma == "en" else
                    f"Planilha_Garmin_{nome_seguro}.zip")
        return Response(
            content=pacote["garmin_zip"],
            media_type="application/zip",
            headers={"Content-Disposition":
                     f'attachment; filename="{nome_arq}"'})
    if arquivo == "coros.txt":
        nome_arq = (f"Personalized_Running_Plan_COROS_"
                    f"{nome_seguro}.txt" if idioma == "en" else
                    f"Planilha_COROS_{nome_seguro}.txt")
        return Response(
            content=pacote["coros"].encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="{nome_arq}"'})
    raise HTTPException(status_code=404, detail="Arquivo não encontrado.")


def enviar_pdf_por_email(email, nome, distancia, data_prova, pdf_bytes,
                         ics_bytes=None, link_redownload=None,
                         atualizada=False, idioma="pt"):
    """E-mail híbrido pós-geração (A10): PDF anexo + .ics + link.

    Mesmo SMTP atual (Gmail), sem provedor pago novo. Nunca lança;
    devolve True só se o servidor aceitou. O download na tela
    continua sendo o caminho principal.
    """
    email = (email or "").strip()
    if not email or "@" not in email or not pdf_bytes:
        return False
    config = _config_email()
    if config is None:
        return False
    remetente, senha = config
    if idioma == "en":
        from i18n_en import build_pdf_email_en
        try:
            distancia_km = float(
                str(distancia).replace(",", ".").split()[0])
        except (ValueError, IndexError):
            distancia_km = 0.0
        data_en = (data_prova.strftime("%m/%d/%Y")
                   if hasattr(data_prova, "strftime")
                   else str(data_prova))
        email_en = build_pdf_email_en(
            nome, distancia_km, data_en, updated=atualizada,
            bonus_url=_link_ebook_assinado("en") or None,
            redownload_url=link_redownload,
            has_ics=bool(ics_bytes))
        mensagem = EmailMessage()
        mensagem["Subject"] = email_en["subject"]
        mensagem["From"] = f"{email_en['from_name']} <{remetente}>"
        mensagem["To"] = email
        mensagem.set_content(email_en["text"])
        mensagem.add_attachment(
            pdf_bytes, maintype="application", subtype="pdf",
            filename=(f"Personalized_Running_Plan_"
                      f"{_nome_arquivo_seguro(nome)}.pdf"))
        if ics_bytes:
            mensagem.add_attachment(
                ics_bytes, maintype="text", subtype="calendar",
                filename=(f"Personalized_Running_Plan_"
                          f"{_nome_arquivo_seguro(nome)}.ics"))
        try:
            with smtplib.SMTP("smtp.gmail.com", 587,
                              timeout=30) as smtp:
                smtp.starttls()
                smtp.login(remetente, senha)
                smtp.send_message(mensagem)
        except Exception as exc:
            print(f"ERRO ao enviar PDF por e-mail: "
                  f"{type(exc).__name__}")
            return False
        return True
    primeiro = ((nome or "").strip().split() or ["corredor(a)"])[0]
    ebook_url = _link_ebook_assinado("pt")
    linhas = [
        f"Olá, {primeiro},",
        "",
        ("Sua planilha foi atualizada e a versão corrigida está "
         "em anexo." if atualizada else
         "Sua planilha está pronta e vai em anexo neste e-mail."),
        f"Ciclo de {distancia}, prova em "
        f"{data_prova.strftime('%d/%m/%Y') if hasattr(data_prova, 'strftime') else data_prova}.",
        "",
        "Em anexo:",
        "- o PDF completo da sua planilha, com checklist semanal de prontidão;",
        "- na página de geração, com o mesmo código e nome, os arquivos Garmin (.FIT) e a folha guiada COROS do mesmo ciclo;",
    ]
    if ics_bytes:
        linhas.append("- o calendário do ciclo (.ics), para importar "
                      "no Google Calendar, Apple ou Outlook, com "
                      "lembrete de cada treino.")
    if link_redownload:
        linhas += [
            "",
            "Se perder o anexo, baixe de novo por este link "
            "(válido por 30 dias):",
            link_redownload,
        ]
    if ebook_url:
        linhas += [
            "",
            "Bônus: baixe o e-book Guia do Corredor aqui:",
            ebook_url,
        ]
    else:
        # B2: bônus nunca some em silêncio (mesma regra do e-mail do código).
        linhas += ["", "Bônus: " + _FALLBACK_EBOOK]
    linhas += [
        "",
        "Se este e-mail cair em spam ou promoções, marque como não é spam para receber as próximas cópias.",
        "Guarde este e-mail: ele é a cópia do ciclo que você gerou. "
        "O código continua de uso único — este link não gera um "
        "ciclo novo.",
        "Se sentir dor, pare e procure avaliação médica. "
        "Ciclo único de treinamento: sem check-in e sem reajuste "
        "no meio do ciclo.",
        "",
        "Dúvidas? Escreva para raul.ufg@gmail.com (resposta em até "
        "1 dia útil, de segunda a sexta, no horário de Brasília) "
        "ou fale com a gente no WhatsApp:",
        f"https://wa.me/{_WHATSAPP_SUPORTE}",
        "",
        "Bons treinos!",
        "Raul Romão, treinador de corrida, já fiz diversas maratonas",
        "",
        _RODAPE_EMAIL_TEXTO,
    ]
    mensagem = EmailMessage()
    mensagem["Subject"] = _assunto_pdf(distancia, data_prova, atualizada)
    mensagem["From"] = _from_email(remetente)
    mensagem["To"] = email
    mensagem.set_content("\n".join(linhas))
    mensagem.add_attachment(
        pdf_bytes, maintype="application", subtype="pdf",
        filename=f"Planilha_RaulRomao_{_nome_arquivo_seguro(nome)}.pdf")
    if ics_bytes:
        mensagem.add_attachment(
            ics_bytes, maintype="text", subtype="calendar",
            filename=f"Planilha_RaulRomao_{_nome_arquivo_seguro(nome)}.ics")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        print(f"ERRO ao enviar PDF por e-mail: {type(exc).__name__}")
        return False
    return True


def _corpo_email_texto(nome, codigo, ebook_url):
    linhas = [
        f"Olá, {nome}," if nome else "Olá,",
        "",
        "Sua compra da Planilha Personalizada de Corrida de Rua — Raul Romão Assessoria Esportiva foi confirmada.",
        "A Hotmart também te manda um e-mail confirmando o pagamento — é a mesma compra. O que vale para gerar a sua planilha é o código deste e-mail, logo abaixo.",
        "Aqui está o seu código de acesso único:",
        "",
        f"    {codigo}",
        "",
        "Como usar:",
        f"1. Abra {_URL_GERADOR}",
        "2. Informe o código acima e responda às 4 etapas (acesso, prova, momento e sua semana).",
        "3. Confira o resumo, clique em gerar e baixe sua planilha em PDF.",
        "4. Na mesma tela, baixe também o calendário do ciclo (.ics), os arquivos Garmin (.FIT) e a folha guiada COROS, se quiser.",
        "   Depois de gerar, o PDF e o calendário do ciclo também chegam neste e-mail, como cópia de segurança; se cair em spam/promoções, marque como não é spam.",
        "",
        "Atenção: o código é de uso único. Se errar algum dado, você tem",
        "30 minutos após a primeira geração para gerar o PDF de novo com",
        "o mesmo código e o mesmo nome, sem gastar outro código.",
        "",
        "Sua compra tem garantia incondicional de 15 dias.",
        "Para maiores de 18 anos. Ciclo único de treinamento: "
        "sem check-in e sem reajuste no meio do ciclo.",
    ]
    if ebook_url:
        linhas += [
            "",
            "Bônus: baixe o e-book Guia do Corredor aqui:",
            ebook_url,
        ]
    else:
        # B2: bônus nunca some em silêncio.
        linhas += ["", _FALLBACK_EBOOK]
    linhas += [
        "",
        "Dúvidas? Escreva para raul.ufg@gmail.com (resposta em até "
        "1 dia útil, de segunda a sexta, no horário de Brasília) "
        "ou fale com a gente no WhatsApp:",
        f"https://wa.me/{_WHATSAPP_SUPORTE}",
        "",
        "Bons treinos!",
        "Raul Romão, treinador de corrida, já fiz diversas maratonas",
        "",
        _RODAPE_EMAIL_TEXTO,
    ]
    return "\n".join(linhas)


def _corpo_email_html(nome, codigo, ebook_url):
    nome_seguro = html.escape(nome) if nome else "corredor(a)"
    codigo_seguro = html.escape(codigo)
    ebook = ""
    if ebook_url:
        ebook = (
            "<p><strong>Bônus:</strong> baixe o e-book Guia do Corredor aqui: "
            f'<a href="{html.escape(ebook_url)}">{html.escape(ebook_url)}</a></p>'
        )
    else:
        ebook = f"<p><strong>Bônus:</strong> {html.escape(_FALLBACK_EBOOK)}</p>"
    return f"""<html><body style="margin:0;background:#f7f8fa;font-family:Arial,sans-serif;color:#223">
<div style="display:none">Seu código chegou: gere sua planilha em 2 minutos.</div>
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:16px;overflow:hidden">
<div style="background:#0b2a4a;color:#fff;padding:24px 32px"><strong style="font-size:24px">RAUL ROMÃO</strong><br><span style="color:#00b0f8;font-size:13px">ASSESSORIA ESPORTIVA · CORRIDA · CREF 12582-G/GO</span></div>
<div style="padding:28px 32px">
<p>Olá, {nome_seguro} — sua planilha está a um passo.</p>
<p>Sua compra da <strong>Planilha Personalizada de Corrida de Rua — Raul Romão Assessoria Esportiva</strong> foi confirmada.</p>
<p>A Hotmart também te manda um e-mail confirmando o pagamento — é a mesma compra. O que vale para gerar a sua planilha é o código deste e-mail, logo abaixo.</p>
<p>Aqui está o seu código de acesso único:</p>
<p style="font-size: 22px; font-weight: bold; letter-spacing: 1px;">{codigo_seguro}</p>
<p><a href="{_URL_GERADOR}" style="display:block;text-align:center;background:#0b6fa4;color:#fff;padding:14px;border-radius:999px;text-decoration:none;font-weight:bold">Gerar minha planilha</a></p>
<p><strong>Como usar:</strong></p>
<ol>
<li>Abra <a href="{_URL_GERADOR}">{_URL_GERADOR}</a></li>
<li>Informe o código acima e responda às 4 etapas (acesso, prova, momento e sua semana).</li>
<li>Confira o resumo, clique em gerar e baixe sua planilha em PDF.</li>
<li>Na mesma tela, baixe também o calendário do ciclo (.ics), os arquivos Garmin (.FIT) e a folha guiada COROS, se quiser. Depois de gerar, o PDF e o calendário do ciclo também chegam neste e-mail, como cópia de segurança; se cair em spam/promoções, marque como não é spam.</li>
</ol>
<p><strong>Atenção:</strong> o código é de uso único. Se errar algum dado, você tem
<strong>30 minutos</strong> após a primeira geração para gerar o PDF de novo com
o mesmo código e o mesmo nome, sem gastar outro código.</p>
<p>Sua compra tem garantia incondicional de 15 dias.</p>
<p>Para maiores de 18 anos. Ciclo único de treinamento: sem check-in e sem reajuste no meio do ciclo.</p>
{ebook}
<p>Dúvidas? Escreva para raul.ufg@gmail.com (resposta em até 1 dia útil, de segunda a sexta, no horário de Brasília) ou fale com a gente no WhatsApp:
<a href="https://wa.me/{_WHATSAPP_SUPORTE}">+55 62 98104-5600</a></p>
<p>Bons treinos!<br><strong>Raul Romão, treinador de corrida, já fiz diversas maratonas</strong></p>
<hr><p style="font-size:12px;color:#778">Raul Romão Assessoria Esportiva · CREF 12582-G/GO<br>MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO<br>Você recebeu este e-mail porque comprou a Planilha Personalizada; seus dados são usados só para entregar seu produto (LGPD).</p>
</div></div></body></html>"""


# LEAD-1 (Bloco 1, pacote v3): corpo do e-mail da amostra ao lead.
# A REDACAO abaixo e a proposta que vai a aprovacao do Raul junto com
# a previa do bloco — nao e texto publicado enquanto a flag estiver
# desligada (ver LEAD1_ENVIO_ATIVO). Mesma identidade dos e-mails do
# codigo (navy + token de acao + acento de marca).
def _treinos_visiveis_amostra(amostra):
    semana = (amostra or {}).get("semana") or {}
    return [t for t in (semana.get("treinos") or []) if t.get("visivel")]


def _fmt_numero_pt(valor):
    """Número como a tela exibe (JS: String(x) com vírgula decimal):
    inteiro sem casa (9), decimal com vírgula (12,5)."""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).replace(".", ",")


def _blocos_email_amostra(amostra):
    """Item 6 (Pacote de Marketing, prévia 23/12/2026): os blocos de
    conteúdo do e-mail da amostra — FONTE ÚNICA dos corpos texto e
    HTML. Espelha, na mesma ordem e com as mesmas frases, TUDO o que
    a tela do quiz exibe a partir do payload de gerar_amostra
    (montarResultadoQE/linhaTreinoQE em venda.html): perfil e
    descrição, perfil do corredor, avisos, painel científico, origem
    dos ritmos, aviso de dor, o Desafio, o cabeçalho da semana, o
    equilíbrio 80/20, TODAS as sessões (visíveis inteiras; bloqueadas
    como dia + selo, sem conteúdo — trava C1), os cartões da semana,
    o Raio-X do ciclo, o glossário e a nota final.

    Antes do item 6, os dois corpos eram escritos à mão e só
    carregavam as sessões visíveis + o perfil resumido: o e-mail era
    um resumo da amostra, não a amostra. Identidade aqui é de
    conteúdo exibido; o que é só interface da página (chips das
    respostas, blur, botões) não atravessa para o e-mail — diferença
    de meio, declarada na prévia. Decisão da prévia: SEM PDF anexo
    (a tela é HTML; PDF por lead custaria o pico de memória
    conhecido da instância num endpoint público e anexo em e-mail
    frio prejudica a entregabilidade)."""
    a = amostra or {}
    blocos = []

    def par(texto):
        blocos.append({"tipo": "paragrafo", "linhas": [texto]})

    def tit(texto):
        blocos.append({"tipo": "titulo", "linhas": [texto]})

    par("Você aceitou o Desafio Semana 1 no quiz da Planilha "
        "Personalizada e ele chegou: esta é a primeira semana do seu "
        "ciclo, montada das suas respostas — para treinar de verdade, "
        "nos seus dias.")
    par(f"Seu perfil: {a.get('perfil_titulo', '')} — "
        f"{a.get('distancia', '')}")
    if a.get("perfil_descricao"):
        par(str(a["perfil_descricao"]))
    pc = a.get("perfil_corredor") or {}
    if pc.get("perfil_nome"):
        linha_pc = (f"Perfil indicado pelo seu lastro: "
                    f"{pc['perfil_nome']} · Metodologia: "
                    f"{pc.get('metodologia', '')}")
        if pc.get("travas"):
            linha_pc += (". Ajuste para você: "
                         + "; ".join(str(t) for t in pc["travas"]) + ".")
        else:
            linha_pc += "."
        par(linha_pc)
    # Dedup (lote 30/12/2026): o aviso da construcao da primeira
    # maratona entra no payload por DOIS caminhos — a lista de
    # avisos (avisos_do_plano) e o Raio-X (raio_x_ciclo) — e o
    # e-mail imprimia os dois, palavra por palavra (topo + Raio-X).
    # Desenho aprovado: a ocorrencia que fica e a do Raio-X, onde o
    # aviso pertence; a copia da lista de avisos e suprimida aqui
    # (so quando o Raio-X de fato vai exibi-lo — sem Raio-X no
    # payload, o aviso continua no topo, nada some em silencio).
    _rx_dedup = (a.get("semana") or {}).get("raio_x_ciclo") or {}
    _aviso_construcao = str(
        (_rx_dedup.get("construcao_primeira_maratona") or {})
        .get("aviso") or "")
    for aviso in a.get("avisos") or []:
        if _aviso_construcao and str(aviso) == _aviso_construcao:
            continue
        par(str(aviso))
    painel = a.get("painel") or {}
    if painel:
        origem = ("calculado do tempo que você informou"
                  if painel.get("origem") == "informado"
                  else "estimativa pelo nível que você declarou")
        par(f"VO2max estimado (VDOT): "
            f"{_fmt_numero_pt(painel.get('vdot'))} — {origem}")
        par(f"Nível do corredor: {painel.get('nivel_corredor', '')} "
            f"(pelas tabelas de Daniels)")
        if painel.get("aviso_coerencia"):
            par(str(painel["aviso_coerencia"]))
    ritmo_base = a.get("ritmo_base") or {}
    if ritmo_base.get("origem") == "informado":
        par(f"Ritmos calculados do seu tempo de "
            f"{ritmo_base.get('tempo', '')} nos "
            f"{ritmo_base.get('distancia', '')}.")
    if a.get("aviso_dor"):
        par("Você disse que sente dor hoje: esta amostra já usa "
            "progressão conservadora. Se a dor for persistente, "
            "procure um médico ou fisioterapeuta — planilha não "
            "trata dor.")
    par("Desafio Semana 1 lançado: esta é a sua primeira semana de "
        "verdade — cumpra os treinos nos seus dias.")
    par("O desafio é individual e no seu ritmo: sem grupo, sem "
        "check-in e sem acompanhamento — o desafio é entre você e a "
        "sua semana.")
    sem = a.get("semana") or {}
    treinos = sem.get("treinos") or []
    visiveis = [t for t in treinos if t.get("visivel")]
    if sem.get("fase") or sem.get("numero"):
        cab = (f"Semana {sem.get('numero', 1)} — {sem.get('fase', '')}"
               f" · {len(visiveis)} sessões liberadas abaixo")
        if sem.get("volume_visivel_km") is not None:
            cab += (f" ({_fmt_numero_pt(sem['volume_visivel_km'])}"
                    f" km visíveis)")
        tit(cab)
    resumo = sem.get("resumo_8020") or {}
    if resumo:
        dist = (resumo.get("distribuicao_texto")
                or f"{resumo.get('leve_pct')}% leve / "
                   f"{resumo.get('qualidade_pct')}% qualidade")
        linha_8020 = f"Equilíbrio da semana completa: {dist}"
        if resumo.get("qualidade_km") is not None:
            linha_8020 += (f" ({_fmt_numero_pt(resumo['qualidade_km'])}"
                           f" km de qualidade)")
        linha_8020 += "."
        if resumo.get("rotulo"):
            linha_8020 += f" {resumo['rotulo']}"
        par(linha_8020)
    for t in treinos:
        if t.get("visivel"):
            linhas_t = [f"{t.get('dia', '')} — {t.get('treino', '')}"]
            linhas_t += list(
                t.get("blocos")
                or str(t.get("estrutura", "")).split("\n"))
            blocos.append({"tipo": "treino",
                           "linhas": [l for l in linhas_t if l]})
        else:
            blocos.append({"tipo": "bloqueado", "linhas": [
                f"{t.get('dia', '')} — 🔒 NO SEU CICLO COMPLETO"]})
    if resumo:
        if (resumo.get("modulo_forca") or {}).get("texto"):
            tit("Fortalecimento na sua semana")
            par(str(resumo["modulo_forca"]["texto"]))
        tit("Esforço percebido (PSE)")
        par("Leve é falar frases completas (PSE 2–3/10); limiar é só "
            "frases curtas (PSE 6–7/10). Em calor ou cansaço, a "
            "sensação manda mais que o pace do relógio.")
        if (resumo.get("combustivel_longo") or {}).get("texto"):
            tit("Combustível do longo")
            par(str(resumo["combustivel_longo"]["texto"]))
    raio_x = sem.get("raio_x_ciclo") or {}
    if raio_x:
        tit(f"Raio-X do seu ciclo ({raio_x.get('semanas_totais')} "
            f"semanas · volume de "
            f"{_fmt_numero_pt(raio_x.get('volume_inicial_km'))} km "
            f"até pico de "
            f"{_fmt_numero_pt(raio_x.get('volume_pico_km'))} "
            f"km/semana)")
        for f in raio_x.get("fases") or []:
            par(f"Semanas {f.get('semana_inicio')}–"
                f"{f.get('semana_fim')}: {f.get('fase')} (até "
                f"{_fmt_numero_pt(f.get('volume_max_km'))} km/semana)")
        construcao = raio_x.get("construcao_primeira_maratona")
        if construcao:
            if construcao.get("bloqueado"):
                par(f"Longo construível neste desenho: cerca de "
                    f"{raio_x.get('longo_alvo_km')} km — abaixo da "
                    f"faixa de 28–30 km da primeira maratona.")
            # Dedup (lote 30/12/2026): no ramo nao-bloqueado, a
            # frase resumida ("o ciclo sobe por marcos graduais
            # ate X km...") saiu — ela repetia, em miniatura e com
            # o mesmo titulo, o paragrafo do aviso impresso logo
            # abaixo (marcos graduais, piso de 28, vespera/dias
            # aliviados). Fica UMA ocorrencia: o paragrafo completo
            # do aviso, texto canonico do motor. No bloqueado, a
            # frase do longo construivel NAO e redundante (e o dado
            # objetivo; o aviso bloqueado e outro texto) e fica.
            if construcao.get("aviso"):
                par(str(construcao["aviso"]))
        par("É o mapa do ciclo completo: base, construção, "
            "específico e polimento nas suas distâncias e dias — os "
            "treinos das semanas seguintes ficam no ciclo pago.")
    par("Em palavras simples: VDOT estima seu condicionamento pelo "
        "tempo informado; limiar é ritmo forte sustentável; Z3 é "
        "moderado; tetos Daniels são limites de dose por zona para "
        "não exagerar.")
    par("Isto é a semana 1 de verdade, gerada agora pelo motor com "
        "as suas respostas. No ciclo completo, você recebe todas as "
        "semanas até a sua prova — com os ritmos de cada treino, a "
        "progressão e as semanas de descarga.")
    return blocos


def _corpo_email_amostra_lead_texto(nome, amostra):
    primeiro = ((nome or "").strip().split() or ["corredor(a)"])[0]
    linhas = [f"Olá, {primeiro}!", ""]
    for bloco in _blocos_email_amostra(amostra):
        linhas.extend(bloco["linhas"])
        linhas.append("")
    linhas += [
        "O ciclo completo (PDF, calendário e arquivos de relógio) está "
        "aqui:",
        str(amostra.get("checkout_url") or
            "https://raulromao.com.br/venda"),
        "",
        "Dúvidas? Fale com a gente no WhatsApp:",
        f"https://wa.me/{_WHATSAPP_SUPORTE}",
        "",
        "Bons treinos!",
        "Raul Romão, treinador de corrida, já fiz diversas maratonas",
        "",
        # Rodape proprio do lead (o _RODAPE_EMAIL_TEXTO e do comprador:
        # o lead NAO comprou — recebeu porque pediu a amostra).
        "Raul Romão Assessoria Esportiva · CREF 12582-G/GO",
        "MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO",
        "Você recebeu este e-mail porque pediu a amostra no quiz e "
        "autorizou o envio; para excluir seus dados, peça pelo "
        "WhatsApp de suporte (LGPD).",
    ]
    return "\n".join(linhas)


def _corpo_email_amostra_lead_html(nome, amostra):
    primeiro = html.escape(
        ((nome or "").strip().split() or ["corredor(a)"])[0])
    partes = []
    for bloco in _blocos_email_amostra(amostra):
        linhas = [html.escape(str(l)) for l in bloco["linhas"]]
        if bloco["tipo"] == "titulo":
            partes.append(f"<p><strong>{linhas[0]}</strong></p>")
        elif bloco["tipo"] == "treino":
            partes.append(
                f"<p><strong>{linhas[0]}</strong><br>"
                + "<br>".join(linhas[1:]) + "</p>"
                if len(linhas) > 1
                else f"<p><strong>{linhas[0]}</strong></p>")
        elif bloco["tipo"] == "bloqueado":
            partes.append(
                f"<p style=\"color:#777788\"><strong>{linhas[0]}"
                f"</strong></p>")
        else:
            partes.append(f"<p>{linhas[0]}</p>")
    corpo_blocos = "\n".join(partes)
    checkout = html.escape(str(amostra.get("checkout_url") or
                               "https://raulromao.com.br/venda"))
    return f"""<html><body style="margin:0;background:#f7f8fa;font-family:Arial,sans-serif;color:#223">
<div style="display:none">Seu Desafio Semana 1 chegou: a sua primeira semana, igual à que você viu na tela.</div>
<div style="max-width:600px;margin:0 auto;background:#fff;border-radius:16px;overflow:hidden">
<div style="background:#0b2a4a;color:#fff;padding:24px 32px"><strong style="font-size:24px">RAUL ROMÃO</strong><br><span style="color:#00b0f8;font-size:13px">ASSESSORIA ESPORTIVA · CORRIDA · CREF 12582-G/GO</span></div>
<div style="padding:28px 32px">
<p>Olá, {primeiro}!</p>
{corpo_blocos}
<p><a href="{checkout}" style="display:block;text-align:center;background:#0b6fa4;color:#fff;padding:14px;border-radius:999px;text-decoration:none;font-weight:bold">Quero meu ciclo completo</a></p>
<p>Dúvidas? Fale com a gente no WhatsApp:
<a href="https://wa.me/{_WHATSAPP_SUPORTE}">+55 62 98104-5600</a></p>
<p>Bons treinos!<br><strong>Raul Romão, treinador de corrida, já fiz diversas maratonas</strong></p>
<hr><p style="font-size:12px;color:#778">Raul Romão Assessoria Esportiva · CREF 12582-G/GO<br>MEI Raul Romão Costa · CNPJ 38.424.267/0001-89 · Goiânia/GO<br>Você recebeu este e-mail porque pediu a amostra no quiz e autorizou o envio; para excluir seus dados, peça pelo WhatsApp de suporte (LGPD).</p>
</div></div></body></html>"""


def _enviar_amostra_lead(email, nome, amostra):
    """LEAD-1: envio UNICO da amostra ao lead, via o mesmo Gmail SMTP
    dos demais e-mails. Nunca lanca; devolve True so se aceito."""
    email = (email or "").strip()
    if not email or "@" not in email or not amostra:
        return False
    config = _config_email()
    if config is None:
        return False
    remetente, senha = config
    mensagem = EmailMessage()
    mensagem["Subject"] = LEAD1_ASSUNTO
    mensagem["From"] = _from_email(remetente)
    mensagem["To"] = email
    mensagem.set_content(_corpo_email_amostra_lead_texto(nome, amostra))
    mensagem.add_alternative(
        _corpo_email_amostra_lead_html(nome, amostra), subtype="html")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        print(f"ERRO LEAD-1 ao enviar amostra para {email}: "
              f"{type(exc).__name__}")
        return False
    return True


def _lead1_ja_enviada(email):
    """Lote PV-A (V-2): True se ESTE e-mail já recebeu a amostra.

    A promessa gravada no consentimento é 'uma única vez' — a
    dedupe é por e-mail (não por funil_id: quem volta em outra
    sessão tem funil novo e recebia tudo de novo).
    """
    alvo = (email or "").strip().lower()
    if not alvo:
        return False
    try:
        leads_alvo = [l for l in fundacao_store.listar_leads()
                      if (l.get("email") or "").strip().lower() == alvo]
        ids = {l.get("id") for l in leads_alvo}
        funis = {l.get("funil_id") for l in leads_alvo if l.get("funil_id")}
        if not ids and not funis:
            return False
        for ev in fundacao_store.listar_eventos():
            if ev.get("evento") != "lead_amostra_email_enviada":
                continue
            if ev.get("funil_id") in funis:
                return True
            try:
                dados = _json.loads(ev.get("dados_json") or "{}")
            except (ValueError, TypeError):
                dados = {}
            if dados.get("lead_id") in ids:
                return True
    except Exception:
        return False
    return False


def _lead1_registrar_falha(lead, lead_id, motivo):
    """Lote PV-A (V-4): a falha do LEAD-1 vira evento rastreável,
    não só print — o lead continua salvo e uma nova captura pode
    tentar de novo (a dedupe só conta envio ACEITO)."""
    _fundacao_segura(
        "evento lead1 falha", fundacao_store.registrar_evento,
        _funil_id_valido(lead.funil_id), "lead_amostra_email_falhou",
        lead.origem, {"lead_id": lead_id, "motivo": motivo}, {})


def _lead1_talvez_enviar_amostra(lead, lead_id):
    """Gancho do LEAD-1 no /leads. Com a flag desligada (padrao), nao
    faz nada. Ligada: gera a amostra das respostas do quiz e envia uma
    unica vez ao e-mail do lead, registrando o evento. Qualquer falha
    e silenciosa para o visitante (a captura do lead ja aconteceu)."""
    # Item 5 (23/12/2026): o e-mail da amostra do LEAD-1 é PT e o
    # desenho EN promete contato humano ("I'll get in touch"), não
    # envio — lead EN nunca entra neste gancho (sem a guarda, ele
    # tentava gerar a amostra PT das respostas EN e registrava
    # lead_amostra_email_falhou para cada lead EN de e-mail).
    if (lead.origem or "") in _ORIGENS_EN:
        return
    if not LEAD1_ENVIO_ATIVO:
        return
    email = (lead.email or "").strip()
    if not email or lead_id is None:
        return
    if _lead1_ja_enviada(email):
        return
    try:
        campos = {k: v for k, v in (lead.respostas or {}).items()
                  if k in RespostasQuizCurto.model_fields}
        campos["funil_id"] = _funil_id_valido(lead.funil_id)
        campos["utms"] = _utms_limpos(lead.utms)
        respostas = RespostasQuizCurto(**campos)
        amostra = gerar_amostra(respostas, None)
    except Exception as exc:
        print(f"LEAD-1: amostra nao gerada ({type(exc).__name__})")
        _lead1_registrar_falha(lead, lead_id, "geracao")
        return
    if _enviar_amostra_lead(email, lead.nome, amostra):
        _fundacao_segura(
            "evento lead1", fundacao_store.registrar_evento,
            _funil_id_valido(lead.funil_id), "lead_amostra_email_enviada",
            lead.origem, {"lead_id": lead_id}, {})
    else:
        _lead1_registrar_falha(lead, lead_id, "envio")


def _link_ebook_assinado(idioma="pt"):
    """Link assinado (30 dias) do bônus, ou "" com alerta.

    Diagnóstico 16/12: o modelo renderizado sem EBOOK_URL no
    ambiente caía no fallback — comportamento correto para falha,
    mas o caminho principal nunca verificava a URL de verdade nem
    assinava o link (entrega_email.py existia só nos testes).
    Agora: verifica EBOOK_URL (https + alcance) e só então emite
    link assinado do próprio domínio; fallback visível + alerta
    apenas em falha real verificada.
    """
    from entrega_email import token_ebook, verificar_ebook_url
    if idioma == "en":
        # Manual EN servido do próprio domínio (opção B, 17/12).
        # Paridade (autorizada por Raul em 17/12): basta o PDF
        # paridade existir no repo para emitir o link assinado;
        # sem ele, vale o fonte enxuto atual (rollback simples).
        base = os.path.dirname(os.path.abspath(__file__))
        fonte = os.path.join(base, "runners-guide-en-parity.pdf")
        if not os.path.isfile(fonte) and not os.path.isfile(
                fonte + ".b64"):
            fonte = os.path.join(base, "runners-guide-en.md")
        ok, motivo = (os.path.isfile(fonte)
                      or os.path.isfile(fonte + ".b64"),
                      "manual EN ausente no repo")
    else:
        ok, motivo = verificar_ebook_url()
    if not ok:
        print(f"ALERTA BONUS_EBOOK indisponivel ({motivo}); "
              "e-mail sai com fallback visivel, nunca em silencio.")
        return ""
    token = token_ebook(dias=30)
    if not token:
        print("ALERTA BONUS_EBOOK sem segredo para assinar o link; "
              "e-mail sai com fallback visivel.")
        return ""
    link = f"https://raulromao.com.br/bonus/ebook?t={token}"
    return link + "&lang=en" if idioma == "en" else link


_MANUAL_EN_CACHE = {"chave": None, "pdf": None}


def _manual_en_pdf():
    """PDF do manual EN gerado do fonte do repo, com cache por
    mtime/tamanho. Servido do próprio domínio atrás do token
    assinado (opção B, 17/12) — sem hospedagem externa."""
    # Paridade: se o PDF integral (tradução do Guia do Corredor)
    # estiver no repo, ele é o manual servido; apagar o arquivo
    # faz rollback automático para o manual enxuto. O binário
    # viaja como .b64 (padrão do repo para anexos grandes).
    pronto = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "runners-guide-en-parity.pdf")
    if os.path.isfile(pronto):
        with open(pronto, "rb") as fh:
            return fh.read()
    if os.path.isfile(pronto + ".b64"):
        import base64
        with open(pronto + ".b64", "r", encoding="ascii") as fh:
            return base64.b64decode(fh.read())
    fonte = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "runners-guide-en.md")
    st = os.stat(fonte)
    chave = (st.st_mtime_ns, st.st_size)
    if _MANUAL_EN_CACHE["chave"] != chave:
        from gerar_manual_en import gerar_manual_en_bytes
        _MANUAL_EN_CACHE["pdf"] = gerar_manual_en_bytes(fonte)
        _MANUAL_EN_CACHE["chave"] = chave
    return _MANUAL_EN_CACHE["pdf"]


@app.get("/bonus/ebook")
def bonus_ebook(t: str = "", lang: str = "pt"):
    """Entrega o bônus do link assinado.

    PT: redireciona para o arquivo real (EBOOK_URL, que nunca vai
    no e-mail nem em log). EN: serve o manual gerado do próprio
    domínio, sem URL externa. Token vencido/adulterado recebe
    410 com orientação de suporte, no idioma do link.
    """
    from entrega_email import token_ebook_origem, token_ebook_valido
    # I-5: registra qual chave conferiu (própria × legada) sem mudar
    # a aceitação — o contador é o instrumento da dívida D-B4-1.
    _origem_ebook = token_ebook_origem(t)
    if _origem_ebook:
        _registrar_uso_ponte_seguro("ebook", _origem_ebook)
    if lang == "en":
        if not token_ebook_valido(t):
            raise HTTPException(
                status_code=410,
                detail=("This bonus link has expired or is not "
                        "valid. Message us on WhatsApp support and "
                        "we will resend The Runner's Guide to you."))
        try:
            pdf = _manual_en_pdf()
        except Exception:
            raise HTTPException(
                status_code=410,
                detail=("This bonus link has expired or is not "
                        "valid. Message us on WhatsApp support and "
                        "we will resend The Runner's Guide to you."))
        return Response(
            content=pdf, media_type="application/pdf",
            headers={"Content-Disposition":
                     'attachment; '
                     'filename="The_Runners_Guide_RaulRomao.pdf"'})
    destino = os.environ.get("EBOOK_URL", "").strip()
    if not destino.startswith("https://") or not token_ebook_valido(t):
        raise HTTPException(
            status_code=410,
            detail=("Este link do bônus expirou ou não é válido. "
                    "Chame no WhatsApp de suporte que reenviamos o "
                    "Guia do Corredor para você."))
    return _RedirectResponse(destino, status_code=302)


def enviar_codigo_por_email(email, nome, codigo, idioma="pt"):
    """Envia o código de acesso ao comprador por Gmail SMTP.

    Devolve True se o e-mail foi aceito pelo servidor, False em qualquer
    outro caso (sem configuração, e-mail inválido ou falha de envio).
    NUNCA lança exceção e NUNCA registra o código em log: o código é
    segredo do comprador.
    """
    email = (email or "").strip()
    codigo = (codigo or "").strip()
    if not email or "@" not in email or not codigo:
        return False
    config = _config_email()
    if config is None:
        return False
    remetente, senha = config
    ebook_url = _link_ebook_assinado(idioma)
    mensagem = EmailMessage()
    if idioma == "en":
        from i18n_en import build_code_email_en
        email_en = build_code_email_en(
            nome, codigo, bonus_url=ebook_url or None)
        mensagem["Subject"] = email_en["subject"]
        mensagem["From"] = f"{email_en['from_name']} <{remetente}>"
        mensagem["To"] = email
        mensagem.set_content(email_en["text"])
        mensagem.add_alternative(email_en["html"], subtype="html")
    else:
        mensagem["Subject"] = _assunto_codigo(nome)
        mensagem["From"] = _from_email(remetente)
        mensagem["To"] = email
        mensagem.set_content(_corpo_email_texto(nome, codigo, ebook_url))
        mensagem.add_alternative(
            _corpo_email_html(nome, codigo, ebook_url), subtype="html")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        # Sem o código no log: a exceção do smtplib não carrega o corpo,
        # mas o nome da exceção basta para diagnosticar.
        print(f"ERRO ao enviar código por e-mail para {email}: {type(exc).__name__}")
        return False
    return True


def _alertar_venda_pendente(transacao, tentativas):
    """Alerta de venda paga sem entrega (C2), sem serviço pago.

    Log em destaque (ALERTA VENDA_PENDENTE), pendência no topo do
    painel com reenvio manual e, se ALERTA_EMAIL_DESTINO estiver
    configurado, e-mail de alerta (sem código) na 1ª e na 5ª falha.
    """
    print(f"ALERTA VENDA_PENDENTE transacao={transacao} "
          f"tentativas={tentativas} — comprador pagou e o e-mail do "
          "código ainda não saiu; reenvio automático agendado e "
          "pendência destacada no painel.")
    destino = os.environ.get("ALERTA_EMAIL_DESTINO", "").strip()
    config = _config_email()
    if not destino or config is None or tentativas not in (1, 5):
        return
    remetente, senha = config
    mensagem = EmailMessage()
    mensagem["Subject"] = "ALERTA: venda pendente de entrega — Planilha"
    mensagem["From"] = remetente
    mensagem["To"] = destino
    mensagem.set_content(
        "Uma compra foi aprovada, o código foi reservado, mas o "
        "e-mail de entrega falhou.\n\n"
        f"Transação: {transacao}\nTentativas: {tentativas}\n\n"
        "O reenvio automático continua tentando com espera crescente. "
        "Confira a pendência no topo do painel do Raul e, se precisar, "
        "force o reenvio por lá. (Este alerta não contém o código.)")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as smtp:
            smtp.starttls()
            smtp.login(remetente, senha)
            smtp.send_message(mensagem)
    except Exception as exc:
        print(f"ERRO alerta venda pendente: {type(exc).__name__}")


def _entregar_codigo(email, nome, codigo, transacao, forcar=False):
    """Envia o código com claim atômico; nunca lança exceção (C2).

    Um só processo envia por vez (claim no banco); falha volta para
    pendente com backoff, gera alerta e o worker tenta de novo.
    Devolve True se enviado (agora ou antes).
    """
    transacao = (transacao or "").strip()
    try:
        venda = reivindicar_envio_email(transacao, forcar=forcar)
    except Exception:
        venda = None
    if venda is None:
        try:
            atual = buscar_venda_por_transacao(transacao)
        except Exception:
            atual = None
        return bool(atual and atual.get("email_enviado") == 1)
    # Dados da venda são a fonte da verdade (não os do chamador).
    email = (venda.get("email") or email or "").strip()
    nome = venda.get("nome") or nome or ""
    codigo = venda.get("codigo") or codigo or ""
    enviado = False
    if email and "@" in email and codigo:
        try:
            enviado = enviar_codigo_por_email(
                email, nome, codigo,
                idioma=(venda.get("idioma") or "pt"))
        except Exception:
            enviado = False
    try:
        if enviado:
            marcar_email_enviado(transacao)
        else:
            marcar_email_pendente(transacao)
            _alertar_venda_pendente(
                transacao, int(venda.get("email_tentativas") or 1))
    except Exception:
        pass
    return enviado


def _worker_reenvio_email(parar):
    """Reenvio automático + retenção, em thread própria (C2/A15).

    A cada minuto busca vendas pendentes vencidas e tenta entregar
    (claim atômico impede envio duplicado com o webhook/painel).
    Na largada já varre pendências de antes do restart. A retenção
    LGPD roda 1x por dia. Falha aqui nunca derruba a API.
    """
    ultimo_expurgou = 0.0
    while not parar.is_set():
        try:
            for venda in listar_envios_pendentes(somente_devidos=True):
                if parar.is_set():
                    break
                _entregar_codigo(
                    venda.get("email") or "", venda.get("nome") or "",
                    venda.get("codigo") or "",
                    venda.get("transacao") or "")
        except Exception as exc:
            print(f"AVISO worker reenvio: {type(exc).__name__}")
        if time.monotonic() - ultimo_expurgou > 86400:
            ultimo_expurgou = time.monotonic()
            _fundacao_segura("retencao", fundacao_store.expurgar_retencao)
            # B-5 (30/12/2026): a retenção dos erros do sistema
            # (30 dias) roda no mesmo passo diário.
            _fundacao_segura("retencao_erros",
                             fundacao_store.expurgar_erros_sistema)
            # Triagem C1 (30/12/2026): o expurgo em duas camadas da
            # triagem roda no mesmo passo diário — texto livre ao
            # fim do ciclo + 45 dias, registro estruturado aos
            # 5 anos, com trilha. Falha nunca derruba o worker.
            _fundacao_segura("retencao_triagem",
                             triagem_saude.expurgar_triagens)
        parar.wait(60)


def _eh_compra_aprovada_hotmart(payload):
    """Detecta compra aprovada aceitando variações do payload Hotmart.

    M4 — o `event` manda: só PURCHASE_APPROVED aprova. Um `status`
    approved só vale quando o `event` está ausente/vazio (um evento
    de reembolso/cancelamento que carregue status approved não pode
    reservar um código).
    """
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    evento = payload.get("event") or data.get("event") or ""
    if str(evento).strip():
        return str(evento).strip().upper() == "PURCHASE_APPROVED"
    status = purchase.get("status") or data.get("status") or payload.get("status") or ""
    return str(status).lower() == "approved"


def _produto_confere(produto):
    """Produto da compra precisa ser a Planilha (fail-closed).

    Com PRODUTO_ESPERADO configurado (nome exato, ou lista separada
    por vírgula), só esses nomes passam. Sem a variável, NÃO aceita
    qualquer produto: só passa nome que contenha "planilha" e
    ("corrida" ou "evolution") — produto vazio ou estranho é
    ignorado com alerta, em vez de drenar código.
    """
    nome = (produto or "").strip().lower()
    esperado = os.environ.get("PRODUTO_ESPERADO", "").strip()
    if esperado:
        aceitos = {x.strip().lower() for x in esperado.split(",") if x.strip()}
        return nome in aceitos
    if "planilha" in nome and ("corrida" in nome or "evolution" in nome):
        return True
    # Produto EN só entra com a edição ligada: sem EN_ENABLED, compra
    # EN não drena código nem recebe e-mail apontando para rota 404.
    return _en_ativo() and "personalized running plan" in nome


_EVENTOS_REVOGACAO_HOTMART = {
    "PURCHASE_REFUNDED", "PURCHASE_CHARGEBACK", "PURCHASE_PROTEST",
    "PURCHASE_CANCELED", "SUBSCRIPTION_CANCELLATION",
}
_EVENTOS_REVOGACAO_ASAAS = {
    "PAYMENT_REFUNDED", "PAYMENT_CHARGEBACK_REQUESTED",
    "PAYMENT_CHARGEBACK_DISPUTE", "PAYMENT_DELETED",
}


def _revogar_se_reembolso(provedor, evento, status, transacao):
    """A3: reembolso/chargeback/cancelamento revoga código e exportação."""
    evento_norm = str(evento or "").strip().upper()
    status_norm = str(status or "").strip().lower()
    revoga = (
        (provedor == "hotmart" and evento_norm in _EVENTOS_REVOGACAO_HOTMART)
        or (provedor == "asaas" and evento_norm in _EVENTOS_REVOGACAO_ASAAS)
        or status_norm in ("refunded", "chargeback", "charged_back")
    )
    if revoga and str(transacao or "").strip():
        try:
            if revogar_transacao(str(transacao)):
                print(f"ALERTA revogacao: {provedor} {evento_norm} "
                      f"transacao={transacao} — código e exportações "
                      "revogados.")
        except Exception as exc:
            print(f"ERRO revogacao {provedor}: {type(exc).__name__}")
    return revoga


def _extrair_comprador_hotmart(payload):
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    buyer = data.get("buyer") if isinstance(data.get("buyer"), dict) else {}
    if not buyer and isinstance(payload.get("buyer"), dict):
        buyer = payload["buyer"]
    email = buyer.get("email") or ""
    nome = buyer.get("name") or buyer.get("first_name") or ""
    return email, nome



def _registrar_desfecho_seguro(provedor, transacao, evento, status="",
                               email="", nome="", produto="", dados=None,
                               valor=None, moeda="",
                               comissao_afiliado=None, afiliado=""):
    """Fase 0: desfecho do webhook (compra/reembolso/cancelamento).

    Nunca bloqueia o webhook: falha de salvamento vira aviso no log.
    Só metadados mínimos entram em `dados` — nunca o payload inteiro,
    nunca código de acesso. Bloco 4 (A-OP1): valor/moeda/comissão/
    afiliado vão em colunas próprias, extraídos por
    _financeiro_hotmart/_financeiro_asaas; campo que o provedor não
    entrega fica None/vazio — nunca número inventado.
    """
    _fundacao_segura(
        "desfecho", fundacao_store.registrar_desfecho,
        provedor, str(transacao or ""), str(evento or ""), str(status or ""),
        email or "", nome or "", produto or "", dados or {},
        valor=valor, moeda=moeda or "",
        comissao_afiliado=comissao_afiliado, afiliado=afiliado or "",
    )


def _numero(valor):
    """Float de um campo de webhook (aceita número ou texto), ou None."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    try:
        return float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _financeiro_hotmart(payload):
    """(valor, moeda, comissao_afiliado, afiliado) do payload Hotmart.

    Formato documentado do webhook 2.0: purchase.price.value /
    price.currency_value; data.commissions[] com source
    (PRODUCER/AFFILIATE/COPRODUCER) — a comissão do afiliado é a
    soma das entradas AFFILIATE; data.affiliates[] traz nome/e-mail
    do afiliado. Campo ausente devolve None/"" (nunca inventa).
    """
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    price = purchase.get("price") if isinstance(purchase.get("price"), dict) else {}
    valor = _numero(price.get("value"))
    moeda = str(price.get("currency_value")
                or price.get("currency_code") or "").strip().upper()
    comissao = None
    comissoes = data.get("commissions")
    if isinstance(comissoes, list):
        soma = 0.0
        achou = False
        for item in comissoes:
            if not isinstance(item, dict):
                continue
            if str(item.get("source") or "").strip().upper() != "AFFILIATE":
                continue
            v = _numero(item.get("value"))
            if v is not None:
                soma += v
                achou = True
        if achou:
            comissao = soma
    afiliado = ""
    afiliados = data.get("affiliates")
    if isinstance(afiliados, list) and afiliados \
            and isinstance(afiliados[0], dict):
        afiliado = str(afiliados[0].get("name")
                       or afiliados[0].get("email") or "").strip()
    return valor, moeda, comissao, afiliado


def _financeiro_asaas(payload):
    """(valor, moeda, comissao, afiliado) do payload Asaas.

    O Asaas entrega payment.value (BRL); comissão de afiliado e
    afiliado não existem neste provedor aqui — ficam None/"".
    """
    payment = payload.get("payment") if isinstance(payload.get("payment"), dict) else {}
    valor = _numero(payment.get("value"))
    return valor, ("BRL" if valor is not None else ""), None, ""


def _idioma_da_compra(payload, produto):
    """Idioma da compra (fail-safe PT): sinal explícito ou produto EN."""
    from i18n_en import detect_language
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    buyer = data.get("buyer") if isinstance(data.get("buyer"), dict) else {}
    for fonte in (payload, data, purchase, buyer):
        for chave in ("idioma", "language", "lang", "locale"):
            if fonte.get(chave):
                return detect_language(
                    {"language": fonte.get(chave), "product": produto})
    return detect_language({"product": produto})


def _processar_webhook_hotmart(payload):
    """Parte síncrona (banco) do webhook — roda em threadpool (A1).

    Devolve (resposta, entrega) onde entrega é a tupla para o envio
    em background, ou None. Levanta HTTPException 503 sem código.
    """
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    email, nome = _extrair_comprador_hotmart(payload)
    transacao = purchase.get("transaction") or data.get("transaction") or payload.get("transaction") or ""
    product = data.get("product") if isinstance(data.get("product"), dict) else {}
    produto = product.get("name") or purchase.get("product_name") or ""
    evento_hotmart = str(payload.get("event") or data.get("event") or "").strip()
    _fin = _financeiro_hotmart(payload)
    _registrar_desfecho_seguro(
        "hotmart", transacao,
        evento_hotmart or ("PURCHASE_APPROVED" if _eh_compra_aprovada_hotmart(payload) else "EVENTO_SEM_NOME"),
        purchase.get("status") or data.get("status") or "",
        email, nome, produto,
        {"utms": _utms_limpos(purchase.get("tracking") if isinstance(purchase.get("tracking"), dict) else {})},
        valor=_fin[0], moeda=_fin[1], comissao_afiliado=_fin[2],
        afiliado=_fin[3],
    )
    if _revogar_se_reembolso(
            "hotmart", evento_hotmart,
            purchase.get("status") or data.get("status") or "", transacao):
        return {"status": "ignored"}, None
    if not _eh_compra_aprovada_hotmart(payload):
        return {"status": "ignored"}, None
    if not str(transacao).strip():
        print("ALERTA webhook Hotmart: compra aprovada sem ID de transação — ignorada.")
        return {"status": "ignored"}, None
    if not _produto_confere(produto):
        print(f"ALERTA webhook Hotmart: produto inesperado {produto!r} — ignorado.")
        return {"status": "ignored"}, None
    codigo = reservar_codigo(
        email, nome, produto, str(transacao),
        idioma=_idioma_da_compra(payload, produto))
    if codigo is None:
        venda = buscar_venda_por_transacao(str(transacao))
        if venda and venda.get("revogado"):
            return {"status": "ignored"}, None
        print("ALERTA webhook Hotmart: compra aprovada sem código disponível.")
        raise HTTPException(
            status_code=503,
            detail="Sem códigos disponíveis no momento. Tente novamente mais tarde.",
        )
    return {"status": "ok"}, (email, nome, codigo, str(transacao))


# B9: registro anti-replay do webhook (hash do payload + janela).
# A idempotencia por transacao ja impedia duplicar codigo/e-mail;
# isto barra replay identico repetido e deixa trilha auditavel.
_REPLAY_WEBHOOK = {}
_TRAVA_REPLAY = threading.Lock()
_JANELA_REPLAY_S = 24 * 3600


def _replay_visto(chave):
    import time as _time
    agora = _time.time()
    with _TRAVA_REPLAY:
        for k in [k for k, t in _REPLAY_WEBHOOK.items()
                  if agora - t > _JANELA_REPLAY_S]:
            del _REPLAY_WEBHOOK[k]
        if chave in _REPLAY_WEBHOOK:
            return True
        _REPLAY_WEBHOOK[chave] = agora
        return False


@app.post("/webhook/hotmart")
async def webhook_hotmart(request: Request, background: BackgroundTasks,
                          hottok: str = ""):
    # B9: token preferencialmente via header (x-hottok); query
    # continua aceita para nao quebrar a URL ja configurada na
    # Hotmart. Migracao: configurar header no painel e depois
    # remover o token da URL (query vaza em log/historico).
    recebido = request.headers.get("x-hottok") or hottok
    if not _token_confere(recebido, os.environ.get("HOTMART_HOTTOK", "")):
        raise HTTPException(status_code=401, detail="Token inválido.")
    payload = await _payload_json(request)
    _hash_payload = hashlib.sha256(
        _json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if _replay_visto("hotmart:" + _hash_payload):
        # B9: replay identico detectado e registrado. NAO
        # curto-circuita: a idempotencia no banco decide (reentrega
        # legitima = ok sem duplicar; apos reembolso = ignored).
        print("ALERTA webhook Hotmart: payload repetido (replay/reentrega).")
    # Banco em threadpool e e-mail em background: SMTP lento nunca
    # congela venda/quiz/geração (A1); a resposta 200 sai rápido.
    resposta, entrega = await run_in_threadpool(
        _processar_webhook_hotmart, payload)
    if entrega:
        background.add_task(_entregar_codigo, *entrega)
    return resposta


def _processar_webhook_asaas(payload):
    """Parte síncrona (banco) do webhook Asaas — threadpool (A1)."""
    evento = payload.get("event") or ""
    payment = payload.get("payment") if isinstance(payload.get("payment"), dict) else {}
    transacao = payment.get("id") or payload.get("id") or ""
    email = payment.get("email") or payload.get("email") or ""
    referencia = payment.get("externalReference") or ""
    if not email and "@" in str(referencia):
        email = str(referencia)
    nome = payment.get("customer") or ""
    produto = payment.get("description") or ""
    _fin = _financeiro_asaas(payload)
    _registrar_desfecho_seguro(
        "asaas", transacao, evento or "EVENTO_SEM_NOME",
        payment.get("status") or "", email, nome, produto, {},
        valor=_fin[0], moeda=_fin[1], comissao_afiliado=_fin[2],
        afiliado=_fin[3],
    )
    if _revogar_se_reembolso(
            "asaas", evento, payment.get("status") or "", transacao):
        return {"status": "ignored"}, None
    if evento not in ("PAYMENT_RECEIVED", "PAYMENT_CONFIRMED"):
        return {"status": "ignored"}, None
    if not str(transacao).strip():
        print("ALERTA webhook Asaas: pagamento confirmado sem ID — ignorado.")
        return {"status": "ignored"}, None
    if not _produto_confere(produto):
        print(f"ALERTA webhook Asaas: produto inesperado {produto!r} — ignorado.")
        return {"status": "ignored"}, None
    codigo = reservar_codigo(email, nome, produto, str(transacao))
    if codigo is None:
        venda = buscar_venda_por_transacao(str(transacao))
        if venda and venda.get("revogado"):
            return {"status": "ignored"}, None
        print("ALERTA webhook Asaas: pagamento confirmado sem código disponível.")
        raise HTTPException(
            status_code=503,
            detail="Sem códigos disponíveis no momento. Tente novamente mais tarde.",
        )
    return {"status": "ok"}, (email, nome, codigo, str(transacao))


@app.post("/webhook/asaas")
async def webhook_asaas(request: Request, background: BackgroundTasks,
                        token: str = ""):
    # O Asaas envia o token na query ou no header asaas-access-token.
    recebido = token or request.headers.get("asaas-access-token") or ""
    if not _token_confere(recebido, os.environ.get("ASAAS_WEBHOOK_TOKEN", "")):
        raise HTTPException(status_code=401, detail="Token inválido.")
    payload = await _payload_json(request)
    resposta, entrega = await run_in_threadpool(
        _processar_webhook_asaas, payload)
    if entrega:
        background.add_task(_entregar_codigo, *entrega)
    return resposta


def _pace_para_fracao_vdot(vdot, fracao):
    """Pace (s/km) correspondente a uma fração do VDOT.

    Inverte a equação de custo de oxigênio de Daniels & Gilbert
    (VO2 = -4,60 + 0,182258*v + 0,000104*v², v em m/min): dado o
    VO2-alvo = fracao * VDOT, resolve a velocidade por Bhaskara.
    É a âncora dos ritmos de treino de Daniels (E/M/T/I/R).
    """
    alvo = fracao * vdot
    a, b, c = 0.000104, 0.182258, -4.60 - alvo
    v = (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a)  # m/min
    return 60000 / v  # s/km


# Frações do VDOT de cada zona (Daniels): Z1 regenerativo, Z2 fácil
# (E), Z3 moderado/marathon (M), Z4 limiar (T), Z5 VO2 (I),
# Z6 velocidade/repetição (R). Faixa (fração rápida, fração lenta).
_FRACOES_ZONAS_VDOT = {
    "Z1": (0.65, 0.59),
    "Z2": (0.74, 0.65),
    "Z3": (0.82, 0.76),
    "Z4": (0.88, 0.84),
    "Z5": (0.99, 0.94),
    "Z6": (1.07, 1.02),
}


def _velocidade_kmh(pace_seg_km):
    """Pace (s/km) -> velocidade de esteira (km/h), 1 casa, vírgula."""
    return f"{3600 / pace_seg_km:.1f}".replace(".", ",")


def _faixa_pace_kmh(pace_rapido_seg, pace_lento_seg):
    """Faixa limpa: "05:20 a 05:40/km · 10,6–11,3 km/h".

    O km/h inverte a ordem (pace menor = velocidade maior) e entra
    uma vez por faixa, sem repetir explicação: serve para a esteira
    na amostra e no PDF pago, onde a faixa já aparecia.
    """
    return (
        f"{formatar_pace(pace_rapido_seg)} a {formatar_pace(pace_lento_seg)}/km"
        f" · {_velocidade_kmh(pace_lento_seg)}–{_velocidade_kmh(pace_rapido_seg)} km/h"
    )


def _calcular_zonas_pace(tempo_atual, dist_nome, tempo_alvo=None):
    """Zonas de ritmo (Z1–Z6 e ritmo-alvo) ancoradas no VDOT atual.

    Teste do motor 11/12: o fator fixo sobre o pace atual distorcia
    as pontas — no iniciante de 5 km o tiro (Z5/Z6) nunca chegava
    perto do ritmo de prova; no maratonista avançado o Z6 saía a
    3:22/km, ritmo de 5 km em ~17 min. Agora cada zona é uma fração
    do VDOT calculado da performance ATUAL (Daniels & Gilbert, a
    mesma fórmula do painel da amostra): o tiro do iniciante fica
    coerente com a forma dele e o do avançado volta a ser ritmo de
    repetição de maratonista, não de fundista. O tempo-alvo só
    define a faixa "Alvo". Z2 (fácil) continua, por construção,
    bem mais lenta que o pace atual e que o pace de prova.
    """
    min_atual = converter_para_minutos(tempo_atual)
    dist_km = distancias[dist_nome]
    pace_atual_sec = (min_atual / dist_km) * 60
    if tempo_alvo:
        pace_alvo_sec = (converter_para_minutos(tempo_alvo) / dist_km) * 60
    else:
        pace_alvo_sec = pace_atual_sec * 0.95
    vdot = _calcular_vdot(dist_km, min_atual)
    zonas = {}
    for nome, (f_rapida, f_lenta) in _FRACOES_ZONAS_VDOT.items():
        zonas[nome] = _faixa_pace_kmh(
            _pace_para_fracao_vdot(vdot, f_rapida),
            _pace_para_fracao_vdot(vdot, f_lenta))
    # Faixa estreita (auditoria 12/12: ±10 s/km = janela de 14 min
    # na maratona). ±3 s/km = ~4 min na maratona, ~30 s nos 5 km.
    zonas["Alvo"] = _faixa_pace_kmh(pace_alvo_sec - 3, pace_alvo_sec + 3)
    return zonas


def _dia_semana_da_prova(ficha):
    """Nome do dia da semana da data da prova, ou None sem data."""
    data_str = getattr(ficha, "data_prova", None)
    if not data_str:
        return None
    try:
        data = datetime.strptime(data_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
    return [d for d, i in dias_semana_ordem.items() if i == data.weekday()][0]


def _rodagem_leve_texto(p_Z2, rng=None, longo=False, sem_strides=False, sem_progressivo=False):
    """Texto da rodagem leve, com formato variado por plano.

    As variantes são fisiologicamente equivalentes (tudo em Z2;
    educativos curtos não mudam a carga) e servem para dois planos
    da mesma ficha não saírem gêmeos nem nos dias leves.
    """
    if rng is None:
        return f"Endurance: Rodagem Leve ({p_Z2})" if longo else f"Rodagem Leve ({p_Z2})"
    prefixo = "Endurance: " if longo else ""
    variantes = [
        f"Rodagem Leve contínua ({p_Z2})",
        f"Rodagem Leve ({p_Z2}) + 4x 80m strides leves no final, voltando trotando/caminhando entre eles",
        f"Rodagem Leve progressiva dentro da zona ({p_Z2}), terminando no teto da Z2",
        f"Rodagem Leve ({p_Z2}) em terreno variado, sem forçar as subidas",
    ]
    if sem_strides:
        variantes = [v for v in variantes if "strides" not in v]
    if sem_progressivo:
        variantes = [v for v in variantes if "progressiva" not in v]
    # Bloco 5 (monotonia, O3): sorteio sem reposição por SEMANA
    # ENTREGUE e contexto (leve comum × longo). A memória por
    # chamada falhou onde a semana é remontada pelas travas V2/V3:
    # a chamada entregue cai sempre na mesma paridade e a
    # alternância não aparece no plano (armadilha medida no estudo
    # de 20/12). Aqui a referência é a variante registrada para a
    # semana ANTERIOR (a última montagem de cada semana é a
    # entregue; remontagens da mesma semana sobrescrevem o próprio
    # registro, nunca o da anterior). Texto apenas; dose e carga
    # não mudam.
    _attr_var = "_var_longo_semana" if longo else "_var_leve_semana"
    _por_semana = getattr(rng, _attr_var, None)
    if _por_semana is None:
        _por_semana = {}
        try:
            setattr(rng, _attr_var, _por_semana)
        except Exception:
            _por_semana = {}
    _sem_atual = getattr(rng, "_semana_atual", None)
    _anterior = None
    if _sem_atual is not None and _por_semana:
        _sem_anteriores = [s for s in _por_semana if s < _sem_atual]
        if _sem_anteriores:
            _anterior = _por_semana[max(_sem_anteriores)]
    if _anterior is None:
        _anterior = getattr(
            rng, "_ultima_variante_longo" if longo
            else "_ultima_variante_leve", None)
    _opcoes = [v for v in variantes if v != _anterior] \
        if _anterior and len(variantes) > 1 else variantes
    _escolhida = rng.choice(_opcoes or variantes)
    if _sem_atual is not None:
        _por_semana[_sem_atual] = _escolhida
    try:
        setattr(rng, "_ultima_variante_longo" if longo
                else "_ultima_variante_leve", _escolhida)
    except Exception:
        pass
    return prefixo + _escolhida


def montar_tabela_semana(info_sem, ficha, zonas, rng=None,
                         tetos_tempo=None):
    tabela, volume_total, _resumo = montar_tabela_semana_detalhada(info_sem, ficha, zonas, rng=rng, tetos_tempo=tetos_tempo)
    return tabela, volume_total


def montar_tabela_semana_detalhada(info_sem, ficha, zonas, rng=None,
                                   tetos_tempo=None):
    """Monta a tabela de treinos de UMA semana do ciclo.

    Extraído do laço de gerar_planilha_pdf: recebe a semana planejada
    (item de planejar_semanas), os dados do atleta (objeto com os
    atributos distancia, experiencia, dias_treino e dia_longo — uma
    FichaAluno ou o namespace da amostra) e as zonas de ritmo de
    _calcular_zonas_pace. Devolve (tabela, volume_total): a tabela é a
    lista de {"Dia", "Treino", "Estrutura"} usada no PDF e na amostra.
    O volume_total é o volume de TREINO da semana; na semana da
    prova, a distância da prova aparece na tabela mas não entra
    nessa soma (é prova, não treino). O terceiro retorno é o resumo
    80/20: km leves, km de qualidade (parte principal dos estímulos
    + bloco em pace de prova do longo) e os percentuais.
    """
    sem = info_sem["semana"]
    # Bloco 5 (O3): publica a semana corrente no rng para a
    # memória de variantes por semana entregue.
    if rng is not None:
        try:
            rng._semana_atual = sem
        except Exception:
            pass
    fase = info_sem["fase"]
    v_sem = info_sem["volume"]
    semanas_faltando = info_sem["semanas_faltando"]
    descarga = info_sem.get("descarga", False)
    semana_prova = info_sem.get("semana_prova", semanas_faltando == 0)
    p_Z1, p_Z2, p_Alvo = zonas["Z1"], zonas["Z2"], zonas["Alvo"]

    dias_ordenados = sorted(ficha.dias_treino, key=lambda x: dias_semana_ordem.get(x, 0))

    # Qualidade nunca em dias consecutivos nem colada no longo;
    # 2 estímulos só com 5+ dias/semana (regra 80/20 do Raul).
    dia_f, dia_q2 = escolher_dias_qualidade(dias_ordenados, ficha.dia_longo)
    dia_pre = encontrar_dia_pre_longo(dias_ordenados, ficha.dia_longo)
    if dia_pre in (dia_f, dia_q2):
        dia_pre = None  # qualidade manda; pré-longo só rotula dia leve

    perfil_info = calcular_perfil_corredor(ficha)
    dor_info = dor_diferenciada_cerebro(ficha)
    dor = bool(getattr(ficha, "dor_atual", False)) or getattr(ficha, "lesao_12m", None) == "com_dor" \
        or dor_info["bloqueia_qualidade"]
    # Bloco em pace de prova do longo é EXPOSIÇÃO de qualidade
    # (auditoria 12/12: contava no % mas não no contador; semana de
    # 4 dias tinha 2 exposições contra a regra do Raul). Regras:
    # só com 5+ dias, só perfil com lastro, e SUBSTITUI o segundo
    # estímulo da semana — total de exposições nunca passa de 2
    # (5+ dias) nem de 1 (<=4 dias, onde o estímulo único é
    # dimensionado para a faixa). Decidido antes da distribuição
    # para o dia substituído já nascer leve.
    # Durabilidade também com <=4 dias (P1): em 21/42 km, nas últimas
    # 6 semanas, o bloco em pace de prova no longo ALTERNA com o
    # estímulo único (semana de bloco = exposição única da semana,
    # sem estímulo no dia forte). Com 5+ dias, o bloco substitui o
    # segundo estímulo, como antes.
    bloco_unico = (
        fase == "Fase Específica" and not dor and not descarga
        and not semana_prova and len(dias_ordenados) < 5
        and ficha.distancia in ("15 km", "21 km", "42 km")
        and perfil_info["perfil"] in ("evolucao", "experiente")
        and semanas_faltando <= 6 and semanas_faltando % 2 == 0
    )
    bloco_previsto = bloco_unico or (
        fase == "Fase Específica" and not dor and not descarga
        and not semana_prova and len(dias_ordenados) >= 5
        and perfil_info["perfil"] in ("evolucao", "experiente")
        and semanas_faltando <= 6
    )
    # Na descarga (e com dor) o segundo estímulo vira rodagem leve:
    # ele também não recebe peso de qualidade na distribuição.
    # Polimento/semana da prova: UMA exposição só (comparativo 13/12:
    # S13 tinha 2 qualidades). Ativação curta, resto leve/descanso.
    q2_ativo = dia_q2 if not (descarga or dor or bloco_previsto or semana_prova or "Polimento" in fase) else None
    # Pace leve aproximado p/ teto de duração do longão: pace atual
    # +15% (Z2 é bem mais lenta que o pace de prova).
    try:
        pace_longo = converter_para_minutos(ficha.tempo_atual) * 60 / distancias[ficha.distancia] * 1.15
    except Exception:
        pace_longo = None
    _maior_30d_pre = info_sem.get("maior_sessao_30d_km") or (
        maior_sessao_inicial_estimada(ficha)[0]
        if getattr(ficha, "maior_sessao_30d_km", None) else None)
    admin_longao = administracao_longao_cerebro(
        ficha, fase, semanas_faltando, descarga, pace_longo, _maior_30d_pre,
        volume_semana=v_sem, semanas_totais=info_sem.get("semanas_totais"))
    _construcao = admin_longao.get("construcao") or {}
    _construindo = bool(_construcao.get("aplicavel")
                        and not _construcao.get("bloqueado"))
    vols_dias = distribuir_volumes_proporcionais(
        v_sem, dias_ordenados, ficha.dia_longo, dia_f, q2_ativo, dia_pre,
        ficha.experiencia, fase, ficha.distancia,
        fator_longao=info_sem.get("fator_longao", 1.0), descarga=descarga,
        pace_longo_seg_km=pace_longo,
        teto_longao_km=(admin_longao["teto_semana_km"] if ficha.distancia == "42 km"
                        else admin_longao.get("teto_dor_pausa_km")),
        duracao_longao_max_min=(admin_longao["duracao_max_min"]
                                if ficha.distancia == "42 km" or dor else None),
        piso_longao_km=admin_longao["piso_km"],
        fracao_longao_maxima=0.50 if _construindo else None,
        piso_longao_exato=_construindo,
        vespera_fracao_maxima=(0.30 if _construindo else
                              0.38 if ficha.distancia == "42 km"
                              and len(dias_ordenados) in (4, 5) else None),
        teto_qualidade_km=16 if _construindo and not descarga and "Polimento" not in fase else None,
        leve_fracao_maxima=0.60 if _construindo else None,
    )
    # Trava de pico de sessão (Frandsen 2025): só com histórico
    # explícito da semana (sequência do plano completo) ou maior
    # sessão declarada — chamada isolada sem histórico não inventa
    # teto a partir da própria semana.
    _maior_30d = info_sem.get("maior_sessao_30d_km") or (
        maior_sessao_inicial_estimada(ficha)[0]
        if getattr(ficha, "maior_sessao_30d_km", None) else None)
    if _construindo and _maior_30d and not semana_prova:
        # Marco de construcao (+2 km/exposicao) substitui o teto
        # generico de +10% so para o longo; demais dias intactos.
        _teto_construcao = int(float(_maior_30d)) + 2
        if vols_dias.get(ficha.dia_longo, 0) > _teto_construcao:
            vols_dias[ficha.dia_longo] = _teto_construcao
        trava_pico_info = {"teto_km": _teto_construcao,
                           "maior_30d_km": _maior_30d, "cortado_km": 0,
                           "redistribuido_km": 0, "semana_ponte": False}
    else:
        vols_dias, trava_pico_info = aplicar_trava_pico_sessao(
            vols_dias, _maior_30d, semana_prova=semana_prova)

    # Semana da prova: a semana culmina no dia da prova (teste
    # 11/12 — antes a última semana era polimento genérico e o
    # domingo da prova virava "longo" de 10/12 km).
    dia_prova = _dia_semana_da_prova(ficha) if semana_prova else None
    dias_exibidos = list(dias_ordenados)
    if dia_prova:
        idx_prova = dias_semana_ordem[dia_prova]
        # Prova na segunda: a véspera (domingo) pertence à semana
        # anterior, já em polimento; aqui entra só o dia da prova.
        vespera = [d for d, i in dias_semana_ordem.items() if i == idx_prova - 1][0] if idx_prova > 0 else None
        for extra in (vespera, dia_prova):
            if extra is None:
                continue
            if extra not in dias_exibidos:
                dias_exibidos.append(extra)
        dias_exibidos.sort(key=lambda x: dias_semana_ordem[x])

    # Polimento/pré-prova (Raul 13/12): volume menor E menos dias.
    # Não justifica corrida de 2 km na véspera só para cansar: a
    # véspera é descanso, a semana da prova fica com no máximo 3
    # sessões curtas e espaçadas antes da prova, e a semana anterior
    # (faltando 1) perde o pré-longo/dia leve menor. O volume dos
    # dias retirados NÃO é redistribuído — a queda de volume é o
    # objetivo; os dias mantidos guardam a proporção do taper.
    dias_descanso_polimento = set()
    if dia_prova:
        idx_p = dias_semana_ordem[dia_prova]
        candidatos = [d for d in dias_exibidos
                      if 2 <= idx_p - dias_semana_ordem[d]
                      and vols_dias.get(d, 0) > 0]
        manter = []
        if dia_f in candidatos and idx_p - dias_semana_ordem[dia_f] >= 4:
            manter.append(dia_f)  # ativação curta longe da prova
        # Dia a 2 dias da prova (soltura curta) se existir e espaçado.
        for d in candidatos:
            if idx_p - dias_semana_ordem[d] == 2 and all(
                    abs(dias_semana_ordem[d] - dias_semana_ordem[m]) >= 2
                    for m in manter):
                manter.append(d)
        for d in candidatos:
            if len(manter) >= 3:
                break
            if d not in manter and all(
                    abs(dias_semana_ordem[d] - dias_semana_ordem[m]) >= 2
                    for m in manter):
                manter.append(d)
        if not manter and candidatos:
            manter = [candidatos[0]]
        for d in dias_exibidos:
            faltam_d = idx_p - dias_semana_ordem[d]
            if faltam_d >= 1 and d not in manter:
                dias_descanso_polimento.add(d)
                vols_dias[d] = 0
    elif "Polimento" in fase and (
            semanas_faltando == 1
            or (semanas_faltando == 2 and len(dias_ordenados) >= 6)):
        # Semana anterior à da prova: sai 1 dia — o pré-longo se
        # houver, senão o dia leve menor (nunca qualidade nem longo).
        leves = [d for d in dias_ordenados
                 if d not in (dia_f, q2_ativo, ficha.dia_longo)
                 and vols_dias.get(d, 0) > 0]
        if leves and len(dias_ordenados) >= 4:
            retirar = dia_pre if dia_pre in leves else min(
                leves, key=lambda d: vols_dias.get(d, 0))
            dias_descanso_polimento.add(retirar)
            vols_dias[retirar] = 0

    if dias_descanso_polimento:
        # Redistribui só até fechar o volume planejado (já reduzido
        # nas frações do taper), com teto por dia mantido: menos
        # dias, sessões de tamanho correto, total menor.
        alvo = v_sem
        atual = sum(vols_dias.get(d,0) for d in dias_exibidos
                    if not dia_prova or dias_semana_ordem[dia_prova]-dias_semana_ordem[d]>=2)
        faltam_km = alvo - atual
        if faltam_km > 0:
            if dia_prova:
                ordem = sorted([d for d in dias_exibidos if vols_dias.get(d,0)>0],
                               key=lambda d: -(dias_semana_ordem[dia_prova]-dias_semana_ordem[d]))
            else:
                ordem = [d for d in dias_ordenados if vols_dias.get(d,0)>0 and d != ficha.dia_longo]
            for d in ordem:
                if faltam_km <= 0: break
                if dia_prova:
                    fd = dias_semana_ordem[dia_prova]-dias_semana_ordem[d]
                    teto_d = max(3, math.ceil(v_sem * {2:0.30,3:0.40,4:0.50}.get(fd,0.55)))
                else:
                    teto_d = vols_dias.get(ficha.dia_longo, vols_dias[d])
                add = min(faltam_km, max(0, teto_d - vols_dias[d]))
                vols_dias[d] += add; faltam_km -= add

    # ---- Orçamento 80/20 da semana ----
    # Denominador: volume de treino que será exibido (na semana da
    # prova, os tetos decrescentes e a véspera reduzem o total).
    # Alvo de qualidade por fase/perfil (auditoria 12/12): faixa
    # 75-85% leve / 15-25% qualidade como referência, teto duro de
    # 20% (regra do Raul) e tetos Daniels por zona. Quem tem
    # lastro e 5+ dias entra na faixa já na semana 1 (15%, base
    # piramidal moderada) e sobe no específico (18%); com até 4
    # dias um estímulo só não alcança a faixa sem furar o teto de
    # zona, então a semana 1 é adaptação rotulada e o específico
    # fecha a faixa com o bloco do longo. Base/dor/idade ficam
    # abaixo da faixa de propósito, também rotulado.
    # Km distribuídos para o dia da prova são treino fantasma (a
    # prova substitui o longo): redistribui para os dias antes,
    # respeitando o teto decrescente de cada um.
    if dia_prova and vols_dias.get(dia_prova):
        sobra_prova = vols_dias[dia_prova]
        vols_dias[dia_prova] = 0
        for dia in sorted(dias_exibidos,
                          key=lambda d: dias_semana_ordem[dia_prova] - dias_semana_ordem[d]):
            if sobra_prova <= 0:
                break
            faltam_d = dias_semana_ordem[dia_prova] - dias_semana_ordem[dia]
            if faltam_d < 2 or dia in dias_descanso_polimento:
                continue  # véspera e dias retirados do polimento: descanso
            teto_d = 2 if faltam_d == 1 else max(
                3, math.ceil(v_sem * {2: 0.30, 3: 0.40, 4: 0.50}.get(faltam_d, 0.55)))
            add = min(sobra_prova, max(0, teto_d - vols_dias.get(dia, 0)))
            vols_dias[dia] = vols_dias.get(dia, 0) + add
            sobra_prova -= add

    # Ativação com strides na semana da prova (comparativo 13/12):
    # sessão mantida mais longe da prova (>=3 dias), sem dor.
    dia_ativacao_prova = None
    if dia_prova and not dor:
        _cand = [d for d in dias_exibidos
                 if dias_semana_ordem[dia_prova] - dias_semana_ordem[d] >= 3
                 and vols_dias.get(d, 0) >= 4
                 and d not in dias_descanso_polimento]
        if _cand:
            dia_ativacao_prova = max(
                _cand, key=lambda d: dias_semana_ordem[dia_prova] - dias_semana_ordem[d])

    def _teto_dia_prova(faltam):
        # Teto decrescente proporcional ao volume da semana da
        # prova (antes teto fixo 4/5/7/10 colapsava a semana do
        # experiente para 6 km exibidos).
        if faltam == 1:
            return 2
        fracao = {2: 0.30, 3: 0.40, 4: 0.50}.get(faltam, 0.55)
        return max(3, math.ceil(v_sem * fracao))

    if dia_prova:
        volume_base = 0
        for dia in dias_exibidos:
            faltam = dias_semana_ordem[dia_prova] - dias_semana_ordem[dia]
            if faltam >= 1:
                volume_base += min(vols_dias.get(dia, 0), _teto_dia_prova(faltam))
    else:
        volume_base = sum(vols_dias.values())
    perfil_nome_chave = perfil_info["perfil"]
    n_dias_semana = len(dias_ordenados)
    # Perfil base nas 4 primeiras semanas: só leve/strides/run-walk,
    # sem estímulo de qualidade (fundação protegida).
    base_inicial = perfil_nome_chave == "base" and sem <= 4 and not semana_prova
    iniciante_absoluto = (getattr(ficha, "anos_corrida", None) == "comecando"
                          and getattr(ficha, "fortalecimento", None) in (None, "nao"))
    # Lote Correções Potencialização (C-2, decisão de Raul em
    # 21/12: SUPRIMIR): com o protocolo de dor ativo, o alvo de
    # qualidade é ZERO em qualquer semana — a dor vem PRIMEIRO na
    # cascata. Antes ela vinha depois de prova/descarga, e a semana
    # de descarga do caso P7 entregava Fartlek em Z4 enquanto o
    # protocolo impresso prometia "sem tiro e sem strides enquanto
    # houver dor". Sem dor, a ordem e os valores são exatamente os
    # de antes (byte a byte).
    if dor:
        # Trava global de dor (auditoria Gemini 16/12): enquanto
        # houver dor, sem progressivo, strides, limiar ou qualquer
        # qualidade — só leve. Planilha não trata dor.
        alvo_q = 0.0
    elif semana_prova or "Polimento" in fase:
        alvo_q = 0.08
    elif descarga:
        alvo_q = 0.08
    elif base_inicial:
        alvo_q = 0.0
    elif perfil_nome_chave == "base":
        alvo_q = 0.12 if "Base" in fase else 0.15
    elif "Base" in fase:
        alvo_q = 0.15 if n_dias_semana >= 5 else 0.10
        if sem >= 5 and n_dias_semana >= 5:
            alvo_q = 0.16
        if ficha.distancia == "5 km":
            alvo_q = min(alvo_q, 0.14)  # forte nao encosta no teto (16/12)
    else:  # Fase Específica
        alvo_q = 0.18 if n_dias_semana >= 5 else 0.16  # 4 dias: fecha a faixa sem furar tetos
        if ficha.distancia == "5 km":
            alvo_q = min(alvo_q, 0.16)  # 5 km: faixa sem encostar em 20%
    # Teto do perfil (idade/dor já embutidos) e teto duro de 20%.
    fracao_q = min(alvo_q, perfil_info["fracao_qualidade"], FRACAO_QUALIDADE_MAXIMA)
    if perfil_nome_chave in ("evolucao", "experiente") and not dor and not descarga \
            and "Polimento" not in fase and not semana_prova:
        # Idade 60+ já limita fracao_qualidade a 15% no perfil.
        fracao_q = min(alvo_q, FRACAO_QUALIDADE_MAXIMA,
                       perfil_info["fracao_qualidade"] if (perfil_info.get("idade") or 0) >= 60 else 1.0)
    # Arredonda para cima só nas semanas de faixa (base/específica
    # de quem tem lastro); descarga/polimento/conservador arredonda
    # para baixo — reduzir de propósito não pode virar aumento.
    _arredonda = math.ceil if (perfil_nome_chave in ("evolucao", "experiente")
                               and alvo_q >= 0.15
                               and not dor and not descarga
                               and "Polimento" not in fase
                               and not semana_prova
                               and (perfil_info.get("idade") or 0) < 60) else math.floor
    orcamento_qualidade = min(
        _arredonda(volume_base * fracao_q - 1e-9) if _arredonda is math.ceil
        else _arredonda(volume_base * fracao_q + 1e-9),
        math.floor(volume_base * FRACAO_QUALIDADE_MAXIMA),
    ) if volume_base else 0

    # Bloco em pace de prova: ver bloco_previsto acima (5+ dias,
    # substitui o 2º estímulo, entra no contador de exposições).
    vol_longo = vols_dias.get(ficha.dia_longo, 0)
    longo_especifico = bloco_previsto and not dia_prova and vol_longo >= 10
    b_prova = 0
    if longo_especifico and orcamento_qualidade > 0:
        if rng is not None:
            fracao_bloco = rng.choice(
                [0.15, 0.20, 0.25] if "Iniciante" in ficha.experiencia
                else [0.20, 0.25, 0.30])
        else:
            fracao_bloco = 0.20 if "Iniciante" in ficha.experiencia else 0.25
        b_prova = max(1, round(vol_longo * fracao_bloco))
        # Bloco único (<=4 dias) usa o orçamento inteiro da semana
        # até o teto T do estímulo único; com 5+ dias ele divide o
        # orçamento com o estímulo primário (teto de 45%).
        teto_bloco = orcamento_qualidade if bloco_unico else \
            max(1, math.ceil(orcamento_qualidade * 0.45))
        teto_zona_bloco = 0.15 if bloco_unico else TETO_DOSE_ZONA["T"]
        fracao_longo_bloco = 0.40 if bloco_unico else 0.35
        teto_abs_bloco = 6 if ficha.distancia == "15 km" else 10
        b_prova = min(b_prova, teto_bloco, teto_abs_bloco,
                      max(1, math.floor(volume_base * teto_zona_bloco)),
                      max(1, math.floor(vol_longo * fracao_longo_bloco)))
        if bloco_unico:
            # Bloco único progride até o teto permitido conforme a
            # prova aproxima (faltando 6 -> 80% do teto, 2 -> 100%).
            teto_real = min(teto_bloco, teto_abs_bloco,
                            math.floor(volume_base * teto_zona_bloco),
                            math.floor(vol_longo * fracao_longo_bloco))
            fator_prog = 0.8 if semanas_faltando >= 6 else \
                0.9 if semanas_faltando >= 4 else 1.0
            b_prova = max(b_prova, min(teto_real,
                                       round(teto_real * fator_prog)))
        if orcamento_qualidade - b_prova < 1:
            b_prova = max(0, orcamento_qualidade - 1)
            longo_especifico = b_prova > 0

    restante = max(0, orcamento_qualidade - b_prova)
    if bloco_unico and longo_especifico:
        # Semana de durabilidade: o bloco é a exposição única — o
        # dia forte vira rodagem leve (regra de 1 exposição <=4 dias).
        restante = 0
    if q2_ativo:
        aloc_primario = max(1, math.ceil(restante * 0.6)) if restante else 0
        aloc_secundario = max(0, restante - aloc_primario)
    else:
        aloc_primario, aloc_secundario = restante, 0
    unico = not q2_ativo
    t_forte, t_sec = escolher_estimulos_qualidade(
        sem, fase, ficha.distancia, ficha.experiencia,
        zonas["Z2"], zonas["Z3"], zonas["Z4"], zonas["Z5"], zonas["Z6"], rng=rng,
        max_dist_parte_primario=aloc_primario or None,
        max_dist_parte_secundario=aloc_secundario or None,
        volume_semana=volume_base, perfil=perfil_nome_chave, descarga=descarga,
        unico=unico, conservador=dor or perfil_nome_chave == "base",
        registrar_historico=not bloco_unico,
    )
    if bloco_previsto and rng is not None:
        _hist_obj = getattr(rng, "_historico_objetivos", None)
        if _hist_obj is None:
            _hist_obj = []
            try:
                rng._historico_objetivos = _hist_obj
            except Exception:
                _hist_obj = None
        if _hist_obj is not None and "Específica" in fase:
            _hist_obj.append("durabilidade")

    def _estimulo_no_dia(est, vol_dia):
        """Ajusta o estímulo ao dia: se a dose não cabe no dia
        (aq+parte+desaq), reescreve na dose que cabe — texto igual
        à dose contada no resumo 80/20."""
        parte = _parte_qualidade_km(vol_dia, est["dist_parte"])
        # Dose + recuperações + aq/desaq precisam caber no dia:
        # encolhe a dose até caber (recuperação contada, não extra).
        for _ in range(12):
            if parte >= est["dist_parte"] - 0.05 and \
                    parte + est.get("rec_km", 0.0) <= vol_dia - 2 + 0.05:
                break
            alvo = min(parte, est["dist_parte"] - 0.5) \
                if parte + est.get("rec_km", 0.0) > vol_dia - 2 + 0.05 else parte
            if alvo < 0.4:
                break
            est = _reescrever_dose(est, alvo, zonas["Z3"], zonas["Z4"],
                                   zonas["Z5"], zonas["Z6"])
            parte = _parte_qualidade_km(vol_dia, est["dist_parte"])
        return est, parte


    # Piso do polimento: dia de 1 km parece treino de mentira.
    # Sobe para 2 km tirando 1 km do maior dia da semana (total
    # preservado); sem doador, vira descanso declarado.
    if "Polimento" in fase and not semana_prova:
        for _d in list(vols_dias):
            if vols_dias.get(_d) == 1 and _d != ficha.dia_longo:
                doadores = [x for x in vols_dias
                            if x != _d and vols_dias.get(x, 0) >= 5]
                if doadores:
                    doador = max(doadores, key=lambda x: vols_dias[x])
                    vols_dias[doador] -= 1
                    vols_dias[_d] = 2
                else:
                    vols_dias[_d] = 0
                    dias_descanso_polimento.add(_d)

    if tetos_tempo is not None:
        # Fase 1, Lote 3 — L7 CIRÚRGICA: o teto de tempo corta
        # SOMENTE a sessão que estoura, dentro da própria montagem
        # (passagem única): nada de remontar a semana com volume
        # menor (o Lote 2 mudava dias inocentes e consumia rng de
        # novo). O corte é no km do dia, neste ponto — depois de
        # distribuição, trava de pico, orçamento 80/20 e escolha
        # dos estímulos, antes de gerar as linhas — e o km cortado
        # NÃO é redistribuído: sai da semana (o volume exibido cai
        # pelo corte, e V2/V3 leem o exibido). Não consome rng:
        # dias leves sorteiam o texto independentemente do km e a
        # geração da qualidade é determinística — os demais dias
        # (e as outras semanas) saem byte a byte iguais aos do
        # plano sem teto. O teto em km de cada dia resolve a MESMA
        # fórmula da detecção (pace mais lento impresso + descansos
        # em pé, x fator do terreno) para km; nos dias de qualidade
        # a duração é medida por SIMULAÇÃO da própria geração da
        # linha, porque a reescrita da dose pode trocar recuperação
        # em distância por descanso em pé (a fórmula sobre a dose
        # original subestima — medido no Lote 3). Piso de 1 km/dia
        # como no Lote 2; o que nem no piso couber é sinalizado
        # pela verificação exata de _montar_dados_plano (bloqueio
        # honesto, padrão V1).
        _tg = tetos_tempo.get("teto_geral")
        _tl = tetos_tempo.get("teto_longo")
        _fat = tetos_tempo.get("fator") or 1.0
        _pz1 = _pace_lento_seg_km(p_Z1)
        _pz2 = _pace_lento_seg_km(p_Z2)

        def _alvo_corte(dia):
            """(teto_min, pace_lento_seg, descansos_min, km_min,
            estimulo) do dia, espelhando o papel que o laço de
            linhas vai dar a ele; None = dia sem teto aplicável.
            estimulo preenchido marca dia de QUALIDADE: nele a
            duração é medida por simulação (abaixo), não pela
            fórmula — a reescrita da dose pode trocar recuperação
            em distância por descanso em pé, e só o texto final
            diz a duração verdadeira."""
            if dia == ficha.dia_longo:
                if not _tl:
                    return None
                if longo_especifico:
                    # Bloco de prova é a parte principal do longo:
                    # o corte recai sobre a parte leve; o mínimo
                    # estrutural preserva bloco + leve + desaq.
                    return (_tl, _pz1, 0.0, b_prova + 2, None)
                return (_tl, _pz2, 0.0, 1, None)
            if not _tg:
                return None
            if dia == dia_f:
                if dia_prova:
                    _qual = (dias_semana_ordem[dia_prova]
                             - dias_semana_ordem[dia] >= 4
                             and not dor and aloc_primario > 0)
                else:
                    _qual = not (base_inicial or aloc_primario <= 0)
                if _qual and t_forte:
                    return (_tg, 0, 0.0, 1, t_forte)
                return (_tg, _pz2, 0.0, 1, None)
            if dia_q2 and dia == dia_q2:
                if q2_ativo and t_sec and not (
                        descarga or dor or base_inicial
                        or bloco_previsto or aloc_secundario <= 0):
                    return (_tg, 0, 0.0, 1, t_sec)
                return (_tg, _pz2, 0.0, 1, None)
            if dia_pre and dia == dia_pre:
                # Soltura pré-longo imprime pace de Z1.
                return (_tg, _pz1, 0.0, 1, None)
            return (_tg, _pz2, 0.0, 1, None)

        def _est_sessao_qualidade(est_obj, km):
            """Duração estimada EXATA da sessão de qualidade se o
            dia tiver `km`: roda a mesma maquinaria que gera a
            linha (dose reescrita para caber no dia + estrutura
            aq/principal/desaq) e mede o texto resultante com o
            estimador oficial."""
            _e2, _parte = _estimulo_no_dia(dict(est_obj), km)
            _vx, _estr = montar_estrutura_qualidade(
                km, _e2["dist_parte"], _e2["desc_parte"], p_Z2,
                p_Z1, rec_km=_e2.get("rec_km", 0.0))
            # A linha final passa por aplicar_descanso_proporcional
            # (fim do montar): o descanso impresso vira pausa em pé
            # proporcional ao pace, o que pode AUMENTAR a duração
            # real (recuperação em distância não contava pausa). A
            # simulação aplica a MESMA reescrita e mede o texto
            # final — sem isso, sessões de qualidade escapavam do
            # teto por poucos minutos (achado do Lote 3).
            _estr = aplicar_descanso_proporcional(
                _estr, perfil_info["perfil"], dor)
            return _duracao_estimada_sessao_min(
                {"Treino": f"{_vx}km", "Estrutura": _estr},
                ficha, _fat, None)

        _cortados = {}
        for _dia in list(vols_dias):
            _vol = vols_dias.get(_dia, 0)
            if not _vol or _vol <= 0:
                continue
            if dia_prova and _dia == dia_prova:
                continue  # dia da prova fora do teto (regra L7)
            _alvo = _alvo_corte(_dia)
            if not _alvo:
                continue
            _teto_min, _pace_l, _desc_m, _km_min, _est_obj = _alvo
            if _est_obj is not None:
                if _est_sessao_qualidade(_est_obj, _vol) \
                        <= _teto_min:
                    continue
                _novo = _vol
                while _novo > max(1, _km_min) and \
                        _est_sessao_qualidade(_est_obj, _novo) \
                        > _teto_min:
                    _novo -= 1
            else:
                if not _pace_l:
                    continue
                _km_teto = int(((_teto_min / _fat) - _desc_m) * 60.0
                               / _pace_l + 1e-9)
                if _km_teto >= _vol:
                    continue
                _novo = max(1, _km_min, _km_teto)
            if _novo < _vol:
                vols_dias[_dia] = _novo
                _cortados[_dia] = [_vol, _novo]

        _cortados_faixa = {}
        if _cortados and not dia_prova:
            # Guarda da faixa 80/20 (invariante executável do
            # cérebro: qualidade exibida <= 25% do volume da
            # semana). Cortar só o leve/longo com a dose intacta
            # pode empurrar a fração para cima da faixa; nesse
            # caso — e só nesse caso — apara a dose de qualidade
            # da própria semana (dia forte, depois o 2º estímulo,
            # depois o bloco do longo), 1 km por vez até voltar à
            # faixa. É o mínimo que o Lote 2 obtinha remontando a
            # semana inteira, sem tocar em nenhum outro dia. Sem
            # corte de tempo na semana, a guarda nem roda: plano
            # idêntico ao legado.
            def _projecao_8020():
                _q = 0.0
                if longo_especifico:
                    _q += b_prova
                if t_forte and not (base_inicial
                                    or aloc_primario <= 0) \
                        and vols_dias.get(dia_f, 0) > 0:
                    _q += _estimulo_no_dia(
                        dict(t_forte), vols_dias[dia_f])[1]
                if q2_ativo and t_sec and not (
                        descarga or dor or base_inicial
                        or bloco_previsto or aloc_secundario <= 0) \
                        and vols_dias.get(dia_q2, 0) > 0:
                    _q += _estimulo_no_dia(
                        dict(t_sec), vols_dias[dia_q2])[1]
                _v = sum(vols_dias.get(_d, 0)
                         for _d in dias_exibidos)
                return round(100 * round(_q, 1) / _v) if _v else 0

            def _apara(dia):
                _antes = vols_dias.get(dia, 0)
                while vols_dias.get(dia, 0) > 1 \
                        and _projecao_8020() > 25:
                    vols_dias[dia] -= 1
                if vols_dias.get(dia, 0) != _antes:
                    _cortados_faixa[dia] = [_antes,
                                            vols_dias[dia]]

            if _projecao_8020() > 25:
                if dia_f:
                    _apara(dia_f)
                if _projecao_8020() > 25 and q2_ativo and dia_q2:
                    _apara(dia_q2)
                while b_prova > 1 and _projecao_8020() > 25:
                    b_prova -= 1
        _reg = tetos_tempo.get("registro")
        if _reg is not None:
            _reg["cortados"] = _cortados
            _reg["cortados_faixa"] = _cortados_faixa
    tabela = []
    volume_treino = 0
    qualidade_km = 0
    # Resumo em três faixas (P2): leve Z1/Z2, moderado Z3/Z4
    # (aeróbico/limiar/ritmo/bloco de prova longa), forte Z5/Z6
    # (VO2/velocidade/ativação). qualidade_km = moderado + forte,
    # para compatibilidade com o orçamento 80/20.
    moderado_km = 0
    forte_km = 0

    def _registrar_qualidade(km, objetivo):
        nonlocal qualidade_km, moderado_km, forte_km
        qualidade_km += km
        if objetivo in ("vo2", "velocidade", "reatividade", "ativacao",
                        "coordenacao", "forca") and not (
                "Iniciante" in ficha.experiencia and objetivo == "vo2"):
            forte_km += km
        else:
            moderado_km += km

    estimulos_aplicados = 0
    # Strides sistemáticos na base (P3): quem tem lastro mantém
    # 1-2 toques curtos de coordenação por semana no fim de rodagem
    # leve (fora do orçamento de qualidade), nunca com dor, nunca
    # no pré-longo nem colado no dia de qualidade/longo.
    dias_strides = set()
    if ("Base" in fase and not dor and not descarga
            and perfil_nome_chave in ("evolucao", "experiente")):
        candidatos_strides = [
            d for d in dias_ordenados
            if d not in (dia_f, ficha.dia_longo, dia_pre)
            and vols_dias.get(d, 0) >= 4]
        for d in candidatos_strides:
            if len(dias_strides) >= 2:
                break
            if all(abs(dias_semana_ordem[d] - dias_semana_ordem[x]) >= 2
                   for x in dias_strides):
                dias_strides.add(d)
    for dia in dias_exibidos:
        vol_dia = vols_dias.get(dia, 0)
        if dia_prova:
            faltam = dias_semana_ordem[dia_prova] - dias_semana_ordem[dia]
            if faltam == 0:
                dist_txt = ficha.distancia.replace(" km", "km")
                # C-2 (SUPRIMIR): com dor ativa, o aquecimento da
                # prova também sai SEM strides — o protocolo promete
                # "sem strides enquanto houver dor" e a entrega
                # cumpre, inclusive no dia da prova. Sem dor, o texto
                # é byte a byte o de antes.
                _aq_prova = (
                    f"Dia da prova ({ficha.distancia}): aquecimento leve de 10–15 min "
                    f"({p_Z1})"
                    + ("" if dor else " + strides curtos")
                    + f"; largue no ritmo-alvo ({p_Alvo}) "
                    "sem forçar o primeiro terço. A distância da prova não entra "
                    "no volume de treino da semana."
                )
                tabela.append({
                    "Dia": dia,
                    "Treino": f"{dist_txt} — PROVA",
                    "Estrutura": _aq_prova,
                })
                continue
            if faltam < 0:
                tabela.append({"Dia": dia, "Treino": "0km", "Estrutura": "Descanso pós-prova — recuperação"})
                continue
            if faltam == 1:
                # Véspera: descanso (Raul 13/12 — corrida de 2 km na
                # véspera só cansa; ativação fica 2+ dias antes).
                tabela.append({"Dia": dia, "Treino": "0km", "Estrutura": "Descanso — véspera da prova"})
                continue
            # Dias antes da prova: teto decrescente conforme a prova
            # se aproxima; qualidade só como ativação, longe da prova.
            teto_dia = _teto_dia_prova(faltam)
            vol_dia = min(vol_dia, teto_dia)
            if vol_dia == 0:
                tabela.append({"Dia": dia, "Treino": "0km", "Estrutura": "Descanso — polimento: menos dias para chegar inteiro" if dia in dias_descanso_polimento else "Descanso — recuperação"})
                continue
            volume_treino += vol_dia
            if dia == dia_f and faltam >= 4 and not dor and aloc_primario > 0:
                est_dia, parte_dia = _estimulo_no_dia(t_forte, vol_dia)
                _registrar_qualidade(parte_dia, est_dia["objetivo"])
                estimulos_aplicados += 1
                vol_exibido, estr = montar_estrutura_qualidade(
                    vol_dia, est_dia["dist_parte"], est_dia["desc_parte"], p_Z2, p_Z1,
                    rec_km=est_dia.get("rec_km", 0.0))
                tabela.append({"Dia": dia, "Treino": f"{vol_exibido}km", "Estrutura": estr})
            elif dia == dia_ativacao_prova:
                tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": f"Rodagem Leve ({p_Z2}) — semana da prova, sem forçar + 4x 80m strides leves no final, voltando trotando/caminhando entre eles"})
            else:
                tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": f"Rodagem Leve ({p_Z2}) — semana da prova, sem forçar"})
            continue

        volume_treino += vol_dia
        if vol_dia == 0:
            # Semana de polimento com volume muito baixo: o dia
            # vira descanso (a soma da semana continua exata).
            tabela.append({"Dia": dia, "Treino": "0km", "Estrutura": "Descanso — polimento: menos dias para chegar inteiro" if dia in dias_descanso_polimento else "Descanso — recuperação"})
        elif dia == ficha.dia_longo:
            if longo_especifico:
                # Rótulo honesto (teste 11/12): não é "21 km de
                # aquecimento", é rodagem leve + bloco de prova.
                # b_prova já vem limitado pelo orçamento 80/20.
                _registrar_qualidade(
                    b_prova,
                    "vo2" if ficha.distancia in ("3 km", "5 km") else "ritmo")
                estimulos_aplicados += 1  # bloco conta como exposição
                desaq = min(2.5, max(1, math.floor((vol_dia - b_prova) * 0.15)))
                leve = (vol_dia - b_prova) - desaq
                estr = (
                    f"Longo específico: {fmt_km(leve)}km rodagem leve ({p_Z2}) + "
                    f"{fmt_km(b_prova)}km em pace de prova ({p_Alvo}) + "
                    f"{fmt_km(desaq)}km desaquecimento ({p_Z1})"
                )
            elif descarga:
                estr = f"Longo de descarga: rodagem leve ({p_Z2}), sem bloco de prova"
            else:
                # Strides nunca depois do longo (16/12): longo e durabilidade,
                # velocidade fica nos dias leves curtos.
                estr = _rodagem_leve_texto(p_Z2, rng, longo=True, sem_strides=True, sem_progressivo=dor)
            tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": estr})
        elif dia == dia_f and (base_inicial or aloc_primario <= 0):
            # Texto certo para cada motivo (auditoria 12/12: dor
            # recebia texto de base com strides; base sem dor
            # recebia texto de dor). Com dor: sem strides, sem
            # run-walk forçado — leve e para se doer.
            if bloco_unico and longo_especifico:
                estr_base = (f"Rodagem Leve ({p_Z2}) — semana de durabilidade: "
                             "o bloco em pace de prova do longo é a exposição "
                             "de qualidade da semana")
            elif dor:
                estr_base = (f"Rodagem leve com dor em observação ({p_Z2}): "
                             "sem tiro e sem strides enquanto houver dor; "
                             "se a dor aumentar durante o treino, pare — "
                             "planilha não trata dor.")
            elif base_inicial:
                _absoluto = (getattr(ficha, "anos_corrida", None) == "comecando"
                             and getattr(ficha, "fortalecimento", None) in (None, "nao"))
                if _absoluto and sem <= 2:
                    # Decisão segura (16/12): iniciante absoluto sem
                    # fortalecimento não recebe strides nas semanas
                    # 1-2; primeiro constância e tecido.
                    estr_base = (f"Base inicial: rodagem leve ({p_Z2}) com trechos de "
                                 "corrida/caminhada se precisar, sem strides "
                                 "nas duas primeiras semanas")
                elif _absoluto:
                    estr_base = (f"Base inicial: rodagem leve ({p_Z2}) com trechos de "
                                 "corrida/caminhada se precisar + 4x 80m strides leves "
                                 "por esforço (PSE 6/10, aceleração solta e "
                                 "confortável, sem pace-alvo) no final")
                else:
                    estr_base = (f"Base inicial: rodagem leve ({p_Z2}) com trechos de "
                                 "corrida/caminhada se precisar + 4x 80m strides leves "
                                 "no final, voltando trotando/caminhando entre eles "
                                 "(sem tiro forte nas primeiras semanas)")
            else:
                estr_base = f"Rodagem Leve ({p_Z2})"
            tabela.append({"Dia": dia, "Treino": f"{vol_dia}km",
                           "Estrutura": estr_base})
        elif dia == dia_f:
            # F7: aq + parte + desaq soma exatamente vol_dia.
            est_dia, parte_dia = _estimulo_no_dia(t_forte, vol_dia)
            _registrar_qualidade(parte_dia, est_dia["objetivo"])
            estimulos_aplicados += 1
            vol_exibido, estr_forte = montar_estrutura_qualidade(vol_dia, est_dia["dist_parte"], est_dia["desc_parte"], p_Z2, p_Z1, rec_km=est_dia.get("rec_km", 0.0))
            tabela.append({"Dia": dia, "Treino": f"{vol_exibido}km", "Estrutura": estr_forte})
        elif dia == dia_q2 and (descarga or dor or base_inicial or bloco_previsto or aloc_secundario <= 0):
            # Só um estímulo/exposição a menos na semana; o segundo
            # dia vira rodagem leve, com o motivo CERTO no texto.
            if "Polimento" in fase:
                motivo = "polimento: uma ativação só na semana, o resto é leve"
            elif dor:
                motivo = "sem segundo estímulo enquanto houver dor"
            elif descarga:
                motivo = "semana de descarga"
            elif bloco_previsto and longo_especifico and b_prova > 0:
                motivo = ("o bloco em pace de prova do longo conta como a "
                          "segunda exposição de qualidade da semana")
            elif base_inicial:
                motivo = "base inicial protegida"
            else:
                motivo = "qualidade concentrada no estímulo principal da semana"
            vol_exibido, estr_q2 = vol_dia, f"Rodagem Leve ({p_Z2}) — {motivo}"
            if dia in dias_strides and "strides" not in estr_q2:
                estr_q2 += " + 6x 80m strides leves no final, voltando trotando/caminhando entre eles"
            tabela.append({"Dia": dia, "Treino": f"{vol_exibido}km", "Estrutura": estr_q2})
        elif dia == dia_q2:
            est_dia, parte_dia = _estimulo_no_dia(t_sec, vol_dia)
            _registrar_qualidade(parte_dia, est_dia["objetivo"])
            estimulos_aplicados += 1
            vol_exibido, estr_q2 = montar_estrutura_qualidade(vol_dia, est_dia["dist_parte"], est_dia["desc_parte"], p_Z2, p_Z1, rec_km=est_dia.get("rec_km", 0.0))
            tabela.append({"Dia": dia, "Treino": f"{vol_exibido}km", "Estrutura": estr_q2})
        else:
            estr_leve = (_rodagem_leve_texto(p_Z2, rng, sem_strides=dor or iniciante_absoluto, sem_progressivo=dor)
                         if dia != dia_pre
                         else f"Soltura Leve Pré-Longo ({p_Z1})")
            if dia in dias_strides and "strides" not in estr_leve:
                estr_leve += " + 6x 80m strides leves no final, voltando trotando/caminhando entre eles"
            tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": estr_leve})

    qualidade_km = round(qualidade_km, 1)
    moderado_km = round(moderado_km, 1)
    forte_km = round(max(0.0, qualidade_km - moderado_km), 1)
    leve_km = round(max(0, volume_treino - qualidade_km), 1)
    qualidade_pct = round(100 * qualidade_km / volume_treino) if volume_treino else 0
    moderado_pct = round(100 * moderado_km / volume_treino) if volume_treino else 0
    forte_pct = round(100 * forte_km / volume_treino) if volume_treino else 0
    leve_pct = max(0, 100 - moderado_pct - forte_pct) if volume_treino else 0
    if semana_prova or not volume_treino:
        distribuicao_texto = "semana da prova"
    else:
        distribuicao_texto = (
            f"leve {leve_pct}% · moderado {moderado_pct}% · forte {forte_pct}%")
    # Rótulo honesto da semana (auditoria 12/12): nem toda semana é
    # 80/20 — adaptação, descarga, polimento e perfil conservador
    # ficam abaixo da faixa de propósito e dizem isso.
    if semana_prova or "Polimento" in fase:
        rotulo_curto = "polimento"
        rotulo = "Polimento: qualidade reduzida de propósito para chegar inteiro à prova."
    elif descarga:
        rotulo_curto = "descarga"
        rotulo = "Semana de descarga: qualidade reduzida de propósito para absorver a carga."
    elif dor:
        rotulo_curto = "conservador"
        rotulo = ("Progressão conservadora por causa da dor: qualidade reduzida "
                  "de propósito enquanto houver dor; planilha não trata dor — "
                  "dor persistente pede médico ou fisioterapeuta.")
    elif base_inicial:
        rotulo_curto = "adaptação"
        rotulo = ("Semana de adaptação (base protegida): quase só leve no começo; "
                  "a qualidade entra e sobe nas semanas seguintes.")
    elif "Base" in fase and forte_km == 0 and moderado_km > 0:
        # Base piramidal (P2): moderado Z3/Z4 não é o polo forte do
        # polarizado — o rótulo diz a distribuição real em 3 faixas.
        rotulo_curto = "adaptação" if sem == 1 else \
            "faixa 80/20" if 15 <= qualidade_pct <= 25 else "progressão"
        rotulo = (f"Base piramidal: {distribuicao_texto} — muito leve, "
                  "moderado controlado e forte só na fase específica.")
    elif 15 <= qualidade_pct <= 25:
        rotulo_curto = "faixa 80/20"
        rotulo = ("Dentro da faixa 75–85% leve / 15–25% qualidade "
                  f"({distribuicao_texto}).")
    elif perfil_nome_chave == "base" or (perfil_info.get("idade") or 0) >= 60:
        rotulo_curto = "conservador"
        rotulo = ("Progressão conservadora pelo seu perfil (construindo base): "
                  "qualidade abaixo da faixa de propósito, subindo com "
                  "segurança ao longo do ciclo.")
    elif sem == 1:
        rotulo_curto = "adaptação"
        rotulo = ("Semana 1 de adaptação: qualidade abaixo da faixa neste começo; "
                  "ela sobe para a faixa 75–85% leve / 15–25% qualidade nas semanas seguintes.")
    else:
        rotulo_curto = "progressão"
        rotulo = ("Qualidade em progressão nesta semana, a caminho da faixa "
                  "75–85% leve / 15–25% qualidade.")
    # Explicação semanal do cérebro especialista: por que este
    # estímulo, nesta distância e fase — sem prometer adaptação
    # individual que o ciclo único não faz.
    _nome_obj = {"vo2": "VO2máx", "limiar": "limiar", "ritmo": "ritmo de prova",
                 "durabilidade": "durabilidade", "aerobico": "aeróbico moderado",
                 "velocidade": "velocidade", "forca": "força específica",
                 "coordenacao": "coordenação", "ativacao": "ativação",
                 "reatividade": "reatividade"}
    if semana_prova:
        explicacao_cerebro = "Semana da prova: chegar descansado e executar o ritmo-alvo."
    elif "Polimento" in fase:
        explicacao_cerebro = "Polimento: menos volume, toque de ritmo para chegar inteiro."
    elif descarga:
        explicacao_cerebro = "Descarga: absorver o bloco anterior, qualidade reduzida de propósito."
    elif bloco_unico and longo_especifico:
        explicacao_cerebro = (f"Semana de durabilidade: bloco em ritmo de prova no longo, "
                              f"prioridade de {ficha.distancia} na fase específica.")
    elif dor:
        explicacao_cerebro = "Semana conservadora por causa da dor: só leve, sem progressivo, strides ou limiar enquanto houver dor."
    elif "Base" in fase:
        explicacao_cerebro = (f"Base piramidal para {ficha.distancia}: muito leve, "
                              "moderado controlado e strides de coordenação.")
    else:
        explicacao_cerebro = (
            f"Semana de {_nome_obj.get(t_forte['objetivo'], t_forte['objetivo'])}: "
            f"prioridade de {ficha.distancia} na fase específica, dentro dos tetos de dose.")
    resumo_8020 = {
        "explicacao_cerebro": explicacao_cerebro,
        "leve_km": leve_km,
        "qualidade_km": qualidade_km,
        "leve_pct": leve_pct,
        "qualidade_pct": qualidade_pct,
        "moderado_km": moderado_km,
        "moderado_pct": moderado_pct,
        "forte_km": forte_km,
        "forte_pct": forte_pct,
        "distribuicao_texto": distribuicao_texto,
        "estimulos_qualidade": estimulos_aplicados,
        "exposicoes_qualidade": estimulos_aplicados,
        "bloco_pace_prova_km": b_prova if longo_especifico else 0,
        "perfil": perfil_info["perfil"],
        "perfil_nome": perfil_info["perfil_nome"],
        "metodologia": perfil_info["metodologia"],
        "fracao_qualidade_maxima": fracao_q,
        "alvo_qualidade_pct": round(fracao_q * 100),
        "rotulo": rotulo,
        "rotulo_curto": rotulo_curto,
        # Enriquecimento do cérebro (16/12): módulos auditáveis da
        # semana, sem prometer adaptação individual do ciclo único.
        "distribuicao_padrao": distribuicao_padrao_cerebro(
            ficha, perfil_info["perfil"]),
        "trava_pico_sessao": trava_pico_info,
        "modulo_forca": modulo_forca_cerebro(ficha, fase, semanas_faltando),
        "combustivel_longo": combustivel_longo_cerebro(
            (vols_dias.get(ficha.dia_longo, 0) * (pace_longo or 360) / 60)
            if vols_dias.get(ficha.dia_longo) else 0,
            ficha.distancia, sem),
        "ajuste_calor": ajuste_calor_cerebro(ficha),
        "predicao_pacing": predicao_e_pacing_cerebro(ficha),
        "dor_diferenciada": dor_info,
        "ancoras_campo": ancoras_campo_cerebro(),
        "retorno_aderencia": retorno_e_aderencia_cerebro(ficha),
        "administracao_longao": admin_longao,
    }
    for _tr in tabela:
        _tr["Estrutura"] = aplicar_descanso_proporcional(
            _tr["Estrutura"], perfil_info["perfil"], dor)
    # O7: rotação da redação da micro-dose sobre a forma entregue
    # (decisão por semana, idempotente em remontagem).
    _o7_aplicar_semana(tabela, sem, rng)
    return tabela, volume_treino, resumo_8020


class CodigoAcesso(BaseModel):
    codigo_acesso: str


@app.post("/conferir_ficha")
def conferir_ficha_endpoint(ficha: FichaAluno):
    """Tela de conferência ANTES de gerar (previa 16/12).

    Recebe a ficha, devolve resumo + achados de plausibilidade
    cruzada. NÃO valida, não queima e não guarda o código: o
    campo codigo_acesso é ignorado aqui de propósito.
    """
    if ficha.idade is None:
        raise HTTPException(status_code=422,
                            detail="Informe a idade: a Planilha "
                                   "Personalizada é para maiores de "
                                   "18 anos.")
    return avaliar_plausibilidade(ficha)


@app.post("/validar_codigo")
def validar_codigo_endpoint(dados: CodigoAcesso):
    """Confere o código na etapa 1 da geração, sem queimá-lo.

    A página pós-compra valida antes de a pessoa preencher tudo;
    a queima continua acontecendo só na geração do PDF.
    """
    validar_codigo_acesso(dados.codigo_acesso)
    return {"valido": True}



def _hash_ficha(ficha):
    """Hash canônico da ficha do plano comprado (C1).

    Exclui código, nome (variação de acento/meio não trava, A5),
    funil e horário do calendário (escolha de entrega). Qualquer
    mudança de treino — distância, data, tempos, volume, dias,
    lastro — muda o hash e a exportação é recusada.
    """
    campos = {
        "distancia": ficha.distancia,
        "tempo_atual": ficha.tempo_atual,
        "tempo_alvo": ficha.tempo_alvo,
        "experiencia": ficha.experiencia,
        "volume_semanal": ficha.volume_semanal,
        "data_prova": ficha.data_prova,
        "dias_treino": sorted(ficha.dias_treino or []),
        "dia_longo": ficha.dia_longo,
        "dor_atual": bool(getattr(ficha, "dor_atual", False)),
        "idade": getattr(ficha, "idade", None),
        "anos_corrida": getattr(ficha, "anos_corrida", None),
        "fortalecimento": getattr(ficha, "fortalecimento", None),
        "lesao_12m": getattr(ficha, "lesao_12m", None),
        "maior_distancia": getattr(ficha, "maior_distancia", None),
        "regularidade": getattr(ficha, "regularidade", None),
        "metodologia_escolhida": getattr(ficha, "metodologia_escolhida", None),
    }
    # Campos novos só entram no hash quando informados: ficha
    # antiga (sem eles) mantém o mesmo hash e o download válido.
    for _campo in ("maior_sessao_30d_km", "tipo_dor", "dor_escala",
                   "calor_prova", "pausa_recente"):
        _valor = getattr(ficha, _campo, None)
        if _valor is not None:
            campos[_campo] = _valor
    bruto = _json.dumps(campos, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def _semente_plano(cod_validado, ficha):
    """Semente de variação reproduzível do plano — F-2 (Fase
    Brutal 22/12/2026; folha de decisão 23/12/2026).

    Derivada SÓ da ficha canônica (_hash_ficha: exclui código,
    nome, funil e horário): a amostra do quiz e a geração paga da
    MESMA ficha sorteiam os mesmos estímulos, e a semana 1 exibida
    na amostra é a semana 1 literal do plano — a promessa "a
    amostra é a Semana 1 de verdade" vale por construção. O MESMO
    comprador recebe exatamente o mesmo ciclo no PDF e nos
    downloads (calendário/Garmin/COROS). O código nunca aparece:
    só o hash truncado, impresso como código do plano. O custo do
    desenho, declarado na folha: dois compradores com a mesma
    ficha recebem o mesmo plano (morre a variação cosmética entre
    compradores do desenho anterior, cuja semente misturava
    código + nome) e planos gerados antes da troca mudam de
    formato de estímulo numa regeneração — volumes, zonas e
    estrutura nunca mudam: a semente só sorteia formatos dentro
    da mesma prescrição.
    """
    return hashlib.sha256(
        _hash_ficha(ficha).encode("utf-8")).hexdigest()[:8].upper()




def _mediana(valores):
    """Mediana de uma lista de números (0 se vazia)."""
    if not valores:
        return 0
    ordenados = sorted(valores)
    n = len(ordenados)
    meio = n // 2
    if n % 2:
        return ordenados[meio]
    return (ordenados[meio - 1] + ordenados[meio]) / 2


def _montar_dados_plano(ficha, cod_validado):
    """Monta o ciclo completo (zonas, semanas, tabelas) uma vez só.

    Usado pela geração do PDF e pelos downloads de entrega do
    ciclo, para os três arquivos descreverem o MESMO plano.
    """
    zonas = _calcular_zonas_pace(ficha.tempo_atual, ficha.distancia, ficha.tempo_alvo)
    data_prova = datetime.strptime(ficha.data_prova, "%Y-%m-%d").date()
    dias_restantes = (data_prova - date.today()).days
    semanas_totais = max(1, math.ceil(dias_restantes / 7))
    perfil_info = calcular_perfil_corredor(ficha)
    avisos = avisos_do_plano(ficha, semanas_totais)
    # PRÉVIA 16/12: plausibilidade cruzada. Com inconsistência
    # grave, o volume inicial parte da âncora conservadora e o
    # aviso vai impresso; dado coerente não muda em nada.
    plausibilidade = avaliar_plausibilidade(ficha, semanas_totais)
    # Lote Correções Potencialização (C-1b): o aviso da âncora só é
    # impresso quando a âncora foi APLICADA de fato. Antes ele saía
    # com qualquer nível "inconsistente" — no caso P1 da auditoria
    # (achado meta_prazo, fator 1,0, aplicada=False) o plano afirmava
    # uma âncora que nunca existiu e duplicava o aviso correto da
    # meta. Sem âncora aplicada, os achados vivem na tela de
    # conferência pré-geração (resumo da plausibilidade), não no
    # documento entregue.
    if plausibilidade["nivel"] == "inconsistente" \
            and plausibilidade["ancora"]["aplicada"]:
        avisos.append(
            "Dados declarados com inconsistência entre si: o ciclo "
            "partiu de uma âncora conservadora de volume "
            f"({plausibilidade['ancora']['volume_semanal_km']} km/sem). "
            "Se algum dado estava errado, use a janela de correção "
            "de 30 minutos ou fale com o suporte.")
    _fator_retorno = retorno_e_aderencia_cerebro(ficha)["fator_volume_inicial"]
    _fator_retorno *= plausibilidade["ancora"]["fator_volume_inicial"]
    _construcao_plano = construcao_primeira_maratona(ficha, semanas_totais)
    semanas_planejadas = planejar_semanas(
        max(5, round(ficha.volume_semanal * _fator_retorno)),
        semanas_totais, ficha.distancia, ficha.experiencia,
        dor_atual=getattr(ficha, 'dor_atual', False),
        perfil=perfil_info["perfil"], idade=getattr(ficha, "idade", None),
        n_dias=len(ficha.dias_treino),
        pace_longo_seg_km=(converter_para_minutos(ficha.tempo_atual) * 60
                           / distancias[ficha.distancia] * 1.15),
        construcao_longo_km=(_construcao_plano["alvo_km"]
                             if _construcao_plano["aplicavel"]
                             and not _construcao_plano["bloqueado"] else 0),
    )
    ciclo_exibicao = min(semanas_totais, MAX_SEMANAS_EXIBIDAS)
    semente_variacao = _semente_plano(cod_validado, ficha)
    rng_plano = random.Random(semente_variacao)
    dados_pdf = []
    # Histórico rolante de 30 dias p/ trava de pico de sessão:
    # maior sessão exibida nas últimas 4 semanas (ou a inicial
    # declarada/estimada). A prova não entra como sessão de treino.
    _maior_inicial, _origem_maior = maior_sessao_inicial_estimada(ficha)
    _historico_sessoes = [_maior_inicial]
    _segunda_prova_tmp = data_prova - timedelta(days=data_prova.weekday())
    _inicio_ciclo_tmp = _segunda_prova_tmp - timedelta(weeks=semanas_totais - 1)
    # Fase 1, V2/V3 (auditoria Fase 0): travas sobre o volume
    # EXIBIDO (o que o atleta treina), nao so o planejado. A
    # distribuicao pode exibir salto de +19-21% sobre a semana
    # anterior exibida (V2) e a primeira semana de polimento pode
    # empatar com o pico exibido (V3), porque as travas antigas
    # incidiam sobre o volume planejado. Correcao na geracao: se o
    # exibido viola a trava, a semana e remontada UMA vez com o
    # volume planejado reduzido ao teto exibido -- planos que nao
    # violam nao sao remontados e saem identicos.
    _exibido_anterior = None
    # Fase 1, Lote 2 (L6/L7): tetos de tempo por sessão e fator de
    # terreno, preparados uma vez. Sem campos novos, _tetos_tempo
    # fica None e _fator_terr = 1.0: o loop abaixo não muda nada e
    # o plano sai idêntico ao legado (provado por hash).
    _teto_geral = getattr(ficha, "tempo_max_sessao_min", None)
    _teto_longo_efetivo = getattr(ficha, "tempo_max_longo_min", None) \
        or _teto_geral
    _tem_teto_tempo = bool(_teto_geral or _teto_longo_efetivo)
    _fator_terr = _fator_terreno(ficha)
    # Fase 1, Lote 3: os tetos descem para DENTRO da montagem
    # (corte cirúrgico na sessão que estoura, passagem única);
    # "registro" recebe, a cada montagem, os dias cortados da
    # tabela final daquela chamada — a última chamada da semana é
    # a que vale. Sem tetos, None: montagem idêntica ao legado.
    _tetos_param = {
        "teto_geral": _teto_geral, "teto_longo": _teto_longo_efetivo,
        "fator": _fator_terr, "registro": {},
    } if _tem_teto_tempo else None
    _pace_fallback = (converter_para_minutos(ficha.tempo_atual) * 60
                      / distancias[ficha.distancia] * 1.15)
    _limites = {
        "terreno": getattr(ficha, "terreno", None),
        "tempo_max_sessao_min": _teto_geral,
        "tempo_max_longo_min": getattr(ficha, "tempo_max_longo_min", None),
        "semanas_ajustadas": 0, "longo_limitado": False,
        "longo_max_km": 0.0, "bloqueado": False,
        "sessoes_acima_teto": 0, "estimulo_subida_semanas": 0,
    }
    _pico_exibido_pre_polimento = 0
    _polimento_comecou = False
    # Lote M-TAPER (Ofensiva 23/12, achado M-1): a curva EXIBIDA
    # da Fase Específica, acumulada semana a semana (volumes e
    # maior longo) — é dela que o Polimento passa a derivar na
    # trava do loop. Sem Específica exibida, fica vazia e a trava
    # não se aplica (nada muda).
    _vols_exibidos_especifica = []
    _longo_max_especifica = 0.0
    _taper_curva_exibida = None  # (mediana exibida, razão exib/plan)
    # Lote Correções Potencialização (C-1): totais planejado ×
    # exibido e pico exibido das semanas de treino (a da prova fica
    # fora — o volume dela é fantasma redistribuído). Alimentam os
    # avisos pós-montagem, cujos números passam a ser conferidos
    # contra o plano entregue (trava de classe aviso × entrega).
    _vol_planejado_total = 0
    _vol_exibido_total = 0
    _pico_exibido_cap = 0
    for info_sem in semanas_planejadas[:ciclo_exibicao]:
        info_sem = dict(info_sem)
        # Maior sessao ja alcancada (inicial declarada ou exibida
        # no ciclo): voltar a um pico ja feito nao e salto novo.
        # A janela de 4 semanas derrubava o teto apos cada
        # descarga e travava o longo no patamar da descarga.
        info_sem["semanas_totais"] = semanas_totais
        info_sem["maior_sessao_30d_km"] = max(_historico_sessoes)
        info_sem["maior_sessao_origem"] = _origem_maior
        tabela, volume_semana, resumo_8020 = montar_tabela_semana_detalhada(info_sem, ficha, zonas, rng=rng_plano, tetos_tempo=_tetos_param)
        _eh_polimento = "Polimento" in info_sem["fase"]
        if _eh_polimento and not _polimento_comecou:
            _polimento_comecou = True
            # V3: taper sobre o pico EXIBIDO: a primeira semana de
            # polimento tem que abrir abaixo do pico ja exibido.
            if _pico_exibido_pre_polimento > 0 and \
                    volume_semana >= _pico_exibido_pre_polimento:
                _teto_taper = max(
                    3, int(0.82 * _pico_exibido_pre_polimento))
                if _teto_taper < info_sem["volume"]:
                    info_sem["volume"] = _teto_taper
                    tabela, volume_semana, resumo_8020 = \
                        montar_tabela_semana_detalhada(
                            info_sem, ficha, zonas, rng=rng_plano,
                            tetos_tempo=_tetos_param)
        elif not _eh_polimento and not info_sem.get("semana_prova") \
                and _exibido_anterior is not None \
                and not _polimento_comecou:
            # V2: progressao sobre o volume EXIBIDO, teto de +14%
            # (o mesmo do retorno pos-descarga) sobre a semana
            # anterior exibida, fora de polimento/prova.
            _teto_prog = int(_exibido_anterior * 1.14)
            if volume_semana > _teto_prog and _teto_prog >= 3:
                info_sem["volume"] = min(info_sem["volume"], _teto_prog)
                tabela, volume_semana, resumo_8020 = \
                    montar_tabela_semana_detalhada(
                        info_sem, ficha, zonas, rng=rng_plano,
                        tetos_tempo=_tetos_param)
        if _eh_polimento and not info_sem.get("semana_prova") \
                and _vols_exibidos_especifica:
            # M-TAPER (Ofensiva 23/12, achado M-1): o Polimento
            # derivava da curva PLANEJADA (pico_alcancado de
            # planejar_semanas) enquanto a Específica EXIBIDA
            # podia desabar na montagem (a remontagem V2 em
            # espiral, tetos de tempo, capacidade dos dias): o
            # taper "voltava" ao planejado, subia acima da carga
            # exibida e punha longo recorde dentro do taper
            # (seed 712266: Específica exibida a 6 km/sem com
            # longo de 3 km; taper de 22 km com longo de 17 km).
            # Correção na causa: a semana de Polimento que fura a
            # curva exibida é remontada com o volume DERIVADO da
            # curva exibida da Específica — a fração do taper
            # aplicada sobre a mediana exibida (razão entre as
            # medianas exibida/planejada da Específica), e não
            # sobre o pico planejado. Trava da semana: volume
            # exibido <= mediana exibida da Específica; <= teto
            # de progressão de +14% sobre a semana anterior
            # exibida (a régua de transições passa a incluir a
            # entrada no Polimento — o buraco que escondia o
            # defeito); e longo <= maior longo exibido da
            # Específica (nunca recorde no taper). Semana que
            # não fura não é remontada e sai idêntica.
            if _taper_curva_exibida is None:
                _plan_esp = [s["volume"] for s in
                             semanas_planejadas[:ciclo_exibicao]
                             if "Específica" in s["fase"]]
                _med_plan_esp = _mediana(_plan_esp)
                _med_exib_esp = _mediana(_vols_exibidos_especifica)
                _taper_curva_exibida = (
                    _med_exib_esp,
                    (_med_exib_esp / _med_plan_esp)
                    if _med_plan_esp else 1.0)
            _med_exib_esp, _razao_exibida = _taper_curva_exibida
            _teto_taper_exib = _med_exib_esp
            if _exibido_anterior is not None:
                _teto_trans = int(_exibido_anterior * 1.14)
                if _teto_trans >= 3:
                    _teto_taper_exib = min(_teto_taper_exib,
                                           _teto_trans)
            _longo_sem = max(
                ((_parse_km_treino(_tr) or 0) for _tr in tabela
                 if _tr.get("Dia") == ficha.dia_longo),
                default=0)
            _tent_taper = 0
            _exib_tent_anterior = None
            while (volume_semana > _teto_taper_exib
                   or _longo_sem > _longo_max_especifica) \
                    and _tent_taper < 4:
                _tent_taper += 1
                # Alvo EXIBIDO da remontagem: na 1ª, a fração do
                # taper sobre a curva exibida (volume planejado x
                # razão das medianas), sem passar do teto; nas
                # seguintes, o próprio teto. Violação só de longo
                # escala o alvo pela razão longo-teto/longo.
                if volume_semana > _teto_taper_exib:
                    _alvo_exib = (
                        min(info_sem["volume"] * _razao_exibida,
                            _teto_taper_exib)
                        if _tent_taper == 1 else _teto_taper_exib)
                else:
                    _alvo_exib = volume_semana
                if _longo_sem > _longo_max_especifica:
                    _alvo_exib = min(
                        _alvo_exib, volume_semana
                        * (_longo_max_especifica / _longo_sem))
                # Converte o alvo exibido em volume planejado
                # pela razão de montagem OBSERVADA da última
                # montagem desta semana (a razão deriva com o
                # volume — pisos e arredondamentos de sessão —,
                # por isso ela é relida a cada tentativa).
                _razao_mont = (volume_semana / info_sem["volume"]
                               if info_sem["volume"] else 1.0)
                _novo_vol = int(round(
                    _alvo_exib / max(_razao_mont, 0.05)))
                if _exib_tent_anterior is not None \
                        and volume_semana >= _exib_tent_anterior:
                    # Semana saturada: a remontagem anterior não
                    # moveu o exibido (a montagem está pinada num
                    # teto de exibição e a razão não responde) —
                    # o planejado cai direto ao teto exibido.
                    _novo_vol = min(
                        _novo_vol, max(3, int(_teto_taper_exib)))
                if _novo_vol >= info_sem["volume"]:
                    _novo_vol = max(
                        3, int(info_sem["volume"] * 0.85))
                _novo_vol = max(3, min(info_sem["volume"], _novo_vol))
                if _novo_vol >= info_sem["volume"]:
                    break
                _exib_tent_anterior = volume_semana
                info_sem["volume"] = _novo_vol
                tabela, volume_semana, resumo_8020 = \
                    montar_tabela_semana_detalhada(
                        info_sem, ficha, zonas, rng=rng_plano,
                        tetos_tempo=_tetos_param)
                _longo_sem = max(
                    ((_parse_km_treino(_tr) or 0) for _tr in tabela
                     if _tr.get("Dia") == ficha.dia_longo),
                    default=0)
        if _tem_teto_tempo:
            # L7 (Lote 3, cirúrgica): o corte já aconteceu DENTRO
            # da montagem, só na sessão que estourou (ver
            # montar_tabela_semana_detalhada) — aqui só se lê o
            # registro da montagem final da semana e roda a
            # verificação EXATA sobre o exibido, antes de atualizar
            # pico/histórico (progressão V2 e taper V3 continuam
            # sobre o que o atleta realmente vai treinar). O que
            # nem no piso estrutural coube (teto fisicamente
            # impossível) marca bloqueado com aviso honesto
            # (padrão V1) — nunca estoura em silêncio e nunca zera
            # o plano (regra: trava não pode impedir um plano
            # adequado; o comprador gera uma vez só). Até o Lote 2
            # este bloco REMONTAVA a semana inteira com o volume
            # reduzido pelo fator da pior sessão: dias dentro do
            # teto mudavam junto — defeito corrigido neste lote.
            _cortados = (_tetos_param["registro"].get("cortados")
                         or {}) if _tetos_param else {}
            if _cortados:
                _limites["semanas_ajustadas"] += 1
                if ficha.dia_longo in _cortados:
                    _limites["longo_limitado"] = True
            _viol_final = _violacoes_tempo_sessao(
                tabela, ficha, _teto_geral, _teto_longo_efetivo,
                _fator_terr, _pace_fallback)
            if _viol_final:
                _limites["bloqueado"] = True
                _limites["sessoes_acima_teto"] += len(_viol_final)
                if any(tr.get("Dia") == ficha.dia_longo
                       for tr, _t, _e in _viol_final):
                    _limites["longo_limitado"] = True
        if not _eh_polimento:
            _pico_exibido_pre_polimento = max(
                _pico_exibido_pre_polimento, volume_semana)
        if "Específica" in info_sem["fase"]:
            # M-TAPER: alimenta a curva exibida da Específica da
            # qual o Polimento deriva (volume e maior longo).
            _vols_exibidos_especifica.append(volume_semana)
            for _tr in tabela:
                if _tr.get("Dia") == ficha.dia_longo:
                    _km_l = _parse_km_treino(_tr)
                    if _km_l:
                        _longo_max_especifica = max(
                            _longo_max_especifica, _km_l)
        if not info_sem.get("semana_prova"):
            # C-1: info_sem["volume"] neste ponto é o planejado que
            # entrou na montagem final da semana (V2/V3 já
            # ajustaram); volume_semana é o exibido dela.
            _vol_planejado_total += info_sem["volume"]
            _vol_exibido_total += volume_semana
            _pico_exibido_cap = max(_pico_exibido_cap, volume_semana)
        _exibido_anterior = volume_semana
        _vols_exibidos = []
        for _tr in tabela:
            try:
                _v = float(str(_tr.get("Treino", "0")).replace("km", "").replace(",", "."))
            except ValueError:
                _v = 0
            if _v > 0 and not info_sem.get("semana_prova"):
                _vols_exibidos.append(_v)
        if _vols_exibidos:
            _historico_sessoes.append(max(_vols_exibidos))
        dados_pdf.append({"inicio_semana": _inicio_ciclo_tmp + timedelta(weeks=info_sem["semana"] - 1), "semana": info_sem["semana"], "fase": info_sem["fase"], "volume": volume_semana, "treinos": tabela, "resumo_8020": resumo_8020, "intencao": (resumo_8020.get("explicacao_cerebro") or intencao_semana(info_sem["fase"], info_sem.get("descarga", False), info_sem.get("semana_prova", False)))})
    # Fase 1, Lote 2 (L6): estímulo textual de subida — 1 sessão
    # leve por semana (fora de polimento/prova), dose zero: não
    # muda km, intensidade nem o 80/20. E (L7) avisos dinâmicos da
    # trava de tempo, no padrão honesto da V1.
    _estimulo_subida = ESTIMULO_SUBIDA.get(getattr(ficha, "terreno", None))
    if _estimulo_subida:
        for _sem in dados_pdf:
            if "Polimento" in _sem["fase"] or "Prova" in _sem["fase"]:
                continue
            for _tr in _sem["treinos"]:
                if _tr.get("Dia") == ficha.dia_longo:
                    continue
                if str(_tr.get("Estrutura", "")).startswith("Rodagem Leve") \
                        and "semana da prova" not in str(_tr.get("Estrutura", "")):
                    _tr["Estrutura"] = str(_tr["Estrutura"]) + _estimulo_subida
                    _limites["estimulo_subida_semanas"] += 1
                    break
    # C-1: os totais conferíveis do plano exibido ficam no dict
    # estruturado (PDF/teste/harness leem sem parsear texto).
    _limites["volume_planejado_total"] = _vol_planejado_total
    _limites["volume_exibido_total"] = _vol_exibido_total
    _limites["reducao_volume_pct"] = (
        round(100 * (1 - _vol_exibido_total / _vol_planejado_total))
        if _vol_planejado_total else 0)
    _limites["pico_exibido"] = _pico_exibido_cap
    if _tem_teto_tempo:
        for _sem in dados_pdf:
            # C-1a: a semana da prova fica FORA do máximo — a linha
            # do dia do longo nela é a própria prova (21 km no caso
            # P8), e era ela que o aviso citava como "longo
            # limitado", quando o maior longo de treino exibido era
            # 7 km. O número do aviso é o maior longo DE TREINO.
            if "Prova" in _sem["fase"]:
                continue
            for _tr in _sem["treinos"]:
                if _tr.get("Dia") == ficha.dia_longo \
                        and "PROVA" not in str(_tr.get("Treino", "")):
                    _km_l = _parse_km_treino(_tr)
                    if _km_l:
                        _limites["longo_max_km"] = max(
                            _limites["longo_max_km"], _km_l)
        if _limites["bloqueado"]:
            avisos.append(
                "Tempo máximo por sessão muito curto: mesmo no "
                "mínimo seguro de 1 km por dia, alguma sessão "
                "passa do seu teto — essas sessões saíram no "
                "mínimo seguro, acima do teto pedido. Aumente o "
                "tempo máximo por sessão para o plano caber "
                "inteiro no seu tempo.")
        elif _limites["longo_limitado"]:
            # C-1a (segunda metade): quando o teto cortou semanas e
            # o volume total exibido caiu de forma material (>=3%),
            # o aviso DIZ isso, com os dois totais e o percentual —
            # antes o corte de ~27% do volume (P8) passava em
            # silêncio e o aviso descrevia outro plano.
            _txt_vol = ""
            if _limites["semanas_ajustadas"] > 0 \
                    and _vol_planejado_total \
                    and _vol_exibido_total <= 0.97 * _vol_planejado_total:
                _txt_vol = (
                    " O teto também reduziu o volume total exibido: "
                    f"{fmt_km(_vol_planejado_total)} km planejados, "
                    f"{fmt_km(_vol_exibido_total)} km entregues "
                    f"— cerca de {_limites['reducao_volume_pct']}% "
                    "a menos.")
            avisos.append(
                "Tempo máximo por sessão aplicado: o treino "
                f"longo foi limitado a cerca de "
                f"{fmt_km(_limites['longo_max_km'])} km para "
                "caber no seu teto de tempo." + _txt_vol + " Se "
                "quiser o longo completo do ciclo, aumente o tempo "
                "máximo do dia do longo, adicione um dia de treino "
                "ou aceite uma preparação mais conservadora.")
    # C-1c: aviso de capacidade pós-montagem (nasceu em
    # avisos_do_plano com estimativa pré-plano; ver o comentário
    # lá). Só entra quando o pico EXIBIDO encosta na capacidade do
    # formato (>=97%) — e cita o pico exibido, conferível no plano.
    _n_dias_cap = len(getattr(ficha, "dias_treino", []) or [])
    if _n_dias_cap and ficha.distancia in TETO_LONGAO_KM \
            and ficha.volume_semanal:
        _capacidade = capacidade_semana_coerente(
            _n_dias_cap, ficha.distancia)
        if round(ficha.volume_semanal * 1.6) > _capacidade \
                and _pico_exibido_cap >= 0.97 * _capacidade:
            avisos.append(
                f"Volume alto para {_n_dias_cap} dias/semana: pico "
                f"limitado a ~{fmt_km(_pico_exibido_cap)} km/semana "
                "para não virar dois longões seguidos. Um dia a "
                "mais distribuiria melhor.")
    segunda_prova = data_prova - timedelta(days=data_prova.weekday())
    inicio_ciclo = segunda_prova - timedelta(weeks=semanas_totais - 1)
    fim_exibicao = inicio_ciclo + timedelta(weeks=ciclo_exibicao) - timedelta(days=1)
    return {
        "zonas": zonas, "data_prova": data_prova,
        "inicio_ciclo": inicio_ciclo, "fim_exibicao": fim_exibicao,
        # A4: quando faltarem 24 semanas, nasce o ciclo final.
        "data_novo_ciclo": data_prova - timedelta(weeks=MAX_SEMANAS_EXIBIDAS),
        "semanas_totais": semanas_totais,
        "polimento_semanas": semanas_polimento_por_distancia(ficha.distancia),
        "perfil_info": perfil_info, "avisos": avisos,
        "ciclo_exibicao": ciclo_exibicao,
        "aviso_ciclo_longo": semanas_totais > MAX_SEMANAS_EXIBIDAS,
        "semente_variacao": semente_variacao, "dados_pdf": dados_pdf,
        "plausibilidade": plausibilidade,
        # Fase 1, Lote 2: limites aplicados (terreno/teto de tempo),
        # estruturado para PDF/teste/harness lerem sem parsear texto.
        "limites_sessao": _limites,
        # PRÉVIA 16/12: cérebro como software (núcleo puro em
        # cerebro_software.py): snapshot versionado, invariantes
        # executáveis e trilha de decisão por semana.
        "snapshot": _snapshot_plano(
            {"dados_pdf": dados_pdf},
            {"distancia": ficha.distancia,
             "volume_semanal": ficha.volume_semanal,
             "dias": len(ficha.dias_treino)}),
        "invariantes_violacoes": _violacoes_com_alerta(
            {"dados_pdf": dados_pdf, "semanas_totais": semanas_totais},
            ficha),
        "trilha_decisao": _trilha_decisao({"dados_pdf": dados_pdf}),
    }


def _violacoes_com_alerta(plano, ficha):
    """Invariantes calculadas nunca são descartadas em silêncio:
    violação gera ALERTA em log (sem dado pessoal) e, desde o
    Bloco 4 (G-1), é GRAVADA para o painel enxergar na seção
    "Alertas do motor" — antes era só um print no stdout, que o
    painel não lê. Não bloqueia a geração do comprador por risco
    de falso positivo travar quem pagou; a gravação roda pela via
    segura da fundação (falha dela também nunca bloqueia)."""
    violacoes = _verificar_invariantes(plano, ficha)
    if violacoes:
        print(f"ALERTA INVARIANTES n={len(violacoes)} "
              f"distancia={ficha.distancia}")
        _fundacao_segura(
            "invariantes", fundacao_store.registrar_violacoes_invariantes,
            getattr(ficha, "distancia", ""), violacoes)
    return violacoes


def _pace_velocidade_texto(faixa):
    """'04:52 a 05:24/km · 11,1–12,3 km/h' -> linha rotulada p/ atleta."""
    m = re.match(r"(\d+:\d{2}) a (\d+:\d{2})/km · ([\d,–-]+) km/h", faixa or "")
    if not m:
        return faixa or ""
    return f"Pace {m.group(1)}–{m.group(2)} min/km · Velocidade {m.group(3)} km/h"


def _blocos_enxutos(estrutura, vol_dia_texto, p_z2, p_z6=None, fase=None,
                    p_z5=None):
    """Apresentação enxuta aprovada (13/12): um bloco por linha, sem
    contabilidade do motor. Só reescreve o texto da sessão — dose,
    pace e descanso planejados não mudam. Todo bloco com pace traz
    as palavras Pace e Velocidade; descanso sempre explícito."""
    # P0 auditoria: dia de 0 km é Descanso, nunca cartão "0 km" com
    # "Parte principal" (o motivo vem depois do travessão).
    if (vol_dia_texto or "").strip().replace(" ", "").startswith("0km") \
            or (estrutura or "").strip().lower().startswith("descanso"):
        motivo = re.sub(r"^descanso\s*(?:—|-)?\s*", "",
                        (estrutura or "").strip(), flags=re.I)
        return ["Descanso" + (f" — {motivo}" if motivo else "")]
    vol = re.sub(r"km$", "", (vol_dia_texto or "").strip())
    linhas = []
    _parte_atual = [None]
    def _cabecalho(parte):
        if _parte_atual[0] != parte:
            linhas.append(parte)
            _parte_atual[0] = parte
    _segmentos = [s.strip() for s in (estrutura or "").split(" + ")
                  if s.strip()]
    # Trava Raul 16/12: sub-bloco leve interno ("3,2km Rodagem Leve"
    # entre a parte principal e o desaquecimento, vindo de plano
    # salvo antigo) NÃO aparece — seus km são somados ao
    # desaquecimento. Estrutura é só aquecimento, parte principal
    # e desaquecimento.
    _re_leve_solto = re.compile(
        r"^(\d+(?:,\d+)?)km (?:Rodagem Leve|rodagem leve|leve)\b")
    _tem_aq = any(re.search(r"\bAq\b|aquecimento", s, re.I)
                  for s in _segmentos)
    _idx_desaq = next(
        (i for i, s in enumerate(_segmentos)
         if re.search(r"\bDesaq\b|desaquecimento", s, re.I)), None)
    if _tem_aq and _idx_desaq is not None:
        _km_solto = 0.0
        _limpos = []
        for _s in _segmentos:
            _m_solto = _re_leve_solto.match(_s)
            if _m_solto and "aquecimento" not in _s.lower():
                _km_solto += float(_m_solto.group(1).replace(",", "."))
                continue
            _limpos.append(_s)
        if _km_solto > 0:
            _segmentos = []
            for _s in _limpos:
                if re.search(r"\bDesaq\b|desaquecimento", _s, re.I):
                    _s = re.sub(
                        r"^(\d+(?:,\d+)?)km",
                        lambda m: fmt_km(
                            float(m.group(1).replace(",", "."))
                            + _km_solto) + "km",
                        _s, count=1)
                _segmentos.append(_s)
    for seg in _segmentos:
        # Distancia de recuperacao entre tiros nao vai pro atleta
        # (Raul 13/12): confunde. Fica so o descanso em tempo e
        # como descansar, ja escrito no bloco principal.
        if re.match(r"recuperações leves somam [\d,]+km.*", seg):
            continue
        # Rótulo do estímulo ("Blocos Moderados: 5km...") sai; fica a execução.
        seg = re.sub(r"^[A-ZÀ-Ú][^:]{2,42}: ", "", seg)
        seg = seg.replace("Endurance: ", "")
        # Descanso explícito, com tempo/distância e como descansar.
        seg = re.sub(r'c/ (\d+)\'(\d+)?"? ?(?:leves|leve)? ?entre (?:blocos|repetições)',
                     lambda m: (f"com descanso de {m.group(1)} minuto"
                                + ("s" if m.group(1) != "1" else "")
                                + (f" e {m.group(2)} segundos" if m.group(2) else "")
                                + " trotando leve entre cada bloco"), seg)
        seg = re.sub(r"c/ (\d+)m leves entre repetições",
                     r"com descanso de 2 minutos trotando leve entre cada tiro", seg)
        seg = seg.replace("c/ retorno leve",
                          "com descanso de retorno leve caminhando ou trotando")
        seg = seg.replace(", em blocos com pausas leves curtas",
                          " em blocos, com descanso curto trotando leve entre os blocos")
        seg = seg.replace(", com pausas leves curtas entre blocos",
                          ", com descanso de 1 minuto trotando leve entre os blocos")
        seg = seg.replace("em blocos, com descanso curto trotando leve entre os blocos",
                          "em blocos, com descanso de 1 minuto trotando leve entre os blocos")
        # Descanso planejado "c/ X' rec" sempre visível (tabela Daniels).
        seg = re.sub(r"c/ (\d+)'(\d+)?\"? ?rec\b",
                     lambda m: (f"com descanso de {m.group(1)} minuto"
                                + ("s" if m.group(1) != "1" else "")
                                + (f" e {m.group(2)} segundos" if m.group(2) else "")
                                + " trotando leve entre cada tiro"), seg)
        seg = re.sub(r'c/ (\d+)" ?rec\b',
                     r"com descanso de \1 segundos parado ou caminhando entre cada tiro", seg)
        seg = re.sub(r"c/ (\d+)m leves entre (?:trechos|blocos)",
                     r"com descanso de 2 minutos trotando leve entre cada bloco", seg)
        seg = re.sub(r"c/ (\d+)' ?leves? entre (?:trechos|blocos)",
                     lambda m: ("com descanso de " + m.group(1) + " minuto"
                                + ("s" if m.group(1) != "1" else "")
                                + " trotando leve entre cada trecho"), seg)
        seg = seg.replace("c/ retorno leve completo",
                          "com descanso de 2 minutos trotando leve entre cada tiro")
        seg = seg.replace("com descanso de retorno leve caminhando ou trotando",
                          "com descanso de 1 minuto trotando leve entre cada tiro")
        # Strides ja trazem descanso em tempo: nao duplicar.
        if "strides de" in seg:
            seg = re.sub(r" com descanso de 1 minuto trotando leve entre cada tiro", "", seg)
        seg = seg.replace("c/ descida leve",
                          "com descanso descendo leve caminhando ou trotando entre cada subida")
        # Vocabulário simples do atleta.
        seg = re.sub(r"^(\d+(?:,\d+)?)km Aq\b", r"\1 km leve (aquecimento)", seg)
        seg = re.sub(r"^(\d+(?:,\d+)?)km Desaq\b", r"\1 km desaquecimento leve", seg)
        seg = re.sub(r"^(\d+(?:,\d+)?)km Rodagem Leve\b", r"\1 km leve", seg)
        seg = re.sub(r"^(\d+(?:,\d+)?)km rodagem leve\b", r"\1 km leve", seg)
        seg = re.sub(r"^(\d+(?:,\d+)?)km desaquecimento\b", r"\1 km desaquecimento leve", seg)
        seg = seg.replace("Soltura Leve Pré-Longo", f"{vol} km soltura")
        seg = seg.replace("Soltura de véspera", f"{vol} km soltura de véspera")
        seg = re.sub(r"^Rodagem Leve( progressiva dentro da zona| contínua)?\b",
                     f"{vol} km leve", seg)
        seg = seg.replace(", terminando no teto da Z2", ", terminando um pouco mais rápido")
        seg = seg.replace(", voltando trotando/caminhando entre eles", "")
        seg = seg.replace(" voltando trotando/caminhando entre eles", "")
        seg = seg.replace(" em terreno variado, sem forçar as subidas", "")
        seg = seg.replace(" — semana de descarga", " (descarga)")
        seg = seg.replace(" — semana da prova, sem forçar", " (semana da prova)")
        seg = re.sub(r" — o bloco em pace de prova.*$", "", seg)
        seg = seg.replace("Longo de descarga: rodagem leve", f"{vol} km longo leve (descarga)")
        seg = seg.replace(", sem bloco de prova", "")
        seg = re.sub(r"(\d+(?:,\d+)?)km moderados em Z3", r"\1 km moderado", seg)
        seg = re.sub(r"(\d+)x ([\d,]+)km em Z3", r"\1x\2 km moderado", seg)
        seg = re.sub(r"(\d+)x (\d+)m em Ritmo de Limiar", r"\1x\2m limiar", seg)
        seg = re.sub(r"(\d+(?:,\d+)?)km contínuos em Ritmo de Limiar", r"\1 km limiar contínuo", seg)
        seg = re.sub(r"(\d+(?:,\d+)?)km em blocos de ritmo Z4", r"\1 km limiar em blocos", seg)
        seg = re.sub(r"(\d+(?:,\d+)?)km em pace de prova", r"\1 km ritmo de prova", seg)
        seg = seg.replace("educativos curtos", "strides curtos")
        # Strides: distancia do stride + descanso em tempo (sem distancia de recuperacao).
        seg = re.sub(r"(\d+)x (\d+)m progressivos até Z[45]",
                     r"\1 strides de \2 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando entre cada stride", seg)
        seg = re.sub(r"(\d+)x (\d+)m (?:educativos|strides)(?: leves)?(?: no final)?",
                     r"\1 strides de \2 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando entre cada stride", seg)
        seg = re.sub(r"(\d+)x (\d+)m strides leves(?: no final, voltando trotando/caminhando entre eles| no final)?",
                     r"\1 strides de \2 m cada, com descanso de 1 minuto e 15 segundos parado ou caminhando entre cada stride", seg)
        seg = re.sub(r"(\d+)x (\d+)m progressivos até Z5", r"\1x\2m forte progressivo", seg)
        if "strides de" in seg or "educativos de" in seg:
            # Descanso dos strides já escrito acima: remove o segundo
            # descanso que veio do "c/ X rec" original (duplicado).
            seg = re.sub(r" com descanso de [^()]*? entre cada tiro", "", seg)
        seg = re.sub(r"(\d+)x (\d+)m(?= \()", r"\1x\2m forte", seg)
        # P0 auditoria: moderado/limiar SEM repetições escritas não é
        # tiro — é bloco. O descanso é entre os blocos, e o texto diz
        # "em blocos" para o atleta saber que deve fracionar.
        if "entre cada tiro" in seg and not re.search(r"\d+x", seg):
            seg = seg.replace("entre cada tiro", "entre os blocos")
            def _moderado_blocos(m):
                km = float(m.group(1).replace(",", "."))
                n = max(2, round(km / 2))
                cada = km / n
                cada_txt = (str(int(cada)) if cada == int(cada)
                            else f"{cada:.1f}".replace(".", ","))
                return f"{n}x{cada_txt} km moderado"
            seg = re.sub(r"(\d+(?:,\d+)?) km moderado(?: em blocos)?\b",
                         _moderado_blocos, seg)
        # Pace/velocidade em linha própria rotulada — TODAS as faixas
        # do segmento (bloco combinado Z4+Z5, progressivo Z2->Z4),
        # em parênteses ou colchetes, viram linha Pace/Velocidade.
        faixas = re.findall(
            r"[\(\[](\d+:\d{2} a \d+:\d{2}/km · [\d,–-]+ km/h)[\)\]]", seg)
        faixa = faixas[0] if faixas else None
        if faixas:
            seg = re.sub(
                r" ?[\(\[]\d+:\d{2} a \d+:\d{2}/km · [\d,–-]+ km/h[\)\]]",
                "", seg)
            # Rótulo de zona solto ("1km Z4 + 400m Z5") vira nome.
            seg = seg.replace("km Z4", "km limiar").replace(
                "m Z5", "m forte").replace("em Z2", "leve").replace(
                "em Z4", "em limiar")
        seg = seg.replace("km", " km").replace("  ", " ").strip(" ,")
        seg = re.sub(r"(\d+)x (\d+)m forte$", r"\1x\2m forte", seg)
        baixo = seg.lower()
        if "desaquecimento" in baixo:
            _cabecalho("Desaquecimento:")
        elif "aquecimento" in baixo:
            _cabecalho("Aquecimento:")
        else:
            _cabecalho("Parte principal:")
        linhas.append(seg)
        if "strides de" in seg.lower() and "sem strides" not in seg.lower():
            if "por esforço" in seg.lower() or "pse" in seg.lower():
                linhas.append("    Nos strides: aceleração solta e confortável (PSE 6/10), sem pace-alvo e sem sprint máximo")
            else:
                alvo = _pace_velocidade_texto(p_z6 or faixa or p_z2)
                linhas.append(f"    Alcançar nos strides: {alvo} (progressivo, sem sprint máximo)")
        elif faixas:
            for _fx in faixas:
                linhas.append("    " + _pace_velocidade_texto(_fx))
        elif "subida" in baixo:
            # Subida é por esforço (a inclinação manda no relógio):
            # referência de esforço equivalente, rotulada como tal —
            # Pace e Velocidade presentes sem inventar alvo de pace.
            ref = _pace_velocidade_texto(p_z5 or p_z6 or p_z2)
            linhas.append(
                f"    Esforço equivalente a {ref} no plano "
                "(na subida, guie-se pelo esforço, não pelo relógio)")
        elif re.search(r"\d+(?:,\d+)? ?km|\d+x ?\d+ ?m", seg):
            # P0: nenhum bloco de corrida sem Pace/Velocidade.
            linhas.append("    " + _pace_velocidade_texto(p_z2))
        # Raul 16/12: descanso ATIVO (trotando leve) traz o pace do
        # leve escrito, para não rodar abaixo do leve; descanso
        # passivo já vem escrito "parado ou caminhando" no bloco.
        if "trotando leve" in seg.lower() and p_z2 \
                and p_z2 not in (faixas or []):
            linhas.append(
                "    Descanso ativo (leve): "
                + _pace_velocidade_texto(p_z2))
        # Descanso passivo como observacao em estimulos fortes, por fase.
        if re.search(r"\dx ?(?:800|1000)m forte|\dx ?(?:3000|5000)m|\dx ?[35] km limiar|limiar em blocos", seg):
            if fase and "Polimento" in fase:
                obs = "qualidade acima de volume: descanso passivo (parado ou caminhando) é bem-vindo para chegar inteiro em cada tiro"
            elif fase and "Base" in fase:
                obs = "trote leve é o padrão nesta fase; se o pace cair, faça parte do descanso parado ou caminhando (passivo) para sustentar o próximo tiro"
            else:
                obs = "se não sustentar o pace, faça parte do descanso parado ou caminhando (passivo) em vez de forçar o próximo tiro"
            linhas.append(f"    Obs. descanso: {obs}.")
    return linhas



# Cores de referencia das zonas (mesmas da tabela SEUS RITMOS)
_CORES_ZONA_GRAFICO = {
    "Z1": (134, 239, 172), "Z2": (74, 222, 128), "Z3": (253, 224, 71),
    "Z4": (251, 191, 36), "Z5": (248, 113, 113), "Z6": (239, 68, 68),
    "PROVA": (56, 189, 248),
}
# Opcao B aprovada por Raul (2026-12-16): mini-grafico do treino mais
# curto e altinho; versao B+ um pouco maior (54 mm x ate 11 mm)
# para ficar bem visivel. Leve ~4,4 mm, moderado ~6,9 mm.
_ALTURA_ZONA_GRAFICO = {"Z1": 0.30, "Z2": 0.40, "Z3": 0.63, "Z4": 0.74,
                        "Z5": 0.88, "Z6": 1.0, "PROVA": 0.78}
_MINI_GRAFICO_LARGURA = 54
_MINI_GRAFICO_ALTURA = 11

def _zona_grafico(baixo, padrao="Z2"):
    if "ritmo de prova" in baixo or "pace de prova" in baixo: return "PROVA"
    for z in ("Z6", "Z5", "Z4", "Z3", "Z2", "Z1"):
        if z.lower() in baixo: return z
    if any(k in baixo for k in ("strides", "educativos", "progressivos")): return "Z6"
    if any(k in baixo for k in ("forte", "tiros", "vo2", "vo₂")): return "Z5"
    if any(k in baixo for k in ("limiar", "tempo run", "cruzeiro")): return "Z4"
    if "moderado" in baixo: return "Z3"
    if any(k in baixo for k in ("desaq", "descanso", "recupera")): return "Z1"
    return padrao

def _blocos_grafico_treino(estrutura):
    """Blocos (largura_km, altura 0-1, cor) estilo Garmin, nas cores
    de referencia das zonas da tabela SEUS RITMOS."""
    blocos=[]
    for seg in (estrutura or "").split(" + "):
        baixo=seg.lower()
        m=re.search(r"(\d+)x\s*([\d,]+)\s*(km|m)\b", seg)
        if m and ("aq" not in baixo):
            n=int(m.group(1)); d=float(m.group(2).replace(",","."))
            km=d if m.group(3)=="km" else d/1000
            zona=_zona_grafico(baixo, "Z5")
            for i in range(min(n,20)):
                blocos.append((max(km,0.15),_ALTURA_ZONA_GRAFICO[zona],_CORES_ZONA_GRAFICO[zona]))
                if i<n-1:
                    blocos.append((max(km*0.5,0.12),_ALTURA_ZONA_GRAFICO["Z1"],_CORES_ZONA_GRAFICO["Z1"]))
            continue
        m=re.search(r"([\d,]+)\s*km\b", seg)
        if not m: continue
        km=float(m.group(1).replace(",","."))
        zona=_zona_grafico(baixo, "Z1" if "desaq" in baixo else "Z2")
        blocos.append((km,_ALTURA_ZONA_GRAFICO[zona],_CORES_ZONA_GRAFICO[zona]))
    return blocos

def _desenhar_grafico_treino_mini(pdf, estrutura, x0, y0,
                                 largura=_MINI_GRAFICO_LARGURA,
                                 altura=_MINI_GRAFICO_ALTURA):
    """Mini grafico na frente do treino, no espaco em branco a direita
    do cabecalho do dia. Sem legenda repetida: cores = zonas."""
    blocos=_blocos_grafico_treino(estrutura)
    if not blocos: return
    base=y0+altura
    total=sum(b[0] for b in blocos) or 1
    x=x0
    for km,alt,cor in blocos:
        w=max(largura*km/total,0.7)
        h=max(altura*alt,0.9)
        pdf.set_fill_color(*cor)
        pdf.rect(x,base-h,max(w-0.15,0.55),h,'F')
        x+=w
        if x>x0+largura: break
    pdf.set_draw_color(203,213,225); pdf.set_line_width(0.15)
    pdf.line(x0,base,x0+largura,base)

def _tipo_curto_dia(estrutura):
    e = (estrutura or "").lower()
    if "prova" in e and "dia da prova" in e: return "PROVA"
    if "soltura" in e: return "soltura"
    if "limiar" in e or "tempo run" in e or "cruzeiro" in e: return "limiar"
    if "moderado" in e: return "moderado"
    if any(k in e for k in ("tiros", "fartlek", "forte", "vo2")): return "qualidade"
    if "longo" in e or "endurance" in e: return "longo"
    if "descanso" in e: return "descanso"
    return "leve"


def _finalizar_geracao_pdf(ficha, cod_validado, plano, pdf_bytes,
                           idioma="pt"):
    """Burn code, save plan, e-mail backup and return the PDF.

    Shared by PT and EN generation so post-purchase behavior
    (one-time code, 30-minute window, e-mail backup) is identical;
    only PDF language/units and e-mail language change.
    """
    perfil_info = plano["perfil_info"]
    avisos = plano["avisos"]
    zonas = plano["zonas"]
    semente_variacao = plano["semente_variacao"]
    semanas_totais = plano["semanas_totais"]
    ciclo_exibicao = plano["ciclo_exibicao"]
    dados_pdf = plano["dados_pdf"]
    data_prova = plano["data_prova"]
    # Marcar código como usado
    try:
        queimar_codigo_acesso(cod_validado, ficha.nome, _hash_ficha(ficha))
    except HTTPException:
        if idioma == "en":
            raise HTTPException(
                status_code=401,
                detail=("This code has already been used to generate "
                        "a plan. The 30-minute regeneration window "
                        "covers the same data; different data needs "
                        "a new code."))
        raise

    # Fase 0: memória do sistema — ficha (sem código), plano e
    # versão do motor salvos a cada geração. Falha aqui NUNCA
    # bloqueia a entrega do PDF.
    _funil = _funil_id_valido(getattr(ficha, "funil_id", ""))
    _plano_id = _fundacao_segura(
        "plano gerado", fundacao_store.salvar_plano_gerado,
        {
            "nome": ficha.nome, "distancia": ficha.distancia,
            "tempo_atual": ficha.tempo_atual, "tempo_alvo": ficha.tempo_alvo,
            "experiencia": ficha.experiencia,
            "volume_semanal": ficha.volume_semanal,
            "data_prova": ficha.data_prova,
            "dias_treino": ficha.dias_treino, "dia_longo": ficha.dia_longo,
            "dor_atual": getattr(ficha, "dor_atual", False),
            "idade": getattr(ficha, "idade", None),
            "anos_corrida": getattr(ficha, "anos_corrida", None),
            "fortalecimento": getattr(ficha, "fortalecimento", None),
            "lesao_12m": getattr(ficha, "lesao_12m", None),
            "maior_distancia": getattr(ficha, "maior_distancia", None),
            "regularidade": getattr(ficha, "regularidade", None),
            "metodologia_escolhida": getattr(ficha, "metodologia_escolhida", None),
            "horario_treino": getattr(ficha, "horario_treino", "06:00"),
            "perfil": perfil_info, "avisos": avisos,
        },
        {
            "zonas": zonas, "semente_variacao": semente_variacao,
            "semanas_totais": semanas_totais,
            "semanas_exibidas": ciclo_exibicao, "semanas": dados_pdf,
        },
        _funil,
        codigo_hash=hashlib.sha256(
            cod_validado.encode("utf-8")).hexdigest(),
        ficha_hash=_hash_ficha(ficha),
    )
    _fundacao_segura(
        "evento plano", fundacao_store.registrar_evento,
        _funil, "planilha_gerada", "gerador",
        {"distancia": ficha.distancia, "nivel": ficha.experiencia,
         "idioma": idioma}, {},
    )

    # A10 híbrido: PDF + .ics + link de re-download no e-mail do
    # comprador (o da venda), em thread — o download na tela não
    # espera SMTP. Sem venda (VIP/teste) ou sem SMTP configurado,
    # nada sai e nada quebra. Regeneração com PDF diferente na
    # janela de 30 min sai identificada como versão atualizada.
    try:
        _venda = codigos_store.buscar_venda_por_codigo(cod_validado)
        _email_compra = ((_venda or {}).get("email") or "").strip()
        if _email_compra and _config_email() is not None:
            _hash_pdf = hashlib.sha256(pdf_bytes).hexdigest()
            _hash_codigo = hashlib.sha256(
                cod_validado.encode("utf-8")).hexdigest()
            _anterior = _PDF_EMAIL_ENVIADO.get(_hash_codigo)
            if _anterior != _hash_pdf:
                _PDF_EMAIL_ENVIADO[_hash_codigo] = _hash_pdf
                try:
                    _h, _m = ficha.horario_treino.split(":")
                    from datetime import time as _time
                    if idioma == "en":
                        # Item 2: o anexo do e-mail EN é o calendário
                        # EN (mesmo idioma do PDF e do corpo do e-mail).
                        _ics = gerar_ics(
                            _treinos_do_plano(ficha, plano, "en"),
                            hora_inicio=_time(int(_h), int(_m)),
                            nome_calendario="Running Plan — Raul Romão",
                            prodid="-//Raul Romao//Running Plan//EN")
                    else:
                        _ics = gerar_ics(
                            _treinos_do_plano(ficha, plano),
                            hora_inicio=_time(int(_h), int(_m)))
                except Exception:
                    _ics = None
                _token = _token_redownload(_plano_id)
                _link = (f"https://raulromao.com.br/re-download/"
                         f"{_token}" if _token else None)
                threading.Thread(
                    target=enviar_pdf_por_email,
                    args=(_email_compra, ficha.nome, ficha.distancia,
                          data_prova, pdf_bytes),
                    kwargs={"ics_bytes": _ics,
                            "link_redownload": _link,
                            "atualizada": _anterior is not None,
                            "idioma": ((_venda or {}).get("idioma")
                                       or "pt")},
                    name="pdf-email", daemon=True).start()
    except Exception as exc:
        print(f"AVISO e-mail híbrido: {type(exc).__name__}")

    # O nome do arquivo vai no cabeçalho HTTP e precisa ser ASCII:
    # aqui os acentos do nome SÃO removidos (limpa_texto), só no
    # nome do arquivo — dentro do PDF os acentos são preservados.
    # B1 — nome sanitizado ([A-Za-z0-9_-], máx. 60) e entre aspas.
    _arquivo = (
        f"Personalized_Running_Plan_{_nome_arquivo_seguro(ficha.nome)}.pdf"
        if idioma == "en" else
        f"Planilha_RaulRomao_{_nome_arquivo_seguro(ficha.nome)}.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{_arquivo}"'}
    )


class _PlanilhaPDF(FPDF):
    """FPDF da planilha com rodape de paginacao (Fase 2, Lote 2 — E2).

    O layout aprovado previa rodape com pagina, mas o gerador usava
    FPDF puro e nenhuma pagina saia numerada. Rodape discreto (cinza,
    7,5 pt) em todas as paginas menos a capa: "Pagina X de Y".
    """

    def footer(self):
        if self.page_no() <= 1:
            return
        self.set_y(-13)
        self.set_font("Inter", "", 7.5)
        self.set_text_color(120, 130, 140)
        self.cell(0, 6, f"Página {self.page_no()} de {{nb}}",
                  align="C")
        self.set_text_color(0, 0, 0)


# ==========================================
# TRIAGEM DE SAÚDE C1 NA GERAÇÃO (publicada em 30/12/2026)
# ==========================================
# Porta única herdada do Lote 14 (Série 3): consentimento, triagem,
# motor, nessa ordem. A triagem roda na GERAÇÃO pós-compra, nunca no
# checkout. O modo vigente é o de TRIAGEM_GERACAO_MODO (render.yaml
# nasce com "ciencia", decisão do Raul de 30/12/2026 sobre a prévia
# revisada); sem a variável, o padrão do código é "desligada" e
# nada aqui muda o comportamento.

class _PedidoTriagem(BaseModel):
    respostas: triagem_saude.RespostasTriagem


def _resposta_avaliacao_triagem(respostas, idioma):
    avaliacao = triagem_saude.avaliar(respostas)
    return {
        **avaliacao,
        "orientacao": triagem_saude.orientacao(
            avaliacao["estado"], idioma),
        "perguntas": [
            {"id": p["id"], "pt": p["pt"], "en": p["en"],
             "curto": p["curto"], "short": p["short"]}
            for p in triagem_saude.PERGUNTAS_PARQ
        ],
        "condicoes": [
            {"id": c["id"], "pt": c["pt"], "en": c["en"],
             "curto": c["curto"], "short": c["short"]}
            for c in triagem_saude.CONDICOES
        ],
    }


@app.post("/triagem/avaliar")
def triagem_avaliar(pedido: _PedidoTriagem):
    """Avaliação ao vivo da triagem (PT): não toca no código de
    acesso nem gera nada; só classifica e orienta."""
    return _resposta_avaliacao_triagem(pedido.respostas, "pt")


@app.post("/en/triage/evaluate")
def triage_evaluate_en(pedido: _PedidoTriagem):
    """Live screening evaluation (EN mirror of /triagem/avaliar)."""
    _en_ou_404()
    return _resposta_avaliacao_triagem(pedido.respostas, "en")


def _porta_triagem_geracao(ficha, cod_validado, idioma):
    """A porta C1 dentro da geração: roda DEPOIS da validação do
    código e ANTES de montar o plano (e de queimar o código).

    Sem consentimento válido, nada é registrado (a coleta nem
    começa). Com consentimento, o registro é best-effort no padrão
    da fundação: falha de banco nunca bloqueia a entrega; quem
    bloqueia é o veredito, e só nos modos que seguram.
    """
    modo = triagem_saude.modo_triagem()
    if modo == "desligada":
        return
    respostas = ficha.triagem
    if respostas is None:
        if modo == "aviso":
            return
        raise HTTPException(
            status_code=422,
            detail=("Before generating, please answer the health "
                    "check in step 4. It takes about a minute and "
                    "exists for your safety."
                    if idioma == "en" else
                    "Antes de gerar, responda a checagem de saúde da "
                    "etapa 4. Ela leva cerca de um minuto e existe "
                    "para a sua segurança."))
    avaliacao = triagem_saude.avaliar(respostas)
    if avaliacao["estado"] != "SEM_CONSENTIMENTO":
        try:
            triagem_saude.registrar_triagem(
                cod_validado, respostas, avaliacao, idioma,
                ciclo_fim=str(ficha.data_prova or ""))
        except Exception:
            pass  # registro nunca bloqueia a entrega (padrão fundação)
    if not avaliacao["pode_gerar"]:
        raise HTTPException(
            status_code=409,
            detail=triagem_saude.orientacao(
                avaliacao["estado"], idioma))


def _gerar_planilha_pdf(ficha: FichaAluno, idioma_forcado=None):
    idioma = idioma_forcado or "pt"
    if ficha.idade is None:
        raise HTTPException(
            status_code=422,
            detail=("Please enter your age: the Personalized "
                    "Running Plan is for runners 18 and over."
                    if idioma == "en" else
                    "Informe a idade: a Planilha Personalizada é "
                    "para maiores de 18 anos."))
    # Validar o código uma única vez, antes de gerar o PDF. O nome vai
    # junto (M1): dentro da janela de 30 min, só o mesmo atleta regenera.
    try:
        cod_validado = validar_codigo_acesso(
            ficha.codigo_acesso, ficha.nome)
    except HTTPException:
        if idioma == "en":
            raise HTTPException(
                status_code=401,
                detail=("Invalid or already used access code. "
                        "Check the code you received after purchase."))
        raise

    # Porta C1: com o modo ligado, a triagem decide antes de o
    # motor montar qualquer plano e antes de o código queimar.
    _porta_triagem_geracao(ficha, cod_validado, idioma)

    try:
        plano = _montar_dados_plano(ficha, cod_validado)
        zonas = plano["zonas"]
        p_Z1, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6, p_Alvo = (
            zonas["Z1"], zonas["Z2"], zonas["Z3"], zonas["Z4"],
            zonas["Z5"], zonas["Z6"], zonas["Alvo"],
        )
        data_prova = plano["data_prova"]
        semanas_totais = plano["semanas_totais"]
        polimento_semanas = plano["polimento_semanas"]
        perfil_info = plano["perfil_info"]
        avisos = plano["avisos"]
        ciclo_exibicao = plano["ciclo_exibicao"]
        aviso_ciclo_longo = plano["aviso_ciclo_longo"]
        semente_variacao = plano["semente_variacao"]
        dados_pdf = plano["dados_pdf"]

        # Sale language decides the PDF: EN purchase (or the EN
        # generation form) gets the EN PDF in miles; PT purchase
        # keeps the PT PDF byte-for-byte path below.
        if idioma_forcado is None:
            try:
                _venda_idioma = codigos_store.buscar_venda_por_codigo(
                    cod_validado)
                idioma = ((_venda_idioma or {}).get("idioma")
                          or "pt")
            except Exception:
                idioma = "pt"
        if idioma == "en":
            from gerar_pdf_en import (
                adaptar_plano_real, gerar_pdf_en_bytes)
            pdf_bytes = gerar_pdf_en_bytes(adaptar_plano_real(
                plano, ficha, _blocos_enxutos,
                _blocos_grafico_treino,
                itens_estrategia=_itens_estrategia_finais(ficha)))
            return _finalizar_geracao_pdf(
                ficha, cod_validado, plano, pdf_bytes, "en")

        # =======================
        # GERAÇÃO SEGURA DO PDF COM IDENTIDADE VISUAL COMPLETA
        # =======================
        # fpdf2 + fontes Unicode (sistema Archivo/Inter desde 01/01/2027;
        # DejaVu aposentada neste PDF): os acentos vão direto para o
        # PDF, sem limpa_texto. As fontes ficam em fonts/ no repositório
        # como .b64 (o .ttf é binário e é gerado na primeira execução).
        # No fpdf2 2.8.x, add_font NÃO tem parâmetro `uni`.
        _fonts_dir = _garantir_fontes()
        pdf = _PlanilhaPDF()
        pdf.add_font("DejaVu", "", os.path.join(_fonts_dir, "DejaVuSans.ttf"))
        pdf.add_font("DejaVu", "B", os.path.join(_fonts_dir, "DejaVuSans-Bold.ttf"))
        pdf.add_font("Inter", "", os.path.join(_fonts_dir, "Inter-Regular.ttf"))
        pdf.add_font("Inter", "B", os.path.join(_fonts_dir, "Inter-Bold.ttf"))
        pdf.add_font("Archivo", "", os.path.join(_fonts_dir, "Archivo-Bold.ttf"))
        pdf.add_font("Archivo", "B", os.path.join(_fonts_dir, "Archivo-ExtraBold.ttf"))
        pdf.set_auto_page_break(auto=True, margin=15)
        # CAPA + CARTA (aperfeicoamento 12/12): primeira pagina do ciclo
        pdf.add_page()
        pdf.set_fill_color(11, 42, 74)
        pdf.rect(0, 0, 210, 297, 'F')
        pdf.set_text_color(0, 174, 239)
        pdf.set_font("Archivo", 'B', 13)
        pdf.set_y(38)
        pdf.cell(0, 8, "RAUL ROMÃO ASSESSORIA ESPORTIVA", new_x="LMARGIN", new_y="NEXT", align='C')
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Archivo", 'B', 27)
        pdf.ln(10)
        pdf.multi_cell(0, 13, "Sua planilha\nde corrida", align='C')
        pdf.set_font("Archivo", '', 14)
        pdf.ln(4)
        pdf.multi_cell(0, 8, f"{ficha.nome}\n{ficha.distancia} · prova em {data_prova.strftime('%d/%m/%Y')}\n{semanas_totais} semanas · perfil {perfil_info['perfil_nome']}", align='C')
        pdf.ln(14)
        pdf.set_x(25)
        pdf.set_font("Inter", '', 11)
        carta = (
            "Olá! Este é o seu ciclo específico, montado a partir do seu momento: "
            "seus dias reais, seu tempo atual, seu volume e suas travas de segurança. "
"As zonas nascem do seu condicionamento de hoje. Siga os dias leves leves de verdade, "
            "proteja a véspera do longo e, se a dor aparecer, reduza e procure avaliação "
            "profissional. Boa prova!\n\n"
            "Como ler cada treino: distância e intensidade, depois Pace em min/km e "
            "Velocidade em km/h para a esteira. Cada treino de qualidade tem só "
            "aquecimento, parte principal e desaquecimento. Nos tiros, o descanso vem "
            "escrito com tempo e como descansar: parado ou caminhando, ou trotando "
            "leve no pace do leve indicado.\n\n"
            "Raul Romão — treinador de corrida, já fiz diversas maratonas\nCREF 12582-G/GO"
        )
        pdf.multi_cell(160, 6.5, carta, align='L')
        pdf.add_page()
        
        # Faixa Preta do Cabeçalho
        pdf.set_fill_color(13, 13, 13)
        pdf.rect(0, 0, 210, 36, 'F')
        
        # Tentativa de carregar a Logo
        try:
            pdf.image("RAUL ROMÃO PNG 2.png", x=46, y=3, w=118)
            pdf.ln(36)
        except Exception:
            pdf.set_y(15)
            pdf.set_font("Archivo", 'B', 20)
            pdf.set_text_color(0, 174, 239)
            pdf.cell(0, 10, "RAUL ROMÃO ASSESSORIA ESPORTIVA", new_x="LMARGIN", new_y="NEXT", align='C')
            pdf.ln(25)
        
        # Dados do Atleta
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 12)
        pdf.set_text_color(0, 174, 239)
        pdf.cell(0, 5.8, "DADOS DO ATLETA:", new_x="LMARGIN", new_y="NEXT", align='L')

        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", '', 9.5)
        pdf.set_text_color(40, 40, 40)
        _forca_rotulo = {"nao": "não faz", "vezes": "às vezes", "1x": "1x/semana",
                         "2x_mais": "2x/semana ou mais"}.get(
                             getattr(ficha, "fortalecimento", None), "não informado")
        _idade_txt = f" · {ficha.idade} anos" if getattr(ficha, "idade", None) else ""
        # Dados completos do atleta (Raul 16/12): abertura rica e
        # organizada, sem recomendacao repetida.
        info_atleta = (
            f"Nome: {ficha.nome}{_idade_txt}\n"
            f"Prova/objetivo: {ficha.distancia} em {data_prova.strftime('%d/%m/%Y')} · "
            f"tempo atual {_tempo_legivel(ficha.tempo_atual)} · meta {_tempo_legivel(ficha.tempo_alvo)}\n"
            f"Nível: {ficha.experiencia} · perfil {perfil_info['perfil_nome']}\n"
            f"Volume atual: {ficha.volume_semanal} km/semana · {len(ficha.dias_treino)} dias/semana "
            f"({', '.join(ficha.dias_treino)}) · longo no {ficha.dia_longo}\n"
            f"Ciclo: {plano['inicio_ciclo'].strftime('%d/%m/%Y')} a {data_prova.strftime('%d/%m/%Y')} · "
            f"{semanas_totais} semanas (polimento de {polimento_semanas}, contando a semana da prova) · "
            f"força atual: {_forca_rotulo}"
        )
        pdf.multi_cell(0, 4.9, info_atleta, border=1, align='L')
        pdf.ln(1.8)
        # AVISO IMPORTANTE em cor destacada (pedido do Raul 13/12):
        # caixa âmbar com borda, logo no topo, impossível de passar batido.
        _avisos_topo = []
        if perfil_info["travas"]:
            _avisos_topo.append("Ajuste de segurança: " + "; ".join(perfil_info["travas"]) + ".")
        _avisos_topo.extend(
            a for a in avisos
            if not (aviso_ciclo_longo
                    and a.startswith("Ciclo maior que 24 semanas")))
        if aviso_ciclo_longo:
            _avisos_topo.append(
                "Ciclo maior que 24 semanas: esta planilha cobre as 24 primeiras semanas "
                f"({plano['inicio_ciclo'].strftime('%d/%m/%Y')} a {plano['fim_exibicao'].strftime('%d/%m/%Y')}), "
                "SEM o polimento e SEM a semana da prova. A partir de "
                f"{plano['data_novo_ciclo'].strftime('%d/%m/%Y')} gere o novo ciclo com um novo código."
            )
        _avisos_topo.append(
            "Dia leve é leve de verdade e a véspera do longo é protegida. "
            "Dor que altera a passada, dor no peito, tontura ou palpitação: pare e procure avaliação profissional."
        )
        pdf.set_x(pdf.l_margin)
        pdf.set_fill_color(254, 243, 199)
        pdf.set_draw_color(217, 119, 6)
        pdf.set_line_width(0.7)
        pdf.set_text_color(146, 64, 14)
        pdf.set_font("Inter", 'B', 9.5)
        pdf.cell(0, 5.4, "  AVISO IMPORTANTE — LEIA ANTES DE TREINAR", new_x="LMARGIN", new_y="NEXT", fill=True, border='LTR', align='L')
        pdf.set_font("Inter", '', 8.5)
        pdf.set_text_color(120, 53, 15)
        for _av in _avisos_topo:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(0, 4.3, f"  • {_av}", fill=True, border='LR', align='L')
        pdf.set_x(pdf.l_margin)
        pdf.cell(0, 1.2, "", new_x="LMARGIN", new_y="NEXT", fill=True, border='LBR')
        pdf.set_line_width(0.2)
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        pdf.ln(1.8)

        # Zonas de Treinamento Coloridas
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 11)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 6.5, "SEUS RITMOS — PACE E VELOCIDADE P/ ESTEIRA:", new_x="LMARGIN", new_y="NEXT", align='L')
        
        zonas_linhas = [
            ("Z1 Desaquecimento", p_Z1, (134, 239, 172), (20, 83, 45)),
            ("Z2 Leve / Longo", p_Z2, (74, 222, 128), (20, 83, 45)),
            ("Z3 Moderado", p_Z3, (253, 224, 71), (113, 63, 18)),
            ("Z4 Limiar", p_Z4, (251, 191, 36), (120, 53, 15)),
            ("Z5 Forte", p_Z5, (248, 113, 113), (127, 29, 29)),
            ("Z6 Tiro curto", p_Z6, (239, 68, 68), (255, 255, 255)),
            ("Ritmo de prova", p_Alvo, (56, 189, 248), (12, 74, 110)),
        ]
        pdf.set_font("Inter", 'B', 9)
        for nome_z, pace_z, cor_fundo, cor_texto in zonas_linhas:
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(*cor_fundo)
            pdf.set_text_color(*cor_texto)
            pdf.cell(48, 5.2, f" {nome_z}", border=1, fill=True, align='L')
            pdf.cell(142, 5.2, f" {_pace_velocidade_texto(pace_z)}", border=1, fill=True, new_x="LMARGIN", new_y="NEXT", align='L')
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", '', 8.5)
        pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(0, 4.4, "O limiar (Z4) nasce do seu tempo atual; o ritmo de prova é a meta do ciclo — não force o limiar no ritmo de prova.", align='L')
        pdf.ln(2)

        # Texto da forca calculado ANTES do grafico (Fase 2, Lote 2
        # — E7): grafico + titulo + caixa de forca sao tratados como
        # um bloco so na decisao de quebra, medindo a caixa de verdade
        # (dry-run) em vez do chute fixo antigo (y > 200).
        _forca = getattr(ficha, "fortalecimento", None)
        _modulo_forca = modulo_forca_cerebro(ficha)
        if _forca == "2x_mais":
            _txt_forca = ("Você declarou força 2x/semana ou mais: mantenha, longe do dia de qualidade "
                          "e da véspera do longo. " + _modulo_forca["texto"])
        elif _forca == "1x":
            _txt_forca = ("Você declarou força 1x/semana: mantenha esse dia e, se sobrar energia na base, "
                          "some a segunda sessão do módulo. " + _modulo_forca["texto"])
        else:
            _txt_forca = _modulo_forca["texto"] + " Dor articular não é meta."
        pdf.set_font("Inter", '', 9)
        _alt_forca = pdf.multi_cell(0, 4.9, _txt_forca, dry_run=True,
                                    output="HEIGHT")

        # Gráfico (com quebra de página se necessário), em memória
        # (BytesIO). Se a geração falhar, o erro fica no log e o PDF
        # avisa no lugar do gráfico — nada de falha silenciosa (F13).
        try:
            grafico_buf = gerar_grafico_bytes(dados_pdf)
            if pdf.get_y() + 61 + 5.8 + _alt_forca + 3 > 282:
                pdf.add_page()
            pdf.set_x(pdf.l_margin)
            pdf.image(grafico_buf, x=pdf.l_margin+11, y=pdf.get_y(), w=168)
            pdf.ln(61)
        except Exception as e:
            print(f"ERRO ao gerar o gráfico de evolução: {e!r}")
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Inter", '', 9)
            pdf.set_text_color(150, 25, 25)
            pdf.cell(0, 6, "Gráfico de evolução indisponível nesta geração.", new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)
            pdf.ln(4)
        
        # Forca por frequencia declarada, UMA vez abaixo do
        # grafico, com o TEXTO ANTIGO de umas tres versoes atras
        # (commit 9c7c893), nessa cor e nessa posicao (Raul
        # 16/12 19:04): titulo azul-marinho sem fundo e texto
        # cinza em caixa branca de borda fina, branquinho/
        # transparente, sem amarelo. Nao repete nas semanas
        # nem no final.
        # Se o grafico caiu no caminho de excecao (altura diferente),
        # re-checa: titulo + caixa de forca nao abrem no pe da pagina.
        if pdf.get_y() + 5.8 + _alt_forca + 3 > 282:
            pdf.add_page()
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 10)
        pdf.set_text_color(11, 42, 74)
        pdf.cell(0, 5.8, "FORÇA NA SEMANA:", new_x="LMARGIN", new_y="NEXT", align='L')
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", '', 9)
        pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(0, 4.9, _txt_forca, border=1, align='L')
        pdf.ln(3)
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        # Listagem dos Treinos
        # Abertura limpa (Raul 16/12): logo/dados/grafico ficam
        # nas paginas de abertura; as semanas comecam SEMPRE em
        # pagina propria, mesmo sobrando espaco em branco.
        pdf.add_page()
        _comb_alvo_anterior = 0
        for sem_info in dados_pdf:
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Inter", 'B', 10.5)
            pdf.set_fill_color(45, 45, 45)
            pdf.set_text_color(255, 255, 255)
            _ini = sem_info.get("inicio_semana")
            _datas = f" | {_ini.strftime('%d/%m/%Y')} a {(_ini + timedelta(days=6)).strftime('%d/%m/%Y')}" if _ini else ""
            cab_sem = f" SEMANA {sem_info['semana']} — {sem_info['fase']} | Volume: {fmt_km(sem_info['volume'])} km{_datas}"
            # Nunca deixar o cabecalho da semana orfao no pe da
            # pagina: precisa caber cabecalho + intencao +
            # distribuicao + primeiro cartao. Com o cartao inteiro
            # (E1), a guarda antiga (y > 235) nao bastava: o bloco
            # do cabecalho cabia e o primeiro cartao ia sozinho
            # para a pagina seguinte. Agora a altura REAL do
            # primeiro cartao entra na conta (Fase 2, Lote 2 — E1b).
            _alt_primeiro = 0.0
            if sem_info['treinos']:
                _tr0 = sem_info['treinos'][0]
                _linhas0 = _blocos_enxutos(
                    _tr0['Estrutura'], _tr0['Treino'], p_Z2,
                    p_z6=p_Z6, fase=sem_info.get('fase'), p_z5=p_Z5)
                _alt_primeiro = 8.6 + 1.1
                for _lt0 in _linhas0:
                    pdf.set_font("Inter",
                                 'B' if _lt0.endswith(':') else '', 9)
                    pdf.set_x(pdf.l_margin)
                    _alt_primeiro += pdf.multi_cell(
                        0, 4.9, f"  {_lt0}", dry_run=True,
                        output="HEIGHT")
            if pdf.get_y() > 235 or (
                    _alt_primeiro
                    and pdf.get_y() + 22 + _alt_primeiro > 282
                    and 22 + _alt_primeiro <= 268):
                pdf.add_page()
            pdf.cell(0, 6.6, cab_sem, new_x="LMARGIN", new_y="NEXT", fill=True, align='L')
            if sem_info.get("intencao"):
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Inter", '', 8.5)
                pdf.set_fill_color(254, 249, 195)
                pdf.set_text_color(113, 63, 18)
                pdf.cell(0, 5.0, f" {sem_info['intencao']}", new_x="LMARGIN", new_y="NEXT", fill=True, align='L')
            _dist_txt = (sem_info.get("resumo_8020") or {}).get("distribuicao_texto")
            if _dist_txt:
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Inter", '', 8)
                pdf.set_fill_color(241, 245, 249)
                pdf.set_text_color(71, 85, 105)
                pdf.cell(0, 4.6, f" Distribuição da semana: {_dist_txt}",
                         new_x="LMARGIN", new_y="NEXT", fill=True, align='L')

            _resumo_sem = sem_info.get("resumo_8020") or {}
            # Combustivel so aparece quando a meta MUDA (progressao
            # real), nao o mesmo texto verbatim toda semana.
            _comb = _resumo_sem.get("combustivel_longo") or {}
            _alvo_g = _comb.get("alvo_g_h") or 0
            if _alvo_g and _alvo_g != _comb_alvo_anterior:
                pdf.set_x(pdf.l_margin); pdf.set_font("Inter", '', 7.8)
                pdf.set_fill_color(236, 253, 245); pdf.set_text_color(6, 78, 59)
                pdf.multi_cell(0, 4.2, f" Combustível do longo: mire ~{_alvo_g} g/h de carboidrato, só o que tolerar e já tiver testado.", fill=True, align='L')
            _comb_alvo_anterior = _alvo_g or _comb_alvo_anterior
            pdf.set_text_color(0, 0, 0)
            for tr in sem_info['treinos']:
                _linhas_tr = _blocos_enxutos(tr['Estrutura'], tr['Treino'], p_Z2, p_z6=p_Z6, fase=sem_info.get('fase'), p_z5=p_Z5)
                # Cartao inteiro na mesma pagina (Fase 2, Lote 2 —
                # E1): estima a altura real do cartao (cabecalho +
                # linhas medidas em dry-run + fecho) e quebra ANTES
                # se ele nao cabe aqui mas cabe numa pagina inteira.
                # Cartao maior que uma pagina (raro) continua fluindo.
                _alt_cartao = 8.6 + 1.1
                for _lt in _linhas_tr:
                    pdf.set_font("Inter", 'B' if _lt.endswith(':') else '', 9)
                    pdf.set_x(pdf.l_margin)
                    _alt_cartao += pdf.multi_cell(
                        0, 4.9, f"  {_lt}", dry_run=True, output="HEIGHT")
                if pdf.get_y() > 268 or (
                        pdf.get_y() + _alt_cartao > 282
                        and _alt_cartao <= 268):
                    pdf.add_page()
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Inter", 'B', 9.5)
                pdf.set_fill_color(224, 242, 254)
                # P0: cartão de 0 km vira Descanso no cabeçalho.
                vol_txt = ("Descanso" if tr['Treino'].strip().startswith("0")
                           else tr['Treino'].replace("km", " km"))
                _y_cab = pdf.get_y()
                _dia_base = tr['Dia'].split(' —')[0]
                _data_tr = ""
                if sem_info.get("inicio_semana") and _dia_base in dias_semana_ordem:
                    _data_tr = " " + (sem_info["inicio_semana"] + timedelta(days=dias_semana_ordem[_dia_base])).strftime("%d/%m")
                pdf.cell(104, 8.6, f" {tr['Dia']}{_data_tr} — {vol_txt}", fill=True, align='L', border='LT')
                pdf.set_fill_color(255, 255, 255)
                pdf.cell(86, 8.6, "", new_x="LMARGIN", new_y="NEXT", fill=True, border='TR')
                _desenhar_grafico_treino_mini(pdf, tr['Estrutura'], pdf.l_margin+124, _y_cab+1.2)
                for linha in _linhas_tr:
                    pdf.set_x(pdf.l_margin)
                    pdf.set_font("Inter", 'B' if linha.endswith(':') else '', 9)
                    pdf.multi_cell(0, 4.9, f"  {linha}", align='L', border='LR')
                pdf.set_x(pdf.l_margin)
                pdf.cell(0, 1.1, "", new_x="LMARGIN", new_y="NEXT", border='LBR')
            pdf.ln(2.2)

        # Resumo do ciclo em grade (paisagem): dias lado a lado.
        pdf.add_page(orientation='L')
        pdf.set_fill_color(13, 13, 13)
        pdf.rect(0, 0, 297, 22, 'F')
        pdf.set_y(6)
        pdf.set_font("Archivo", 'B', 13)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(0, 8, "RESUMO DO CICLO — TODAS AS SEMANAS", new_x="LMARGIN", new_y="NEXT", align='C')
        pdf.ln(6)
        dias_grade = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
        larg = (297 - 20 - 22) / 7
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 8)
        pdf.set_fill_color(11, 42, 74)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(22, 6, "Semana", border=1, fill=True, align='C')
        for d in dias_grade:
            pdf.cell(larg, 6, d, border=1, fill=True, align='C')
        pdf.ln()
        for sem_info in dados_pdf:
            if pdf.get_y() > 192:
                pdf.add_page(orientation='L')
            por_dia = {tr['Dia'].split(' —')[0]: tr for tr in sem_info['treinos']}
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Inter", 'B', 7.5)
            pdf.set_fill_color(224, 242, 254)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(22, 7.6, f"S{sem_info['semana']} · {fmt_km(sem_info['volume'])}km", border=1, fill=True, align='C')
            pdf.set_font("Inter", '', 7.5)
            for d in dias_grade:
                tr = por_dia.get(d)
                if not tr or tr['Treino'].startswith("0"):
                    pdf.set_fill_color(241, 245, 249)
                    pdf.cell(larg, 7.6, "Descanso", border=1, fill=True, align='C')
                else:
                    tipo = _tipo_curto_dia(tr['Estrutura'])
                    pdf.set_fill_color(*((254, 249, 195) if tipo in ("qualidade", "limiar", "moderado")
                                         else (220, 252, 231) if tipo in ("longo", "PROVA")
                                         else (255, 255, 255)))
                    rotulo_grade = (tr['Treino'].replace('km', ' km')
                                    if tipo == "PROVA" else
                                    f"{tr['Treino'].replace('km', ' km')} {tipo}")
                    pdf.cell(larg, 7.6, rotulo_grade, border=1, fill=True, align='C')
            pdf.ln()

        # Avisos finais TODOS numa pagina so, na ULTIMA pagina
        # (Raul 16/12 19:04): quebra obrigatoria antes, sem
        # comecar colado no fim da ultima semana e sem espalhar.
        # O resumo do ciclo vem antes; entrega/calendario,
        # estrategia, seguranca e checklist fecham o material.
        pdf.add_page()
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Archivo", 'B', 13)
        pdf.set_text_color(11, 42, 74)
        pdf.cell(0, 8, "AVISOS FINAIS", new_x="LMARGIN", new_y="NEXT", align='L')
        pdf.ln(1)
        # Entrega do ciclo: calendário e relógio (mesmo ciclo do PDF)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 10)
        pdf.set_text_color(11, 42, 74)
        pdf.cell(0, 6.5, "LEVE ESTE CICLO PARA O CALENDÁRIO E O RELÓGIO:", new_x="LMARGIN", new_y="NEXT", align='L')
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", '', 8.5)
        pdf.set_text_color(50, 50, 50)
        texto_entrega_pdf = (
            "Na mesma página em que você gerou esta planilha, com o mesmo código e nome, você baixa sem gastar outro código "
            "o mesmo ciclo deste PDF em outros formatos: "
            "(1) o calendário do ciclo (.ics, com lembrete) para Google Calendar/Apple/Outlook; "
            "(2) os arquivos de treino Garmin (.FIT) — copie via USB para a pasta GARMIN/NewFiles do relógio e confira os passos antes de correr "
            "(o Garmin Connect não importa treino planejado por arquivo; a compatibilidade varia por modelo/firmware); "
            "(3) a folha guiada COROS, com a ordem, duração e pace de cada passo para montar no app/Training Hub e sincronizar "
            "(a COROS não importa arquivo de treino planejado — por isso é folha de montagem, não arquivo). "
            "É o ciclo específico que você comprou, só em outro formato."
        )
        pdf.multi_cell(0, 4.6, texto_entrega_pdf, border=1, align='L')

        # Estratégia de prova e contingência (mental/comportamental enxuto)
        pdf.ln(3)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 10)
        pdf.set_text_color(11, 42, 74)
        pdf.cell(0, 6.5, "ESTRATÉGIA DE PROVA, SONO E CONTINGÊNCIA:", new_x="LMARGIN", new_y="NEXT", align='L')
        # Bloco 2 (F-ED1/F-ED3): itens da fonte única, um parágrafo
        # por item — rótulo em negrito + corpo em caixa, com respiro
        # entre itens. Antes era um bloco único denso com o rótulo
        # duplicado na abertura de dois itens.
        for _rotulo, _corpo in _itens_estrategia_finais(ficha):
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Inter", 'B', 8.5)
            pdf.set_text_color(11, 42, 74)
            pdf.cell(0, 4.6, f"{_rotulo}:", new_x="LMARGIN",
                     new_y="NEXT", align='L')
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Inter", '', 8.5)
            pdf.set_text_color(50, 50, 50)
            pdf.multi_cell(0, 4.6, _corpo, border=1, align='L')
            pdf.ln(1.2)

        # Orientações Finais e Alertas (Rodapé de Segurança)
        pdf.ln(3)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 10)
        pdf.set_text_color(180, 25, 25)
        pdf.cell(0, 6.5, "ORIENTAÇÕES DE SEGURANÇA E SINAIS DE ALERTA DURANTE O TREINO:", new_x="LMARGIN", new_y="NEXT", align='L')

        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", '', 8.5)
        pdf.set_text_color(50, 50, 50)
        texto_final_pdf = (
            "- O que costuma ser esperado: respiração ofegante proporcional ao ritmo da sessão, fadiga e/ou "
            "queimação muscular temporária em treinos de limiar e tiros, e leve rigidez muscular inicial que cede com o aquecimento.\n"
            "- Quando redobrar a atenção: palpitações anormais, dor ou aperto no peito, tontura, mal-estar súbito, "
            "ou dores articulares/musculares agudas ou recorrentes que alteram a sua biomecânica/passada.\n"
            "- Nestes casos de alerta: interrompa ou adapte o treino e procure avaliação de um médico, fisioterapeuta e "
            "do seu profissional de educação física. O lastro fisiológico leva tempo para se adaptar. Respeite as cargas."
        )
        pdf.multi_cell(0, 4.6, texto_final_pdf, border=1, align='L')


        # Material extra de valor: checklist de prontidão (sem assessoria).
        pdf.ln(3)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Inter", 'B', 10); pdf.set_text_color(11, 42, 74)
        pdf.cell(0, 6.5, "CHECKLIST SEMANAL DE PRONTIDÃO:", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Inter", '', 8.5); pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(0, 4.6, "Antes do treino de qualidade e do longo, marque mentalmente: sono suficiente; dor que não altera a passada; PSE dos leves realmente leve; combustível testado no longo anterior; tênis/roupa e rota definidos. Se dois sinais estiverem ruins, reduza o treino do dia e não compense depois. Este checklist ajuda você a executar o ciclo; ele não substitui avaliação profissional nem promete adaptação individual.\n\nNa véspera da prova: número de peito, tênis, combustível já treinado, horário de acordar, café da manhã conhecido e ritmo dos primeiros quilômetros controlado.", border=1)
        # Converte o PDF para envio (fpdf2: output() sem argumentos
        # devolve bytearray; o `dest='S'` antigo está depreciado).
        pdf_bytes = bytes(pdf.output())
        
        return _finalizar_geracao_pdf(
            ficha, cod_validado, plano, pdf_bytes, idioma)

    except HTTPException as he:
        raise he
    except Exception as _exc_geracao:
        # Erro interno NUNCA vaza para o comprador: log com traceback
        # e id de correlação; cliente recebe mensagem humana. O código
        # só é queimado depois do PDF pronto, então falha aqui não
        # gasta o código do comprador.
        import traceback as _tb
        _cid = secrets.token_hex(4)
        print(f"ERRO gerar_planilha_pdf [{_cid}]:\n{_tb.format_exc()}")
        # B-5 (30/12/2026): a geração é o terceiro sumidouro de
        # erro — o traceback dela também vira registro na tabela
        # (origem "geracao"), pra tabela ser a fonte ÚNICA da
        # evidência e não sobrar erro só no log. O código de
        # suporte do comprador (_cid) e a resposta não mudam.
        _registrar_erro_sistema(
            _exc_geracao, origem="geracao",
            rota="(geração de planilha)",
            mensagem=f"suporte {_cid}: {_exc_geracao}")
        raise HTTPException(
            status_code=500,
            detail=(
                "We could not generate your plan right now. Your "
                "code was NOT spent - try again in a few minutes. "
                "If it persists, message WhatsApp support with "
                f"support code {_cid}."
                if idioma == "en" else
                "Não conseguimos gerar sua planilha agora. Seu código "
                "NÃO foi gasto — tente de novo em alguns minutos. Se "
                f"persistir, chame no WhatsApp informando o código de "
                f"suporte {_cid}."
            ),
        )



@app.post("/gerar_planilha")
def gerar_planilha_pdf(ficha: FichaAluno):
    return _gerar_planilha_pdf(ficha)


# ==========================================
# EN POST-PURCHASE GENERATION (mirrors PT form, miles at the edge)
# ==========================================
class FichaAlunoEN(BaseModel):
    access_code: str = Field(max_length=32)
    name: str = Field(max_length=80)
    goal: Literal["5k", "10k", "15k", "half", "marathon"]
    race_date: str
    current_time: str
    goal_time: str
    experience: Literal["beginner", "intermediate", "advanced"]
    weekly_miles: float = Field(ge=3, le=125)
    training_days: list[Literal["Mon", "Tue", "Wed", "Thu", "Fri",
                                "Sat", "Sun"]]
    long_day: Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    current_pain: bool = False
    age: int = Field(ge=10, le=90)
    years_running: Literal["starting", "under_6m", "6m_2y",
                           "2y_5y", "over_5y"] | None = None
    strength: Literal["none", "sometimes", "once",
                      "twice_plus"] | None = None
    injury_12m: Literal["none", "returned",
                        "current_pain"] | None = None
    longest_distance: Literal["up_to_3_11mi", "6_21mi",
                              "9_32_13_11mi",
                              "marathon_plus"] | None = None
    regularity: Literal["returning", "half",
                        "almost_all"] | None = None
    longest_session_miles: float | None = Field(
        default=None, ge=0.6, le=37.3)
    pain_type: Literal["none", "tendon", "focal_bone", "muscle",
                       "other"] | None = None
    pain_scale: int | None = Field(default=None, ge=0, le=10)
    race_heat: Literal["mild", "hot", "very_hot"] | None = None
    # Fase 1, Lote 2 (L6/L7): same optional fields as PT.
    terrain: Literal["flat", "rolling", "hilly", "treadmill"] | None = None
    max_session_minutes: int | None = Field(default=None, ge=20, le=300)
    max_long_minutes: int | None = Field(default=None, ge=20, le=400)
    recent_break: Literal["none", "up_to_7d", "7_14d",
                          "over_14d", "illness"] | None = None
    workout_time: str = Field(default="06:00", max_length=5)
    # Health screening C1 (published 2026-12-30): same optional
    # payload as PT; the generation gate enforces it only when
    # TRIAGEM_GERACAO_MODO is on.
    triage: triagem_saude.RespostasTriagem | None = None
    # Lote Correções do Funil (30/12/2026, brecha B-4): o funil do
    # visitante EN — espelho do FichaAluno PT. Sem este campo, o
    # modelo EN descartava o funil_id que a página já guarda
    # (funilIdEN) e o evento planilha_gerada EN nascia sem funil,
    # sempre. Não entra no _hash_ficha (desenho C1): é ligação de
    # medição, não prescrição — o plano não muda um bit.
    funil_id: str = Field(default="", max_length=64)

    @field_validator("age")
    @classmethod
    def _age_adult(cls, v):
        if v < 18:
            raise ValueError(
                "The Personalized Running Plan is for runners 18 "
                "and over.")
        return v

    @field_validator("access_code")
    @classmethod
    def _code_not_empty(cls, v):
        if not (v or "").strip():
            raise ValueError(
                "Enter the access code you received after purchase.")
        return v.strip()

    @field_validator("name")
    @classmethod
    def _name_minimum(cls, v):
        if len((v or "").strip()) < 2:
            raise ValueError(
                "Enter the athlete's name (at least 2 characters).")
        return (v or "").strip()


_EN_EXPERIENCE = {
    "beginner": "Iniciante (Completar a Prova)",
    "intermediate": "Intermediário (Melhorar Tempo)",
    "advanced": "Avançado (Alta Performance)",
}
_EN_INJURY = {"none": "nao", "returned": "voltou",
              "current_pain": "com_dor"}
_EN_LONGEST = {"up_to_3_11mi": "ate_5km", "6_21mi": "10km",
               "9_32_13_11mi": "15_21km",
               "marathon_plus": "maratona_mais"}
_EN_REGULARITY = {"returning": "parado", "half": "metade",
                  "almost_all": "quase_todas"}
_EN_PAIN_TYPE = {"none": "nenhuma", "tendon": "tendinea",
                 "focal_bone": "ossea_focal", "muscle": "muscular",
                 "other": "outra"}
_EN_HEAT = {"mild": "ameno", "hot": "quente",
            "very_hot": "muito_quente"}
_EN_BREAK = {"none": "nenhuma", "up_to_7d": "ate_7d",
             "7_14d": "7_14d", "over_14d": "mais_14d",
             "illness": "doenca"}
_EN_TERRAIN = {"flat": "plano", "rolling": "ondulado",
               "hilly": "montanhoso", "treadmill": "esteira"}


def _ficha_pt_da_en(dados: FichaAlunoEN) -> FichaAluno:
    """Miles at the edge, km inside the engine (same plan as PT)."""
    from i18n_en import mi_to_km
    return FichaAluno(
        codigo_acesso=dados.access_code,
        nome=dados.name,
        distancia=_EN_GOAL[dados.goal],
        tempo_atual=dados.current_time,
        tempo_alvo=dados.goal_time,
        experiencia=_EN_EXPERIENCE[dados.experience],
        volume_semanal=max(5, min(200, round(
            mi_to_km(float(dados.weekly_miles))))),
        data_prova=dados.race_date,
        dias_treino=[_EN_DAY[d] for d in dados.training_days],
        dia_longo=_EN_DAY[dados.long_day],
        dor_atual=dados.current_pain,
        idade=dados.age,
        anos_corrida=_EN_YEARS.get(dados.years_running or ""),
        fortalecimento=_EN_STRENGTH.get(dados.strength or ""),
        lesao_12m=_EN_INJURY.get(dados.injury_12m or ""),
        maior_distancia=_EN_LONGEST.get(
            dados.longest_distance or ""),
        regularidade=_EN_REGULARITY.get(dados.regularity or ""),
        maior_sessao_30d_km=(
            round(mi_to_km(float(dados.longest_session_miles)), 1)
            if dados.longest_session_miles else None),
        tipo_dor=_EN_PAIN_TYPE.get(dados.pain_type or ""),
        dor_escala=dados.pain_scale,
        calor_prova=_EN_HEAT.get(dados.race_heat or ""),
        pausa_recente=_EN_BREAK.get(dados.recent_break or ""),
        terreno=_EN_TERRAIN.get(dados.terrain or ""),
        tempo_max_sessao_min=dados.max_session_minutes,
        tempo_max_longo_min=dados.max_long_minutes,
        horario_treino=dados.workout_time,
        funil_id=_funil_id_valido(dados.funil_id),
        triagem=dados.triage,
    )


class CodigoAcessoEN(BaseModel):
    access_code: str = Field(max_length=32)


@app.post("/en/validate-code")
def validar_codigo_en(dados: CodigoAcessoEN):
    """Check the code in step 1 without spending it (EN mirror)."""
    _en_ou_404()
    try:
        validar_codigo_acesso(dados.access_code)
    except HTTPException:
        raise HTTPException(
            status_code=401,
            detail=("Invalid or already used access code. Check "
                    "the code you received after purchase."))
    return {"valid": True}


@app.post("/en/generate")
def gerar_planilha_en(dados: FichaAlunoEN):
    """Post-purchase EN generation: same engine/code rules as PT."""
    _en_ou_404()
    try:
        ficha = _ficha_pt_da_en(dados)
    except Exception:
        raise HTTPException(
            status_code=422,
            detail=("Please check your data: race date must allow "
                    "the minimum build for your goal, goal time "
                    "must be faster than current time, the long-run "
                    "day must be one of your training days, and "
                    "weekly miles must fit your training days."))
    return _gerar_planilha_pdf(ficha, idioma_forcado="en")


# ==========================================
# ENTREGA DO CICLO ÚNICO — DOWNLOADS (atrás do código)
# ==========================================
# Quem comprou e JÁ gerou a planilha baixa, com o mesmo código e o
# mesmo nome (sem queimar código novo e sem a janela de 30 min), o
# mesmo ciclo comprado em: calendário .ics, arquivos Garmin .FIT
# (zip, via USB/NewFiles) e folha guiada COROS. Só entrega do ciclo
# específico, sem readaptação.
# Código ainda não gerado NÃO libera download (o ciclo completo não
# sai sem consumir o código) e a amostra grátis não tem acesso a
# nada disto. O código vai no corpo do POST, nunca na URL.

def _autorizar_exportacao(ficha, idioma="pt"):
    """401 se não gerou, se revogado ou se a ficha diverge (C1/A3).

    A exportação é do plano comprado: mesmo código, nome compatível
    e MESMA ficha (hash gravado na geração). Ficha nova = ciclo
    novo = novo código.
    """
    if _eh_vip(ficha.codigo_acesso):
        return (ficha.codigo_acesso or "").strip().upper()
    if not _validar_exportacao(ficha.codigo_acesso, ficha.nome,
                               _hash_ficha(ficha)):
        if idioma == "en":
            raise HTTPException(
                status_code=401,
                detail=("Downloads are released for the plan already "
                        "generated with this code, name and the exact "
                        "same data used at generation. Check that the "
                        "form matches the generated plan exactly; a "
                        "different form is a new cycle and needs a "
                        "new code."),
            )
        raise HTTPException(
            status_code=401,
            detail=("Downloads liberados para o plano já gerado com "
                    "este código, nome e os mesmos dados da geração. "
                    "Confira se a ficha é exatamente a da planilha "
                    "gerada; ficha diferente é um novo ciclo e pede "
                    "um novo código."),
        )
    return (ficha.codigo_acesso or "").strip().upper()


_RE_FAIXA_PACE = re.compile(r"(\d+):(\d{2}) a (\d+):(\d{2})/km")
_RE_REPETICOES = re.compile(r"(\d+)x\s+(\d+(?:[.,]\d+)?)\s*(km|m)\b")
_RE_KM_INICIO = re.compile(r"^(\d+(?:[.,]\d+)?)\s*km\b\s*(.*)$")
_RE_REC_DISTANCIA = re.compile(r"c/\s*(\d+)\s*m\s+(?:leves|leve)\b")
_RE_REC_TEMPO = re.compile(r"c/\s*(\d+)'(?:(\d+)\")?")
# A faixa "(06:57 a 07:41/km · 7,8–8,6 km/h)" é pace/velocidade,
# NÃO distância (Achado nº 1 da bateria final, 30/12/2026): a busca
# de "N km" no meio do segmento lia o teto da velocidade como
# metros do passo, e o nome cortado no ":" vazava o fragmento
# "(06". A busca de distância e o nome desse ramo rodam no
# segmento SEM a faixa — a distância de verdade do bloco vem
# sempre antes dela e continua casando igual.
_RE_FAIXA_PAREN = re.compile(
    r"\s*[\(\[]\d+:\d{2} a \d+:\d{2}/km(?: · [\d,–-]+ km/h)?[\)\]]")


def _faixa_pace_texto(texto):
    """'05:20 a 05:40/km' -> (320, 340) s/km; sem faixa, None.

    Nunca inventa alvo: estímulo por sensação (subida, educativos)
    sai sem pace, como está escrito na planilha.
    """
    m = _RE_FAIXA_PACE.search(texto or "")
    if not m:
        return None
    rapido = int(m.group(1)) * 60 + int(m.group(2))
    lento = int(m.group(3)) * 60 + int(m.group(4))
    return (rapido, lento)


def _passos_da_estrutura(estrutura, vol_km):
    """Traduz o texto da sessão em passos estruturados p/ relógio.

    Lê os segmentos que o motor escreve ("2km Aq (pace) + 8x 400m
    (pace) c/ 1' rec + 1km Desaq (pace)") sem mudar dose nem pace:
    repetições viram passos com descanso entre elas; o que não tem
    distância/pace escrito (subida por sensação) fica sem alvo.
    """
    m_rot = re.search(r"(?:^|\+ )([A-ZÀ-Ú][^:+()]{2,42}):", estrutura)
    rotulo = m_rot.group(1).strip() if m_rot else ""
    passos = []
    for segmento in estrutura.split(" + "):
        seg = segmento.strip()
        if not seg or "recuperações leves somam" in seg:
            continue  # já contadas entre as repetições
        pace = _faixa_pace_texto(seg)
        m_rep = _RE_REPETICOES.search(seg)
        if m_rep:
            reps = int(m_rep.group(1))
            dist_m = float(m_rep.group(2).replace(",", "."))
            if m_rep.group(3) == "km":
                dist_m *= 1000
            nome = rotulo or seg[:40]
            m_rec_d = _RE_REC_DISTANCIA.search(seg)
            m_rec_t = _RE_REC_TEMPO.search(seg)
            for i in range(reps):
                passos.append(Passo(
                    f"{nome} {i + 1}/{reps}" if reps > 1 else nome,
                    ("distancia", int(round(dist_m))), "ativo", pace))
                if i < reps - 1:
                    if m_rec_d:
                        passos.append(Passo("Recuperação leve",
                                            ("distancia", int(m_rec_d.group(1))),
                                            "descanso", None))
                    elif m_rec_t:
                        seg_rec = int(m_rec_t.group(1)) * 60 + int(m_rec_t.group(2) or 0)
                        passos.append(Passo("Recuperação leve",
                                            ("tempo", seg_rec), "descanso", None))
                    elif "retorno leve" in seg or "descida leve" in seg:
                        passos.append(Passo("Retorno leve",
                                            ("distancia", int(round(dist_m))),
                                            "descanso", None))
            continue
        m_km = _RE_KM_INICIO.match(seg)
        if m_km:
            km = float(m_km.group(1).replace(",", "."))
            resto = re.sub(r"\([^)]*\)", "", m_km.group(2)).strip(" -—")
            baixo = seg.lower()
            if "desaq" in baixo or "desaquecimento" in baixo:
                intensidade = "desaquecimento"
            elif re.search(r"\baq\b|aquecimento", baixo):
                intensidade = "aquecimento"
            else:
                intensidade = "ativo"
            passos.append(Passo(resto[:40] or "Corrida",
                                ("distancia", int(round(km * 1000))),
                                intensidade, pace))
            continue
        seg_dist = _RE_FAIXA_PAREN.sub("", seg)
        m_km_meio = re.search(r"(\d+(?:[.,]\d+)?)\s*km\b", seg_dist)
        if m_km_meio:
            km = float(m_km_meio.group(1).replace(",", "."))
            nome = (seg_dist.split(":")[0].strip() if ":" in seg_dist
                    else re.sub(r"\([^)]*\)", "", seg_dist).strip(" -—"))
            baixo = seg.lower()
            intensidade = ("desaquecimento" if "desaq" in baixo
                           else "aquecimento" if "aquecimento" in baixo
                           else "ativo")
            passos.append(Passo(nome[:40] or "Corrida",
                                ("distancia", int(round(km * 1000))),
                                intensidade, pace))
            continue
        # Segmento sem distância (ex.: "Rodagem Leve (pace)"):
        # vira o passo único do dia com o volume escrito na tabela.
        # Nome: o rótulo do segmento quando ele o traz ("Endurance:
        # Rodagem Leve..." -> "Endurance", como a folha já mostrava
        # nas sessões com rótulo); sem rótulo, o texto antes da
        # faixa, inteiro — cortar em 40 no meio da palavra
        # ("progressiva dent") era pior que o nome completo.
        if pace and not passos and vol_km:
            m_rot_seg = re.search(r"^([A-ZÀ-Ú][^:+()]{2,42}):", seg)
            nome = (m_rot_seg.group(1).strip() if m_rot_seg
                    else seg.split("(")[0].strip())
            passos.append(Passo(nome[:60] or "Corrida",
                                ("distancia", int(round(vol_km * 1000))),
                                "ativo", pace))
    if not passos:
        passos = [Passo((rotulo or estrutura)[:40],
                        ("distancia", int(round(vol_km * 1000))) if vol_km
                        else ("aberto", None),
                        "ativo", _faixa_pace_texto(estrutura))]
    return passos[:50]


def _treinos_do_plano(ficha, plano, idioma="pt"):
    """Sessões do ciclo com data real (âncora: semana da prova).

    A última semana é a da prova; contando para trás, cada sessão
    cai no seu dia da semana. Sessões já passadas e dias de descanso
    (0km) ficam fora dos downloads. Devolve os treinos do ciclo.

    idioma="en" (item 2 da fila, 18/12/2026): MESMAS sessões, datas e
    doses — só o texto exibido nasce em inglês, pelo mesmo caminho
    de produção do PDF EN: título composto com dia/milhas, descrição
    das linhas enxutas (_blocos_enxutos + translate_text, a cobertura
    travada no item 1) e nome de passo traduzido DEPOIS do parsing
    de dose (as regexes leem o PT; traduzir antes quebraria a dose).
    """
    inicio_ciclo = plano.get("inicio_ciclo")
    if inicio_ciclo is None:
        data_prova = plano["data_prova"]
        segunda_prova = data_prova - timedelta(days=data_prova.weekday())
        inicio_ciclo = segunda_prova - timedelta(
            weeks=plano["semanas_totais"] - 1)
    pace_atual = (converter_para_minutos(ficha.tempo_atual) * 60
                  / distancias[ficha.distancia])
    hoje = date.today()
    treinos = []
    for sem_info in plano["dados_pdf"]:
        for tr in sem_info["treinos"]:
            if tr["Treino"].strip().startswith("0km"):
                continue
            data_sessao = (inicio_ciclo
                           + timedelta(weeks=sem_info["semana"] - 1,
                                       days=dias_semana_ordem[tr["Dia"]]))
            if data_sessao < hoje:
                continue
            m_vol = re.match(r"([\d.,]+)\s*km", tr["Treino"])
            vol_km = float(m_vol.group(1).replace(",", ".")) if m_vol else 0.0
            m_rot = re.search(r"(?:^|\+ )([A-ZÀ-Ú][^:+()]{2,42}):", tr["Estrutura"])
            if "PROVA" in tr["Treino"]:
                rotulo = "Prova"
            elif m_rot:
                rotulo = m_rot.group(1).strip()
            elif "Longo" in tr["Estrutura"] or "Endurance" in tr["Estrutura"]:
                rotulo = "Longo leve"
            elif "Rodagem" in tr["Estrutura"] or "Soltura" in tr["Estrutura"]:
                rotulo = "Rodagem leve"
            else:
                rotulo = "Treino"
            duracao = int(round(vol_km * pace_atual * 1.12 / 60)) if vol_km else 60
            passos = _passos_da_estrutura(tr["Estrutura"], vol_km)
            if idioma == "en":
                from i18n_en import fmt_mi, translate_text
                from gerar_pdf_en import _DAY_EN
                zonas = plano.get("zonas") or {}
                linhas = _blocos_enxutos(
                    tr["Estrutura"], tr["Treino"], zonas.get("Z2"),
                    p_z6=zonas.get("Z6"), fase=sem_info.get("fase"),
                    p_z5=zonas.get("Z5"))
                titulo = (f"Week {sem_info['semana']} · "
                          f"{_DAY_EN.get(tr['Dia'], tr['Dia'])} — "
                          f"{translate_text(tr['Treino'])} · "
                          f"{translate_text(rotulo)}")
                descricao = (
                    "\n".join(translate_text(str(linha))
                              for linha in linhas)
                    + f"\nWeek {sem_info['semana']} "
                      f"({translate_text(str(sem_info['fase']))}) · "
                      f"week volume {fmt_mi(sem_info['volume'])} · "
                      "Raul Romão Running Plan. Pain that changes "
                      "your stride: stop and seek evaluation — a "
                      "plan does not treat pain.")
                passos = [Passo(translate_text(p.nome), p.duracao,
                                p.intensidade, p.pace_s_km, p.repeticoes)
                          for p in passos]
            else:
                titulo = (f"Semana {sem_info['semana']} · {tr['Dia']} — "
                          f"{tr['Treino']} · {rotulo}")
                descricao = (
                    f"{tr['Estrutura']}\n"
                    f"Semana {sem_info['semana']} ({sem_info['fase']}) · "
                    f"volume da semana {fmt_km(sem_info['volume'])}km · "
                    "Planilha Raul Romão. Dor que altera a passada: "
                    "pare e procure avaliação — planilha não trata dor.")
            treinos.append(Treino(
                data=data_sessao, titulo=titulo, descricao=descricao,
                duracao_min=max(20, min(300, duracao)),
                passos=passos,
            ))
    return treinos


def _plano_para_exportacao(ficha, idioma="pt"):
    cod = _autorizar_exportacao(ficha, idioma)
    plano = _montar_dados_plano(ficha, cod)
    treinos = _treinos_do_plano(ficha, plano, idioma)
    return plano, treinos


def _exportar_calendario(ficha, idioma="pt"):
    """Calendário do ciclo (.ics) com lembrete."""
    _plano, treinos = _plano_para_exportacao(ficha, idioma)
    if _plano.get("aviso_ciclo_longo"):
        # A4: o calendário marca quando gerar o ciclo final, para o
        # trecho sem polimento/prova não virar surpresa.
        if idioma == "en":
            treinos = list(treinos) + [Treino(
                data=max(_plano["data_novo_ciclo"], date.today()),
                titulo="Generate the final cycle for your race (new code)",
                descricao=(
                    "Your current plan covers the first 24 weeks, "
                    f"through {_plano['fim_exibicao'].strftime('%m/%d/%Y')}, "
                    "without the taper or race week. Now that 24 weeks "
                    "remain, generate the final cycle with a new code so "
                    "it is built from your current times."),
                duracao_min=30, passos=[])]
        else:
            treinos = list(treinos) + [Treino(
                data=max(_plano["data_novo_ciclo"], date.today()),
                titulo="Gerar o ciclo final da sua prova (novo código)",
                descricao=(
                    "Sua planilha atual cobre as 24 primeiras semanas, "
                    f"até {_plano['fim_exibicao'].strftime('%d/%m/%Y')}, sem "
                    "polimento nem semana da prova. Agora que faltam 24 "
                    "semanas, gere o ciclo final com um novo código para "
                    "ele nascer dos seus tempos atuais."),
                duracao_min=30, passos=[])]
    _h, _m = ficha.horario_treino.split(':')
    from datetime import time as _time
    if idioma == "en":
        conteudo = gerar_ics(
            treinos, hora_inicio=_time(int(_h), int(_m)),
            nome_calendario="Running Plan — Raul Romão",
            prodid="-//Raul Romao//Running Plan//EN")
        arquivo = (f"Personalized_Running_Plan_"
                   f"{_nome_arquivo_seguro(ficha.nome)}.ics")
    else:
        conteudo = gerar_ics(treinos, hora_inicio=_time(int(_h), int(_m)))
        arquivo = f"Planilha_RaulRomao_{_nome_arquivo_seguro(ficha.nome)}.ics"
    return Response(
        content=conteudo, media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="{arquivo}"'})


@app.post("/exportar/calendario.ics")
def exportar_calendario(ficha: FichaAluno):
    return _exportar_calendario(ficha)


@app.post("/en/export/calendar.ics")
def exportar_calendario_en(dados: FichaAlunoEN):
    _en_ou_404()
    return _exportar_calendario(_ficha_pt_da_en(dados), "en")


def _zip_garmin_de_treinos(treinos, plano, idioma="pt"):
    """O .zip Garmin (README + um .FIT por sessão) a partir dos
    treinos já montados. Fonte única do pacote: as rotas
    /exportar/* e o pacote E-3 do plano gravado passam por aqui.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        if idioma == "en":
            z.writestr("README-GARMIN.txt", (
                "GARMIN — your plan's workouts (.FIT files)\n\n"
                "1. Connect the watch to the computer with the USB cable.\n"
                "2. Copy the .FIT files for the upcoming sessions into "
                "the watch's GARMIN/NewFiles folder.\n"
                "3. Disconnect, open Training > Workouts on the watch "
                "and check the steps before running.\n\n"
                "Honest limits: Garmin Connect does NOT import planned "
                "workouts by file (an upload there becomes a completed "
                "activity or a course) — that is why the path is USB. "
                "NewFiles compatibility varies by model/firmware; if a "
                "file does not show up on the watch, build the session "
                "from the calendar/PDF and let Raul know on the "
                "purchase WhatsApp.\n"
                + (f"\nCYCLE LONGER THAN 24 WEEKS: these files cover "
                   f"the first 24 weeks, through "
                   f"{plano['fim_exibicao'].strftime('%m/%d/%Y')}, "
                   f"without taper/race week. From "
                   f"{plano['data_novo_ciclo'].strftime('%m/%d/%Y')} "
                   "generate the final cycle with a new code.\n"
                   if plano.get("aviso_ciclo_longo") else "")))
        else:
            z.writestr("LEIA-ME-GARMIN.txt", (
                "GARMIN — treinos da sua planilha (arquivos .FIT)\n\n"
                "1. Conecte o relógio ao computador pelo cabo USB.\n"
                "2. Copie os arquivos .FIT das próximas sessões para a pasta "
                "GARMIN/NewFiles do relógio.\n"
                "3. Desconecte, abra Treino > Treinos no relógio e confira os "
                "passos antes de correr.\n\n"
                "Limites honestos: o Garmin Connect NÃO importa treino "
                "planejado por arquivo (upload lá vira atividade já feita ou "
                "percurso) — por isso o caminho é o USB. A compatibilidade "
                "do NewFiles varia por modelo/firmware; se um arquivo não "
                "aparecer no relógio, monte a sessão pelo calendário/PDF e "
                "avise o Raul pelo WhatsApp da compra.\n"
                + (f"\nCICLO MAIOR QUE 24 SEMANAS: estes arquivos cobrem "
                   f"as 24 primeiras semanas, até "
                   f"{plano['fim_exibicao'].strftime('%d/%m/%Y')}, sem "
                   f"polimento/prova. A partir de "
                   f"{plano['data_novo_ciclo'].strftime('%d/%m/%Y')} gere "
                   "o ciclo final com um novo código.\n"
                   if plano.get("aviso_ciclo_longo") else "")))
        for tr in treinos:
            m_tit = re.match(r"(?:Semana|Week) (\d+) · (\S+) —", tr.titulo)
            sufixo = (f"S{m_tit.group(1)}_{_nome_arquivo_seguro(m_tit.group(2))}"
                      if m_tit else "treino")
            nome = f"{tr.data.isoformat()}_{sufixo}.fit"
            z.writestr(nome, gerar_fit_garmin(tr))
    return buffer.getvalue()


def _exportar_garmin(ficha, idioma="pt"):
    """Um .FIT de treino por sessão + instruções USB (NewFiles).

    Limite honesto (também no LEIA-ME/README): o Garmin Connect não
    importa treino planejado por arquivo; o caminho é copiar via USB
    para GARMIN/NewFiles. Compatibilidade varia por modelo/firmware
    e o arquivo não foi testado em relógio físico — conferir os
    passos no relógio antes de correr.
    """
    _plano, treinos = _plano_para_exportacao(ficha, idioma)
    arquivo = (f"Personalized_Running_Plan_Garmin_"
               f"{_nome_arquivo_seguro(ficha.nome)}.zip"
               if idioma == "en" else
               f"Planilha_Garmin_{_nome_arquivo_seguro(ficha.nome)}.zip")
    return Response(
        content=_zip_garmin_de_treinos(treinos, _plano, idioma),
        media_type="application/zip",
        headers={"Content-Disposition":
                 f'attachment; filename="{arquivo}"'})


@app.post("/exportar/garmin.zip")
def exportar_garmin(ficha: FichaAluno):
    return _exportar_garmin(ficha)


@app.post("/en/export/garmin.zip")
def exportar_garmin_en(dados: FichaAlunoEN):
    _en_ou_404()
    return _exportar_garmin(_ficha_pt_da_en(dados), "en")


def _folha_coros_de_treinos(treinos, plano, idioma="pt"):
    """A folha guiada COROS (texto) a partir dos treinos montados.

    Fonte única: rotas /exportar/* e o pacote E-3 passam por aqui.
    """
    if idioma == "en":
        partes = [
            "COROS — build sheet for your plan (Raul Romão)",
            "COROS does not import planned workout files: build each "
            "workout in Profile > Workout Library (app) or in the "
            "Training Hub, schedule it on the date and sync the watch "
            "before the session. Check the steps on the watch.",
            "",
        ]
        if plano.get("aviso_ciclo_longo"):
            partes += [
                f"CYCLE LONGER THAN 24 WEEKS: this sheet covers the "
                f"first 24 weeks, through "
                f"{plano['fim_exibicao'].strftime('%m/%d/%Y')}, "
                f"without taper/race week. From "
                f"{plano['data_novo_ciclo'].strftime('%m/%d/%Y')} "
                "generate the final cycle with a new code.",
                "",
            ]
    else:
        partes = [
            "COROS — folha de montagem da sua planilha (Raul Romão)",
            "A COROS não importa arquivo de treino planejado: monte cada "
            "treino em Perfil > Biblioteca de Treinos (app) ou no Training "
            "Hub, agende na data e sincronize o relógio antes da sessão. "
            "Confira os passos no relógio.",
            "",
        ]
        if plano.get("aviso_ciclo_longo"):
            partes += [
                f"CICLO MAIOR QUE 24 SEMANAS: esta folha cobre as 24 "
                f"primeiras semanas, até "
                f"{plano['fim_exibicao'].strftime('%d/%m/%Y')}, sem "
                f"polimento/prova. A partir de "
                f"{plano['data_novo_ciclo'].strftime('%d/%m/%Y')} gere o "
                "ciclo final com um novo código.",
                "",
            ]
    for tr in treinos:
        partes.append(f"=== {tr.titulo} ===")
        partes.append(folha_coros(tr, idioma))
        partes.append("")
    return "\n".join(partes)


def _exportar_coros(ficha, idioma="pt"):
    """Folha guiada COROS (montagem no app/Training Hub).

    A COROS não documenta importação de arquivo de treino planejado;
    prometer arquivo seria falso. A folha traz ordem, duração e pace
    de cada passo para montar e sincronizar.
    """
    _plano, treinos = _plano_para_exportacao(ficha, idioma)
    arquivo = (f"Personalized_Running_Plan_COROS_"
               f"{_nome_arquivo_seguro(ficha.nome)}.txt"
               if idioma == "en" else
               f"Planilha_COROS_{_nome_arquivo_seguro(ficha.nome)}.txt")
    return Response(
        content=_folha_coros_de_treinos(
            treinos, _plano, idioma).encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="{arquivo}"'})


@app.post("/exportar/coros.txt")
def exportar_coros(ficha: FichaAluno):
    return _exportar_coros(ficha)


@app.post("/en/export/coros.txt")
def exportar_coros_en(dados: FichaAlunoEN):
    _en_ou_404()
    return _exportar_coros(_ficha_pt_da_en(dados), "en")


# ==========================================
# AMOSTRA DO QUIZ EMBUTIDO — POST /amostra
# ==========================================
# O quiz curto embutido na /venda (5 perguntas) chama este endpoint
# para gerar UMA semana de exemplo real do ciclo do visitante,
# montada pelo próprio motor (planejar_semanas + montar_tabela_semana
# + _calcular_zonas_pace — o mesmo caminho do PDF de quem compra).
# A 5ª pergunta (opcional) traz o tempo real da pessoa numa distância
# já corrida: quando informado, os ritmos da amostra nascem desse
# tempo — e a resposta inclui um mini-painel científico (VO2max
# estimado/VDOT de Daniels & Gilbert + classificação de nível).
#
# Limites de segurança (obrigatórios):
# - NÃO recebe, NÃO valida, NÃO reserva e NÃO queima código de
#   venda/VIP: a amostra não tem campo de código e nunca chama
#   validar_codigo_acesso/queimar_codigo_acesso/reservar_codigo.
# - NÃO cria venda nem registro de cliente. Fase 0: só o evento
#   amostra_gerada (funil_id + arquétipo) é registrado; contato
#   só entra pelo /leads, com consentimento explícito.
# - Rate limiting por IP em _LIMITES_TAXA ("/amostra": 10/min, o
#   mesmo teto do /gerar_planilha).
# - Entradas são enums fechados (Literal) validados pelo Pydantic;
#   qualquer valor fora das opções do quiz é rejeitado com 422.

class RespostasQuizCurto(BaseModel):
    """Respostas do quiz curto embutido na /venda (5 perguntas).

    objetivo = distância-alvo (mesmas chaves de `distancias`);
    nivel = experiência declarada; rotina = dias/semana + faixa de
    volume combinados numa opção só; dor = situação atual de dor.
    A 5ª pergunta é opcional: tempo_distancia + tempo_recente são o
    tempo real da pessoa numa distância que ela já correu. Os dois
    campos andam juntos — ambos vazios = "não sei" (a amostra usa o
    pace de referência do nível); ambos presentes = tempo validado
    com erro_tempo, a mesma régua do FichaAluno de quem compra
    (formato + pace plausível de 2:30 a 12:00 min/km), e qualquer
    problema rejeita o payload com 422, como no formulário gerador.
    """
    objetivo: Literal["3 km", "5 km", "10 km", "15 km", "21 km", "42 km"]
    nivel: Literal["iniciante", "intermediario", "avancado"]
    rotina: Literal["parado", "leve", "moderada", "forte", "intensa", "alta6", "alta7"]
    # Dias reais escolhidos nos cards do quiz (amostra fiel). Opcional
    # p/ compatibilidade; quando vem, a contagem tem que bater com a
    # rotina (validado em mapear_quiz_para_ficha via model_validator).
    dias_treino: list[Literal["Segunda", "Terça", "Quarta", "Quinta",
                               "Sexta", "Sábado", "Domingo"]] | None = None
    dor: Literal["nenhuma", "passada", "atual"]
    idade_faixa: Literal["menor_18", "18_29", "ate_29", "30_39", "40_49", "50_59", "60_mais"] | None = None  # obrigatória na porta /amostra
    anos_corrida: Literal["comecando", "menos_6m", "6m_2a", "2a_5a", "mais_5a"] | None = None
    fortalecimento: Literal["nao", "vezes", "1x", "2x_mais"] | None = None
    lesao_12m: Literal["nao", "voltou", "com_dor"] | None = None
    maior_distancia: Literal["ate_5km", "10km", "15_21km", "maratona_mais"] | None = None
    regularidade: Literal["parado", "metade", "quase_todas"] | None = None
    metodologia_escolhida: Literal["base", "evolucao", "experiente"] | None = None
    horario_treino: str = Field(default="06:00", max_length=5)  # hora do calendário .ics
    tempo_distancia: Literal["3 km", "5 km", "10 km", "15 km", "21 km", "42 km"] | None = None
    tempo_recente: str | None = Field(default=None, max_length=10)
    # Fase 0: identificador do funil + UTMs (opcionais, não mudam a amostra)
    funil_id: str = Field(default="", max_length=64)
    # Avaliação Funil 22/12 (F-1): idioma da superfície que pediu a
    # amostra — só para o evento amostra_gerada ser classificado no
    # idioma certo no painel; não muda treino, cache nem semente.
    idioma: str = Field(default="pt", max_length=2)
    utms: dict = Field(default_factory=dict)

    @field_validator("idade_faixa")
    @classmethod
    def _idade_faixa_maioridade(cls, v):
        if v == "menor_18":
            raise ValueError(
                "A Planilha Personalizada é para maiores de 18 anos. "
                "Se você tem menos de 18, peça a um responsável para "
                "falar com o Raul no WhatsApp antes de comprar.")
        return v

    @field_validator("tempo_recente", mode="before")
    @classmethod
    def _tempo_vazio_vira_none(cls, v):
        # Campo em branco no quiz = "não sei", não erro de formato.
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @model_validator(mode="after")
    def _tempo_coerente(self):
        if (self.tempo_distancia is None) != (self.tempo_recente is None):
            raise ValueError(
                "Informe a distância e o tempo juntos — ou deixe os "
                "dois vazios se ainda não tiver um tempo para informar."
            )
        if self.tempo_recente is not None:
            erro = erro_tempo(self.tempo_recente, self.tempo_distancia, "Tempo informado")
            if erro:
                raise ValueError(erro)
        if self.dias_treino is not None:
            esperado = _ROTINA_QUIZ[self.rotina][0]
            if len(set(self.dias_treino)) != len(self.dias_treino):
                raise ValueError("Escolha cada dia de treino uma única vez.")
            if len(self.dias_treino) != esperado:
                raise ValueError(
                    f"Pela sua rotina, escolha {esperado} dias de treino.")
        return self


# Micro-lote EXPERIÊNCIA-FORMA (30/12/2026): o mapeamento devolve
# a FORMA LONGA — a mesma string que o formulário de geração sempre
# carrega (PT: valor do select e QUIZ_NIVEL de gerar.html; EN: a
# conversão _EN_EXPERIENCE). Antes era a forma curta ("Iniciante")
# e, como a string entra no _hash_ficha, a semente da amostra
# diferia da semente da entrega: as sessões da Semana 1 sorteadas
# divergiam no caminho real do comprador (provado ao vivo no lote
# Correções do Funil, EN iniciante). Nenhum plano da rota de
# geração muda — eles já nasciam da forma longa; muda a amostra
# (semente e o rótulo de nível exibido, que passa a ser o do
# formulário/entrega). Trava: test_experiencia_forma_2026_12_30.
_NIVEL_EXPERIENCIA_QUIZ = {
    "iniciante": "Iniciante (Completar a Prova)",
    "intermediario": "Intermediário (Melhorar Tempo)",
    "avancado": "Avançado (Alta Performance)",
}

# Rotina do quiz -> (nº de dias de treino/semana, volume de referência
# em km/sem). O volume é o ponto de partida típico da faixa declarada;
# o mapeamento ainda o ajusta ao teto por nível do motor e à dor.
_ROTINA_QUIZ = {
    "parado": (3, 10),     # não está correndo: 3 dias, volume mínimo seguro
    "leve": (3, 12),       # 3 dias, até ~15 km/sem
    "moderada": (4, 22),   # 4 dias, 15–30 km/sem
    "forte": (5, 40),      # 5 dias, 30–50 km/sem
    "intensa": (5, 55),    # 5 dias, mais de 50 km/sem
    "alta6": (6, 65),      # 6 dias, 50–80 km/sem (corredor forte)
    "alta7": (7, 75),      # 7 dias, mais de 60 km/sem (maratonista)
}

# Dias concretos por nº de dias/semana; o treino longo fecha a semana.
_DIAS_POR_ROTINA_QUIZ = {
    3: (["Terça", "Quinta", "Sábado"], "Sábado"),
    4: (["Terça", "Quinta", "Sábado", "Domingo"], "Domingo"),
    5: (["Terça", "Quarta", "Quinta", "Sábado", "Domingo"], "Domingo"),
    6: (["Segunda", "Terça", "Quarta", "Quinta", "Sábado", "Domingo"], "Domingo"),
    7: (["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"], "Domingo"),
}

# Pace de referência (seg/km) para estimar tempo atual/alvo de quem
# respondeu "não sei" na 5ª pergunta do quiz curto. Fica dentro do
# plausível do motor (2:30–12:00 min/km) para qualquer distância, e o
# alvo é 5% mais rápido que o atual (regra cruzada do motor:
# alvo < atual).
_PACE_REFERENCIA_SEG_KM = {"iniciante": 450, "intermediario": 360, "avancado": 300}


def _pace_informado_seg_km(respostas: RespostasQuizCurto):
    """Pace real (seg/km) da 5ª pergunta, ou None no caminho "não sei".

    A validação já aconteceu no modelo (erro_tempo), então aqui o
    tempo sempre converte e está dentro do plausível do motor.
    """
    if respostas.tempo_recente is None or respostas.tempo_distancia is None:
        return None
    minutos = converter_para_minutos(respostas.tempo_recente)
    return minutos * 60 / distancias[respostas.tempo_distancia]


def _ritmo_base_amostra(respostas: RespostasQuizCurto):
    """Transparência da amostra: de onde saíram os ritmos exibidos.

    Com tempo informado, devolve o tempo normalizado e a distância
    para a página exibir "Ritmos calculados do seu tempo de X nos
    Y km"; no caminho "não sei", só a origem estimada.
    """
    if _pace_informado_seg_km(respostas) is None:
        return {"origem": "estimado"}
    segundos = converter_para_minutos(respostas.tempo_recente) * 60
    return {
        "origem": "informado",
        "tempo": formatar_pace(segundos),
        "distancia": respostas.tempo_distancia,
    }


def _calcular_vdot(dist_km, tempo_min):
    """VO2max estimado (VDOT) pela fórmula de Daniels & Gilbert.

    A partir de uma performance real (distância + tempo): velocidade
    v em m/min; custo de oxigênio da corrida VO2 = -4,60 +
    0,182258*v + 0,000104*v²; fração do VO2max sustentável por t
    minutos = 0,8 + 0,1894393*e^(-0,012778*t) +
    0,2989558*e^(-0,1932605*t); VDOT = VO2 / fração.
    Conferido: 10 km em 50:00 -> 40,0; 5 km em 20:00 -> 49,8.
    """
    v = dist_km * 1000 / tempo_min
    vo2 = -4.60 + 0.182258 * v + 0.000104 * v ** 2
    fracao = (
        0.8
        + 0.1894393 * math.exp(-0.012778 * tempo_min)
        + 0.2989558 * math.exp(-0.1932605 * tempo_min)
    )
    return vo2 / fracao


# Faixas de classificação do corredor pelo VDOT (tabelas de Daniels):
# < 35 Iniciante · 35–44,9 Intermediário · 45–55 Avançado ·
# > 55 Elite amador. A classificação usa o VDOT já arredondado a
# 1 casa, para o nível exibido sempre combinar com o número exibido.
def _classificar_vdot(vdot):
    if vdot < 35:
        return "Iniciante"
    if vdot < 45:
        return "Intermediário"
    if vdot <= 55:
        return "Avançado"
    return "Elite amador"


def _painel_cientifico_amostra(respostas: RespostasQuizCurto):
    """Mini-painel científico da amostra: VDOT + nível do corredor.

    Com tempo informado, o VDOT nasce da performance real informada
    (é a definição do VDOT — não do tempo projetado na distância-
    objetivo). No caminho "não sei", nasce do pace de referência do
    nível aplicado a 10 km (âncora fixa, igual para qualquer
    objetivo) e a origem fica rotulada "estimado".
    """
    if _pace_informado_seg_km(respostas) is not None:
        dist_km = distancias[respostas.tempo_distancia]
        tempo_min = converter_para_minutos(respostas.tempo_recente)
        origem = "informado"
    else:
        dist_km = 10.0
        tempo_min = _PACE_REFERENCIA_SEG_KM[respostas.nivel] * 10 / 60
        origem = "estimado"
    vdot = round(_calcular_vdot(dist_km, tempo_min), 1)
    painel = {
        "vdot": vdot,
        "origem": origem,
        "nivel_corredor": _classificar_vdot(vdot),
    }
    # B6: tempo de elite com nivel iniciante declarado e
    # inconsistencia provavel (erro de digitacao ou nivel errado);
    # avisar com honestidade em vez de projetar pace elite calado.
    if origem == "informado" and respostas.nivel == "iniciante" and vdot > 55:
        painel["aviso_coerencia"] = (
            "O tempo informado corresponde a um nível muito acima "
            "de iniciante. Confira se o tempo está certo: os ritmos "
            "da amostra nascem dele.")
    return painel

# Perfis do quiz curto: mesmos nomes do quiz completo (/quiz), com
# descrições curtas próprias para a seção embutida da /venda.
_PERFIS_QUIZ_CURTO = {
    "A": ("Estreante em construção",
          "Pelas suas respostas, o que você precisa não é de mais intensidade — é de uma progressão que o seu corpo acompanhe."),
    "B": ("Retorno ao jogo",
          "Você já correu antes: a volta precisa de rampa, não de atalho. A semana abaixo parte de onde você está hoje, não de onde você parou."),
    "C": ("Rumo à primeira meia",
          "A meia maratona pune quem improvisa. A semana abaixo é a base do ciclo que te leva aos 21 km com progressão de verdade."),
    "D": ("Performance",
          "Quem busca performance — ou os 42 km — precisa de distribuição certa entre treino leve, ritmo e longo. Não de volume aleatório."),
    "E": ("Primeiro, correr sem dor",
          "Planilha não trata dor. Mas a semana abaixo já nasce com progressão conservadora, que é como a carga deveria subir para não machucar."),
    "F": ("Base e constância",
          "Com sua distância-alvo definida, o que faz diferença é um ciclo com começo, meio e progressão — não treinos soltos que se repetem."),
}


def _arquetipo_quiz_curto(r: RespostasQuizCurto):
    """Roteamento simplificado do quiz curto — mesma prioridade do
    quiz completo (/quiz): dor atual primeiro; depois maratona
    (performance), meia, retorno, estreante e, por fim, base."""
    if r.dor == "atual":
        return "E"
    if r.nivel == "avancado" and r.rotina != "parado":
        return "D"
    if r.objetivo == "42 km" and r.nivel != "iniciante" and r.rotina != "parado":
        return "D"
    if r.objetivo == "21 km":
        return "C"
    if r.rotina == "parado" and r.nivel != "iniciante":
        return "B"
    if r.nivel == "iniciante":
        return "A"
    return "F"


def _formatar_tempo_total(segundos):
    """Duração total em segundos -> "H:MM:SS" (formato aceito por
    converter_para_minutos e pelos validadores de tempo do motor)."""
    s = int(round(segundos))
    h, resto = divmod(s, 3600)
    m, seg = divmod(resto, 60)
    return f"{h}:{m:02d}:{seg:02d}"


def mapear_quiz_para_ficha(respostas: RespostasQuizCurto):
    """Traduz as respostas do quiz curto para as entradas do motor.

    Devolve um namespace com os atributos que o motor usa de
    FichaAluno (distancia, experiencia, volume_semanal, dias_treino,
    dia_longo, tempo_atual, tempo_alvo, data_prova) — SEM código de
    acesso: a amostra nunca toca nos códigos. Os defaults respeitam
    as validações do motor: prazo mínimo de preparação por distância
    (data da prova = mínimo + 4 semanas), teto de volume por nível,
    ao menos 1 km por dia de treino e tempo alvo mais rápido que o
    atual, com paces dentro do plausível (2:30–12:00 min/km). Se a
    5ª pergunta trouxe o tempo real, ele substitui o pace de
    referência do nível (pace preservado entre distâncias).
    """
    experiencia = _NIVEL_EXPERIENCIA_QUIZ[respostas.nivel]
    n_dias, volume = _ROTINA_QUIZ[respostas.rotina]
    if respostas.dor == "atual":
        # Quem sente dor hoje recebe progressão conservadora: a
        # amostra parte de um volume 20% menor (é o que a página
        # promete para quem tem histórico/atualidade de dor).
        volume = round(volume * 0.8)
    # Trava de coerência nível x rotina: iniciante que marca 7 dias
    # e 75 km não recebe essa semana como prescrição — a amostra
    # parte de um volume seguro para o nível declarado.
    # Primeira maratona (16/12): quem declara rotina forte/intensa
    # (40-55 km/sem) nao pode ser rebaixado a 30 km/sem na amostra --
    # a semana 1 e o raio-X precisam representar a construcao real
    # ate 28-30 km da planilha paga. Fora da maratona, o teto
    # conservador do iniciante continua.
    teto_iniciante = 55 if respostas.objetivo == "42 km" else 30
    volume = min(volume, {"iniciante": teto_iniciante, "intermediario": 65,
                          "avancado": 100}[respostas.nivel])
    volume = min(volume, TETO_VOLUME_SEMANAL[_nivel(experiencia)])
    volume = max(volume, n_dias)  # regra do motor: >= 1 km por dia de treino

    if respostas.dias_treino:
        # Dias reais da pessoa, em ordem da semana; o longo fecha a
        # semana dela (último dia escolhido).
        dias_treino = sorted(respostas.dias_treino,
                             key=lambda d: dias_semana_ordem[d])
        dia_longo = dias_treino[-1]
    else:
        dias_treino, dia_longo = _DIAS_POR_ROTINA_QUIZ[n_dias]

    dist_km = distancias[respostas.objetivo]
    pace_informado = _pace_informado_seg_km(respostas)
    if pace_informado is not None:
        # 5ª pergunta respondida: os ritmos da amostra nascem do
        # tempo REAL da pessoa. O motor não tem equivalência pronta
        # entre distâncias, então preservamos o pace: tempo atual na
        # distância-objetivo = pace informado x distância-objetivo
        # (na mesma distância, é o próprio tempo informado), e o
        # alvo segue a regra de sempre (5% mais rápido). Como o pace
        # já foi validado no plausível (2:30–12:00), atual e alvo
        # também estão — em qualquer distância-objetivo.
        pace_atual = pace_informado
    else:
        pace_atual = _PACE_REFERENCIA_SEG_KM[respostas.nivel]
    tempo_atual = _formatar_tempo_total(pace_atual * dist_km)
    tempo_alvo = _formatar_tempo_total(pace_atual * 0.95 * dist_km)

    semanas = PRAZO_MINIMO_SEMANAS[respostas.objetivo] + 4
    data_prova = (date.today() + timedelta(weeks=semanas)).strftime("%Y-%m-%d")

    return SimpleNamespace(
        distancia=respostas.objetivo,
        experiencia=experiencia,
        volume_semanal=volume,
        dias_treino=list(dias_treino),
        dia_longo=dia_longo,
        tempo_atual=tempo_atual,
        tempo_alvo=tempo_alvo,
        data_prova=data_prova,
        dor_atual=respostas.dor == "atual",
        idade={"18_29": 25, "ate_29": 25, "30_39": 35, "40_49": 45, "50_59": 55, "60_mais": 65}.get(respostas.idade_faixa),
        anos_corrida=respostas.anos_corrida,
        fortalecimento=respostas.fortalecimento,
        # F-2 completado (lote Correções do Funil, 30/12/2026,
        # brecha B-1 do Teste do Funil como Comprador): a lesão em
        # 12 meses é derivada da DOR quando o campo não vem
        # explícito. O quiz não pergunta lesão, mas o formulário de
        # geração pré-preenche lesao_12m a partir da dor
        # (gerar.html: atual->com_dor, passada->voltou,
        # nenhuma->nao; en.html: current->current_pain,
        # past->returned, none->none) — a ficha da entrega SEMPRE
        # carregava um valor e a da amostra nascia com None; como
        # lesao_12m entra no _hash_ficha, a semente de variação
        # mudava e a Semana 1 sorteada divergia da entregue. A
        # derivação agora mora aqui, uma fonte só pros dois
        # idiomas (o EN passa por este mesmo mapeamento), com a
        # MESMA tabela das páginas; campo explícito continua
        # mandando, como em regularidade/maior_distancia abaixo.
        lesao_12m=respostas.lesao_12m or {
            "nenhuma": "nao", "passada": "voltou",
            "atual": "com_dor",
        }[respostas.dor],
        # Lastro derivado das respostas existentes (auditoria
        # 12/12: sem isso o perfil experiente era inalcançável na
        # amostra): regularidade vem da rotina ATUAL declarada e a
        # maior distância, da distância do tempo já corrido. Quem
        # enviar os campos explícitos manda neles.
        maior_distancia=respostas.maior_distancia or {
            "5 km": "ate_5km", "10 km": "10km",
            "21 km": "15_21km", "42 km": "maratona_mais",
        }.get(respostas.tempo_distancia),
        regularidade=respostas.regularidade or {
            "parado": "parado", "leve": "metade", "moderada": "quase_todas",
            "forte": "quase_todas", "intensa": "quase_todas",
            "alta6": "quase_todas", "alta7": "quase_todas",
        }[respostas.rotina],
        metodologia_escolhida=respostas.metodologia_escolhida,
    )


# A8: cache em memória da amostra (determinística por respostas +
# data). Respostas iguais = mesma semana 1, sem rodar o motor de
# novo; funil/checkout são injetados por requisição, nunca cacheados.
_CACHE_AMOSTRA = {}
_TRAVA_CACHE_AMOSTRA = threading.Lock()


def _semente_amostra(respostas: RespostasQuizCurto):
    return hashlib.sha256(_json.dumps({
        "objetivo": respostas.objetivo, "nivel": respostas.nivel,
        "rotina": respostas.rotina, "dor": respostas.dor,
        "dias": sorted(respostas.dias_treino or []),
        "tempo": [respostas.tempo_distancia, respostas.tempo_recente],
        "idade_faixa": respostas.idade_faixa,
        "anos": respostas.anos_corrida,
        "fort": respostas.fortalecimento, "lesao": respostas.lesao_12m,
        "maior": respostas.maior_distancia,
        "reg": respostas.regularidade,
        "metodologia": respostas.metodologia_escolhida,
        "data": date.today().isoformat(),
    }, sort_keys=True).encode("utf-8")).hexdigest()


def _registrar_evento_amostra(background, funil_id, arquetipo,
                              distancia, nivel, utms, idioma="pt"):
    dados_evento = {"arquetipo": arquetipo, "distancia": distancia,
                    "nivel": nivel}
    if idioma == "en":
        # F-1: sem este marcador, _idioma_evento classifica a amostra
        # EN como PT (origem compartilhada "quiz_embutido").
        dados_evento["idioma"] = "en"
    args = ("evento amostra", fundacao_store.registrar_evento,
            funil_id, "amostra_gerada", "quiz_embutido",
            dados_evento, _utms_limpos(utms))
    if background is not None:
        background.add_task(_fundacao_segura, *args)
    else:  # chamada direta (testes): registra na hora
        _fundacao_segura(*args)


def _raio_x_ciclo(planejadas, construcao=None):
    """Raio-X do ciclo p/ amostra: fases e volumes projetados,
    sem liberar treino pago nem ritmo das semanas bloqueadas."""
    fases = []
    for info in planejadas:
        fase = info.get("fase") or "Base"
        if fases and fases[-1]["fase"] == fase:
            fases[-1]["semana_fim"] = info["semana"]
            fases[-1]["volume_max_km"] = max(fases[-1]["volume_max_km"], round(info.get("volume") or 0, 1))
        else:
            fases.append({"fase": fase, "semana_inicio": info["semana"],
                          "semana_fim": info["semana"],
                          "volume_max_km": round(info.get("volume") or 0, 1)})
    volumes = [round(i.get("volume") or 0, 1) for i in planejadas]
    rx = {"semanas_totais": len(planejadas), "fases": fases,
          "volume_inicial_km": volumes[0] if volumes else 0,
          "volume_pico_km": max(volumes) if volumes else 0}
    if construcao and construcao.get("aplicavel"):
        # Indicacao honesta do longo-alvo do ciclo (agregado, sem
        # vazar treino/ritmo de semana paga).
        rx["longo_alvo_km"] = construcao["alvo_km"]
        rx["construcao_primeira_maratona"] = {
            "alvo_km": construcao["alvo_km"],
            "piso_km": construcao["piso_km"],
            "bloqueado": construcao["bloqueado"],
            "travas": construcao["travas"],
            "aviso": construcao["aviso"],
        }
    return rx


@app.post("/amostra")
def gerar_amostra(respostas: RespostasQuizCurto,
                  background: BackgroundTasks = None):
    """Gera a semana 1 de exemplo do ciclo a partir do quiz embutido.

    Sem código de acesso e sob o rate limiting de /amostra.
    Fase 0: registra o evento amostra_gerada ligado ao funil_id
    (em background, A8: a escrita no banco não segura a resposta).
    Devolve o perfil do corredor e a semana montada pelo motor,
    com as 2 primeiras sessões visíveis e o restante marcado como
    bloqueado (o blur é aplicado na página).
    """
    if respostas.idade_faixa is None:
        raise HTTPException(status_code=422,
                            detail="Informe sua faixa de idade: a "
                                   "Planilha Personalizada é para "
                                   "maiores de 18 anos.")
    funil_id = _funil_id_valido(respostas.funil_id)
    chave_cache = _semente_amostra(respostas)
    with _TRAVA_CACHE_AMOSTRA:
        em_cache = _CACHE_AMOSTRA.get(chave_cache)
    if em_cache is not None:
        import copy as _copy
        dados = _copy.deepcopy(em_cache)
        dados["funil_id"] = funil_id
        dados["checkout_url"] = (
            "https://pay.hotmart.com/K108837364X?checkoutMode=10&"
            + _utm_checkout(respostas.utms, funil_id))
        _registrar_evento_amostra(
            background, funil_id, dados["arquetipo"],
            dados["distancia"], dados["nivel"], respostas.utms,
            idioma=getattr(respostas, "idioma", "pt"))
        return dados
    ficha = mapear_quiz_para_ficha(respostas)
    # F-2 (Fase Brutal 22/12/2026): a amostra nasce do MESMO
    # _montar_dados_plano da geração paga — mesma semente de ficha,
    # mesmo fator de retorno/plausibilidade, mesmas travas sobre o
    # exibido (V2/V3, pico de sessão, teto de tempo). A semana
    # exibida é a semana 1 LITERAL do plano daquela ficha, não uma
    # segunda montagem com outra semente e outro caminho.
    ficha.nome = ""
    ficha.codigo_acesso = None
    plano = _montar_dados_plano(ficha, None)
    zonas = plano["zonas"]
    semanas_totais = plano["semanas_totais"]
    perfil_info = plano["perfil_info"]
    _construcao_amostra = construcao_primeira_maratona(
        ficha, semanas_totais)
    planejadas = [{"semana": s["semana"], "fase": s["fase"],
                   "volume": s["volume"]} for s in plano["dados_pdf"]]
    semana1 = plano["dados_pdf"][0]
    info_sem = {"semana": semana1["semana"], "fase": semana1["fase"],
                "semanas_totais": semanas_totais}
    tabela = semana1["treinos"]
    resumo_8020 = semana1["resumo_8020"]

    # C1 (auditoria 12/12): o servidor NUNCA serializa a sessão
    # bloqueada — só as 2 visíveis vão inteiras; do restante vai
    # apenas o dia (sem volume, estrutura ou ritmo). O blur na
    # página é só apresentação, não proteção.
    treinos = []
    bloqueados_dias = []
    for i, tr in enumerate(tabela):
        if i < 2:
            _blocos = _blocos_enxutos(tr["Estrutura"], tr["Treino"],
                                      zonas["Z2"], p_z6=zonas["Z6"],
                                      fase=info_sem["fase"],
                                      p_z5=zonas["Z5"])
            treinos.append({
                "dia": tr["Dia"],
                # P0: 0 km na amostra é Descanso, não cartão de treino.
                "treino": ("Descanso" if tr["Treino"].strip().startswith("0")
                           else tr["Treino"]),
                # Novo modelo também na amostra: 3 partes, Pace e
                # Velocidade escritos, descanso explícito.
                "estrutura": "\n".join(_blocos),
                "blocos": _blocos,
                "visivel": True,
            })
        else:
            treinos.append({"dia": tr["Dia"], "visivel": False})
            bloqueados_dias.append(tr["Dia"])

    arquetipo = _arquetipo_quiz_curto(respostas)
    titulo, descricao = _PERFIS_QUIZ_CURTO[arquetipo]
    # A8: evento fora do caminho da resposta (banco lento não atrasa
    # a amostra; falha continua silenciosa via _fundacao_segura).
    _registrar_evento_amostra(
        background, funil_id, arquetipo, ficha.distancia,
        ficha.experiencia, respostas.utms,
        idioma=getattr(respostas, "idioma", "pt"))
    dados = {
        "funil_id": funil_id,
        "arquetipo": arquetipo,
        "perfil_titulo": titulo,
        "perfil_descricao": descricao,
        "distancia": ficha.distancia,
        "nivel": ficha.experiencia,
        "ritmo_base": _ritmo_base_amostra(respostas),
        "painel": _painel_cientifico_amostra(respostas),
        "semana": {
            "numero": info_sem["semana"],
            "fase": info_sem["fase"],
            # Só o volume das sessões visíveis: o total permitiria
            # deduzir a soma das bloqueadas.
            "volume_visivel_km": round(sum(
                float(re.match(r"([\d.,]+)\s*km", tr["treino"]).group(1)
                      .replace(",", "."))
                for tr in treinos if tr.get("visivel")
                and re.match(r"([\d.,]+)\s*km", tr.get("treino") or "")
            ), 1),
            # B6: sem volume total nem resumo completo (permitia
            # deduzir as sessoes bloqueadas). So percentuais e os
            # cartoes genericos que a pagina exibe.
            "resumo_8020": {
                "leve_pct": resumo_8020.get("leve_pct"),
                "qualidade_pct": resumo_8020.get("qualidade_pct"),
                "modulo_forca": resumo_8020.get("modulo_forca"),
                "combustivel_longo": resumo_8020.get("combustivel_longo"),
            },
            "raio_x_ciclo": _raio_x_ciclo(planejadas, _construcao_amostra),
            "treinos": treinos,
            "bloqueados": {
                "quantidade": len(bloqueados_dias),
                "dias": bloqueados_dias,
            },
        },
        "aviso_dor": respostas.dor == "atual",
        "perfil_corredor": perfil_info,
        "avisos": avisos_do_plano(ficha, semanas_totais),
        "checkout_url": "https://pay.hotmart.com/K108837364X?checkoutMode=10&" + _utm_checkout(respostas.utms, funil_id),
        "whatsapp_url": "https://wa.me/5562981045600?text=" + _urlquote(
            "Oi, Raul! Fiz o quiz na página da Planilha, vi minha semana de exemplo e quero tirar uma dúvida."
        ),
    }
    with _TRAVA_CACHE_AMOSTRA:
        if len(_CACHE_AMOSTRA) >= 256:
            _CACHE_AMOSTRA.pop(next(iter(_CACHE_AMOSTRA)), None)
        _CACHE_AMOSTRA[chave_cache] = dados
    return dados
