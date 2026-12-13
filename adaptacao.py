"""Adaptação do ciclo da Planilha — módulo sem dependências.

Integrado ao site atrás do código de acesso (12/12/2026, com
autorização explícita do Raul): o comprador que já gerou a planilha
baixa calendário ICS, arquivos Garmin .FIT e a folha guiada COROS, e
responde o check-in de reteste a cada 4 semanas. A amostra grátis
não libera nenhum download completo.

Funções:
- gerar_ics(): calendário iCalendar (RFC 5545) dos treinos + retestes.
- gerar_fit_garmin(): arquivo .FIT de treino estruturado (workout) para
  copiar via USB para GARMIN/NewFiles. NÃO é integração com o Garmin
  Connect: o Connect importa .fit/.tcx/.gpx como atividade já feita,
  não como treino planejado.
- folha_coros(): texto passo a passo para montar o treino no app /
  Training Hub da COROS. A COROS não documenta importação de arquivo
  de treino planejado; importação .fit/.tcx dela é de atividade feita.
- avaliar_reteste(): decisão de ajuste a cada 4 semanas por dor/falha,
  devolvendo fatores para a regeneração (não regenera sozinha).
"""
from __future__ import annotations

import hashlib
import struct
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

# ---------------------------------------------------------------- dados


@dataclass
class Passo:
    nome: str
    # duracao: ("tempo", segundos) | ("distancia", metros) | ("aberto", None)
    duracao: tuple
    intensidade: str = "ativo"  # aquecimento|ativo|descanso|desaquecimento
    # pace alvo em s/km: (mais_rapido, mais_lento) ou None (sem alvo)
    pace_s_km: tuple | None = None
    repeticoes: int = 1  # >1 expande o passo (sem passo de descanso auto)


@dataclass
class Treino:
    data: date
    titulo: str
    descricao: str = ""
    duracao_min: int = 60
    passos: list = field(default_factory=list)


def _sem_acento(texto: str, limite: int) -> str:
    limpo = unicodedata.normalize("NFKD", texto)
    limpo = "".join(c for c in limpo if not unicodedata.combining(c))
    return limpo.encode("ascii", "ignore").decode()[:limite].strip()


# ------------------------------------------------------------------ ICS


def _ics_escape(texto: str) -> str:
    return (texto.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n"))


def _ics_fold(linha: str) -> list:
    """Dobra em <=75 octetos (RFC 5545 §3.1), sem partir UTF-8."""
    partes, atual = [], ""
    for ch in linha:
        if len((atual + ch).encode("utf-8")) > 75:
            partes.append(atual)
            atual = " " + ch
        else:
            atual += ch
    partes.append(atual)
    return partes


def gerar_ics(treinos, hora_inicio: time = time(6, 0),
              lembrete_min: int | None = 720,
              nome_calendario: str = "Planilha de Corrida — Raul Romão",
              agora: datetime | None = None) -> bytes:
    """ICS com horário flutuante: 06:00 é 06:00 no aparelho que abrir,
    em qualquer fuso — o certo para treino (não é reunião entre fusos).
    UID determinístico: reimportar o mesmo ciclo não duplica eventos
    em clientes que respeitam UID."""
    agora = agora or datetime.now(timezone.utc)
    dtstamp = agora.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0",
              "PRODID:-//Raul Romao//Planilha de Corrida//PT-BR",
              "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
              f"X-WR-CALNAME:{_ics_escape(nome_calendario)}"]
    for t in sorted(treinos, key=lambda x: (x.data, x.titulo)):
        inicio = datetime.combine(t.data, hora_inicio)
        fim = inicio + timedelta(minutes=max(1, t.duracao_min))
        uid_src = f"{t.data.isoformat()}|{t.titulo}|{inicio.time()}"
        uid = hashlib.sha256(uid_src.encode()).hexdigest()[:24]
        linhas += ["BEGIN:VEVENT", f"UID:{uid}@planilha.raulromao",
                   f"DTSTAMP:{dtstamp}",
                   f"DTSTART:{inicio.strftime('%Y%m%dT%H%M%S')}",
                   f"DTEND:{fim.strftime('%Y%m%dT%H%M%S')}",
                   f"SUMMARY:{_ics_escape(t.titulo)}"]
        if t.descricao:
            linhas.append(f"DESCRIPTION:{_ics_escape(t.descricao)}")
        if lembrete_min:
            linhas += ["BEGIN:VALARM", "ACTION:DISPLAY",
                       f"DESCRIPTION:{_ics_escape(t.titulo)}",
                       f"TRIGGER:-PT{int(lembrete_min)}M", "END:VALARM"]
        linhas.append("END:VEVENT")
    linhas.append("END:VCALENDAR")
    dobradas = []
    for linha in linhas:
        dobradas += _ics_fold(linha)
    return ("\r\n".join(dobradas) + "\r\n").encode("utf-8")


