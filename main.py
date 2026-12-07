from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator, model_validator
from contextlib import asynccontextmanager
from datetime import datetime, date, timedelta
import hmac
import math
import os
import tempfile
import uuid
import matplotlib
matplotlib.use('Agg') # Trava o gráfico para não abrir telas no servidor
import matplotlib.pyplot as plt
from fpdf import FPDF
from codigos_store import queimar as _queimar_codigo, validar as _validar_codigo
from codigos_store import contar_disponiveis, popular_se_vazio, reservar_codigo
from gerar_codigos import gerar_lote_deterministico


@asynccontextmanager
async def lifespan(app):
    # Seed automático (sem custo, sem Shell): se o banco ainda não tem
    # nenhum código e o segredo CODIGOS_SEED estiver definido no ambiente,
    # gera os 1000 códigos desse seed. A lista de venda é exatamente essa.
    # Se o banco já tem códigos, nada acontece.
    seed = os.environ.get("CODIGOS_SEED", "").strip()
    if seed:
        inseridos = popular_se_vazio(gerar_lote_deterministico(seed))
        print(f"Seed de códigos: {inseridos} código(s) carregado(s); disponíveis: {contar_disponiveis()}.")
    yield


app = FastAPI(
    title="Evolution Run - Motor Científico",
    description="API que gera planilhas de treinamento periodizadas em PDF",
    version="2.0",
    lifespan=lifespan,
)


@app.get("/health")
def saude():
    return {"status": "ok", "codigos_disponiveis": contar_disponiveis()}


@app.get("/")
def carregar_site():
    return FileResponse("index.html")

@app.get("/logo.png")
def carregar_logo():
    return FileResponse("RAUL ROMÃO PNG 2.png")

