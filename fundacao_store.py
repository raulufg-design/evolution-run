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
`CREATE TABLE/INDEX IF NOT EXISTS`: rodam a cada operação sem custo
relevante e nunca apagam dado. JSON fica em TEXT nos dois dialetos
(simples, portável e suficiente para a Fase 0).

Regra de ouro: quem chama estas funções em caminho de entrega
(gerar PDF, amostra, webhook) envolve a chamada em try/except —
falha de salvamento NUNCA bloqueia a entrega ao aluno/comprador.
"""

import json

import codigos_store as _cs

# Versão do motor registrada em cada plano gerado. Suba a cada
# mudança de prescrição, para saber qual motor gerou qual plano.
VERSAO_MOTOR = "motor-2026-12-13-auditoria"


def _schema():
    pg = _cs._usar_postgres()
    id_col = "id SERIAL PRIMARY KEY" if pg else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    ts = "TIMESTAMPTZ" if pg else "TEXT"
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
    ]


def _garantir_schema(conn):
    with _cs._cursor(conn) as cur:
        for ddl in _schema():
            cur.execute(ddl)
        # Migração aditiva: bancos antigos ganham os hashes (C1).
        existentes = _cs._colunas_tabela(conn, "planos_gerados")
        for nome in ("codigo_hash", "ficha_hash"):
            if nome not in existentes:
                cur.execute(
                    f"ALTER TABLE planos_gerados ADD COLUMN {nome}"
                    " TEXT NOT NULL DEFAULT ''")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_planos_codigo_hash"
            " ON planos_gerados (codigo_hash)")


def _json(dados):
    return json.dumps(dados or {}, ensure_ascii=False, default=str)


def _ph():
    return _cs._ph()


def salvar_plano_gerado(ficha, plano, funil_id="", versao_motor=None,
                        codigo_hash="", ficha_hash=""):
    """Salva ficha (sem código) + plano + versão do motor.

    `ficha` e `plano` são dicts já sanitizados por quem chama
    (o código de acesso nunca entra aqui). Devolve o id da linha.
    """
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
                    versao_motor or VERSAO_MOTOR,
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
    """
    if not consentimento:
        return None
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
    """Registra um evento do funil ligado pelo funil_id."""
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


def registrar_desfecho(provedor, transacao, evento, status="",
                       email="", nome="", produto="", dados=None):
    """Registra desfecho de venda (compra, reembolso, cancelamento...).

    Idempotente: reentrega do mesmo provedor+transação+evento não
    duplica (ON CONFLICT DO NOTHING / INSERT OR IGNORE). Devolve
    True se inseriu agora, False se já existia.
    """
    transacao = (transacao or "").strip()
    evento = (evento or "").strip()
    if not transacao or not evento:
        return False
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
                f"  email, nome, produto, dados_json)"
                f" VALUES ({_cs._agora_sql()}, {_ph()}, {_ph()}, {_ph()}, {_ph()},"
                f" {_ph()}, {_ph()}, {_ph()}, {_ph()}){conflito}",
                (
                    (provedor or "").strip(),
                    transacao,
                    evento,
                    (status or "").strip(),
                    (email or "").strip(),
                    (nome or "").strip(),
                    (produto or "").strip(),
                    _json(dados),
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
    return _linhas_desc(
        "leads",
        "id, criado_em, funil_id, nome, email, whatsapp, origem,"
        " respostas_json, utms_json",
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
        " nome, produto",
        limite,
    )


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
            cur.execute("SELECT evento, criado_em, origem, dados_json"
                        " FROM eventos_funil")
            for evento, criado_em, origem, dados_json in cur.fetchall():
                evento = evento or "(sem nome)"
                resumo["eventos_por_tipo"][evento] = (
                    resumo["eventos_por_tipo"].get(evento, 0) + 1)
                idioma = _idioma_evento(origem, dados_json)
                chave = f"eventos_{idioma}"
                resumo[chave][evento] = resumo[chave].get(evento, 0) + 1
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
    hoje = datetime.now(timezone.utc).date()
    base = {hoje - timedelta(days=i): {
        "dia": (hoje - timedelta(days=i)).isoformat(),
        "vendas": 0, "vendas_pt": 0, "vendas_en": 0,
        "leads": 0, "planos": 0, "eventos": 0,
    } for i in range(dias)}

    def _data(valor):
        if valor is None:
            return None
        if isinstance(valor, str):
            try:
                valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
            except ValueError:
                return None
        return valor.date()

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


# --- Retenção / LGPD (A15) ---------------------------------------------------
# Política: leads e eventos do funil expiram em 12 meses; a ficha do
# plano (dor/lesão/idade — dado sensível) é anonimizada em 24 meses,
# mantendo o plano para recuperação/auditoria sem o dado de saúde.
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
                " nome = '[expurgado]' WHERE "
                + _antes_de(RETENCAO_FICHA_DIAS)
                + " AND nome <> '[expurgado]'")
            resultado["fichas_anonimizadas"] = cur.rowcount
    return resultado
