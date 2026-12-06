import json
import random
import string

def gerar_lote_codigos(quantidade=1000):
    codigos_db = {}
    lista_txt = []

    # Usa letras sem confusão visual (tira O, 0, I, 1)
    caracteres = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    while len(codigos_db) < quantidade:
        parte1 = ''.join(random.choices(caracteres, k=4))
        parte2 = ''.join(random.choices(caracteres, k=4))
        codigo = f"EVO-{parte1}-{parte2}"
        
        if codigo not in codigos_db:
            codigos_db[codigo] = {
                "usado": False,
                "usado_em": None,
                "atleta": None
            }
            lista_txt.append(codigo)

    # Salva o banco de validação do servidor
    with open("codigos.json", "w", encoding="utf-8") as f:
        json.dump(codigos_db, f, indent=2, ensure_ascii=False)

    # Salva a lista limpa para você cadastrar na Hotmart / Asaas
    with open("lista_codigos_venda.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lista_txt))

    print(f"Sucesso! {quantidade} códigos gerados em 'codigos.json' e 'lista_codigos_venda.txt'.")
    print(f"Exemplo dos 3 primeiros códigos: {lista_txt[:3]}")

if __name__ == "__main__":
    gerar_lote_codigos(1000)