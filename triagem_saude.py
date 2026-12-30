"""Triagem de saúde C1 na geração pós-compra.

PUBLICADA em 30/12/2026 (lote de publicação da triagem C1, com as
decisões do Raul sobre a prévia de 28/12 revisada em 30/12: modo de
comportamento = "ciencia" e retenção em duas camadas — ver a seção
de expurgo no fim deste módulo e o relatório do lote). Em produção o
modo nasce "ciencia" pela variável TRIAGEM_GERACAO_MODO declarada
no render.yaml; sem a variável, o padrão do código segue
"desligada" (rede de segurança: ambiente sem a configuração se
comporta como antes da triagem existir).

Desenho herdado do Lote 14 da Série 3 (lab-verificacao, 2026-12-19),
onde C1 (PAR-Q+ + anamnese) e C2 (consentimento LGPD versionado) foram
implementados e provados: porta única consentimento, anamnese,
triagem, motor; classificador em 3 estados; bandeiras vermelhas
nomeadas. Aqui o desenho é adaptado ao fluxo real do produto: a
triagem acontece na etapa de GERAÇÃO (depois da compra, nunca no
checkout), antes de o motor montar a planilha.

O que esta camada é e o que ela NÃO é:
- É uma checagem de segurança com orientação. Triagem não é
  diagnóstico, e nenhum texto aqui promete adaptação, check-in ou
  acompanhamento: a planilha continua sendo o ciclo único montado a
  partir da ficha de corrida, como o produto anuncia.
- As respostas de saúde NÃO mudam a prescrição. Elas decidem apenas
  se a geração segue, segue com ciência expressa, ou espera uma
  liberação médica declarada. Quem muda treino é a ficha de corrida.

Revisão de melhoria (30/12/2026, prévia): três ajustes de
fluxo/cobertura sobre a prévia original de 28/12 —
(1) pergunta sem resposta NÃO vira "não": o cliente envia nulo e o
classificador devolve o estado INCOMPLETA (nos modos que seguram,
gera só depois de responder tudo);
(2) recusar o consentimento não trava a compra: sem consentimento
nada é coletado nem registrado e a geração segue sem a checagem,
com aviso expresso na tela (consentimento condicionado à entrega
de produto já pago seria consentimento frágil na LGPD);
(3) a anamnese ganhou a condição "diabetes" como item de
detalhamento (não é bandeira vermelha: diabetes controlado não é
barreira, mas muda a orientação de longão/hidratação e é a lacuna
metabólica da lista original).

Comportamento CONFIGURÁVEL (variável de ambiente
TRIAGEM_GERACAO_MODO), porque a decisão final é do Raul sobre esta
prévia:
- "desligada" (padrão): a triagem não é pedida e a geração segue como
  sempre seguiu. É o comportamento de produção hoje.
- "aviso": a triagem é pedida e a orientação aparece, mas a geração
  nunca é segurada. O veredito fica registrado.
- "ciencia" (RECOMENDADO, ver o relatório da prévia): APTO gera;
  quem precisa detalhar gera depois de detalhar tudo e marcar a
  ciência da orientação; quem cai em bandeira vermelha só gera depois
  de declarar liberação médica obtida após a triagem.
- "bloqueio": qualquer resposta que não seja APTO limpo segura a
  geração até liberação médica declarada. É o modo mais rígido e o
  que mais gera barreira desnecessária (ver recomendação no
  relatório: a Colaboração PAR-Q+ redesenhou o instrumento justamente
  para reduzir encaminhamentos e barreiras que não aumentam a
  segurança).

Fundamento (PAR-Q+ Collaboration / CSEP): o PAR-Q+ é um instrumento
de AUTORRELATO. Responder "sim" não é contraindicação: leva às
perguntas de aprofundamento, e a orientação é procurar um
profissional qualificado antes de aumentar a intensidade. Sintomas
atuais (dor no peito, tontura/desmaio) são a exceção tratada com
rigor aqui: liberação genérica antiga não apaga sintoma atual.

Dados (LGPD): saúde é dado sensível (Art. 11). A coleta só acontece
com consentimento específico e destacado, sob versão de termo
registrada (TERMO_TRIAGEM_VERSAO). Guarda-se o mínimo: código da
compra, respostas estruturadas, detalhamento curto por item,
veredito, bandeiras e os carimbos de ciência/liberação. Nome e
e-mail NÃO são gravados nesta tabela. Logs nunca recebem conteúdo
de saúde, só metadados da decisão (veredito, contagens, hash).
"""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

