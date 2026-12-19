"""Regenera os PDFs públicos de exemplo PT e EN.

PT: /exemplo, /amostra-planilha.pdf. EN: /en/example,
/sample-plan-en.pdf (item 3 da nova fila, 18/12/2026 — a vitrine EN
não tinha exemplo público; fonte única do caso, os dois idiomas
regeneram com o mesmo comando).

Item 3 da fila (18/12/2026): o exemplo público envelheceu em silêncio
atrás do produto (gerado em 16/12, antes do editorial 9,4 e dos
motores 1.2–1.4) porque nada ligava o arquivo estático ao gerador.
Este script é a fonte única do caso canônico e a correção nomeada
pela trava de frescor (tests/test_item3_frescor_pdf_publico.py):
quando motor/editorial mudarem o que o comprador recebe, a trava
falha e a correção é rodar:

    python gerar_exemplo_publico.py

O caso é o mesmo que o público já via (reconstruído do PDF de
16/12/2026: maratona 42 km, 16 semanas; volumes, zonas e travas
reproduzem o original). Item 5 da nova fila (19/12/2026): troca
deliberada SÓ do calendário — a prova de 04/04/2027 envelheceria a
vitrine (prova vencida a partir de abril/2027 e ciclo de 14/12/2026
cada vez mais no passado). Prova nova: 07/11/2027 (primeiro domingo
de novembro), referência 19/07/2027 — a mesma geometria (segunda de
início, domingo de prova, 111 dias, 16 semanas) e a mesma ficha, de
modo que o motor entrega a mesma progressão de volumes. Validade
desta vitrine: troca seguinte devida até a segunda da semana 9 do
ciclo (13/09/2027) e obrigatória antes da prova (07/11/2027).
A data de referência é
congelada no início do ciclo impresso (19/07/2027): sem congelar,
regenerar depois encurtaria o ciclo e a trava acusaria falso
positivo. A geração usa banco descartável temporário e um código de
exemplo que só existe nele — nunca toca codes.db, produção ou
e-mail. Também regenera a miniatura da capa (/miniatura-pdf.jpg),
com o hash do texto do PDF embutido no comentário JPEG para a
trava conferir que imagem e PDF nasceram juntos.
"""
import base64
import hashlib
import io
import os
import re
import subprocess
import sys
import unicodedata
from datetime import date

# Caso canônico do exemplo público. Mudou aqui, mudou a vitrine:
# a trava de frescor exige regenerar os arquivos estáticos junto.
CASO_EXEMPLO = {
    "codigo_acesso": "EXEMPLO-PUBLICO",
    "nome": "Atleta Exemplo",
    "distancia": "42 km",
    "tempo_atual": "4:40:00",
    "tempo_alvo": "4:20:00",
    "experiencia": "Iniciante",
    "volume_semanal": 45,
    "data_prova": "2027-11-07",
    "dias_treino": ["Segunda", "Terça", "Quinta", "Sábado", "Domingo"],
    "dia_longo": "Domingo",
    "idade": 35,
    "anos_corrida": "menos_6m",
    "fortalecimento": "1x",
}
DATA_REFERENCIA = date(2027, 7, 19)  # segunda-feira de início do ciclo


def ficha_exemplo():
    import main
    return main.FichaAluno(**CASO_EXEMPLO)


def data_congelada():
    """Contexto com main.date fixo na referência do caso canônico."""
    import contextlib

    import main

    class _DataCongelada(date):
        @classmethod
        def today(cls):
            return cls(DATA_REFERENCIA.year, DATA_REFERENCIA.month,
                       DATA_REFERENCIA.day)

    @contextlib.contextmanager
    def _ctx():
        data_real = main.date
        main.date = _DataCongelada
        try:
            yield
        finally:
            main.date = data_real

    return _ctx()


def gerar_pdf_exemplo_bytes() -> bytes:
    """PDF do caso canônico pelo caminho real do produto.

    Pressupõe banco descartável já configurado (fixture de teste ou
    o __main__ deste script): insere o código de exemplo, congela a
    data de referência e gera como um comprador geraria.
    """
    import codigos_store
    import main

    codigos_store.inserir_codigos([CASO_EXEMPLO["codigo_acesso"]])
    with data_congelada():
        resposta = main._gerar_planilha_pdf(ficha_exemplo())
    return resposta.body


def gerar_pdf_exemplo_en_bytes() -> bytes:
    """PDF EN do MESMO caso canônico, pelo caminho real do comprador EN.

    Item 3 da nova fila (18/12/2026): a vitrine EN não tinha exemplo
    público nenhum. A fonte do caso continua única (CASO_EXEMPLO +
    DATA_REFERENCIA): só muda o idioma forçado, que é exatamente o
    que um comprador EN equivalente recebe (milhas, DejaVu, rodapé
    "Page X of Y"). Trocar o caso aqui regenera PT e EN juntos.
    """
    import codigos_store
    import main

    codigos_store.inserir_codigos([CASO_EXEMPLO["codigo_acesso"]])
    with data_congelada():
        resposta = main._gerar_planilha_pdf(
            ficha_exemplo(), idioma_forcado="en")
    return resposta.body


