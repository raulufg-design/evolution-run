"""Fundação silenciosa (Fase 0 do roadmap além da planilha).

Memória e ouvido do sistema, sem mudar a experiência do aluno:

- `planos_gerados`: ficha do comprador (SEM o código de acesso),
  plano gerado e versão do motor, a cada geração de PDF.
- `leads`: contato opcional deixado no quiz/amostra, só com
  consentimento explícito, com origem e UTMs.
- `eventos_funil`: eventos ligados por `funil_id` (quiz iniciado,
  amostra gerada, clique no checkout, planilha gerada...).
- `desfechos`: eventos de compra/reembolso/cancelamento vindos dos
  webhooks Hotmart/Asaas, idempotentes por provedor+transação+evento.

Mesmo banco dos códigos (Postgres/Supabase em produção, SQLite em
dev/testes, via codigos_store). Todas as migrações são
`CREATE TABLE/INDEX IF NOT EXISTS` e nunca apagam dado; desde a
cura B-2 (30/12/2026) a bateria roda UMA vez por processo por
banco (ver _garantir_schema) — rodar a cada operação custava
~7,7 s por escrita contra o Postgres remoto. JSON fica em TEXT
nos dois dialetos (simples, portável e suficiente para a Fase 0).

Regra de ouro: quem chama estas funções em caminho de entrega
(gerar PDF, amostra, webhook) envolve a chamada em try/except —
falha de salvamento NUNCA bloqueia a entrega ao aluno/comprador.
"""

import hashlib
import json
import os
import random
import threading
import time

import codigos_store as _cs
import cerebro_software as _cerebro

# Versão do motor registrada em cada plano gerado: a FONTE ÚNICA
# é cerebro_software.VERSAO_MOTOR, a que o próprio motor declara.
# Este nome é só uma referência a ela (leitores legados); a
# gravação lê _cerebro.VERSAO_MOTOR na hora de gravar. NUNCA
# digite uma string de versão aqui: até a correção B-7
# (30/12/2026) vivia neste ponto a string congelada
# "motor-2026-12-13-auditoria", e todo plano gerado desde 13/12
# registrou uma versão que não era a do motor real (1.5.0).
VERSAO_MOTOR = _cerebro.VERSAO_MOTOR


# --- Retentativa de deadlock (micro-lote 23/12/2026) -----------------------
# Diagnóstico (diagnostico-leads-503-2026-12-23): toda escrita da
# fundação roda a bateria de DDL de _garantir_schema (Share locks em
# todas as tabelas) antes do DML; duas escritas concorrentes invertem
# a ordem e o Postgres mata uma com DeadlockDetected (40P01). Sem
# retentativa, o deadlock transitório virava perda definitiva — o
# salvar_lead mostrou (HTTP 503 no aceite do Item 6, 23/12 16:46:14);
# os outros escritores perdiam em silêncio via _fundacao_segura.
# Correção: retentar SÓ deadlock/serialização (sqlstate 40P01/40001),
# 3 tentativas no total, espera curta e crescente com jitter. Qualquer
# outro erro sobe na hora, sem máscara. Cada tentativa abre uma
# transação nova (o corpo _…_uma_vez usa `with _cs._banco()`), e os
# escritores são idempotentes (dedupe/ON CONFLICT), então retentar
# nunca duplica linha. A cura estrutural (schema uma vez por processo
# no boot) é lote próprio futuro; este retry segue útil depois dela.
_SQLSTATES_RETENTAVEIS = ("40P01", "40001")
_TENTATIVAS_DEADLOCK = 3
_ATRASOS_DEADLOCK = (0.15, 0.40)  # antes da 2ª e da 3ª tentativa


def _eh_retentavel(exc):
    return getattr(exc, "sqlstate", None) in _SQLSTATES_RETENTAVEIS


def _com_retentativa_deadlock(rotulo, operacao):
    """Roda `operacao` retentando só em deadlock/serialização.

    Imprime um AVISO por retentativa — a frequência do deadlock fica
    visível no log em vez de invisível. Esgotadas as tentativas,
    relança a exceção original (o comportamento de erro de hoje).
    """
    tentativa = 1
    while True:
        try:
            return operacao()
        except Exception as exc:
            if not _eh_retentavel(exc) or tentativa >= _TENTATIVAS_DEADLOCK:
                raise
            atraso = _ATRASOS_DEADLOCK[tentativa - 1]
            atraso *= 1 + random.uniform(-0.3, 0.3)
            print(f"AVISO deadlock ao {rotulo} (tentativa {tentativa})")
            time.sleep(atraso)
            tentativa += 1