import codigos_store as _cs

# Versão do texto de consentimento da triagem. Mudou o texto,
# sobe a versão: consentimento antigo não autoriza coleta nova.
TERMO_TRIAGEM_VERSAO = "triagem-2026-12-30-v2"

MODOS_TRIAGEM = ("desligada", "aviso", "ciencia", "bloqueio")


def modo_triagem() -> str:
    """Modo vigente, lido do ambiente a cada chamada.

    Padrão "desligada": sem a variável, o produto se comporta
    exatamente como hoje (a prévia roda com a variável definida).
    Valor desconhecido cai para "desligada", nunca para um modo
    que segure a geração por engano de digitação.
    """
    modo = os.environ.get("TRIAGEM_GERACAO_MODO", "desligada").strip().lower()
    return modo if modo in MODOS_TRIAGEM else "desligada"


# ----------------------------------------------------------------------
# Perguntas gerais do PAR-Q+ (formulação pública do instrumento,
# PAR-Q+ Collaboration 2020). Ids estáveis q1..q7; PT e EN lado a
# lado, mesmo sentido, mesma ordem.
# ----------------------------------------------------------------------

PERGUNTAS_PARQ = (
    {
        "id": "q1",
        "pt": "Algum médico já disse que você tem uma condição no coração ou pressão alta?",
        "en": "Has your doctor ever said that you have a heart condition or high blood pressure?",
        "curto": "a condição no coração ou a pressão alta",
        "short": "the heart condition or high blood pressure",
    },
    {
        "id": "q2",
        "pt": "Você sente dor no peito em repouso, nas atividades do dia a dia ou quando faz atividade física?",
        "en": "Do you feel pain in your chest at rest, in your daily activities of living, or when you do physical activity?",
        "curto": "a dor no peito",
        "short": "the chest pain",
    },
    {
        "id": "q3",
        "pt": "Você perde o equilíbrio por tontura ou perdeu a consciência nos últimos 12 meses?",
        "en": "Do you lose balance because of dizziness or have you lost consciousness in the last 12 months?",
        "curto": "a tontura ou a perda de consciência",
        "short": "the dizziness or loss of consciousness",
    },
    {
        "id": "q4",
        "pt": "Você já recebeu diagnóstico de alguma outra condição crônica de saúde, fora doença do coração e pressão alta?",
        "en": "Have you ever been diagnosed with another chronic medical condition (other than heart disease or high blood pressure)?",
        "curto": "a outra condição crônica de saúde",
        "short": "the other chronic medical condition",
    },
    {
        "id": "q5",
        "pt": "Você está tomando algum medicamento receitado para uma condição crônica de saúde?",
        "en": "Are you currently taking prescribed medications for a chronic medical condition?",
        "curto": "o medicamento para a condição crônica",
        "short": "the medication for the chronic condition",
    },
    {
        "id": "q6",
        "pt": "Você tem hoje, ou teve nos últimos 12 meses, algum problema em osso, articulação ou tecido mole (músculo, ligamento ou tendão) que pode piorar se você ficar mais ativo? Responda não se o problema é antigo e não limita hoje a sua capacidade de se exercitar.",
        "en": "Do you currently have (or have had within the past 12 months) a bone, joint, or soft tissue (muscle, ligament, or tendon) problem that could be made worse by becoming more physically active? Please answer no if you had a problem in the past, but it does not limit your current ability to be physically active.",
        "curto": "o problema em osso, articulação ou tecido mole",
        "short": "the bone, joint or soft tissue problem",
    },
    {
        "id": "q7",
        "pt": "Algum médico já disse que você só deve fazer atividade física com supervisão médica?",
        "en": "Has your doctor ever said that you should only do medically supervised physical activity?",
        "curto": "a orientação de só treinar com supervisão médica",
        "short": "the advice to only exercise with medical supervision",
    },
)

