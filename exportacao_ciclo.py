"""Entrega do ciclo único da Planilha — módulo sem dependências.

Integrado ao site atrás do código de acesso: o comprador que já
gerou a planilha baixa o mesmo ciclo comprado em calendário ICS,
arquivos Garmin .FIT e folha guiada COROS. É só formato de entrega
do ciclo específico (decisão do Raul em 12/12/2026). A amostra
grátis não libera nenhum download completo.

Funções:
- gerar_ics(): calendário iCalendar (RFC 5545) dos treinos do ciclo.
- gerar_fit_garmin(): arquivo .FIT de treino estruturado (workout) para
  copiar via USB para GARMIN/NewFiles. NÃO é integração com o Garmin
  Connect: o Connect importa .fit/.tcx/.gpx como atividade já feita,
  não como treino planejado.
- folha_coros(): texto passo a passo para montar o treino no app /
  Training Hub da COROS. A COROS não documenta importação de arquivo
  de treino planejado; importação .fit/.tcx dela é de atividade feita.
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
              prodid: str = "-//Raul Romao//Planilha de Corrida//PT-BR",
              agora: datetime | None = None) -> bytes:
    """ICS com horário flutuante: 06:00 é 06:00 no aparelho que abrir,
    em qualquer fuso — o certo para treino (não é reunião entre fusos).
    UID determinístico: reimportar o mesmo ciclo não duplica eventos
    em clientes que respeitam UID."""
    agora = agora or datetime.now(timezone.utc)
    dtstamp = agora.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0",
              f"PRODID:{prodid}",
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


def _fmt_pace_mi(s_km: float) -> str:
    m, s = divmod(int(round(s_km * 1.609344)), 60)
    return f"{m}:{s:02d}/mi"


def folha_coros(treino: Treino, idioma: str = "pt") -> str:
    """Passo a passo manual — a COROS não importa arquivo de treino
    planejado; o treino é montado no app/Training Hub e sincronizado.

    idioma="en": mesmos passos e doses; textos da folha em inglês e
    pace em /mi (paridade com o PDF EN). Distâncias de passo seguem
    em metros, como no PDF EN — converter mudaria a dose programada.
    """
    if idioma == "en":
        linhas = ["COROS — build in the app: Profile > Workout Library > Create",
                  f"Name: {treino.titulo}  |  Date: {treino.data.isoformat()}",
                  "Type: Run. Add the steps in this order:"]
        rotulo = {"aquecimento": "Warm-up", "ativo": "Workout",
                  "descanso": "Recovery", "desaquecimento": "Cooldown"}
        padrao = "Workout"
        aberto, sem_alvo = "open-ended", "no target (by feel)"
        fmt_pace = _fmt_pace_mi
        fecho = ("Save it, schedule it on the date and sync the watch "
                 "in the app before the workout. Check the steps on "
                 "the watch.")
    else:
        linhas = [f"COROS — montar no app: Perfil > Biblioteca de Treinos > Criar",
                  f"Nome: {treino.titulo}  |  Data: {treino.data.isoformat()}",
                  "Tipo: Corrida. Adicione os exercícios nesta ordem:"]
        rotulo = {"aquecimento": "Aquecimento", "ativo": "Treino",
                  "descanso": "Descanso", "desaquecimento": "Desaquecimento"}
        padrao = "Treino"
        aberto, sem_alvo = "aberto", "sem alvo (por sensação)"
        fmt_pace = _fmt_pace
        fecho = ("Salve, agende na data e sincronize o relógio no app "
                 "antes do treino. Confira os passos no relógio.")
    for i, p in enumerate(_expandir(treino.passos), 1):
        tipo, valor = p.duracao
        dur = (f"{valor // 60} min" if tipo == "tempo" and valor % 60 == 0
               else f"{valor} s" if tipo == "tempo"
               else f"{valor} m" if tipo == "distancia" else aberto)
        if p.pace_s_km:
            ligacao = "to" if idioma == "en" else "a"
            alvo = (f"pace {fmt_pace(min(p.pace_s_km))} {ligacao} "
                    f"{fmt_pace(max(p.pace_s_km))}")
        else:
            alvo = sem_alvo
        linhas.append(f"{i}. {rotulo.get(p.intensidade, padrao)} — "
                      f"{p.nome}: {dur}, {alvo}")
    linhas.append(fecho)
    return "\n".join(linhas)