def eventos_reteste(data_inicio: date, data_fim: date,
                    a_cada_semanas: int = 4) -> list:
    """Reteste no fim de cada bloco de 4 semanas, sem passar do fim
    do ciclo nem nas 2 semanas finais (polimento/prova)."""
    eventos, bloco = [], 1
    while True:
        dia = data_inicio + timedelta(weeks=a_cada_semanas * bloco) - timedelta(days=1)
        if dia >= data_fim - timedelta(days=14):
            break
        eventos.append(Treino(
            data=dia, titulo=f"Reteste — fim do bloco {bloco} (semana {a_cada_semanas * bloco})",
            descricao=("Teste de 3 km ou 5 km em ritmo forte e controlado, "
                       "no mesmo percurso do teste inicial. Depois responda "
                       "o check-in: dor (0-10), treinos falhados e tempo do "
                       "teste. A planilha das próximas 4 semanas é "
                       "regenerada com esses dados."),
            duracao_min=60))
        bloco += 1
    return eventos


# ------------------------------------------------------- FIT (Garmin)

_FIT_EPOCH = 631065600  # 1989-12-31 UTC
_CRC_TABLE = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800,
              0xE401, 0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01,
              0x8801, 0x4400]
_INTENSIDADE = {"ativo": 0, "descanso": 1, "aquecimento": 2,
                "desaquecimento": 3}
# duration_type: 0=time(ms) 1=distance(cm) 5=open(lap)
# target_type: 0=speed(custom m/s x1000) 2=open


def _fit_crc(dados: bytes, crc: int = 0) -> int:
    for b in dados:
        tmp = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc ^= tmp ^ _CRC_TABLE[b & 0xF]
        tmp = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc ^= tmp ^ _CRC_TABLE[(b >> 4) & 0xF]
    return crc


def _definicao(local: int, global_num: int, campos: list) -> bytes:
    out = struct.pack("<BBBHB", 0x40 | local, 0, 0, global_num, len(campos))
    for num, tamanho, base in campos:
        out += struct.pack("<BBB", num, tamanho, base)
    return out


def _expandir(passos):
    expandidos = []
    for p in passos:
        for i in range(max(1, p.repeticoes)):
            nome = p.nome if p.repeticoes == 1 else f"{p.nome} {i + 1}/{p.repeticoes}"
            expandidos.append(Passo(nome, p.duracao, p.intensidade, p.pace_s_km))
    return expandidos[:50]  # teto prático de passos nos relógios