# Declarações de condição (anamnese de saúde tipada, herdada do
# HealthDeclarations do Lote 14). São estas declarações, combinadas
# com o PAR-Q+, que levantam as bandeiras vermelhas.
CONDICOES = (
    {
        "id": "cardiaca",
        "pt": "Diagnóstico de doença do coração",
        "en": "Diagnosed heart disease",
        "curto": "a doença do coração",
        "short": "the heart disease",
    },
    {
        "id": "hipertensao",
        "pt": "Pressão alta diagnosticada",
        "en": "Diagnosed high blood pressure",
        "curto": "a pressão alta",
        "short": "the high blood pressure",
    },
    {
        "id": "medicacao_cardiovascular",
        "pt": "Uso medicamento para o coração ou para a pressão",
        "en": "I take medication for my heart or blood pressure",
        "curto": "o medicamento para o coração ou a pressão",
        "short": "the heart or blood pressure medication",
    },
    {
        "id": "cirurgia_recente",
        "pt": "Cirurgia nos últimos 6 meses",
        "en": "Surgery in the last 6 months",
        "curto": "a cirurgia recente",
        "short": "the recent surgery",
    },
    {
        "id": "gestacao_restricao",
        "pt": "Gestação com alguma restrição médica para me exercitar",
        "en": "Pregnancy with a medical restriction on exercise",
        "curto": "a gestação com restrição médica",
        "short": "the pregnancy with a medical restriction",
    },
    {
        "id": "lesao_aguda",
        "pt": "Lesão atual, em tratamento ou com dor que limita o treino hoje",
        "en": "Current injury, under treatment or with pain that limits training today",
        "curto": "a lesão atual",
        "short": "the current injury",
    },
    {
        # Revisão 30/12: lacuna metabólica da lista original.
        # Diabetes entra como item de DETALHAMENTO, nunca como
        # bandeira vermelha sozinho: controlado, não é barreira
        # (filosofia PAR-Q+); o detalhamento é onde o controle,
        # a medicação e a hipoglicemia em treino longo aparecem.
        "id": "diabetes",
        "pt": "Diabetes (tipo 1 ou tipo 2)",
        "en": "Diabetes (type 1 or type 2)",
        "curto": "o diabetes",
        "short": "the diabetes",
    },
)

_IDS_PARQ = tuple(p["id"] for p in PERGUNTAS_PARQ)
_IDS_CONDICOES = tuple(c["id"] for c in CONDICOES)

# Bandeiras vermelhas nomeadas (as 8 do Lote 14). Sintoma atual
# (dor no peito, tontura/desmaio, lesão aguda) bloqueia enquanto
# declarado: liberação genérica não apaga sintoma. Condição sob
# acompanhamento bloqueia só sem liberação registrada.
BANDEIRAS = (
    "dor_no_peito",
    "tontura_desmaio",
    "cardiaca_sem_liberacao",
    "medicacao_cv_sem_liberacao",
    "hipertensao_sem_liberacao",
    "cirurgia_sem_liberacao",
    "gestacao_com_restricao",
    "lesao_aguda",
)


# ----------------------------------------------------------------------
# Modelos de entrada (bordas estritas: bool é bool, nada de texto
# livre onde a resposta é sim/não).
# ----------------------------------------------------------------------

class ParqRespostas(BaseModel):
    # None = pergunta NÃO respondida. Revisão 30/12: em branco não
    # pode virar "não" silencioso nem no cliente nem no servidor —
    # o classificador trata a ausência como estado INCOMPLETA.
    q1: bool | None = None
    q2: bool | None = None
    q3: bool | None = None
    q4: bool | None = None
    q5: bool | None = None
    q6: bool | None = None
    q7: bool | None = None


class CondicoesDeclaradas(BaseModel):
    cardiaca: bool = False
    hipertensao: bool = False
    medicacao_cardiovascular: bool = False
    cirurgia_recente: bool = False
    gestacao_restricao: bool = False
    lesao_aguda: bool = False
    diabetes: bool = False


class RespostasTriagem(BaseModel):
    """O que o comprador responde na etapa de geração."""

    consentimento_saude: bool = False
    versao_termo: str = Field(default="", max_length=40)
    parq: ParqRespostas
    condicoes: CondicoesDeclaradas = Field(default_factory=CondicoesDeclaradas)
    # Liberação médica que o comprador já tinha ao responder.
    liberacao_medica: bool = False
    # Detalhamento por item pendente (id do item -> texto curto).
    detalhamentos: dict[str, str] = Field(default_factory=dict)
    # Ciência expressa da orientação exibida.
    ciencia_orientacao: bool = False
    # Liberação médica obtida DEPOIS da triagem (caminho do
    # bloqueado: passou por avaliação e foi liberado para correr).
    liberacao_pos_triagem: bool = False


