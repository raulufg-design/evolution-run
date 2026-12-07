from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from contextlib import asynccontextmanager
from datetime import datetime, date, timedelta
import math
import os
import matplotlib
matplotlib.use('Agg') # Trava o gráfico para não abrir telas no servidor
import matplotlib.pyplot as plt
from fpdf import FPDF
from codigos_store import queimar as _queimar_codigo, validar as _validar_codigo
from codigos_store import contar_disponiveis, popular_se_vazio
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
    trocas = {
        "é": "e", "á": "a", "í": "i", "ó": "o", "ú": "u", "ç": "c", "ã": "a", "õ": "o", "ê": "e", "â": "a", "ô": "o",
        "É": "E", "Á": "A", "Í": "I", "Ó": "O", "Ú": "U", "Ç": "C", "Ã": "A", "Õ": "O", "Ê": "E", "Â": "A", "Ô": "O", "–": "-", "—": "-"
    }
    for k, v in trocas.items():
        texto = texto.replace(k, v)
    return texto.encode("latin-1", "replace").decode("latin-1")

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
        
    ax.set_title("EVOLUCAO SEMANAL DE VOLUME (KM / SEMANA)", fontsize=9.5, fontweight="bold", color="#0f172a", loc="left", pad=10)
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
    
    nome_arquivo = "grafico_temp.png"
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
    # ao mesmo tempo, só um consegue; o outro recebe 401.
    if not _queimar_codigo(cod_limpo, nome_atleta):
        raise HTTPException(
            status_code=401,
            detail="Este código já foi utilizado para gerar uma planilha.",
        )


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
        pdf = FPDF()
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
            pdf.set_font("Arial", 'B', 20)
            pdf.set_text_color(0, 174, 239)
            pdf.cell(0, 10, "RAUL ROMAO ASSESSORIA ESPORTIVA", ln=True, align='C')
            pdf.ln(25)
        
        # Dados do Atleta
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Arial", 'B', 12)
        pdf.set_text_color(0, 174, 239)
        pdf.cell(0, 8, "DADOS DO ATLETA E PREPARACAO:", ln=True, align='L')
        
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Arial", 'B', 10)
        pdf.set_text_color(40, 40, 40)
        info_atleta = (
            f"Atleta: {limpa_texto(ficha.nome)} | Nivel: {limpa_texto(ficha.experiencia.split(' ')[0])}\n"
            f"Prova Alvo: {limpa_texto(ficha.distancia)} | Data: {data_prova.strftime('%d/%m/%Y')} ({semanas_totais} sem. | Polimento: {polimento_semanas} sem.)\n"
            f"Tempo Atual: {limpa_texto(ficha.tempo_atual)}  >>>  Tempo Alvo: {limpa_texto(ficha.tempo_alvo)}"
        )
        pdf.multi_cell(0, 6.5, info_atleta, border=1, align='L')
        pdf.ln(5)
        
        # Zonas de Treinamento Coloridas
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Arial", 'B', 11)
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
        
        pdf.set_font("Arial", 'B', 9)
        for nome_z, pace_z, cor_fundo, cor_texto in zonas_linhas:
            pdf.set_x(pdf.l_margin)
            pdf.set_fill_color(*cor_fundo)
            pdf.set_text_color(*cor_texto)
            pdf.cell(65, 6.5, limpa_texto(f" {nome_z}"), border=1, fill=True, align='L')
            pdf.cell(55, 6.5, limpa_texto(f" {pace_z}"), border=1, fill=True, ln=True, align='L')
        
        pdf.ln(6)
        
        # Gráfico (com quebra de página se necessário)
        try:
            nome_grafico = gerar_grafico_fisico(dados_pdf)
            if pdf.get_y() > 215:
                pdf.add_page()
            pdf.set_x(pdf.l_margin)
            pdf.image(nome_grafico, x=pdf.l_margin, y=pdf.get_y(), w=190)
            pdf.ln(72)
        except Exception as e:
            pdf.ln(10)
        
        # Listagem dos Treinos
        for sem_info in dados_pdf:
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Arial", 'B', 10.5)
            pdf.set_fill_color(45, 45, 45)
            pdf.set_text_color(255, 255, 255)
            cab_sem = limpa_texto(f" SEMANA {sem_info['semana']} - {sem_info['fase']} | Volume Total: {sem_info['volume']}km")
            pdf.cell(0, 7.5, cab_sem, ln=True, fill=True, align='L')
            
            pdf.set_text_color(0, 0, 0)
            for tr in sem_info['treinos']:
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Arial", 'B', 9.5)
                pdf.set_fill_color(242, 242, 242)
                linha_dia = limpa_texto(f" {tr['Dia']} | Vol: {tr['Treino']}")
                pdf.cell(0, 6.5, linha_dia, ln=True, fill=True, align='L', border='LTR')
                
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Arial", '', 9.5)
                texto_limpo = limpa_texto(tr['Estrutura']).replace('"', " seg")
                pdf.multi_cell(0, 6, f" {texto_limpo}", align='L', border='LBR')
            pdf.ln(3.5)
            
        # Orientações Finais e Alertas (Rodapé de Segurança)
        pdf.ln(3)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Arial", 'B', 10)
        pdf.set_text_color(180, 25, 25)
        pdf.cell(0, 6.5, "ORIENTACOES DE SEGURANCA E SINAIS DE ALERTA DURANTE O TREINO:", ln=True, align='L')
        
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Arial", '', 8.5)
        pdf.set_text_color(50, 50, 50)
        texto_final_pdf = (
            "- O que costuma ser esperado: respiracao ofegante proporcional ao ritmo da sessao, fadiga e/ou "
            "queimacao muscular temporaria em treinos de limiar e tiros, e leve rigidez muscular inicial que cede com o aquecimento.\n"
            "- Quando redobrar a atencao: palpitacoes anormais, dor ou aperto no peito, tontura, mal-estar subitaneo, "
            "ou dores articulares/musculares agudas ou recorrentes que alteram a sua biomecanica/passada.\n"
            "- Nestes casos de alerta: interrompa ou adapte o treino e procure avaliacao de um medico, fisioterapeuta e "
            "do seu profissional de educacao fisica. O lastro fisiologico leva tempo para se adaptar. Respeite as cargas."
        )
        pdf.multi_cell(0, 5, limpa_texto(texto_final_pdf), border=1, align='L')
        
        # Converte o PDF para envio
        pdf_out = pdf.output(dest='S')
        if isinstance(pdf_out, str):
            pdf_bytes = pdf_out.encode('latin-1')
        else:
            pdf_bytes = bytes(pdf_out)
        
        # Marcar código como usado
        queimar_codigo_acesso(cod_validado, ficha.nome)

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=Planilha_Evolution_{ficha.nome.replace(' ', '_')}.pdf"}
        )

    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro crítico no motor: {str(e)}")