def _schema():
    pg = _cs._usar_postgres()
    id_col = "id SERIAL PRIMARY KEY" if pg else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    ts = "TIMESTAMPTZ" if pg else "TEXT"
    # Epoch em segundos: no Postgres REAL é float4 (~7 dígitos —
    # um epoch de hoje arredonda com erro de até ~128 s); o tipo
    # de 8 bytes lá é DOUBLE PRECISION. No SQLite REAL já é 8
    # bytes. Correção do lote Postgres-padrão (30/12/2026),
    # provada pelos testes de lockout contra o banco real; o
    # mesmo padrão já era usado nas colunas de dinheiro (Bloco 4).
    real8 = "DOUBLE PRECISION" if pg else "REAL"
    return [
        f"""
        CREATE TABLE IF NOT EXISTS planos_gerados (
            {id_col},
            criado_em {ts},
            funil_id TEXT NOT NULL DEFAULT '',
            nome TEXT NOT NULL DEFAULT '',
            ficha_json TEXT NOT NULL DEFAULT '{{}}',
            plano_json TEXT NOT NULL DEFAULT '{{}}',
            versao_motor TEXT NOT NULL DEFAULT '',
            codigo_hash TEXT NOT NULL DEFAULT '',
            ficha_hash TEXT NOT NULL DEFAULT ''
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS leads (
            {id_col},
            criado_em {ts},
            funil_id TEXT NOT NULL DEFAULT '',
            nome TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            whatsapp TEXT NOT NULL DEFAULT '',
            origem TEXT NOT NULL DEFAULT '',
            respostas_json TEXT NOT NULL DEFAULT '{{}}',
            utms_json TEXT NOT NULL DEFAULT '{{}}',
            consentimento INTEGER NOT NULL DEFAULT 0,
            consentimento_texto TEXT NOT NULL DEFAULT '',
            consentimento_em {ts}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS eventos_funil (
            {id_col},
            criado_em {ts},
            funil_id TEXT NOT NULL DEFAULT '',
            evento TEXT NOT NULL DEFAULT '',
            origem TEXT NOT NULL DEFAULT '',
            dados_json TEXT NOT NULL DEFAULT '{{}}',
            utms_json TEXT NOT NULL DEFAULT '{{}}'
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS desfechos (
            {id_col},
            criado_em {ts},
            provedor TEXT NOT NULL DEFAULT '',
            transacao TEXT NOT NULL DEFAULT '',
            evento TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            nome TEXT NOT NULL DEFAULT '',
            produto TEXT NOT NULL DEFAULT '',
            dados_json TEXT NOT NULL DEFAULT '{{}}',
            UNIQUE (provedor, transacao, evento)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_planos_funil ON planos_gerados (funil_id)",
        "CREATE INDEX IF NOT EXISTS idx_leads_funil ON leads (funil_id)",
        "CREATE INDEX IF NOT EXISTS idx_eventos_funil ON eventos_funil (funil_id, evento)",
        "CREATE INDEX IF NOT EXISTS idx_desfechos_transacao ON desfechos (transacao)",
        f"""
        CREATE TABLE IF NOT EXISTS admin_acessos (
            {id_col},
            criado_em {ts},
            email TEXT NOT NULL DEFAULT '',
            sucesso INTEGER NOT NULL DEFAULT 0,
            ip TEXT NOT NULL DEFAULT ''
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS metas_admin (
            chave TEXT PRIMARY KEY,
            valor INTEGER NOT NULL DEFAULT 0,
            atualizado_em {ts}
        )
        """,
        # Bloco 4 (A-SEG2): trilha de ações do painel — quem fez o
        # quê, quando. Acessos já vivem em admin_acessos; ações que
        # alteram estado (metas, reenvios, códigos, anúncios) vivem
        # aqui, para o painel responder "último reenvio: quando?".
        f"""
        CREATE TABLE IF NOT EXISTS admin_acoes (
            {id_col},
            criado_em {ts},
            email TEXT NOT NULL DEFAULT '',
            acao TEXT NOT NULL DEFAULT '',
            alvo TEXT NOT NULL DEFAULT '',
            detalhe TEXT NOT NULL DEFAULT ''
        )
        """,
        # Bloco 4 (A-OP3): seção Anúncios lê de fonte atualizável e
        # datada (antes: números digitados à mão no código).
        f"""
        CREATE TABLE IF NOT EXISTS anuncios_admin (
            chave TEXT PRIMARY KEY,
            valor TEXT NOT NULL DEFAULT '',
            atualizado_em {ts}
        )
        """,
        # Bloco 4 (G-1): violações de invariante do motor gravadas
        # para o painel enxergar — antes eram só um print no stdout.
        # Sem dado pessoal: distância, contagem e as descrições das
        # violações (semana/percentual), como o log já fazia.
        f"""
        CREATE TABLE IF NOT EXISTS invariantes_violacoes (
            {id_col},
            criado_em {ts},
            distancia TEXT NOT NULL DEFAULT '',
            quantidade INTEGER NOT NULL DEFAULT 0,
            violacoes_json TEXT NOT NULL DEFAULT '[]'
        )
        """,
        # Lote Correções Potencialização (I-5): uso das pontes
        # legadas de chave (D-B4-1). Cada conferência de token de
        # re-download/e-book grava QUAL chave conferiu — a própria
        # (segredo atual) ou a legada (derivada) — sem nenhum valor
        # de chave ou token: só superfície, tipo e quando. É o
        # instrumento que dirá em 21/03/2027 se a remoção das pontes
        # se sustenta (uso legado zerado) ou não.
        f"""
        CREATE TABLE IF NOT EXISTS pontes_uso (
            {id_col},
            criado_em {ts},
            superficie TEXT NOT NULL DEFAULT '',
            tipo TEXT NOT NULL DEFAULT ''
        )
        """,
        # L-F/S2 (auditoria do painel 21/12; Avaliação Completa
        # 22/12, P-10): lockout do login do painel persistido POR
        # E-MAIL. Antes os contadores viviam num dict em memória do
        # main e zeravam a cada deploy/restart — e o teto era por
        # (IP, e-mail), sem soma global. Aqui sobrevivem ao restart
        # e somam todos os IPs do mesmo e-mail. bloqueado_ate é
        # epoch de 8 bytes nos dois dialetos (DOUBLE PRECISION no
        # Postgres, REAL no SQLite — ver real8 em _schema):
        # comparação direta com time.time(), sem parse nem fuso.
        f"""
        CREATE TABLE IF NOT EXISTS admin_bloqueios (
            email TEXT PRIMARY KEY,
            falhas INTEGER NOT NULL DEFAULT 0,
            bloqueios INTEGER NOT NULL DEFAULT 0,
            bloqueado_ate {real8} NOT NULL DEFAULT 0,
            atualizado_em {ts}
        )
        """,
        # B-5 Observabilidade (30/12/2026): os erros do sistema
        # como FONTE PRIMÁRIA de evidência. Antes, um erro 500
        # deixava só o tipo da exceção num print do handler global
        # e as falhas da fundação eram um print de uma linha — o
        # alerta de e-mail dizia "detalhes no log do Render", um
        # log sem os detalhes (a falha concreta do incidente do
        # HEAD × Content-Length, 29/12). Agora cada erro vira
        # linha consultável: ID da requisição, método, rota, tipo,
        # mensagem, traceback completo e a versão do motor, vista
        # na seção "Erros do sistema" do painel — a página pra
        # onde o alerta aponta. Sem dado pessoal além do que a
        # própria exceção carrega (o traceback é do código).
        # Retenção de 30 dias (RETENCAO_ERROS_DIAS), no mesmo
        # passo diário de retenção das demais tabelas.
        f"""
        CREATE TABLE IF NOT EXISTS erros_sistema (
            {id_col},
            criado_em {ts},
            req_id TEXT NOT NULL DEFAULT '',
            metodo TEXT NOT NULL DEFAULT '',
            rota TEXT NOT NULL DEFAULT '',
            tipo TEXT NOT NULL DEFAULT '',
            mensagem TEXT NOT NULL DEFAULT '',
            traceback TEXT NOT NULL DEFAULT '',
            origem TEXT NOT NULL DEFAULT '',
            versao_motor TEXT NOT NULL DEFAULT ''
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_erros_sistema_req"
        " ON erros_sistema (req_id)",
    ]


# --- Schema uma vez por processo (cura estrutural B-2) ----------------
# Diagnóstico (Teste do Funil como Comprador, 30/12/2026): TODA
# escrita e leitura da fundação rodava a bateria inteira de DDL de
# _garantir_schema_ddl antes do DML — contra o Postgres remoto são
# ~20 idas e vindas por operação, ~7,7 s medidos em produção, com o
# visitante esperando ~8 s em "Salvando…" no /leads (a escrita que a
# tela espera). Cura (desenhada desde o diagnóstico do deadlock de
# 23/12/2026): garantir o schema UMA vez por processo POR BANCO —
# na subida (garantir_schema_no_boot, chamado pelo lifespan) e,
# como rede de segurança, na primeira operação de cada banco. A
# chave é a identidade do banco (hash da DATABASE_URL no Postgres;
# caminho absoluto no SQLite): trocar de banco no mesmo processo
# regarante no banco novo. O conjunto só ganha a chave DEPOIS do
# sucesso — uma falha transitória tenta de novo na próxima
# operação, exatamente como hoje. Corrida: dentro do processo, a
# trava serializa a primeira garantia; entre processos, dois
# processos subindo juntos executam a bateria ao mesmo tempo —
# seguro como hoje, porque o DDL é todo IF NOT EXISTS e
# _adicionar_coluna é imune a corrida (G-3/Bloco 4). De quebra,
# some a superfície do deadlock de escrita (sem DDL por escrita,
# some a inversão de Share locks entre escritas concorrentes); o
# wrapper de retentativa 40P01/40001 fica, protegendo o DML.
_SCHEMA_TRAVA = threading.Lock()
_SCHEMA_GARANTIDO = set()


def _chave_schema():
    if _cs._usar_postgres():
        url = os.environ.get("DATABASE_URL", "")
        return "pg:" + hashlib.sha256(url.encode("utf-8")).hexdigest()
    return "sqlite:" + os.path.abspath(str(_cs.DB_PATH))


def _garantir_schema(conn):
    """Garante o schema no máximo uma vez por processo e banco."""
    chave = _chave_schema()
    if chave in _SCHEMA_GARANTIDO:
        return
    with _SCHEMA_TRAVA:
        if chave in _SCHEMA_GARANTIDO:
            return
        _garantir_schema_ddl(conn)
        _SCHEMA_GARANTIDO.add(chave)


def garantir_schema_no_boot():
    """Garantia de subida: cria tudo em banco vazio e devolve True.

    NUNCA levanta: banco fora do ar no boot não pode derrubar a
    API — a garantia se repete na primeira escrita (a chave só é
    marcada após sucesso) e a falha fica registrada no log.
    """
    try:
        with _cs._banco() as conn:
            _garantir_schema(conn)
        return True
    except Exception as exc:
        print(f"AVISO Fase 0 (schema no boot): {type(exc).__name__}")
        return False


def _garantir_schema_ddl(conn):
    with _cs._cursor(conn) as cur:
        for ddl in _schema():
            cur.execute(ddl)
        # Migração aditiva: bancos antigos ganham os hashes (C1).
        # Pela via imune à corrida de primeiro acesso (G-3/Bloco 4).
        existentes = _cs._colunas_tabela(conn, "planos_gerados")
        for nome in ("codigo_hash", "ficha_hash"):
            _cs._adicionar_coluna(
                cur, conn, "planos_gerados", nome,
                "TEXT NOT NULL DEFAULT ''", existentes)
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_planos_codigo_hash"
            " ON planos_gerados (codigo_hash)")
        # Bloco 4 (A-OP1): o painel passa a gravar o dinheiro —
        # valor, moeda, comissão de afiliado e afiliado de cada
        # desfecho, extraídos do webhook. Migração aditiva: o
        # histórico anterior fica com NULL/vazio (nunca inventado).
        reais = ("DOUBLE PRECISION" if _cs._usar_postgres()
                 else "REAL")
        existentes_d = _cs._colunas_tabela(conn, "desfechos")
        for nome, tipo in (("valor", reais), ("moeda", "TEXT"),
                           ("comissao_afiliado", reais),
                           ("afiliado", "TEXT")):
            definicao = tipo + (" NOT NULL DEFAULT ''"
                                if tipo == "TEXT" else "")
            _cs._adicionar_coluna(cur, conn, "desfechos", nome,
                                  definicao, existentes_d)
        # Lote Postgres-padrão (30/12/2026): bancos Postgres
        # criados antes da correção têm bloqueado_ate como REAL
        # (float4) — a janela do lockout derivava até ~128 s.
        # Converte uma vez; depois o tipo já é double precision
        # e esta checagem não altera mais nada.
        if _cs._usar_postgres():
            cur.execute(
                "SELECT data_type FROM information_schema.columns"
                " WHERE table_schema = 'public'"
                " AND table_name = 'admin_bloqueios'"
                " AND column_name = 'bloqueado_ate'")
            tipo_atual = cur.fetchone()
            if tipo_atual and tipo_atual[0] == "real":
                cur.execute(
                    "ALTER TABLE admin_bloqueios"
                    " ALTER COLUMN bloqueado_ate"
                    " TYPE DOUBLE PRECISION")


def _json(dados):
    return json.dumps(dados or {}, ensure_ascii=False, default=str)


def _ph():
    return _cs._ph()


def salvar_plano_gerado(ficha, plano, funil_id="", versao_motor=None,
                        codigo_hash="", ficha_hash=""):
    """Salva ficha (sem código) + plano + versão do motor.

    `ficha` e `plano` são dicts já sanitizados por quem chama
    (o código de acesso nunca entra aqui). Devolve o id da linha.
    Retenta em deadlock (micro-lote 23/12/2026).
    """
    return _com_retentativa_deadlock(
        "salvar plano gerado",
        lambda: _salvar_plano_gerado_uma_vez(
            ficha, plano, funil_id, versao_motor, codigo_hash, ficha_hash),
    )


def _salvar_plano_gerado_uma_vez(ficha, plano, funil_id="", versao_motor=None,
                                codigo_hash="", ficha_hash=""):
    ficha = dict(ficha or {})
    ficha.pop("codigo_acesso", None)  # cinto e suspensório
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO planos_gerados"
                f" (criado_em, funil_id, nome, ficha_json, plano_json,"
                f" versao_motor, codigo_hash, ficha_hash)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}, {_ph()}, {_ph()})"
                + (" RETURNING id" if _cs._usar_postgres() else ""),
                (
                    (funil_id or "").strip(),
                    str(ficha.get("nome") or ""),
                    _json(ficha),
                    _json(plano),
                    versao_motor or _cerebro.VERSAO_MOTOR,
                    (codigo_hash or "").strip(),
                    (ficha_hash or "").strip(),
                ),
            )
            if _cs._usar_postgres():
                row = cur.fetchone()
                return row[0] if row else None
            return cur.lastrowid