def gerar_fit_garmin(treino: Treino, agora: datetime | None = None) -> bytes:
    """Workout .FIT (file_id.type=5, workout=26, workout_step=27).

    Uso: copiar para GARMIN/NewFiles via USB; aparece em
    Treino > Treinos. Compatibilidade varia por modelo/firmware —
    conferir os passos no relógio antes de correr. Sem passos
    estruturados, gera 1 passo aberto com o título (não inventa alvo).
    """
    agora = agora or datetime.now(timezone.utc)
    passos = _expandir(treino.passos) or [
        Passo(treino.titulo, ("aberto", None), "ativo", None)]
    nome = _sem_acento(treino.titulo, 31) or "Treino"
    corpo = b""
    # file_id: type=5 workout, manufacturer=255 development, product=0,
    # time_created (campo 4)
    corpo += _definicao(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84),
                               (4, 4, 0x86)])
    corpo += struct.pack("<BBHHI", 0, 5, 255, 0,
                         int(agora.timestamp()) - _FIT_EPOCH)
    # workout: sport=1 running (4), num_valid_steps (6), wkt_name (8)
    corpo += _definicao(1, 26, [(4, 1, 0x00), (6, 2, 0x84), (8, 32, 0x07)])
    corpo += struct.pack("<BBH", 1, 1, len(passos))
    corpo += nome.encode().ljust(32, b"\x00")
    # workout_step: message_index 254, nome 0, duration_type 1,
    # duration_value 2, target_type 3, target_value 4,
    # custom_low 5, custom_high 6, intensity 7
    corpo += _definicao(2, 27, [(254, 2, 0x84), (0, 16, 0x07), (1, 1, 0x00),
                                (2, 4, 0x86), (3, 1, 0x00), (4, 4, 0x86),
                                (5, 4, 0x86), (6, 4, 0x86), (7, 1, 0x00)])
    for i, p in enumerate(passos):
        tipo, valor = p.duracao
        if tipo == "tempo":
            dur_tipo, dur_valor = 0, int(valor) * 1000
        elif tipo == "distancia":
            dur_tipo, dur_valor = 1, int(valor) * 100  # cm
        else:
            dur_tipo, dur_valor = 5, 0  # open: botão lap
        if p.pace_s_km:
            rapido, lento = min(p.pace_s_km), max(p.pace_s_km)
            alvo_tipo, alvo_valor = 0, 0  # speed, faixa customizada
            baixo = int(round(1000 / lento * 1000))   # m/s x1000 (lento)
            alto = int(round(1000 / rapido * 1000))   # m/s x1000 (rápido)
        else:
            alvo_tipo, alvo_valor, baixo, alto = 2, 0, 0, 0  # open
        corpo += struct.pack("<BH", 2, i)
        corpo += _sem_acento(p.nome, 15).encode().ljust(16, b"\x00")
        corpo += struct.pack("<BIBIIIB", dur_tipo, dur_valor, alvo_tipo,
                             alvo_valor, baixo, alto,
                             _INTENSIDADE.get(p.intensidade, 0))
    cabecalho = struct.pack("<BBHI", 14, 0x20, 2132, len(corpo)) + b".FIT"
    cabecalho += struct.pack("<H", _fit_crc(cabecalho))
    return cabecalho + corpo + struct.pack("<H", _fit_crc(corpo))


# --------------------------------------------------------------- COROS


def _fmt_pace(s_km: float) -> str:
    m, s = divmod(int(round(s_km)), 60)
    return f"{m}:{s:02d}/km"


def folha_coros(treino: Treino) -> str:
    """Passo a passo manual — a COROS não importa arquivo de treino
    planejado; o treino é montado no app/Training Hub e sincronizado."""
    linhas = [f"COROS — montar no app: Perfil > Biblioteca de Treinos > Criar",
              f"Nome: {treino.titulo}  |  Data: {treino.data.isoformat()}",
              "Tipo: Corrida. Adicione os exercícios nesta ordem:"]
    rotulo = {"aquecimento": "Aquecimento", "ativo": "Treino",
              "descanso": "Descanso", "desaquecimento": "Desaquecimento"}
    for i, p in enumerate(_expandir(treino.passos), 1):
        tipo, valor = p.duracao
        dur = (f"{valor // 60} min" if tipo == "tempo" and valor % 60 == 0
               else f"{valor} s" if tipo == "tempo"
               else f"{valor} m" if tipo == "distancia" else "aberto")
        alvo = (f"pace {_fmt_pace(min(p.pace_s_km))} a "
                f"{_fmt_pace(max(p.pace_s_km))}" if p.pace_s_km
                else "sem alvo (por sensação)")
        linhas.append(f"{i}. {rotulo.get(p.intensidade, 'Treino')} — "
                      f"{p.nome}: {dur}, {alvo}")
    linhas.append("Salve, agende na data e sincronize o relógio no app "
                  "antes do treino. Confira os passos no relógio.")
    return "\n".join(linhas)