def texto_normalizado(pdf_bytes: bytes) -> str:
    """Texto do PDF normalizado para comparação semântica.

    O binário do PDF não é determinístico (data de criação, IDs),
    então a trava compara conteúdo: texto extraído com espaços
    colapsados e quebra de página preservada como marcador — mudança
    de conteúdo, ordem ou paginação aparece; ruído binário, não.
    """
    bruto = subprocess.run(
        ["pdftotext", "-layout", "-", "-"], input=pdf_bytes,
        capture_output=True, check=True).stdout.decode("utf-8", "ignore")
    bruto = unicodedata.normalize("NFC", bruto)
    paginas = bruto.split("\f")
    if paginas and not paginas[-1].strip():
        paginas.pop()
    return "\n<pagina>\n".join(
        re.sub(r"\s+", " ", p).strip() for p in paginas)


def hash_texto_pdf(pdf_bytes: bytes) -> str:
    return hashlib.sha256(
        texto_normalizado(pdf_bytes).encode("utf-8")).hexdigest()


def gerar_miniatura_bytes(pdf_bytes: bytes) -> bytes:
    """Capa (página 1) como JPEG 453x640, padrão da miniatura atual.

    O comentário JPEG guarda o hash do texto do PDF de origem: é o
    elo que a trava de frescor confere entre imagem e PDF.
    """
    import tempfile

    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="miniatura-exemplo-") as tmp:
        origem = os.path.join(tmp, "capa.pdf")
        with open(origem, "wb") as fh:
            fh.write(pdf_bytes)
        subprocess.run(
            ["pdftoppm", "-png", "-r", "80", "-f", "1", "-l", "1",
             "-singlefile", origem, os.path.join(tmp, "capa")],
            capture_output=True, check=True)
        imagem = Image.open(
            os.path.join(tmp, "capa.png")).convert("RGB")
    imagem = imagem.resize((453, 640), Image.LANCZOS)
    saida = io.BytesIO()
    imagem.save(
        saida, "JPEG", quality=88,
        comment=("exemplo-pdf-texto-sha256:"
                 + hash_texto_pdf(pdf_bytes)).encode("ascii"))
    return saida.getvalue()


def ler_comentario_jpeg(jpeg_bytes: bytes) -> str:
    """Comentário (segmento COM) de um JPEG, ou '' se não houver."""
    if jpeg_bytes[:2] != b"\xff\xd8":
        return ""
    i = 2
    while i + 4 <= len(jpeg_bytes):
        if jpeg_bytes[i] != 0xFF:
            return ""
        marcador = jpeg_bytes[i + 1]
        if marcador == 0xDA:  # início dos dados da imagem
            return ""
        tamanho = int.from_bytes(jpeg_bytes[i + 2:i + 4], "big")
        if marcador == 0xFE:  # COM
            return jpeg_bytes[i + 4:i + 2 + tamanho].decode(
                "ascii", "ignore")
        i += 2 + tamanho
    return ""


def main_regenerar() -> None:
    import tempfile

    # Banco descartável ANTES de importar main/codigos_store: a
    # regeneração nunca toca o codes.db da árvore nem produção.
    os.environ.pop("DATABASE_URL", None)
    os.environ["PERMITIR_SQLITE"] = "1"
    tmp = tempfile.mkdtemp(prefix="exemplo-publico-")
    os.environ["CODIGOS_DB_PATH"] = os.path.join(tmp, "codes.db")
    raiz = os.path.dirname(os.path.abspath(__file__))
    if raiz not in sys.path:
        sys.path.insert(0, raiz)
    os.chdir(raiz)

    pdf = gerar_pdf_exemplo_bytes()
    miniatura = gerar_miniatura_bytes(pdf)
    pdf_en = gerar_pdf_exemplo_en_bytes()
    miniatura_en = gerar_miniatura_bytes(pdf_en)
    for nome, dados in (("amostra-planilha.pdf", pdf),
                        ("miniatura-pdf.jpg", miniatura),
                        ("sample-plan-en.pdf", pdf_en),
                        ("miniatura-pdf-en.jpg", miniatura_en)):
        with open(os.path.join(raiz, nome), "wb") as fh:
            fh.write(dados)
        with open(os.path.join(raiz, nome + ".b64"), "wb") as fh:
            fh.write(base64.b64encode(dados))
        print(f"{nome}: {len(dados)} bytes "
              f"sha256={hashlib.sha256(dados).hexdigest()}")
    print(f"texto normalizado sha256={hash_texto_pdf(pdf)}")


if __name__ == "__main__":
    main_regenerar()