def salvar_lead(nome, email, whatsapp, origem, respostas, utms,
                consentimento, consentimento_texto, funil_id=""):
    """Salva um lead do quiz/amostra. Só com consentimento explícito.

    Devolve o id, ou None se o consentimento não veio (nada é salvo
    sem consentimento — LGPD). Um mesmo funil_id pode atualizar o
    contato se a pessoa enviar de novo: apaga o anterior do mesmo
    funil e insere o novo, para não duplicar a mesma pessoa.
    Retenta em deadlock (micro-lote 23/12/2026): foi a vítima do
    503 de 23/12 16:46:14; idempotente pelo dedupe por funil_id.
    """
    if not consentimento:
        return None
    return _com_retentativa_deadlock(
        "salvar lead",
        lambda: _salvar_lead_uma_vez(
            nome, email, whatsapp, origem, respostas, utms,
            consentimento, consentimento_texto, funil_id),
    )


def _salvar_lead_uma_vez(nome, email, whatsapp, origem, respostas, utms,
                         consentimento, consentimento_texto, funil_id=""):
    funil_id = (funil_id or "").strip()
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            if funil_id:
                cur.execute(
                    f"DELETE FROM leads WHERE funil_id = {_ph()}",
                    (funil_id,),
                )
            cur.execute(
                f"INSERT INTO leads"
                f" (criado_em, funil_id, nome, email, whatsapp, origem,"
                f"  respostas_json, utms_json, consentimento,"
                f"  consentimento_texto, consentimento_em)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}, {_ph()}, 1, {_ph()}, {_cs._agora_sql()})"
                + (" RETURNING id" if _cs._usar_postgres() else ""),
                (
                    funil_id,
                    (nome or "").strip(),
                    (email or "").strip().lower(),
                    (whatsapp or "").strip(),
                    (origem or "").strip(),
                    _json(respostas),
                    _json(utms),
                    (consentimento_texto or "").strip(),
                ),
            )
            if _cs._usar_postgres():
                row = cur.fetchone()
                return row[0] if row else None
            return cur.lastrowid


def registrar_evento(funil_id, evento, origem="", dados=None, utms=None):
    """Registra um evento do funil ligado pelo funil_id.

    Retenta em deadlock (micro-lote 23/12/2026) — antes a perda era
    silenciosa via _fundacao_segura.
    """
    return _com_retentativa_deadlock(
        "registrar evento",
        lambda: _registrar_evento_uma_vez(
            funil_id, evento, origem, dados, utms),
    )


def _registrar_evento_uma_vez(funil_id, evento, origem="", dados=None,
                              utms=None):
    """Grava a ocorrência (uma tentativa, sem retentativa).

    A camada de dados grava TODA ocorrência que o servidor decide
    registrar — é a premissa do L-C (publicado): as contagens brutas
    do painel ("eventos no total") são ocorrências reais e rotuladas,
    e a leitura do funil separa funis distintos. O dedupe de
    reenvio/retry do cliente mora na borda (POST /eventos, L-I/PV-B),
    não aqui: quem chama esta função está afirmando uma ocorrência.
    """
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO eventos_funil"
                f" (criado_em, funil_id, evento, origem, dados_json, utms_json)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()}, {_ph()}, {_ph()})",
                (
                    (funil_id or "").strip(),
                    (evento or "").strip(),
                    (origem or "").strip(),
                    _json(dados),
                    _json(utms),
                ),
            )
    return True


# L-I/PV-B (Higiene de dados): janela do dedupe de eventos na borda.
# O reenvio/retry do MESMO evento pelo cliente (mesmo funil, tipo,
# origem e payload idênticos) dentro da janela é a mesma ocorrência
# chegando duas vezes (duplo clique, beacon repetido, retry de rede)
# — não uma segunda ocorrência. Quem confere é o POST /eventos; as
# gravações do próprio servidor (lead, amostra, plano) nascem de
# ações 1:1 e não passam por esta conferência.
DEDUPE_EVENTOS_JANELA_SEGUNDOS = 10


