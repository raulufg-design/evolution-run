"""Trava da correção do erro 500 "Response content shorter than
Content-Length" em GET / (30/12/2026).

O defeito (alertas do L-ALERTA-ATIVO de 29/12/2026, 23h05 e 23h25):
o middleware de cabeçalhos de segurança tratava HEAD reescrevendo
scope["method"] para "GET" e devolvendo uma Response refeita só com
os cabeçalhos do GET (Content-Length cheio) e corpo vazio — correto
para HEAD, MAS o método ficava mutado no scope. O uvicorn (httptools)
confere scope["method"] NA HORA de enviar o corpo: sem ver "HEAD",
cobrava o Content-Length inteiro contra o corpo de 0 bytes e
levantava RuntimeError("Response content shorter than
Content-Length"), que o tratador de 500 registrava/alerta como
"GET /" (o método falsificado pela mutação). Só HEAD disparava —
por isso intermitente (monitores) e invisível para quem testava GET.

A correção: o middleware restaura scope["method"] = "HEAD" assim
que a resposta volta, antes de ela ser enviada.

Estes testes dirigem o app ASGI com um `send` que imita a cobrança
do uvicorn/httptools (a mesma regra do código de produção): ao
enviar o corpo, lê scope["method"]; se não for HEAD, o total de
bytes tem que fechar exatamente com o Content-Length declarado —
fechou curto, RuntimeError igual ao de produção. No código antigo
os testes de HEAD quebram com esse RuntimeError; no corrigido,
passam. O TestClient comum NÃO reproduz o defeito (o transporte
dele não faz essa cobrança), por isso a direção ASGI direta.
"""

import asyncio

import main

APP = main.app


def _dirigir(metodo, caminho):
    """Roda o app ASGI cru com o send-cobrador descrito acima.

    Devolve (status, cabeçalhos, bytes_de_corpo, scope) — o scope é
    devolvido para a trava conferir o método ao fim da troca.
    """
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": metodo,
        "scheme": "http",
        "path": caminho,
        "raw_path": caminho.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver"),
                    (b"accept", b"text/html")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    estado = {"esperado": None, "recebido": 0, "status": None,
              "cabecalhos": {}}
    ja_leu = False

    async def receive():
        # Como a conexão real: a requisição chega UMA vez; depois o
        # canal fica aberto sem entrada (o middleware de base sonda
        # disconnect em paralelo — devolver http.request de novo
        # quebra a sonda, coisa que servidor de verdade não faz).
        nonlocal ja_leu
        if not ja_leu:
            ja_leu = True
            return {"type": "http.request", "body": b"",
                    "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(mensagem):
        if mensagem["type"] == "http.response.start":
            estado["status"] = mensagem["status"]
            for chave, valor in mensagem.get("headers", []):
                nome = chave.decode().lower()
                estado["cabecalhos"][nome] = valor.decode()
                if nome == "content-length":
                    estado["esperado"] = int(valor)
        elif mensagem["type"] == "http.response.body":
            corpo = mensagem.get("body", b"")
            # A cobrança do uvicorn/httptools, fiel ao original:
            if scope["method"] == "HEAD":
                estado["esperado"] = 0
            elif estado["esperado"] is not None:
                if len(corpo) > estado["esperado"]:
                    raise RuntimeError(
                        "Response content longer than Content-Length")
                estado["esperado"] -= len(corpo)
            estado["recebido"] += len(corpo)
            if not mensagem.get("more_body", False) and estado["esperado"]:
                raise RuntimeError(
                    "Response content shorter than Content-Length")

    asyncio.run(APP(scope, receive, send))
    return (estado["status"], estado["cabecalhos"],
            estado["recebido"], scope)


def test_head_paginas_sem_erro_de_content_length():
    """HEAD nas páginas HTML: sem RuntimeError, status do GET,
    Content-Length do GET e corpo de 0 bytes — e o scope termina
    com o método HEAD restaurado (a causa raiz)."""
    for caminho in ("/", "/venda", "/en", "/gerar", "/health",
                    "/sitemap.xml", "/calculadora"):
        status_get, cab_get, bytes_get, _ = _dirigir("GET", caminho)
        status, cab, recebido, scope = _dirigir("HEAD", caminho)
        assert status == status_get == 200, caminho
        assert cab["content-length"] == cab_get["content-length"], caminho
        assert int(cab["content-length"]) == bytes_get, caminho
        assert recebido == 0, caminho
        assert scope["method"] == "HEAD", caminho


def test_head_redirect_404_e_405_sem_erro():
    """O defeito morava no middleware (todas as rotas), não na raiz:
    HEAD em redirect canônico, 404 e 405 também fecham sem erro."""
    status, _, recebido, scope = _dirigir("HEAD", "/quiz")
    assert status == 307 and recebido == 0
    assert scope["method"] == "HEAD"
    status, _, recebido, _ = _dirigir("HEAD", "/en/quiz")
    assert status == 307 and recebido == 0
    status, _, recebido, _ = _dirigir("HEAD", "/nao-existe")
    assert status == 404 and recebido == 0
    # /eventos é só POST: HEAD cai no 405 — que também passava pelo
    # mesmo caminho refeito e disparava o mesmo RuntimeError.
    status, _, recebido, _ = _dirigir("HEAD", "/eventos")
    assert status == 405 and recebido == 0


def test_get_raiz_corpo_fecha_com_content_length():
    """Controle: o GET / sempre fechou — corpo == Content-Length."""
    status, cab, recebido, scope = _dirigir("GET", "/")
    assert status == 200
    assert recebido == int(cab["content-length"]) > 0
    assert scope["method"] == "GET"