# ------------------------------------------- reteste / ajuste 4 semanas


@dataclass
class Checkin:
    dor_max: int            # 0-10, pior dor do bloco
    dor_persistente: bool   # dor que não cedeu em 48h / alterou a passada
    sessoes_planejadas: int
    sessoes_feitas: int
    qualidade_falhadas: int  # treinos de qualidade não completados no alvo
    tempo_teste_s: float | None = None      # reteste 3k/5k
    tempo_teste_anterior_s: float | None = None


def avaliar_reteste(c: Checkin) -> dict:
    """Regras conservadoras e auditáveis. Devolve fatores para a
    regeneração do próximo bloco; nunca aumenta carga com dor/falha.
    Dor alta/persistente = parar qualidade e procurar avaliação —
    o sistema não diagnostica nem 'trata' lesão."""
    if not 0 <= c.dor_max <= 10:
        raise ValueError("dor_max fora de 0-10")
    adesao = (c.sessoes_feitas / c.sessoes_planejadas
              if c.sessoes_planejadas else 0.0)
    motivos = []
    if c.dor_max >= 7 or c.dor_persistente:
        return {"decisao": "pausar_qualidade", "fator_volume": 0.6,
                "fator_qualidade": 0.0, "recalibrar_paces": False,
                "motivos": ["Dor alta ou persistente: sem treino de "
                            "qualidade no próximo bloco, volume reduzido "
                            "e recomendação de avaliação profissional. "
                            "Retomar qualidade só com dor <= 3 por 1 semana."]}
    fator_volume, fator_qualidade = 1.0, 1.0
    if c.dor_max >= 4:
        fator_volume, fator_qualidade = 0.85, 0.5
        motivos.append("Dor moderada (4-6): volume -15% e metade da "
                       "dose de qualidade; sem progressão neste bloco.")
    if adesao < 0.6:
        fator_volume = min(fator_volume, 0.85)
        motivos.append(f"Adesão {adesao:.0%}: repetir a carga do bloco "
                       "anterior em vez de progredir (falta não vira "
                       "dívida de treino).")
    elif adesao < 0.8:
        motivos.append(f"Adesão {adesao:.0%}: progressão mínima.")
        fator_volume = min(fator_volume, 0.95)
    if c.qualidade_falhadas >= 2:
        fator_qualidade = min(fator_qualidade, 0.7)
        motivos.append("2+ treinos de qualidade falhados: dose de "
                       "qualidade -30% e paces recalibrados pelo "
                       "reteste (alvo estava acima do momento).")
    recalibrar = bool(c.tempo_teste_s)
    if recalibrar and c.tempo_teste_anterior_s:
        delta = (c.tempo_teste_anterior_s - c.tempo_teste_s) \
            / c.tempo_teste_anterior_s
        if delta > 0.03 and c.dor_max <= 3 and adesao >= 0.8 \
                and c.qualidade_falhadas == 0:
            motivos.append(f"Reteste {delta:.1%} mais rápido, sem dor e "
                           "com adesão alta: paces novos pelo VDOT do "
                           "reteste e progressão normal do motor.")
        elif delta < -0.03:
            fator_volume = min(fator_volume, 0.9)
            motivos.append(f"Reteste {abs(delta):.1%} mais lento: paces "
                           "recalibrados para baixo e volume -10% "
                           "(fadiga acumulada provável).")
    if not motivos:
        motivos.append("Bloco cumprido sem dor relevante: progressão "
                       "normal do motor e paces pelo reteste.")
    return {"decisao": "regenerar", "fator_volume": fator_volume,
            "fator_qualidade": fator_qualidade,
            "recalibrar_paces": recalibrar, "adesao": round(adesao, 3),
            "motivos": motivos}