def evento_recente_identico(funil_id, evento, origem="",
                            dados=None, utms=None):
    """True se já existe evento idêntico dentro da janela de dedupe."""
    if _cs._usar_postgres():
        janela = ("criado_em >= NOW() - INTERVAL "
                  f"'{DEDUPE_EVENTOS_JANELA_SEGUNDOS} seconds'")
    else:
        janela = ("criado_em >= datetime('now', "
                  f"'-{DEDUPE_EVENTOS_JANELA_SEGUNDOS} seconds')")
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT id FROM eventos_funil WHERE funil_id = {_ph()}"
                f" AND evento = {_ph()} AND origem = {_ph()}"
                f" AND dados_json = {_ph()} AND utms_json = {_ph()}"
                f" AND {janela} LIMIT 1",
                (
                    (funil_id or "").strip(),
                    (evento or "").strip(),
                    (origem or "").strip(),
                    _json(dados),
                    _json(utms),
                ),
            )
            return cur.fetchone() is not None


def registrar_desfecho(provedor, transacao, evento, status="",
                       email="", nome="", produto="", dados=None,
                       valor=None, moeda="", comissao_afiliado=None,
                       afiliado=""):
    """Registra desfecho de venda (compra, reembolso, cancelamento...).

    Idempotente: reentrega do mesmo provedor+transação+evento não
    duplica (ON CONFLICT DO NOTHING / INSERT OR IGNORE). Devolve
    True se inseriu agora, False se já existia.

    Bloco 4 (A-OP1): valor/moeda/comissão/afiliado extraídos do
    webhook são gravados em colunas próprias. None/vazio quando o
    provedor não entrega o campo — nunca número inventado.

    Retenta em deadlock (micro-lote 23/12/2026) — antes a perda era
    silenciosa via _fundacao_segura; idempotente pelo ON CONFLICT.
    """
    transacao = (transacao or "").strip()
    evento = (evento or "").strip()
    if not transacao or not evento:
        return False
    return _com_retentativa_deadlock(
        "registrar desfecho",
        lambda: _registrar_desfecho_uma_vez(
            provedor, transacao, evento, status, email, nome, produto,
            dados, valor, moeda, comissao_afiliado, afiliado),
    )


def _registrar_desfecho_uma_vez(provedor, transacao, evento, status="",
                                email="", nome="", produto="", dados=None,
                                valor=None, moeda="", comissao_afiliado=None,
                                afiliado=""):
    conflito = (
        " ON CONFLICT (provedor, transacao, evento) DO NOTHING"
        if _cs._usar_postgres() else ""
    )
    verbo = "INSERT INTO" if _cs._usar_postgres() else "INSERT OR IGNORE INTO"
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"{verbo} desfechos"
                f" (criado_em, provedor, transacao, evento, status,"
                f"  email, nome, produto, dados_json, valor, moeda,"
                f"  comissao_afiliado, afiliado)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}, {_ph()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}){conflito}",
                (
                    (provedor or "").strip(),
                    transacao,
                    evento,
                    (status or "").strip(),
                    (email or "").strip(),
                    (nome or "").strip(),
                    (produto or "").strip(),
                    _json(dados),
                    valor,
                    (moeda or "").strip().upper(),
                    comissao_afiliado,
                    (afiliado or "").strip(),
                ),
            )
            return cur.rowcount == 1


# --- Leituras (testes, suporte e análises futuras) --------------------------

def _linhas(tabela, colunas, onde="", params=()):
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT {colunas} FROM {tabela} {onde} ORDER BY id",
                params,
            )
            nomes = [c.strip() for c in colunas.split(",")]
            return [dict(zip(nomes, row)) for row in cur.fetchall()]


def listar_planos_gerados():
    return _linhas(
        "planos_gerados",
        "id, criado_em, funil_id, nome, ficha_json, plano_json, versao_motor",
    )


def listar_leads():
    return _linhas(
        "leads",
        "id, criado_em, funil_id, nome, email, whatsapp, origem,"
        " respostas_json, utms_json, consentimento, consentimento_texto,"
        " consentimento_em",
    )


def listar_eventos(funil_id=None):
    if funil_id:
        return _linhas(
            "eventos_funil",
            "id, criado_em, funil_id, evento, origem, dados_json, utms_json",
            f"WHERE funil_id = {_ph()}",
            (funil_id,),
        )
    return _linhas(
        "eventos_funil",
        "id, criado_em, funil_id, evento, origem, dados_json, utms_json",
    )


def listar_desfechos():
    return _linhas(
        "desfechos",
        "id, criado_em, provedor, transacao, evento, status, email,"
        " nome, produto, dados_json",
    )


# --- Leituras da área administrativa (somente leitura) ---------------------

def _linhas_desc(tabela, colunas, limite=100, onde="", params=()):
    limite = max(1, min(int(limite or 100), 500))
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT {colunas} FROM {tabela} {onde}"
                f" ORDER BY id DESC LIMIT {limite}",
                params,
            )
            nomes = [c.strip() for c in colunas.split(",")]
            return [dict(zip(nomes, row)) for row in cur.fetchall()]


def admin_planos(busca="", limite=100):
    """Planilhas geradas, mais recentes primeiro; busca em nome/ficha."""
    busca = (busca or "").strip()
    colunas = "id, criado_em, funil_id, nome, ficha_json, plano_json, versao_motor"
    if busca:
        like = "ILIKE" if _cs._usar_postgres() else "LIKE"
        termo = f"%{busca}%"
        return _linhas_desc(
            "planos_gerados", colunas, limite,
            f"WHERE nome {like} {_ph()} OR ficha_json {like} {_ph()}"
            f" OR funil_id {like} {_ph()}",
            (termo, termo, termo),
        )
    return _linhas_desc("planos_gerados", colunas, limite)


def plano_por_codigo_hash(codigo_hash):
    """O plano gerado mais recente de um código (pelo hash dele).

    Bloco 3 (pós-venda): a cadeia lê daqui a data da prova e a
    distância REAIS do comprador, e o E-3 regenera os arquivos
    deste plano gravado. O código em si nunca é salvo — só o hash.
    """
    linhas = _linhas_desc(
        "planos_gerados",
        "id, criado_em, funil_id, nome, ficha_json, plano_json,"
        " versao_motor, codigo_hash",
        1, f"WHERE codigo_hash = {_ph()}", ((codigo_hash or "").strip(),),
    )
    return linhas[0] if linhas else None


def admin_plano(plano_id):
    linhas = _linhas_desc(
        "planos_gerados",
        "id, criado_em, funil_id, nome, ficha_json, plano_json, versao_motor",
        1, f"WHERE id = {_ph()}", (int(plano_id),),
    )
    return linhas[0] if linhas else None


def admin_leads(limite=50):
    # Pacote Painel (L-C): consentimento entra na leitura — o CSV de
    # leads passa a exibir UTMs e consentimento (capturados desde a
    # fundação, invisíveis até aqui). A tabela do painel não muda.
    return _linhas_desc(
        "leads",
        "id, criado_em, funil_id, nome, email, whatsapp, origem,"
        " respostas_json, utms_json, consentimento,"
        " consentimento_texto, consentimento_em",
        limite,
    )


def admin_eventos(limite=50):
    return _linhas_desc(
        "eventos_funil",
        "id, criado_em, funil_id, evento, origem, dados_json, utms_json",
        limite,
    )


def admin_desfechos(limite=50):
    return _linhas_desc(
        "desfechos",
        "id, criado_em, provedor, transacao, evento, status, email,"
        " nome, produto, valor, moeda, comissao_afiliado, afiliado",
        limite,
    )


# --- Bloco 4: dinheiro gravado (A-OP1) ---------------------------------