# O Formulário que o Bubble vai mandar pra gente
class FichaAluno(BaseModel):
    codigo_acesso: str
    nome: str
    distancia: str
    tempo_atual: str
    tempo_alvo: str
    experiencia: str
    volume_semanal: int
    data_prova: str
    dias_treino: list[str]
    dia_longo: str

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
        try:
            minutos = converter_para_minutos(v)
        except (ValueError, TypeError):
            raise ValueError(f"{rotulo} inválido. Use o formato MM:SS (ex.: 50:00).")
        if not 3 <= minutos <= 600:
            raise ValueError(f"{rotulo} deve estar entre 3 e 600 minutos.")
        return v

    @field_validator("experiencia")
    @classmethod
    def _experiencia_valida(cls, v):
        if not any(n in (v or "") for n in ("Iniciante", "Intermediário", "Avançado")):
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
    def _data_valida(cls, v):
        try:
            data = datetime.strptime(v, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            raise ValueError(
                "Data da prova inválida. Use o formato AAAA-MM-DD (ex.: 2027-03-07)."
            )
        if data < date.today() + timedelta(days=7):
            raise ValueError("A data da prova deve ser ao menos 7 dias a partir de hoje.")
        return v

    @model_validator(mode="after")
    def _dia_longo_em_dias(self):
        if self.dia_longo not in (self.dias_treino or []):
            raise ValueError(
                "O dia do treino longo deve estar entre os dias de treino escolhidos."
            )
        return self

distancias = {"3 km": 3, "5 km": 5, "10 km": 10, "15 km": 15, "21 km": 21.097, "42 km": 42.195}
dias_semana_ordem = {"Segunda": 0, "Terça": 1, "Quarta": 2, "Quinta": 3, "Sexta": 4, "Sábado": 5, "Domingo": 6}

# ==========================================
# FUNÇÕES MATEMÁTICAS 
# ==========================================
def converter_para_minutos(tempo_str):
    t = str(tempo_str).replace('.', ':').replace(',', ':').strip()
    if ':' in t:
        partes = t.split(':')
        if len(partes) == 1: return float(partes[0])
        elif len(partes) == 2: return int(partes[0]) + int(partes[1])/60
        elif len(partes) == 3: return int(partes[0])*60 + int(partes[1]) + int(partes[2])/60
    numeros = "".join(filter(str.isdigit, t))
    if len(numeros) <= 2: return float(numeros)
    elif len(numeros) == 3: return int(numeros[0]) + int(numeros[1:])/60
    elif len(numeros) == 4: return int(numeros[:2]) + int(numeros[2:])/60
    elif len(numeros) == 5: return int(numeros[0])*60 + int(numeros[1:3]) + int(numeros[3:])/60
    elif len(numeros) == 6: return int(numeros[:2])*60 + int(numeros[2:4]) + int(numeros[4:])/60
    raise ValueError

def formatar_pace(segundos_totais):
    s_int = int(round(segundos_totais))
    m = s_int // 60
    s = s_int % 60
    return f"{m:02d}:{s:02d}"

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
            return "4 a 5 dias/semana (maior frequência para sustentar estímulos de VO2/ritmo sem sobrecarga isolada; referência ~55–80+ km/sem)"
    elif dist_nome in ["15 km", "21 km"]:
        if "Iniciante" in experiencia:
            return "3 a 4 dias/semana (foco em concluir com segurança e progressão gradual do longo; referência ~25–45 km/sem)"
        elif "Intermediário" in experiencia:
            return "4 a 5 dias/semana (melhor distribuição de limiar e longos; referência ~45–70 km/sem)"
        else:
            return "5 a 6 dias/semana (sustentação de volume e ritmo de prova; referência ~70–95+ km/sem)"
    else:
        if "Iniciante" in experiencia:
            return "4 dias/semana (prioridade absoluta em concluir com margem de segurança; referência ~35–55 km/sem)"
        elif "Intermediário" in experiencia:
            return "4 a 5 dias/semana (suporte ao volume de longos e blocos de ritmo; referência ~55–80 km/sem)"
        else:
            return "5 a 6 dias/semana (essencial para metas de performance alta, como buscar sub-3h com volume elevado; referência ~80–110+ km/sem)"

def semanas_polimento_por_distancia(dist_nome):
    if dist_nome in ["3 km", "5 km", "10 km", "15 km"]: return 2
    elif dist_nome == "21 km": return 3
    else: return 4

def escolher_estimulos_qualidade(sem, fase, dist_nome, experiencia, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6):
    is_curta_media = dist_nome in ["3 km", "5 km", "10 km"]
    is_iniciante = "Iniciante" in experiencia

    if "Polimento" in fase:
        return {"dist_parte": 3, "desc_parte": f"Ativação: 2km ({p_Z4}) + 4x 200m ({p_Z6}) c/ 1' rec"}, {"dist_parte": 2, "desc_parte": f"Fartlek: 4x (300m [{p_Z5}] / 300m [{p_Z2}])"}

    if "Base" in fase:
        ciclo_base = [
            {"dist_parte": 4, "desc_parte": f"Fartlek Aeróbico: 4km alternando 1km ({p_Z3}) / 1km ({p_Z2})"},
            {"dist_parte": 2, "desc_parte": "Rampa de Força: 10x 100m subida firme c/ descida leve"},
            {"dist_parte": 3, "desc_parte": f"Tiros Coordenação: 8x 200m ({p_Z5 if is_iniciante else p_Z6}) c/ 1' rec"},
            {"dist_parte": 4, "desc_parte": f"Fartlek Progressivo: 4km (500m [{p_Z3} a {p_Z4}] / 500m [{p_Z2}])"}
        ]
        return ciclo_base[(sem - 1) % len(ciclo_base)], {"dist_parte": 2, "desc_parte": "Rampa Curta: 8x 100m subida controlada c/ descida leve"}

    if is_curta_media:
        pool_especifico = [
            {"dist_parte": 4, "desc_parte": f"Tiros 400m: 8x 400m ({p_Z5}) c/ 1' rec"},
            {"dist_parte": 4, "desc_parte": f"Limiar Contínuo: 4km Ritmo de Limiar ({p_Z4})"},
            {"dist_parte": 3, "desc_parte": f"Tiros 200m + Rampa: 8x 200m ({p_Z6}) c/ 45\" rec + 6x 100m subida"}
        ]
        sec_pool = [{"dist_parte": 3, "desc_parte": f"Tiros Curtos: 10x 200m ({p_Z6}) c/ 45\" rec"}]
    else:
        pool_especifico = [
            {"dist_parte": 6, "desc_parte": f"Limiar Fracionado: 3x 2000m ({p_Z4}) c/ 2'30\" rec"},
            {"dist_parte": 5, "desc_parte": f"Tiros 1000m: 5x 1000m ({p_Z5 if not is_iniciante else p_Z4}) c/ 2' rec"},
            {"dist_parte": 6, "desc_parte": f"Tempo Run: 6km Ritmo de Limiar ({p_Z4})"}
        ]
        sec_pool = [{"dist_parte": 4, "desc_parte": f"Tiros 400m: 8x 400m ({p_Z5}) c/ 1' rec"}]

    return pool_especifico[(sem - 1) % len(pool_especifico)], sec_pool[(sem - 1) % len(sec_pool)]

def encontrar_dia_pre_longo(dias_ordenados, dia_longo):
    if len(dias_ordenados) < 3 or dia_longo not in dias_ordenados: return None
    idx = dias_ordenados.index(dia_longo)
    candidato = dias_ordenados[(idx - 1) % len(dias_ordenados)]
    outros = [d for d in dias_ordenados if d != dia_longo]
    return candidato if len(outros) >= 2 and candidato != outros[0] else None

def distribuir_volumes_proporcionais(v_sem, dias_ordenados, dia_longo, dia_forte, dia_qualidade_2, dia_pre_longo, experiencia, fase):
    n = len(dias_ordenados)
    if n == 1: return {dia_longo: max(3, v_sem)}
    peso_longo = 0.35 if "Avançado" in experiencia else (0.38 if "Iniciante" in experiencia else 0.36)
    if "Polimento" in fase: peso_longo = 0.32
    vol_longo = max(4, round(v_sem * peso_longo))
    restante = max(n - 1, v_sem - vol_longo)
    outros = [d for d in dias_ordenados if d != dia_longo]
    pesos = {d: 1.35 if d == dia_forte else (1.10 if d == dia_qualidade_2 else (0.68 if d == dia_pre_longo else 0.90)) for d in outros}
    soma_pesos = sum(pesos.values())
    vols = {dia_longo: vol_longo}
    alocado = 0
    for i, d in enumerate(outros):
        if i < len(outros) - 1:
            v_d = max(2, round(restante * (pesos[d] / soma_pesos)))
            vols[d] = v_d
            alocado += v_d
        else:
            vols[d] = max(2, restante - alocado)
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
    for nome in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"):
        caminho = os.path.join(pasta, nome)
        if not os.path.exists(caminho):
            with open(caminho + ".b64", "r", encoding="ascii") as f:
                dados = base64.b64decode(f.read())
            with open(caminho, "wb") as f:
                f.write(dados)
    return pasta


def gerar_grafico_fisico(dados_pdf):
    semanas = [f"S{d['semana']}" for d in dados_pdf]
    volumes = [d['volume'] for d in dados_pdf]
    fases = [d['fase'] for d in dados_pdf]
    
    fig, ax = plt.subplots(figsize=(8.5, 3.0), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")
    
    x = list(range(len(semanas)))
    ax.plot(x, volumes, color="#0077b6", linewidth=2.5, marker="o", markersize=5.5, zorder=3)
    ax.fill_between(x, volumes, color="#00AEEF", alpha=0.14, zorder=2)
    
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

    # Arquivo único por requisição: o nome fixo "grafico_temp.png" fazia
    # duas requisições simultâneas sobrescreverem o gráfico uma da outra.
    # Quem chama apaga o arquivo depois de embuti-lo no PDF (try/finally).
    nome_arquivo = os.path.join(tempfile.gettempdir(), f"grafico_{uuid.uuid4().hex}.png")
    plt.savefig(nome_arquivo, format="png", dpi=180)
    plt.close(fig)
    return nome_arquivo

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


def validar_codigo_acesso(codigo: str):
    codigo_limpo = (codigo or "").strip().upper()
    if _eh_vip(codigo_limpo):
        return codigo_limpo
    codigo_limpo = _validar_codigo(codigo)
    if codigo_limpo is None:
        raise HTTPException(
            status_code=401,
            detail="Código de acesso inválido ou já utilizado. Verifique o código recebido na compra.",
        )
    return codigo_limpo


def queimar_codigo_acesso(cod_limpo: str, nome_atleta: str):
    # Códigos VIP não queimam: valem para quantas planilhas forem geradas.
    if _eh_vip(cod_limpo):
        return
    # A queima é atômica no banco: se outro pedido usar o mesmo código
    # ao mesmo tempo, só um consegue; o outro recebe 401 — exceto dentro
    # da janela de regeneração de 30 min, em que o mesmo código pode
    # gerar o PDF de novo sem gastar outro código (ver codigos_store).
    if not _queimar_codigo(cod_limpo, nome_atleta):
        raise HTTPException(
            status_code=401,
            detail="Este código já foi utilizado para gerar uma planilha.",
        )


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
# registrado na tabela `vendas` (codigos_store.reservar_codigo). O código
# NUNCA volta em nenhuma resposta do webhook — a entrega do código por
# e-mail ao comprador ainda é um próximo passo (ver README).
# Sem o token configurado no ambiente, o webhook rejeita tudo (401).

def _eh_compra_aprovada_hotmart(payload):
    """Detecta compra aprovada aceitando variações do payload Hotmart."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    evento = payload.get("event") or data.get("event") or ""
    status = purchase.get("status") or data.get("status") or payload.get("status") or ""
    return evento == "PURCHASE_APPROVED" or str(status).lower() == "approved"


def _extrair_comprador_hotmart(payload):
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    buyer = data.get("buyer") if isinstance(data.get("buyer"), dict) else {}
    if not buyer and isinstance(payload.get("buyer"), dict):
        buyer = payload["buyer"]
    email = buyer.get("email") or ""
    nome = buyer.get("name") or buyer.get("first_name") or ""
    return email, nome


@app.post("/webhook/hotmart")
async def webhook_hotmart(request: Request, hottok: str = ""):
    # A Hotmart envia o hottok como parâmetro de query na URL do webhook.
    if not _token_confere(hottok, os.environ.get("HOTMART_HOTTOK", "")):
        raise HTTPException(status_code=401, detail="Token inválido.")
    payload = await _payload_json(request)
    if not _eh_compra_aprovada_hotmart(payload):
        # Eventos que não são compra aprovada: 200 sem reservar nada.
        return {"status": "ignored"}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    email, nome = _extrair_comprador_hotmart(payload)
    transacao = purchase.get("transaction") or data.get("transaction") or payload.get("transaction") or ""
    product = data.get("product") if isinstance(data.get("product"), dict) else {}
    produto = product.get("name") or purchase.get("product_name") or ""
    codigo = reservar_codigo(email, nome, produto, str(transacao))
    if codigo is None:
        # Sem códigos disponíveis: 503 para a Hotmart tentar de novo.
        # O código nunca aparece na resposta.
        print("ALERTA webhook Hotmart: compra aprovada sem código disponível.")
        raise HTTPException(
            status_code=503,
            detail="Sem códigos disponíveis no momento. Tente novamente mais tarde.",
        )
    return {"status": "ok"}


@app.post("/webhook/asaas")
async def webhook_asaas(request: Request, token: str = ""):
    # O Asaas envia o token na query (?token=...) ou no header
    # asaas-access-token; aceitamos os dois.
    recebido = token or request.headers.get("asaas-access-token") or ""
    if not _token_confere(recebido, os.environ.get("ASAAS_WEBHOOK_TOKEN", "")):
        raise HTTPException(status_code=401, detail="Token inválido.")
    payload = await _payload_json(request)
    evento = payload.get("event") or ""
    if evento not in ("PAYMENT_RECEIVED", "PAYMENT_CONFIRMED"):
        # Eventos que não são pagamento confirmado: 200 sem reservar nada.
        return {"status": "ignored"}
    payment = payload.get("payment") if isinstance(payload.get("payment"), dict) else {}
    transacao = payment.get("id") or payload.get("id") or ""
    email = payment.get("email") or payload.get("email") or ""
    referencia = payment.get("externalReference") or ""
    if not email and "@" in str(referencia):
        # O e-mail do comprador pode vir embutido no externalReference.
        email = str(referencia)
    # O payload do Asaas traz o ID do cliente, não o nome: ele fica
    # registrado no campo nome até que o nome venha via externalReference
    # ou consulta à API (ver README).
    nome = payment.get("customer") or ""
    produto = payment.get("description") or ""
    codigo = reservar_codigo(email, nome, produto, str(transacao))
    if codigo is None:
        print("ALERTA webhook Asaas: pagamento confirmado sem código disponível.")
        raise HTTPException(
            status_code=503,
            detail="Sem códigos disponíveis no momento. Tente novamente mais tarde.",
        )
    return {"status": "ok"}


@app.post("/gerar_planilha")
def gerar_planilha_pdf(ficha: FichaAluno):
    # Validar o código uma única vez, antes de gerar o PDF.
    cod_validado = validar_codigo_acesso(ficha.codigo_acesso)

    try:
        min_alvo = converter_para_minutos(ficha.tempo_alvo)
        dist_km = distancias[ficha.distancia]
        pace_alvo_sec = (min_alvo / dist_km) * 60
        fator = {3: 1.06, 5: 1.0, 10: 0.93, 15: 0.90, 21.097: 0.88, 42.195: 0.84}[dist_km]
        ref_alvo = pace_alvo_sec * fator
        
        p_Z1 = f"{formatar_pace(ref_alvo + 70)} a {formatar_pace(ref_alvo + 90)}" 
        p_Z2 = f"{formatar_pace(ref_alvo + 45)} a {formatar_pace(ref_alvo + 65)}"
        p_Z3 = f"{formatar_pace(ref_alvo + 25)} a {formatar_pace(ref_alvo + 45)}"
        p_Z4 = f"{formatar_pace(ref_alvo + 5)} a {formatar_pace(ref_alvo + 25)}"
        p_Z5 = f"{formatar_pace(ref_alvo - 15)} a {formatar_pace(ref_alvo + 5)}"
        p_Z6 = f"{formatar_pace(ref_alvo - 35)} a {formatar_pace(ref_alvo - 15)}"
        p_Alvo = f"{formatar_pace(pace_alvo_sec - 10)} a {formatar_pace(pace_alvo_sec + 10)}"

        data_prova = datetime.strptime(ficha.data_prova, "%Y-%m-%d").date()
        dias_restantes = (data_prova - date.today()).days
        semanas_totais = max(1, math.ceil(dias_restantes / 7))
        polimento_semanas = semanas_polimento_por_distancia(ficha.distancia)
        
        dias_ordenados = sorted(ficha.dias_treino, key=lambda x: dias_semana_ordem.get(x, 0))
        outros_dias = [d for d in dias_ordenados if d != ficha.dia_longo]
        
        dados_pdf = []
        ciclo_exibicao = min(semanas_totais, 24)
        
        for sem in range(1, ciclo_exibicao + 1):
            semanas_faltando = ciclo_exibicao - sem
            posicao_ciclo = (sem - 1) % 4
            mult_vol = 1.05 if posicao_ciclo == 0 else (1.10 if posicao_ciclo == 1 else (1.15 if posicao_ciclo == 2 else 0.90))
            
            if semanas_faltando < polimento_semanas:
                fase = "Polimento (Tapering)"
                f_pol = {1: 0.70, 2: 0.55, 3: 0.45, 4: 0.35}.get(polimento_semanas - semanas_faltando, 0.45)
                v_sem = max(10, round(ficha.volume_semanal * f_pol))
            elif sem <= max(1, math.floor((ciclo_exibicao - polimento_semanas) * 0.45)):
                fase = "Base Aeróbica"
                v_sem = round(ficha.volume_semanal * mult_vol)
            else:
                fase = "Fase Específica"
                v_sem = round(ficha.volume_semanal * (mult_vol + 0.10 if posicao_ciclo != 3 else 1.00))

            t_forte, t_sec = escolher_estimulos_qualidade(sem, fase, ficha.distancia, ficha.experiencia, p_Z2, p_Z3, p_Z4, p_Z5, p_Z6)
            dia_f = outros_dias[0] if len(outros_dias) > 0 else None
            dia_q2 = outros_dias[2] if len(outros_dias) > 2 else None
            dia_pre = encontrar_dia_pre_longo(dias_ordenados, ficha.dia_longo)
            
            vols_dias = distribuir_volumes_proporcionais(v_sem, dias_ordenados, ficha.dia_longo, dia_f, dia_q2, dia_pre, ficha.experiencia, fase)
            
            tabela = []
            for dia in dias_ordenados:
                vol_dia = vols_dias[dia]
                if dia == ficha.dia_longo:
                    if fase in ["Fase Específica", "Polimento (Tapering)"] and semanas_faltando <= 6 and vol_dia >= 6:
                        b_prova = max(1, round(vol_dia * (0.25 if "Iniciante" not in ficha.experiencia else 0.20)))
                        desaq = max(1, math.floor((vol_dia - b_prova) * 0.15))
                        aq = (vol_dia - b_prova) - desaq
                        estr = f"Longo Esp.: {aq}km Aq ({p_Z2}) + {b_prova}km Pace Prova ({p_Alvo}) + {desaq}km Desaq ({p_Z1})"
                    else:
                        estr = f"Endurance: Rodagem Leve ({p_Z2})"
                    tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": estr})
                elif dia == dia_f:
                    aq = max(1, vol_dia - min(t_forte["dist_parte"], max(1, vol_dia - 2)) - 1)
                    tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": f"{aq}km Aq ({p_Z2}) + {t_forte['desc_parte']} + 1km Desaq"})
                elif dia == dia_q2:
                    aq = max(1, vol_dia - min(t_sec["dist_parte"], max(1, vol_dia - 2)) - 1)
                    tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": f"{aq}km Aq ({p_Z2}) + {t_sec['desc_parte']} + 1km Desaq"})
                else:
                    tabela.append({"Dia": dia, "Treino": f"{vol_dia}km", "Estrutura": f"Rodagem Leve ({p_Z2})" if dia != dia_pre else f"Soltura Leve Pré-Longo ({p_Z2})"})
            
            dados_pdf.append({"semana": sem, "fase": fase, "volume": sum(vols_dias.values()), "treinos": tabela})

        # =======================
        # GERAÇÃO SEGURA DO PDF COM IDENTIDADE VISUAL COMPLETA
        # =======================
        # fpdf2 + fonte DejaVu (Unicode): os acentos vão direto para o
        # PDF, sem limpa_texto. As fontes ficam em fonts/ no repositório
        # como .b64 (o .ttf é binário e é gerado na primeira execução).
        # No fpdf2 2.8.x, add_font NÃO tem parâmetro `uni`.
        _fonts_dir = _garantir_fontes()
        pdf = FPDF()
        pdf.add_font("DejaVu", "", os.path.join(_fonts_dir, "DejaVuSans.ttf"))
        pdf.add_font("DejaVu", "B", os.path.join(_fonts_dir, "DejaVuSans-Bold.ttf"))
        pdf.set_auto_page_break(auto=True, margin=12)
        pdf.add_page()
        
        # Faixa Preta do Cabeçalho
        pdf.set_fill_color(13, 13, 13)
        pdf.rect(0, 0, 210, 45, 'F')
        
        # Tentativa de carregar a Logo
        try:
            pdf.image("RAUL ROMÃO PNG 2.png", x=35, y=5, w=140)
            pdf.ln(45)
        except:
            pdf.set_y(15)
            pdf.set_font("DejaVu", 'B', 20)
            pdf.set_text_color(0, 174, 239)
            pdf.cell(0, 10, "RAUL ROMÃO ASSESSORIA ESPORTIVA", ln=True, align='C')
            pdf.ln(25)
        
        # Dados do Atleta
        pdf.set_x(pdf.l_margin)
        pdf.set_font("DejaVu", 'B', 12)
        pdf.set_text_color(0, 174, 239)
        pdf.cell(0, 8, "DADOS DO ATLETA E PREPARAÇÃO:", ln=True, align='L')

        pdf.set_x(pdf.l_margin)
        pdf.set_font("DejaVu", 'B', 10)
        pdf.set_text_color(40, 40, 40)
        info_atleta = (
            f"Atleta: {ficha.nome} | Nível: {ficha.experiencia.split(' ')[0]}\n"
            f"Prova Alvo: {ficha.distancia} | Data: {data_prova.strftime('%d/%m/%Y')} ({semanas_totais} sem. | Polimento: {polimento_semanas} sem.)\n"
            f"Tempo Atual: {ficha.tempo_atual}  >>>  Tempo Alvo: {ficha.tempo_alvo}"
        )
        pdf.multi_cell(0, 6.5, info_atleta, border=1, align='L')
        pdf.ln(5)

        # Zonas de Treinamento Coloridas
        pdf.set_x(pdf.l_margin)
        pdf.set_font("DejaVu", 'B', 11)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 8, "ZONAS DE TREINAMENTO (RITMOS ALVO):", ln=True, align='L')
        
        zonas_linhas = [
            ("Z1 - Regenerativo / Aq / Desaq", p_Z1, (220, 245, 225), (20, 100, 30)),
            ("Z2 - Endurance / Leve / Longo", p_Z2, (220, 245, 225), (20, 100, 30)),
            ("Z3 - Tempo Run", p_Z3, (255, 245, 200), (150, 100, 0)),
            ("Z4 - Limiar", p_Z4, (255, 245, 200), (150, 100, 0)),
            ("Z5 - VO2 Max", p_Z5, (250, 215, 215), (150, 20, 20)),
            ("Z6 - Velocidade / Tiros", p_Z6, (250, 215, 215), (150, 20, 20)),
        ]
        
        pdf.set_font("DejaVu", 'B', 9)
        for nome_z, pace_z, cor_fundo, cor_texto in zonas_linhas:
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(*cor_fundo)
            pdf.set_text_color(*cor_texto)
            pdf.cell(65, 6.5, f" {nome_z}", border=1, fill=True, align='L')
            pdf.cell(55, 6.5, f" {pace_z}", border=1, fill=True, ln=True, align='L')

        pdf.ln(6)

        # Gráfico (com quebra de página se necessário). O arquivo do
        # gráfico é único por requisição e apagado logo após ser embutido.
        nome_grafico = None
        try:
            nome_grafico = gerar_grafico_fisico(dados_pdf)
            if pdf.get_y() > 215:
                pdf.add_page()
            pdf.set_x(pdf.l_margin)
            pdf.image(nome_grafico, x=pdf.l_margin, y=pdf.get_y(), w=190)
            pdf.ln(72)
        except Exception as e:
            pdf.ln(10)
        finally:
            if nome_grafico:
                try:
                    os.remove(nome_grafico)
                except OSError:
                    pass
        
        # Listagem dos Treinos
        for sem_info in dados_pdf:
            pdf.set_x(pdf.l_margin)
            pdf.set_font("DejaVu", 'B', 10.5)
            pdf.set_fill_color(45, 45, 45)
            pdf.set_text_color(255, 255, 255)
            cab_sem = f" SEMANA {sem_info['semana']} - {sem_info['fase']} | Volume Total: {sem_info['volume']}km"
            pdf.cell(0, 7.5, cab_sem, ln=True, fill=True, align='L')

            pdf.set_text_color(0, 0, 0)
            for tr in sem_info['treinos']:
                pdf.set_x(pdf.l_margin)
                pdf.set_font("DejaVu", 'B', 9.5)
                pdf.set_fill_color(242, 242, 242)
                linha_dia = f" {tr['Dia']} | Vol: {tr['Treino']}"
                pdf.cell(0, 6.5, linha_dia, ln=True, fill=True, align='L', border='LTR')

                pdf.set_x(pdf.l_margin)
                pdf.set_font("DejaVu", '', 9.5)
                texto_estrutura = tr['Estrutura'].replace('"', " seg")
                pdf.multi_cell(0, 6, f" {texto_estrutura}", align='L', border='LBR')
            pdf.ln(3.5)

        # Orientações Finais e Alertas (Rodapé de Segurança)
        pdf.ln(3)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("DejaVu", 'B', 10)
        pdf.set_text_color(180, 25, 25)
        pdf.cell(0, 6.5, "ORIENTAÇÕES DE SEGURANÇA E SINAIS DE ALERTA DURANTE O TREINO:", ln=True, align='L')

        pdf.set_x(pdf.l_margin)
        pdf.set_font("DejaVu", '', 8.5)
        pdf.set_text_color(50, 50, 50)
        texto_final_pdf = (
            "- O que costuma ser esperado: respiração ofegante proporcional ao ritmo da sessão, fadiga e/ou "
            "queimação muscular temporária em treinos de limiar e tiros, e leve rigidez muscular inicial que cede com o aquecimento.\n"
            "- Quando redobrar a atenção: palpitações anormais, dor ou aperto no peito, tontura, mal-estar súbito, "
            "ou dores articulares/musculares agudas ou recorrentes que alteram a sua biomecânica/passada.\n"
            "- Nestes casos de alerta: interrompa ou adapte o treino e procure avaliação de um médico, fisioterapeuta e "
            "do seu profissional de educação física. O lastro fisiológico leva tempo para se adaptar. Respeite as cargas."
        )
        pdf.multi_cell(0, 5, texto_final_pdf, border=1, align='L')

        # Converte o PDF para envio (fpdf2: output() sem argumentos
        # devolve bytearray; o `dest='S'` antigo está depreciado).
        pdf_bytes = bytes(pdf.output())
        
        # Marcar código como usado
        queimar_codigo_acesso(cod_validado, ficha.nome)

        # O nome do arquivo vai no cabeçalho HTTP e precisa ser ASCII:
        # aqui os acentos do nome SÃO removidos (limpa_texto), só no
        # nome do arquivo — dentro do PDF os acentos são preservados.
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=Planilha_Evolution_{limpa_texto(ficha.nome.replace(' ', '_'))}.pdf"}
        )

    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro crítico no motor: {str(e)}")