# ----------------------------------------------------------------------
# Avaliação determinística (mesma semântica do Lote 14).
# ----------------------------------------------------------------------

def _bandeiras(r: RespostasTriagem) -> list[str]:
    """Bandeiras vermelhas levantadas, em ordem estável."""
    b = []
    if r.parq.q2:
        b.append("dor_no_peito")
    if r.parq.q3:
        b.append("tontura_desmaio")
    if r.condicoes.cardiaca and not r.liberacao_medica:
        b.append("cardiaca_sem_liberacao")
    if r.condicoes.medicacao_cardiovascular and not r.liberacao_medica:
        b.append("medicacao_cv_sem_liberacao")
    if r.condicoes.hipertensao and not r.liberacao_medica:
        b.append("hipertensao_sem_liberacao")
    if r.condicoes.cirurgia_recente and not r.liberacao_medica:
        b.append("cirurgia_sem_liberacao")
    if r.condicoes.gestacao_restricao:
        b.append("gestacao_com_restricao")
    if r.condicoes.lesao_aguda:
        b.append("lesao_aguda")
    return b


def _itens_pendentes(r: RespostasTriagem) -> list[str]:
    """Itens que pedem detalhamento: todo "sim" do PAR-Q+, toda
    condição declarada e toda bandeira. Detalhamento parcial não
    libera (regra do Lote 14)."""
    itens = [q for q in _IDS_PARQ if getattr(r.parq, q)]
    itens += [c for c in _IDS_CONDICOES if getattr(r.condicoes, c)]
    return itens


def avaliar(r: RespostasTriagem) -> dict:
    """Classifica a triagem. Função pura e determinística.

    Estados: SEM_CONSENTIMENTO, INCOMPLETA, APTO,
    REQUER_DETALHAMENTO, BLOQUEADO_PENDENTE_MEDICO e, quando o
    caminho se completa, LIBERADO_COM_CIENCIA. `pode_gerar` já
    aplica o MODO vigente: é a resposta que a porta de geração usa.

    Revisão 30/12: SEM_CONSENTIMENTO nunca segura a geração (nada
    é coletado nem registrado; a tela avisa e o comprador confirma
    que quer seguir sem a checagem). INCOMPLETA segura nos modos
    que seguram (ciencia/bloqueio): sem resposta não é "não".
    """
    modo = modo_triagem()
    bandeiras = _bandeiras(r)
    pendentes = _itens_pendentes(r)
    sem_resposta = [q for q in _IDS_PARQ
                    if getattr(r.parq, q) is None]
    detalhados = [
        i for i in pendentes
        if (r.detalhamentos.get(i) or "").strip()
    ]
    falta_detalhar = [i for i in pendentes if i not in detalhados]

    if not r.consentimento_saude or r.versao_termo != TERMO_TRIAGEM_VERSAO:
        estado = "SEM_CONSENTIMENTO"
    elif sem_resposta:
        estado = "INCOMPLETA"
    elif bandeiras:
        estado = "BLOQUEADO_PENDENTE_MEDICO"
    elif pendentes:
        estado = "REQUER_DETALHAMENTO"
    else:
        estado = "APTO"

    # Caminhos de liberação conforme o estado.
    liberado = False
    if estado == "APTO":
        liberado = True
    elif estado == "REQUER_DETALHAMENTO":
        liberado = not falta_detalhar and r.ciencia_orientacao
    elif estado == "BLOQUEADO_PENDENTE_MEDICO":
        # Liberação obtida depois da triagem, declarada pelo
        # comprador, com ciência da orientação. A liberação
        # genérica anterior (liberacao_medica) NÃO destrava
        # sintoma atual: é preciso a declaração pós-triagem.
        liberado = r.liberacao_pos_triagem and r.ciencia_orientacao

    if liberado and estado in ("REQUER_DETALHAMENTO",
                              "BLOQUEADO_PENDENTE_MEDICO"):
        estado_final = "LIBERADO_COM_CIENCIA"
    else:
        estado_final = estado

    # O modo decide o efeito prático do veredito.
    if estado == "SEM_CONSENTIMENTO":
        # Recusar o consentimento não trava produto já pago: nada
        # é coletado nem registrado e a geração segue sem a
        # checagem (a tela avisa antes; ver orientação do estado).
        pode_gerar = True
    elif estado == "INCOMPLETA":
        pode_gerar = modo in ("desligada", "aviso")
    elif modo in ("desligada", "aviso"):
        pode_gerar = True
    elif modo == "bloqueio":
        pode_gerar = estado == "APTO" or (
            estado_final == "LIBERADO_COM_CIENCIA"
            and r.liberacao_pos_triagem)
    else:  # ciencia
        pode_gerar = liberado

    return {
        "modo": modo,
        "estado": estado_final,
        "bandeiras": bandeiras,
        "pendentes_detalhamento": pendentes,
        "falta_detalhar": falta_detalhar,
        "sem_resposta": sem_resposta,
        "pode_gerar": pode_gerar,
        "versao_termo": TERMO_TRIAGEM_VERSAO,
    }