def admin_financeiro():
    """Receita gravada dos webhooks, separada por moeda (nunca somada).

    Só vendas aprovadas (PURCHASE_APPROVED / PAYMENT_RECEIVED /
    PAYMENT_CONFIRMED) com valor gravado contam. Mês atual × mês
    anterior, no fuso de Brasília (o criado_em é UTC; o painel já
    exibe tudo em horário de Brasília). Histórico anterior ao Bloco
    4 não tem valor no banco: fica fora, declarado no painel.
    """
    from datetime import datetime, timedelta, timezone

    fuso = timezone(timedelta(hours=-3))
    agora = datetime.now(fuso)
    mes_atual = (agora.year, agora.month)
    ano_ant, mes_ant = (agora.year - 1, 12) if agora.month == 1 \
        else (agora.year, agora.month - 1)
    meses = {mes_atual: "atual", (ano_ant, mes_ant): "anterior"}
    saida = {}
    for moeda in ("BRL", "USD"):
        saida[moeda] = {
            "atual": 0.0, "anterior": 0.0, "vendas_atual": 0,
            "vendas_anterior": 0, "comissao_atual": 0.0,
            "comissao_anterior": 0.0,
        }

    def _quando(valor):
        if valor is None:
            return None
        if isinstance(valor, str):
            try:
                valor = datetime.fromisoformat(
                    valor.replace("Z", "+00:00"))
            except ValueError:
                return None
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        return valor.astimezone(fuso)

    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                "SELECT criado_em, evento, valor, moeda,"
                " comissao_afiliado FROM desfechos")
            for criado_em, evento, valor, moeda, comissao \
                    in cur.fetchall():
                ev = (evento or "").upper()
                if ev not in ("PURCHASE_APPROVED", "PAYMENT_RECEIVED",
                              "PAYMENT_CONFIRMED"):
                    continue
                if valor is None:
                    continue
                moeda = (moeda or "").upper()
                if moeda not in saida:
                    continue
                quando = _quando(criado_em)
                if quando is None:
                    continue
                rotulo = meses.get((quando.year, quando.month))
                if rotulo is None:
                    continue
                saida[moeda][rotulo] += float(valor)
                saida[moeda][f"vendas_{rotulo}"] += 1
                if comissao is not None:
                    saida[moeda][f"comissao_{rotulo}"] += float(comissao)
    return saida


def admin_vendas_por_afiliado(limite=20):
    """Vendas aprovadas agrupadas por afiliado gravado (A-OP1)."""
    linhas = {}
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                "SELECT afiliado, moeda, valor, comissao_afiliado"
                " FROM desfechos WHERE evento IN"
                " ('PURCHASE_APPROVED', 'PAYMENT_RECEIVED',"
                "  'PAYMENT_CONFIRMED') AND afiliado <> ''")
            for afiliado, moeda, valor, comissao in cur.fetchall():
                chave = (afiliado, (moeda or "").upper())
                item = linhas.setdefault(
                    chave, {"afiliado": afiliado,
                            "moeda": chave[1], "vendas": 0,
                            "valor": 0.0, "comissao": 0.0})
                item["vendas"] += 1
                if valor is not None:
                    item["valor"] += float(valor)
                if comissao is not None:
                    item["comissao"] += float(comissao)
    ordenadas = sorted(linhas.values(),
                       key=lambda i: (-i["vendas"], i["afiliado"]))
    return ordenadas[:limite]


# --- Bloco 4: trilha de ações do painel (A-SEG2) ------------------------

def registrar_acao_admin(email, acao, alvo="", detalhe=""):
    """Grava uma ação que alterou estado no painel (quem/o quê/quando)."""
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO admin_acoes"
                f" (criado_em, email, acao, alvo, detalhe)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()})",
                ((email or "").strip(), (acao or "").strip(),
                 (alvo or "").strip(), (detalhe or "").strip()),
            )
    return True


def admin_acoes(limite=20):
    return _linhas_desc(
        "admin_acoes", "id, criado_em, email, acao, alvo, detalhe",
        limite)


def ultimo_reenvio_codigo(transacao):
    """Quando foi o último reenvio manual do código desta venda."""
    linhas = _linhas_desc(
        "admin_acoes", "id, criado_em, email, acao, alvo, detalhe",
        1, f"WHERE acao = {_ph()} AND alvo = {_ph()}",
        ("reenvio_codigo", (transacao or "").strip()))
    return linhas[0]["criado_em"] if linhas else None


# --- Bloco 4: anúncios atualizáveis (A-OP3) ------------------------------

# Registro inicial = os números manuais que o painel exibia até o
# Bloco 4, com a data real deles. Não é frescor: é a migração
# honesta do que existia, agora datado e editável.
_ANUNCIOS_MIGRACAO = {
    "gasto": "R$ 19,19",
    "cliques": "34",
    "leads": "0",
    "referencia": "até 11/12/2026",
    "nota": "desde 09/12, campanha Quiz (Lead); 30 dos cliques eram"
            " Audience Network, excluída em 11/12",
}


def admin_anuncios():
    """Valores da seção Anúncios; sem registro, devolve a migração."""
    valores = dict(_ANUNCIOS_MIGRACAO)
    atualizado_em = None
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                "SELECT chave, valor, atualizado_em FROM anuncios_admin")
            for chave, valor, quando in cur.fetchall():
                if chave in valores:
                    valores[chave] = valor
                    if quando is not None:
                        atualizado_em = quando
    valores["atualizado_em"] = atualizado_em
    return valores


def salvar_anuncios(valores):
    """Salva os campos conhecidos da seção Anúncios (texto, datado)."""
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            for chave in _ANUNCIOS_MIGRACAO:
                if chave not in valores:
                    continue
                texto = str(valores[chave] or "").strip()[:200]
                if _cs._usar_postgres():
                    cur.execute(
                        "INSERT INTO anuncios_admin"
                        " (chave, valor, atualizado_em) VALUES"
                        f" ({_ph()}, {_ph()}, {_cs._agora_sql()})"
                        " ON CONFLICT (chave) DO UPDATE SET"
                        " valor = EXCLUDED.valor,"
                        " atualizado_em = EXCLUDED.atualizado_em",
                        (chave, texto))
                else:
                    cur.execute(
                        "INSERT OR REPLACE INTO anuncios_admin"
                        " (chave, valor, atualizado_em) VALUES"
                        f" ({_ph()}, {_ph()}, {_cs._agora_sql()})",
                        (chave, texto))
    return True


# --- Bloco 4: invariantes visíveis (G-1) ---------------------------------

def registrar_violacoes_invariantes(distancia, violacoes):
    """Grava uma ocorrência de violação de invariante do motor.

    Sem dado pessoal: distância, contagem e as descrições das
    violações (semana/percentual), como o print de log já fazia.
    """
    violacoes = [str(v) for v in (violacoes or [])]
    if not violacoes:
        return False
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO invariantes_violacoes"
                f" (criado_em, distancia, quantidade, violacoes_json)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()})",
                ((distancia or "").strip(), len(violacoes),
                 _json(violacoes)),
            )
    return True


def admin_violacoes_invariantes(limite=20):
    return _linhas_desc(
        "invariantes_violacoes",
        "id, criado_em, distancia, quantidade, violacoes_json",
        limite)


