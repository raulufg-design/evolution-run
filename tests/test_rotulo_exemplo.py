"""Rótulo do exemplo público (Opção A, decisão do Raul em 2026-12-22).

O exemplo público (PDF servido em /exemplo e /en/example) é UM caso
canônico fixo — maratona, iniciante, 45 km/semana, 16 semanas — enquanto
a amostra do quiz nasce das respostas de cada visitante. Para quem
compara os dois não confundir expectativa, toda superfície que
apresenta ou linka o exemplo declara o perfil exato dele, PT × EN.

Esta trava guarda: (1) a presença do rótulo nas superfícies rotuladas;
(2) os PDFs de exemplo byte a byte os mesmos (o lote é só de
apresentação — motor, quiz, caso canônico e PDFs NÃO mudam);
(3) o caso canônico intacto na fonte.
"""
import base64
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ROTULO_PT = "Exemplo: maratona, iniciante, 45 km/semana, 16 semanas"
ROTULO_PT_RODAPE = "(maratona, iniciante, 45 km/semana, 16 semanas)"
ROTULO_EN = "example: marathon, beginner, 28 mi/week, 16 weeks"
ROTULO_EN_RODAPE = "(marathon, beginner, 28 mi/week, 16 weeks)"

# Hashes canônicos dos PDFs públicos de exemplo (conferidos em produção
# desde o Bloco 5; o EN é o conteúdo decodificado do .b64 versionado).
# TROCA F-2 (prévia 23/12/2026): com a semente de ficha, o caso do
# exemplo público sorteia outros formatos de estímulo (volumes,
# zonas e estrutura idênticos) e os dois PDFs foram regenerados
# (gerar_exemplo_publico.py) na mesma troca — PT 934421f6->8b69336f,
# EN de0e9491->ad3673f0. As miniaturas acompanham os .b64.
# REGENERAÇÃO DO ENDURECIMENTO DO O7 (23/12/2026): a alternância da
# micro-dose como função da posição trocou a redação de semanas do
# caso canônico (só a forma contínuo × progressivo; volumes, zonas
# e doses idênticos — A/B de 114 perfis no relatório) e os PDFs
# foram regenerados de novo na mesma leva — PT 8b69336f->cc9f6132,
# EN ad3673f0->e37da1cc.
SHA_PT = "cc9f6132922c6f272b35f359cb9a8e50188764f08a2e1246126fffb99f73b805"
SHA_EN = "e37da1cc5b15d78982c21765548c8aec66d79af9d23dc790e6d1b1869c1cae83"


def _ler(nome):
    return (ROOT / nome).read_text(encoding="utf-8")


def test_rotulo_pt_no_bloco_folheavel_e_no_fallback():
    venda = _ler("venda.html")
    # Bloco folheável (HTML) + bloco "Veja antes de pagar" (fallback JS):
    # o rótulo completo aparece nas duas apresentações do exemplo.
    assert venda.count(ROTULO_PT) >= 2


def test_rotulo_pt_no_rodape_da_venda():
    assert ROTULO_PT_RODAPE in _ler("venda.html")


def test_rotulo_en_no_bloco_e_no_rodape():
    en = _ler("en.html")
    assert ROTULO_EN in en
    assert ROTULO_EN_RODAPE in en


def test_rotulo_pt_no_comparativo():
    assert ROTULO_PT in _ler("comparativo.html")


def test_rotulo_junto_do_link_do_exemplo():
    # O rótulo mora na mesma superfície do link de download, PT × EN —
    # não numa página separada que ninguém lê antes de baixar.
    venda = _ler("venda.html")
    en = _ler("en.html")
    assert 'href="/exemplo"' in venda and ROTULO_PT in venda
    assert 'href="/en/example"' in en and ROTULO_EN in en


def test_pdfs_de_exemplo_byte_a_byte_os_mesmos():
    sha_pt = hashlib.sha256((ROOT / "amostra-planilha.pdf").read_bytes()).hexdigest()
    assert sha_pt == SHA_PT
    bruto = base64.b64decode((ROOT / "sample-plan-en.pdf.b64").read_bytes())
    assert hashlib.sha256(bruto).hexdigest() == SHA_EN


def test_caso_canonico_intacto_na_fonte():
    fonte = _ler("gerar_exemplo_publico.py")
    assert '"distancia": "42 km"' in fonte
    assert '"experiencia": "Iniciante"' in fonte
    assert '"volume_semanal": 45' in fonte
    assert '"data_prova": "2027-11-07"' in fonte
