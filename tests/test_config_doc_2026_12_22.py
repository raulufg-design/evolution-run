# -*- coding: utf-8 -*-
"""Lote Config/Doc (Avaliação Completa 22/12 — G-3 parcial + G-9).

G-3: variável de negócio lida pelo código e NÃO declarada no
render.yaml some em silêncio se o serviço for recriado pelo
blueprint (foi o caso de POS_VENDA_TETO_DIARIO, o teto diário da
cadeia de pós-venda). Esta trava lê o render.yaml e falha se alguma
variável de ambiente lida via os.environ.get/os.getenv em main.py,
cadeia_pos_venda.py ou entrega_email.py não estiver declarada —
com lista de exceções explícita só para as variáveis de dev/teste.

G-9: o README ensinava o monitoramento por token em query
(GET /admin/codigos_disponiveis?token=...), caminho abolido no
Bloco 4 (A-SEG1 v3 — só header). A trava impede o texto de voltar.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# Só dev/teste: nunca existem no serviço de produção e a ausência
# delas é o comportamento seguro desenhado (ver frente de segurança).
EXCECOES_DEV = {"PERMITIR_SQLITE", "CODIGOS_DB_PATH",
                "DESATIVAR_WORKER_EMAIL"}

ARQUIVOS_CODIGO = ["main.py", "cadeia_pos_venda.py", "entrega_email.py"]


def _declaradas_no_render_yaml():
    texto = (RAIZ / "render.yaml").read_text(encoding="utf-8")
    return set(re.findall(r"-\s+key:\s+([A-Z_0-9]+)", texto))


def _lidas_pelo_codigo():
    lidas = set()
    padrao = re.compile(r'os\.(?:environ\.get|getenv)\("([A-Z_0-9]+)"')
    for nome in ARQUIVOS_CODIGO:
        texto = (RAIZ / nome).read_text(encoding="utf-8")
        lidas.update(padrao.findall(texto))
    return lidas


def test_toda_variavel_de_negocio_lida_esta_declarada_no_render_yaml():
    faltando = _lidas_pelo_codigo() - _declaradas_no_render_yaml() \
        - EXCECOES_DEV
    assert not faltando, (
        f"variáveis lidas pelo código e não declaradas no "
        f"render.yaml (some num rebuild pelo blueprint): {faltando}")


def test_pos_venda_teto_diario_declarada_sem_valor():
    texto = (RAIZ / "render.yaml").read_text(encoding="utf-8")
    bloco = re.search(
        r"-\s+key:\s+POS_VENDA_TETO_DIARIO\s*\n\s+sync:\s*false",
        texto)
    assert bloco, "POS_VENDA_TETO_DIARIO deve estar declarada " \
                  "com sync: false (o valor vive só no painel)"
    assert not re.search(
        r"-\s+key:\s+POS_VENDA_TETO_DIARIO\s*\n\s+value:", texto), \
        "nenhum valor de POS_VENDA_TETO_DIARIO neste arquivo"


def test_readme_nao_ensina_token_em_query_no_monitoramento():
    readme = (RAIZ / "README.md").read_text(encoding="utf-8")
    assert "codigos_disponiveis?token=" not in readme, \
        "o README voltou a documentar o caminho abolido " \
        "(token em query no monitoramento — só header, Bloco 4)"
    assert "X-Monitor-Token" in readme