def contar_violacoes_invariantes(dias=30):
    """Ocorrências (não violações individuais) nos últimos N dias."""
    from datetime import datetime, timedelta, timezone

    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    total = 0
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute("SELECT criado_em FROM invariantes_violacoes")
            for (criado_em,) in cur.fetchall():
                if criado_em is None:
                    continue
                valor = criado_em
                if isinstance(valor, str):
                    try:
                        valor = datetime.fromisoformat(
                            valor.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if valor.tzinfo is None:
                    valor = valor.replace(tzinfo=timezone.utc)
                if valor >= corte:
                    total += 1
    return total


# --- B-5 Observabilidade: erros do sistema (30/12/2026) --------------------
# A tabela erros_sistema é a fonte primária da evidência de erro
# (desenho emendado pelo estudo de confronto, §5.2): quem grava é
# o main, pela via que nunca lança (o ponto único
# _registrar_erro_sistema, que conta a própria falha no /health);
# quem lê é o painel. A retenção (30 dias) roda no mesmo passo
# diário das demais — função própria, chamada pelo worker ao
# lado de expurgar_retencao, pra não mudar o contrato (o dict de
# contagens) que os testes da retenção LGPD já travam.

RETENCAO_ERROS_DIAS = 30


def registrar_erro_sistema(req_id, metodo, rota, tipo, mensagem,
                           traceback_txt, origem):
    """Grava um erro do sistema; devolve True.

    A versão do motor é lida da fonte única na hora de gravar
    (mesma regra da B-7). Retenta em deadlock, como as demais
    escritas da fundação. Quem chama trata a falha como
    best-effort — esta função NÃO engole exceção: é o chamador
    (main._registrar_erro_sistema) que decide contar a falha.
    """
    return _com_retentativa_deadlock(
        "registrar erro do sistema",
        lambda: _registrar_erro_sistema_uma_vez(
            req_id, metodo, rota, tipo, mensagem, traceback_txt,
            origem),
    )


def _registrar_erro_sistema_uma_vez(req_id, metodo, rota, tipo,
                                    mensagem, traceback_txt, origem):
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO erros_sistema"
                f" (criado_em, req_id, metodo, rota, tipo, mensagem,"
                f" traceback, origem, versao_motor)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()})",
                ((req_id or "").strip(), (metodo or "").strip(),
                 (rota or "").strip(), (tipo or "").strip(),
                 (mensagem or "")[:2000],
                 (traceback_txt or "")[:12000],
                 (origem or "").strip(), _cerebro.VERSAO_MOTOR),
            )
    return True


def admin_erros_sistema(limite=50, busca=""):
    """Erros recentes, mais novos primeiro; a busca casa ID da
    requisição, rota ou tipo (é a busca que o alerta indica)."""
    colunas = ("id, criado_em, req_id, metodo, rota, tipo,"
               " mensagem, traceback, origem, versao_motor")
    busca = (busca or "").strip()
    if busca:
        like = "ILIKE" if _cs._usar_postgres() else "LIKE"
        termo = f"%{busca}%"
        return _linhas_desc(
            "erros_sistema", colunas, limite,
            f"WHERE req_id {like} {_ph()} OR rota {like} {_ph()}"
            f" OR tipo {like} {_ph()}",
            (termo, termo, termo),
        )
    return _linhas_desc("erros_sistema", colunas, limite)


def contar_erros_sistema(dias=1):
    """Erros registrados nos últimos N dias (janela do painel)."""
    from datetime import datetime, timedelta, timezone

    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    total = 0
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute("SELECT criado_em FROM erros_sistema")
            for (criado_em,) in cur.fetchall():
                if criado_em is None:
                    continue
                valor = criado_em
                if isinstance(valor, str):
                    try:
                        valor = datetime.fromisoformat(
                            valor.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                if valor.tzinfo is None:
                    valor = valor.replace(tzinfo=timezone.utc)
                if valor >= corte:
                    total += 1
    return total


def expurgar_erros_sistema():
    """Retenção dos erros: apaga os de mais de 30 dias e devolve
    quantos saíram. Roda no passo diário de retenção do worker,
    ao lado de expurgar_retencao (que mantém o próprio contrato).
    """
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                "DELETE FROM erros_sistema WHERE "
                + _antes_de(RETENCAO_ERROS_DIAS))
            return cur.rowcount


# --- Lote Correções Potencialização: pontes legadas (I-5) ----------------

def registrar_uso_ponte(superficie, tipo):
    """Registra que uma conferência de token usou a chave própria
    ou a legada. Sem valor de chave/token — só superfície
    ('redownload'/'ebook'), tipo ('propria'/'legada') e quando.
    Chamado pela via que nunca bloqueia (_fundacao_segura)."""
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO pontes_uso (criado_em, superficie, tipo)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()})",
                ((superficie or "").strip(), (tipo or "").strip()),
            )
    return True


def resumo_uso_pontes():
    """Contagens por superfície × tipo: total e últimos 30 dias."""
    from datetime import datetime, timedelta, timezone

    corte = datetime.now(timezone.utc) - timedelta(days=30)
    resumo = {}
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                "SELECT superficie, tipo, criado_em FROM pontes_uso")
            for superficie, tipo, criado_em in cur.fetchall():
                chave = (superficie or "?", tipo or "?")
                item = resumo.setdefault(
                    chave, {"total": 0, "ultimos_30d": 0})
                item["total"] += 1
                valor = criado_em
                if isinstance(valor, str):
                    try:
                        valor = datetime.fromisoformat(
                            valor.replace("Z", "+00:00"))
                    except ValueError:
                        valor = None
                if valor is not None:
                    if valor.tzinfo is None:
                        valor = valor.replace(tzinfo=timezone.utc)
                    if valor >= corte:
                        item["ultimos_30d"] += 1
    return resumo


def admin_resumo():
    """Contagens reais do painel central (funil, leads, desfechos)."""
    from datetime import datetime, timedelta, timezone

    agora = datetime.now(timezone.utc)
    resumo = {
        "planos_total": 0, "planos_7d": 0,
        "leads_total": 0, "leads_7d": 0,
        "eventos_por_tipo": {}, "eventos_7d_por_tipo": {},
        "desfechos_por_evento": {}, "compras": 0, "reembolsos": 0,
        "compras_pt": 0, "compras_en": 0, "compras_outro": 0,
        "reembolsos_pt": 0, "reembolsos_en": 0,
        "eventos_pt": {}, "eventos_en": {},
        "eventos_7d_pt": {}, "eventos_7d_en": {},
        # Pacote Painel (L-C/V1): funis DISTINTOS por evento — a
        # exibição do funil conta visitantes (um funil_id uma vez
        # por etapa), não linhas brutas de eventos_funil.
        "funis_por_tipo": {}, "funis_pt": {}, "funis_en": {},
    }

    def _idioma_evento(origem, dados_json):
        texto = f"{origem or ''} {dados_json or ''}".lower()
        return "en" if ("quiz_en" in texto or "venda_en" in texto
                        or '"idioma": "en"' in texto
                        or '"idioma":"en"' in texto) else "pt"

    def _idioma_produto(produto):
        nome = (produto or "").lower()
        if "personalized running plan" in nome:
            return "en"
        if "planilha" in nome:
            return "pt"
        return "outro"

    def _quando(valor):
        if valor is None:
            return None
        if isinstance(valor, str):
            try:
                valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
            except ValueError:
                return None
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        return valor

    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            for tabela, chave in (("planos_gerados", "planos"),
                                  ("leads", "leads")):
                cur.execute(f"SELECT criado_em FROM {tabela}")
                for (criado_em,) in cur.fetchall():
                    resumo[f"{chave}_total"] += 1
                    quando = _quando(criado_em)
                    if quando and quando >= agora - timedelta(days=7):
                        resumo[f"{chave}_7d"] += 1
            cur.execute("SELECT evento, criado_em, origem, dados_json,"
                        " funil_id FROM eventos_funil")
            _funis_vistos = {}
            for evento, criado_em, origem, dados_json, funil_id \
                    in cur.fetchall():
                evento = evento or "(sem nome)"
                resumo["eventos_por_tipo"][evento] = (
                    resumo["eventos_por_tipo"].get(evento, 0) + 1)
                idioma = _idioma_evento(origem, dados_json)
                chave = f"eventos_{idioma}"
                resumo[chave][evento] = resumo[chave].get(evento, 0) + 1
                # L-C/V1: funil distinto — o mesmo funil_id conta
                # UMA vez por evento (e por idioma), por mais linhas
                # que tenha gravado. Linha sem funil_id não atribui.
                fid = (funil_id or "").strip()
                if fid:
                    vistos = _funis_vistos.setdefault(evento, set())
                    if fid not in vistos:
                        vistos.add(fid)
                        resumo["funis_por_tipo"][evento] = (
                            resumo["funis_por_tipo"].get(evento, 0) + 1)
                    vistos_idioma = _funis_vistos.setdefault(
                        f"{idioma}:{evento}", set())
                    if fid not in vistos_idioma:
                        vistos_idioma.add(fid)
                        chave_f = f"funis_{idioma}"
                        resumo[chave_f][evento] = (
                            resumo[chave_f].get(evento, 0) + 1)
                quando = _quando(criado_em)
                if quando and quando >= agora - timedelta(days=7):
                    resumo["eventos_7d_por_tipo"][evento] = (
                        resumo["eventos_7d_por_tipo"].get(evento, 0) + 1)
                    chave7 = f"eventos_7d_{idioma}"
                    resumo[chave7][evento] = (
                        resumo[chave7].get(evento, 0) + 1)
            cur.execute("SELECT evento, status, produto FROM desfechos")
            for evento, status, produto in cur.fetchall():
                chave = evento or "(sem nome)"
                resumo["desfechos_por_evento"][chave] = (
                    resumo["desfechos_por_evento"].get(chave, 0) + 1)
                texto = f"{evento} {status}".upper()
                idioma = _idioma_produto(produto)
                if "APPROVED" in texto or "COMPLETE" in texto or "PAID" in texto:
                    resumo["compras"] += 1
                    resumo[f"compras_{idioma}"] += 1
                if "REFUND" in texto or "REEMBOLSO" in texto:
                    resumo["reembolsos"] += 1
                    if idioma in ("pt", "en"):
                        resumo[f"reembolsos_{idioma}"] += 1
    return resumo