def hash_triagem(codigo: str, r: RespostasTriagem, avaliacao: dict,
                 idioma: str = "pt") -> str:
    """Hash canônico do registro: mesma triagem, mesmo hash.

    O idioma entra no hash (correção da prova ao vivo, 30/12/2026):
    sem ele, a mesma compra respondendo igual nos dois formulários
    (PT e EN) colidia no mesmo id e o segundo registro era
    descartado como duplicado — o registro gravado ficava com o
    idioma da primeira geração, sem conferir com o que foi
    respondido na segunda.
    """
    canonico = {
        "codigo": (codigo or "").strip().upper(),
        "idioma": idioma,
        "parq": r.parq.model_dump(),
        "condicoes": r.condicoes.model_dump(),
        "liberacao_medica": "true" if r.liberacao_medica else "false",
        "liberacao_pos_triagem": (
            "true" if r.liberacao_pos_triagem else "false"),
        "ciencia_orientacao": (
            "true" if r.ciencia_orientacao else "false"),
        "estado": avaliacao["estado"],
        "bandeiras": avaliacao["bandeiras"],
    }
    bruto = json.dumps(canonico, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------
# Textos de orientação (PT e EN, mesmo conteúdo, voz direta).
# Triagem não é diagnóstico: os textos dizem isso sem rodeio.
# ----------------------------------------------------------------------

_ORIENTACOES = {
    "APTO": {
        "pt": (
            "Pelas suas respostas, nada aqui pede pausa: pode gerar sua "
            "planilha agora. Esta checagem não é um diagnóstico. Se a "
            "sua saúde mudar, vale respondê-la de novo antes de treinar "
            "forte."
        ),
        "en": (
            "From your answers, nothing here calls for a pause: you can "
            "generate your plan now. This check is not a diagnosis. If "
            "your health changes, it is worth answering it again before "
            "training hard."
        ),
    },
    "REQUER_DETALHAMENTO": {
        "pt": (
            "Algumas respostas pedem um cuidado a mais. Conte um pouco "
            "mais em cada item marcado e leia com atenção: o caminho "
            "recomendado pelo PAR-Q+ para quem responde sim é conversar "
            "com um médico ou profissional de exercício qualificado "
            "antes de aumentar a intensidade. Com o detalhamento "
            "completo e a sua ciência desta orientação, sua planilha é "
            "gerada. Comece pelos treinos leves e avance aos poucos."
        ),
        "en": (
            "Some answers call for extra care. Tell us a little more on "
            "each flagged item and read carefully: the path the PAR-Q+ "
            "recommends for a yes answer is to talk to a doctor or a "
            "qualified exercise professional before raising the "
            "intensity. With the details complete and your "
            "acknowledgment of this guidance, your plan is generated. "
            "Start with the easy sessions and build up gradually."
        ),
    },
    "BLOQUEADO_PENDENTE_MEDICO": {
        "pt": (
            "Suas respostas trazem sinais que pedem avaliação médica "
            "antes de treinar. Por segurança, a geração da sua planilha "
            "fica esperando essa avaliação: procure um médico, conte "
            "que você vai seguir um ciclo de corrida e, se for "
            "liberado, volte aqui, marque a liberação e gere sua "
            "planilha. Sua compra está garantida e o código só é gasto "
            "quando a planilha é gerada, então nada se perde. Esta "
            "checagem não é um diagnóstico e não substitui a avaliação "
            "de um profissional de saúde."
        ),
        "en": (
            "Your answers include signs that call for a medical "
            "evaluation before training. For your safety, generating "
            "your plan waits for that evaluation: see a doctor, say "
            "that you will follow a running cycle, and if you are "
            "cleared, come back here, mark the clearance and generate "
            "your plan. Your purchase is safe and your code is only "
            "spent when the plan is generated, so nothing is lost. "
            "This check is not a diagnosis and does not replace an "
            "evaluation by a health professional."
        ),
    },
    "LIBERADO_COM_CIENCIA": {
        "pt": (
            "Orientação registrada e sua planilha pode ser gerada. "
            "Guarde o combinado: qualquer dor no peito, tontura ou "
            "sinal novo durante o ciclo pede pausa e avaliação "
            "profissional. Treino bom é o que você consegue repetir "
            "semana após semana."
        ),
        "en": (
            "Guidance recorded and your plan can be generated. Keep "
            "the agreement in mind: any chest pain, dizziness or new "
            "sign during the cycle calls for a pause and a "
            "professional evaluation. Good training is the kind you "
            "can repeat week after week."
        ),
    },
    "SEM_CONSENTIMENTO": {
        "pt": (
            "Para usar suas respostas de saúde nesta checagem, preciso "
            "da sua autorização específica, no item de consentimento "
            "acima. Sem ela, nada é coletado nem registrado — e a sua "
            "planilha pode ser gerada mesmo assim, sem a checagem de "
            "segurança. Se é isso que você quer, clique em gerar de "
            "novo para confirmar."
        ),
        "en": (
            "To use your health answers in this check, I need your "
            "specific authorization, in the consent item above. "
            "Without it, nothing is collected or recorded — and your "
            "plan can still be generated, without the safety check. "
            "If that is what you want, click generate again to "
            "confirm."
        ),
    },
    "INCOMPLETA": {
        "pt": (
            "Faltou responder alguma pergunta da checagem. Aqui, "
            "deixar em branco não conta como \"não\": responda todas "
            "as perguntas do PAR-Q+ para conferir a sua situação de "
            "verdade."
        ),
        "en": (
            "Some questions in the check are still unanswered. Here, "
            "leaving a question blank does not count as \"no\": "
            "please answer all the PAR-Q+ questions to check your "
            "real situation."
        ),
    },
}


def orientacao(estado: str, idioma: str = "pt") -> str:
    textos = _ORIENTACOES.get(estado) or _ORIENTACOES["APTO"]
    return textos.get(idioma) or textos["pt"]


# ----------------------------------------------------------------------
# Persistência (mesmo banco dos códigos, padrão fundacao_store):
# CREATE TABLE IF NOT EXISTS a cada operação; JSON em TEXT;
# quem chama envolve em try/except, porque falha de registro
# NUNCA pode bloquear a entrega da planilha.
# ----------------------------------------------------------------------

_SCHEMA_TRIAGEM = """
CREATE TABLE IF NOT EXISTS triagens_saude (
    id TEXT PRIMARY KEY,
    codigo TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL DEFAULT '',
    idioma TEXT NOT NULL DEFAULT 'pt',
    modo TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL DEFAULT '',
    bandeiras TEXT NOT NULL DEFAULT '[]',
    respostas TEXT NOT NULL DEFAULT '{}',
    ciencia_em TEXT,
    liberacao_declarada_em TEXT,
    versao_termo TEXT NOT NULL DEFAULT '',
    ciclo_fim TEXT NOT NULL DEFAULT ''
)
"""

_SCHEMA_EXPURGOS = """
CREATE TABLE IF NOT EXISTS triagens_expurgos (
    registro_id TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL DEFAULT '',
    executado_em TEXT NOT NULL DEFAULT ''
)
"""


def _garantir_schema_triagem(cur, conn):
    """Cria as tabelas da triagem e a coluna ciclo_fim em tabela
    antiga (a prévia de laboratório nasceu sem ela). Idempotente.

    A coluna entra pelo _adicionar_coluna da casa (G-3): um ALTER
    cru com try/except em volta envenena a transação do Postgres
    quando a coluna já existe ("current transaction is aborted") e
    derrubava o INSERT seguinte — em produção, o registro da
    triagem se perdia em silêncio (a porta é best-effort) e a
    tabela nem nascia; no SQLite o mesmo código passava, por isso
    a suíte local não pegou e a prova ao vivo pegou (30/12/2026).
    """
    cur.execute(_SCHEMA_TRIAGEM)
    cur.execute(_SCHEMA_EXPURGOS)
    _cs._adicionar_coluna(
        cur, conn, "triagens_saude", "ciclo_fim",
        "TEXT NOT NULL DEFAULT ''",
        _cs._colunas_tabela(conn, "triagens_saude"))


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def registrar_triagem(codigo: str, r: RespostasTriagem,
                      avaliacao: dict, idioma: str = "pt",
                      ciclo_fim: str = "") -> str:
    """Grava o registro mínimo da triagem e devolve o hash/id.

    Minimização: nada de nome ou e-mail aqui. O detalhamento entra
    truncado por item (500 caracteres), porque é contexto clínico
    curto, não prontuário. `ciclo_fim` é a data da prova do ciclo
    gerado (ISO): é dela que o expurgo conta o fim do ciclo.
    """
    rid = hash_triagem(codigo, r, avaliacao, idioma)
    detalhamentos = {
        k: (v or "")[:500] for k, v in r.detalhamentos.items()
        if (v or "").strip()
    }
    respostas = {
        "parq": r.parq.model_dump(),
        "condicoes": r.condicoes.model_dump(),
        "liberacao_medica": r.liberacao_medica,
        "detalhamentos": detalhamentos,
    }
    agora = _agora_iso()
    with _cs._banco() as conn:
        with _cs._cursor(conn) as cur:
            _garantir_schema_triagem(cur, conn)
            cur.execute(
                "INSERT OR IGNORE INTO triagens_saude "
                "(id, codigo, criado_em, idioma, modo, estado, "
                "bandeiras, respostas, ciencia_em, "
                "liberacao_declarada_em, versao_termo, ciclo_fim) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                if not _cs._usar_postgres() else
                "INSERT INTO triagens_saude "
                "(id, codigo, criado_em, idioma, modo, estado, "
                "bandeiras, respostas, ciencia_em, "
                "liberacao_declarada_em, versao_termo, ciclo_fim) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                (
                    rid,
                    (codigo or "").strip().upper(),
                    agora,
                    idioma,
                    avaliacao["modo"],
                    avaliacao["estado"],
                    json.dumps(avaliacao["bandeiras"], ensure_ascii=False),
                    json.dumps(respostas, ensure_ascii=False),
                    agora if r.ciencia_orientacao else None,
                    agora if r.liberacao_pos_triagem else None,
                    TERMO_TRIAGEM_VERSAO,
                    (ciclo_fim or "")[:10],
                ),
            )
    return rid


