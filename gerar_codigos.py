"""Gera códigos de acesso e os grava no banco SQLite (codes.db).

Uso:
    # Gera 1000 códigos novos, salva no banco e exporta a lista de venda:
    python gerar_codigos.py

    # Gera outra quantidade / outro arquivo de lista:
    python gerar_codigos.py --quantidade 500 --saida lista_codigos_venda.txt

    # Importa uma lista já existente (ex.: a lista entregue para cadastro
    # na Hotmart/Asaas), sem gerar códigos novos:
    python gerar_codigos.py --import lista_codigos_venda_NOVA.txt

    # Importa a lista a partir de uma URL (útil no Render Shell):
    python gerar_codigos.py --import-url https://...

A lista de venda (lista_codigos_venda.txt) NÃO vai para o GitHub: ela está
no .gitignore. O banco codes.db também não vai para o GitHub.
"""

import argparse
import secrets
import urllib.request

from codigos_store import DB_PATH, contar_disponiveis, inserir_codigos

CARACTERES = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem O, 0, I, 1
QUANTIDADE_PADRAO = 1000


def gerar_codigo():
    parte = lambda: "".join(secrets.choice(CARACTERES) for _ in range(4))
    return f"EVO-{parte()}-{parte()}"


def ler_lista(caminho):
    with open(caminho, "r", encoding="utf-8") as f:
        return [linha.strip().upper() for linha in f if linha.strip()]


def baixar_lista(url):
    with urllib.request.urlopen(url, timeout=60) as resposta:
        texto = resposta.read().decode("utf-8")
    return [linha.strip().upper() for linha in texto.splitlines() if linha.strip()]


def importar_codigos(codigos, origem):
    inseridos = inserir_codigos(codigos)
    print(f"{inseridos} código(s) novo(s) de '{origem}' gravados no banco {DB_PATH}.")
    print(f"Códigos disponíveis no banco: {contar_disponiveis()}.")
    return inseridos


def gerar_lote(quantidade, saida_txt):
    lote = []
    while len(lote) < quantidade:
        codigo = gerar_codigo()
        # O INSERT OR IGNORE descarta colisões com códigos que já existem
        # no banco, então o lote final só tem códigos realmente novos.
        if inserir_codigos([codigo]) == 1:
            lote.append(codigo)
    with open(saida_txt, "w", encoding="utf-8") as f:
        f.write("\n".join(lote))
    print(f"Sucesso! {len(lote)} códigos gerados no banco {DB_PATH} e na lista '{saida_txt}'.")
    print(f"Exemplo dos 3 primeiros códigos: {lote[:3]}")
    print(f"Códigos disponíveis no banco: {contar_disponiveis()}.")
    return lote


def main():
    parser = argparse.ArgumentParser(
        description="Gera ou importa códigos de acesso (banco SQLite)."
    )
    parser.add_argument("--quantidade", type=int, default=QUANTIDADE_PADRAO,
                        help="quantos códigos novos gerar (padrão: 1000)")
    parser.add_argument("--saida", default="lista_codigos_venda.txt",
                        help="arquivo da lista de venda (padrão: lista_codigos_venda.txt)")
    parser.add_argument("--import", dest="importar", metavar="ARQUIVO",
                        help="importa códigos de um arquivo de lista existente")
    parser.add_argument("--import-url", dest="importar_url", metavar="URL",
                        help="importa códigos de uma lista publicada numa URL")
    args = parser.parse_args()

    if args.importar:
        importar_codigos(ler_lista(args.importar), args.importar)
    elif args.importar_url:
        importar_codigos(baixar_lista(args.importar_url), args.importar_url)
    else:
        gerar_lote(args.quantidade, args.saida)


if __name__ == "__main__":
    main()