def admin_series(dias=30):
    """Séries diárias reais para os gráficos do painel (últimos N dias).

    Devolve lista de dicts por dia (mais antigo primeiro) com vendas
    aprovadas, leads, planilhas geradas e eventos do funil. Dia sem
    registro entra com zero: gráfico honesto, nada inventado.
    """
    from datetime import datetime, timedelta, timezone

    dias = max(7, min(int(dias or 30), 90))
    hoje = datetime.now(timezone(timedelta(hours=-3))).date()
    base = {hoje - timedelta(days=i): {
        "dia": (hoje - timedelta(days=i)).isoformat(),
        "vendas": 0, "vendas_pt": 0, "vendas_en": 0,
        "leads": 0, "planos": 0, "eventos": 0,
    } for i in range(dias)}

    def _data(valor):
        # Avaliação 22/12 (P-6): o dia é o de BRASÍLIA, como em
        # admin_mes_atual e no cabeçalho do painel. Antes era o dia
        # UTC do carimbo: registro das 21h–24h de Brasília caía no
        # dia seguinte no gráfico da Evolução e o mesmo fato tinha
        # dois dias diferentes em duas seções do painel.
        if valor is None:
            return None
        if isinstance(valor, str):
            try:
                valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
            except ValueError:
                return None
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        return valor.astimezone(
            timezone(timedelta(hours=-3))).date()

    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            for tabela, chave in (("leads", "leads"),
                                  ("planos_gerados", "planos"),
                                  ("eventos_funil", "eventos")):
                cur.execute(f"SELECT criado_em FROM {tabela}")
                for (criado_em,) in cur.fetchall():
                    d = _data(criado_em)
                    if d in base:
                        base[d][chave] += 1
            cur.execute("SELECT criado_em, evento, status, produto"
                        " FROM desfechos")
            for criado_em, evento, status, produto in cur.fetchall():
                texto = f"{evento} {status}".upper()
                if not ("APPROVED" in texto or "COMPLETE" in texto
                        or "PAID" in texto):
                    continue
                d = _data(criado_em)
                if d in base:
                    base[d]["vendas"] += 1
                    nome = (produto or "").lower()
                    if "personalized running plan" in nome:
                        base[d]["vendas_en"] += 1
                    elif "planilha" in nome:
                        base[d]["vendas_pt"] += 1
    return [base[d] for d in sorted(base)]


# --- Metas do painel (editáveis pelo administrador) ------------------------

METAS_CHAVES = ("vendas_mes", "vendas_br_mes", "vendas_en_mes",
                "leads_mes", "planilhas_mes")


def admin_metas():
    """Metas mensais definidas no painel; 0 = sem meta definida."""
    metas = {chave: 0 for chave in METAS_CHAVES}
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute("SELECT chave, valor FROM metas_admin")
            for chave, valor in cur.fetchall():
                if chave in metas:
                    metas[chave] = max(0, int(valor or 0))
    return metas


def salvar_metas(valores):
    """Salva metas mensais (só chaves conhecidas, 0 a 100.000)."""
    limpos = {}
    for chave in METAS_CHAVES:
        if chave not in (valores or {}):
            continue
        try:
            valor = int(valores[chave])
        except (TypeError, ValueError):
            continue
        limpos[chave] = max(0, min(valor, 100000))
    if not limpos:
        return admin_metas()
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            for chave, valor in limpos.items():
                cur.execute(
                    f"INSERT INTO metas_admin (chave, valor, atualizado_em)"
                    f" VALUES ({_ph()}, {_ph()}, {_cs._agora_sql()})"
                    f" ON CONFLICT (chave) DO UPDATE SET"
                    f" valor = EXCLUDED.valor,"
                    f" atualizado_em = EXCLUDED.atualizado_em",
                    (chave, valor),
                )
    return admin_metas()


def admin_mes_atual():
    """Contagens reais do mês corrente (horário de Brasília, UTC-3).

    Vendas aprovadas (desfechos), leads e planilhas geradas desde o
    dia 1º do mês. É a base do progresso das metas: dado real, sem
    projeção misturada.
    """
    from datetime import datetime, timedelta, timezone

    brasilia = timezone(timedelta(hours=-3))
    agora = datetime.now(brasilia)
    resultado = {"vendas": 0, "vendas_pt": 0, "vendas_en": 0,
                 "leads": 0, "planos": 0,
                 "mes": agora.strftime("%m/%Y"),
                 "dia": agora.day,
                 "dias_no_mes": _dias_no_mes(agora.year, agora.month)}

    def _no_mes(valor):
        if valor is None:
            return False
        if isinstance(valor, str):
            try:
                valor = datetime.fromisoformat(
                    valor.replace("Z", "+00:00"))
            except ValueError:
                return False
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        local = valor.astimezone(brasilia)
        return local.year == agora.year and local.month == agora.month

    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            for tabela, chave in (("leads", "leads"),
                                  ("planos_gerados", "planos")):
                cur.execute(f"SELECT criado_em FROM {tabela}")
                resultado[chave] = sum(
                    1 for (criado_em,) in cur.fetchall()
                    if _no_mes(criado_em))
            cur.execute("SELECT criado_em, evento, status, produto"
                        " FROM desfechos")
            for criado_em, evento, status, produto in cur.fetchall():
                texto = f"{evento} {status}".upper()
                if ("APPROVED" in texto or "COMPLETE" in texto
                        or "PAID" in texto) and _no_mes(criado_em):
                    resultado["vendas"] += 1
                    nome = (produto or "").lower()
                    if "personalized running plan" in nome:
                        resultado["vendas_en"] += 1
                    elif "planilha" in nome:
                        resultado["vendas_pt"] += 1
    return resultado


def _dias_no_mes(ano, mes):
    import calendar

    return calendar.monthrange(ano, mes)[1]


# --- Log de acesso ao painel (A9) -------------------------------------------

def registrar_acesso_admin(email, sucesso, ip=""):
    """Registra tentativa de login no painel (sucesso ou falha)."""
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"INSERT INTO admin_acessos"
                f" (criado_em, email, sucesso, ip)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()})",
                ((email or "").strip().lower()[:120],
                 1 if sucesso else 0, (ip or "").strip()[:64]),
            )
    return True


def admin_acessos(limite=20):
    return _linhas_desc(
        "admin_acessos", "id, criado_em, email, sucesso, ip", limite)