def buscar_triagem(rid: str) -> dict | None:
    """Lê um registro pelo id (uso administrativo e de teste)."""
    with _cs._banco() as conn:
        with _cs._cursor(conn) as cur:
            _garantir_schema_triagem(cur, conn)
            cur.execute(
                "SELECT id, codigo, criado_em, idioma, modo, estado, "
                "bandeiras, respostas, ciencia_em, "
                "liberacao_declarada_em, versao_termo, ciclo_fim "
                "FROM triagens_saude WHERE id = "
                + ("%s" if _cs._usar_postgres() else "?"),
                (rid,),
            )
            linha = cur.fetchone()
    if not linha:
        return None
    chaves = ("id", "codigo", "criado_em", "idioma", "modo", "estado",
              "bandeiras", "respostas", "ciencia_em",
              "liberacao_declarada_em", "versao_termo", "ciclo_fim")
    registro = dict(zip(chaves, linha))
    registro["bandeiras"] = json.loads(registro["bandeiras"] or "[]")
    registro["respostas"] = json.loads(registro["respostas"] or "{}")
    return registro


# ----------------------------------------------------------------------
# Expurgo no prazo (retenção em duas camadas — decisão do Raul,
# 30/12/2026; é a regra que a política de privacidade promete):
# - Camada 1, o TEXTO LIVRE do detalhamento: apaga ao fim do ciclo
#   gerado (data da prova gravada no registro) + garantia de 15
#   dias + margem de 30 dias. Sem a data do ciclo no registro,
#   conta do registro + 168 dias (24 semanas, o teto do ciclo).
# - Camada 2, o REGISTRO ESTRUTURADO (respostas, veredito,
#   bandeiras, versão do termo): apaga 5 anos depois do registro —
#   é a prova de diligência enquanto ela faz sentido guardar.
# Cada expurgo deixa TRILHA em triagens_expurgos (qual registro,
# qual camada, quando) — sem guardar NADA do conteúdo apagado.
# Idempotente: rodar de novo não apaga nem registra nada a mais.
# Quem chama é o worker diário de retenção (main._worker_reenvio_
# email), no mesmo passo do expurgo da fundação; falha aqui nunca
# derruba a API (o chamador envolve em _fundacao_segura).
# ----------------------------------------------------------------------