# --- L-I: higiene de dados (exclusão de registros de teste) --------
# Desenho: auditoria do painel de 21/12 (V8) + Avaliação Completa de
# 22/12 — excluir registros de TESTE (lead "TESTE Fase 0 (apagar)",
# eventos de verificação) com trilha de ações. Escolha dentro do
# desenho ("excluir ou arquivar"): EXCLUIR, porque arquivar exigiria
# filtrar a linha em todas as leituras/contagens (ou ela seguiria
# poluindo os números, que é o defeito) e porque a retenção automática
# já apaga leads/eventos velhos — apagar é a semântica desta classe
# de dado. A trilha (admin_acoes, gravada pela rota) preserva quem
# excluiu, quando e o quê. Nunca toca venda, código ou desfecho.

def excluir_lead(lead_id):
    """Exclui UM lead pelo id exato e devolve o resumo do que saiu.

    Devolve {id, nome, email, funil_id} ou None se o id não existe.
    Sem exclusão em massa: um alvo por vez, como o desenho pede.
    """
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT id, nome, email, funil_id FROM leads"
                f" WHERE id = {_ph()}",
                (int(lead_id),),
            )
            linha = cur.fetchone()
            if not linha:
                return None
            cur.execute(
                f"DELETE FROM leads WHERE id = {_ph()}",
                (int(lead_id),),
            )
            if cur.rowcount != 1:
                return None
            return {"id": linha[0], "nome": linha[1],
                    "email": linha[2], "funil_id": linha[3]}


def excluir_eventos_do_funil(funil_id, evento=""):
    """Exclui os eventos de um funil_id EXATO (opcional: um tipo só).

    É a ferramenta para os eventos de verificação (funis "verif-…"),
    que contam no funil histórico. Devolve quantos saíram.
    funil_id vazio é recusado (0) — evento sem funil nunca é varrido
    por esta via.
    """
    funil_id = (funil_id or "").strip()
    if not funil_id:
        return 0
    evento = (evento or "").strip()
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            if evento:
                cur.execute(
                    f"DELETE FROM eventos_funil WHERE funil_id = {_ph()}"
                    f" AND evento = {_ph()}",
                    (funil_id, evento),
                )
            else:
                cur.execute(
                    f"DELETE FROM eventos_funil WHERE funil_id = {_ph()}",
                    (funil_id,),
                )
            return cur.rowcount



# --- L-F/S2: lockout do painel persistido por e-mail -------------------
# A política é a mesma do lockout em memória do main (A9): 5 falhas
# seguidas → bloqueio de 15 min, dobrando a cada novo bloqueio
# (900 * 2^(bloqueios-1)); sucesso apaga o registro. A camada em
# memória segue como primeira linha (contagem exata sob a trava do
# processo); esta é a que sobrevive a deploy/restart e soma os IPs.

_LIMITE_FALHAS_ADMIN = 5
_ESPERA_BASE_ADMIN = 900


def _email_bloqueio(email):
    return (email or "").strip().lower()[:120]


def admin_bloqueio(email):
    """Registro persistido do lockout do e-mail (dict ou None)."""
    email = _email_bloqueio(email)
    if not email:
        return None
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT falhas, bloqueios, bloqueado_ate"
                f" FROM admin_bloqueios WHERE email = {_ph()}",
                (email,))
            linha = cur.fetchone()
    if not linha:
        return None
    return {"falhas": int(linha[0]), "bloqueios": int(linha[1]),
            "bloqueado_ate": float(linha[2])}


def admin_bloqueio_registrar_falha(email, agora=None):
    """Soma uma falha no contador persistido do e-mail.

    Devolve o registro resultante; `novo_bloqueio` diz se ESTA
    falha abriu um bloqueio (para quem chama alertar uma vez só).
    """
    email = _email_bloqueio(email)
    if not email:
        return None
    agora = time.time() if agora is None else float(agora)
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"SELECT falhas, bloqueios, bloqueado_ate"
                f" FROM admin_bloqueios WHERE email = {_ph()}",
                (email,))
            linha = cur.fetchone()
            falhas = (int(linha[0]) if linha else 0) + 1
            bloqueios = int(linha[1]) if linha else 0
            bloqueado_ate = float(linha[2]) if linha else 0.0
            novo = False
            if falhas >= _LIMITE_FALHAS_ADMIN:
                bloqueios += 1
                bloqueado_ate = agora + _ESPERA_BASE_ADMIN * (
                    2 ** (bloqueios - 1))
                falhas = 0
                novo = True
            if linha:
                cur.execute(
                    f"UPDATE admin_bloqueios SET falhas = {_ph()},"
                    f" bloqueios = {_ph()}, bloqueado_ate = {_ph()},"
                    f" atualizado_em = {_cs._agora_sql()}"
                    f" WHERE email = {_ph()}",
                    (falhas, bloqueios, bloqueado_ate, email))
            else:
                cur.execute(
                    f"INSERT INTO admin_bloqueios"
                    f" (email, falhas, bloqueios, bloqueado_ate,"
                    f" atualizado_em) VALUES ({_ph()}, {_ph()},"
                    f" {_ph()}, {_ph()}, {_cs._agora_sql()})",
                    (email, falhas, bloqueios, bloqueado_ate))
    return {"falhas": falhas, "bloqueios": bloqueios,
            "bloqueado_ate": bloqueado_ate, "novo_bloqueio": novo}


def admin_bloqueio_limpar(email):
    """Sucesso de login: apaga o registro persistido do e-mail."""
    email = _email_bloqueio(email)
    if not email:
        return False
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"DELETE FROM admin_bloqueios WHERE email = {_ph()}",
                (email,))
    return True


# --- Retenção / LGPD (A15) ---------------------------------------------------
# Política: leads e eventos do funil expiram em 12 meses; a ficha do
# plano (dor/lesão/idade — dado sensível) é anonimizada em 24 meses.
# L-I/PV-B (22/12): o expurgo de 24 meses passa a limpar TAMBÉM o
# plano_json — a redação original do A15 mantinha o plano para
# recuperação/auditoria; o desenho do L-I/PV-B substitui esse trecho:
# aos 730 dias o plano gravado também sai, e a regeneração/reenvio
# de um plano dessa idade deixa de ser possível (a ficha já era
# anonimizada no mesmo ato). O plano é dado de treino, sem contato;
# o que se perde é a recuperação tardia, declarada no relatório.
# Desfechos de venda ficam (registro fiscal/contábil da compra).

RETENCAO_LEADS_DIAS = 365
RETENCAO_EVENTOS_DIAS = 365
RETENCAO_FICHA_DIAS = 730


def _antes_de(dias):
    """Condição SQL: criado_em anterior a N dias atrás (por dialeto)."""
    if _cs._usar_postgres():
        return f"criado_em < NOW() - INTERVAL '{int(dias)} days'"
    return f"criado_em < datetime('now', '-{int(dias)} days')"


def expurgar_retencao():
    """Aplica a retenção; devolve contagens. Nunca apaga venda/código."""
    resultado = {"leads": 0, "eventos": 0, "fichas_anonimizadas": 0}
    with _cs._banco() as conn:
        _garantir_schema(conn)
        with _cs._cursor(conn) as cur:
            cur.execute(
                f"DELETE FROM leads WHERE {_antes_de(RETENCAO_LEADS_DIAS)}")
            resultado["leads"] = cur.rowcount
            cur.execute(
                "DELETE FROM eventos_funil WHERE "
                + _antes_de(RETENCAO_EVENTOS_DIAS))
            resultado["eventos"] = cur.rowcount
            cur.execute(
                "UPDATE planos_gerados SET ficha_json = '{}',"
                " plano_json = '{}', nome = '[expurgado]' WHERE "
                + _antes_de(RETENCAO_FICHA_DIAS)
                + " AND nome <> '[expurgado]'")
            resultado["fichas_anonimizadas"] = cur.rowcount
    return resultado