RETENCAO_TEXTO_MARGEM_DIAS = 45      # garantia (15) + margem (30)
RETENCAO_CICLO_MAX_DIAS = 168       # 24 semanas, teto do ciclo
RETENCAO_ESTRUTURADO_DIAS = 5 * 365  # 5 anos


def _data_de(valor):
    """date a partir de 'AAAA-MM-DD' ou de um ISO com hora."""
    texto = (valor or "")[:10]
    try:
        return datetime.strptime(texto, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _vencimento_texto(criado_em: str, ciclo_fim: str):
    """Data em que o texto livre de um registro vence."""
    criado = _data_de(criado_em)
    if criado is None:
        return None
    fim = _data_de(ciclo_fim) or (
        criado + timedelta(days=RETENCAO_CICLO_MAX_DIAS))
    return fim + timedelta(days=RETENCAO_TEXTO_MARGEM_DIAS)


def expurgar_triagens(agora=None) -> dict:
    """Aplica a retenção em duas camadas; devolve as contagens.

    `agora` injetável (datetime) para a prova com datas simuladas
    em laboratório; em produção, o worker chama sem argumento.
    """
    agora = agora or datetime.now(timezone.utc)
    hoje = agora.date()
    executado_em = agora.isoformat(timespec="seconds")
    ph = "%s" if _cs._usar_postgres() else "?"
    resultado = {"detalhamentos_apagados": 0, "registros_apagados": 0}
    with _cs._banco() as conn:
        with _cs._cursor(conn) as cur:
            _garantir_schema_triagem(cur, conn)
            cur.execute(
                "SELECT id, criado_em, ciclo_fim, respostas "
                "FROM triagens_saude")
            linhas = cur.fetchall()
            for rid, criado_em, ciclo_fim, respostas_json in linhas:
                criado = _data_de(criado_em)
                if criado is None:
                    continue
                # Camada 2 primeiro: registro vencido sai inteiro.
                if (hoje - criado).days >= RETENCAO_ESTRUTURADO_DIAS:
                    cur.execute(
                        f"DELETE FROM triagens_saude WHERE id = {ph}",
                        (rid,))
                    cur.execute(
                        "INSERT INTO triagens_expurgos "
                        "(registro_id, tipo, executado_em) "
                        f"VALUES ({ph}, {ph}, {ph})",
                        (rid, "registro", executado_em))
                    resultado["registros_apagados"] += 1
                    continue
                # Camada 1: só o texto livre, só se houver e venceu.
                try:
                    respostas = json.loads(respostas_json or "{}")
                except (ValueError, TypeError):
                    respostas = {}
                if not (respostas.get("detalhamentos") or {}):
                    continue
                vencimento = _vencimento_texto(criado_em, ciclo_fim)
                if vencimento is None or hoje <= vencimento:
                    continue
                respostas["detalhamentos"] = {}
                cur.execute(
                    f"UPDATE triagens_saude SET respostas = {ph} "
                    f"WHERE id = {ph}",
                    (json.dumps(respostas, ensure_ascii=False), rid))
                cur.execute(
                    "INSERT INTO triagens_expurgos "
                    "(registro_id, tipo, executado_em) "
                    f"VALUES ({ph}, {ph}, {ph})",
                    (rid, "detalhamento", executado_em))
                resultado["detalhamentos_apagados"] += 1
    return resultado
