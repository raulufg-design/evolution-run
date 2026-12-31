"""Checagem periódica do e-book PT (F7, Auditoria Técnica 31/12/2026).

Uso:  EBOOK_URL=<link do ambiente> python verificar_ebook_pt.py

Baixa o conteúdo atrás da EBOOK_URL e compara com o canônico
versionado no repo (guia-do-corredor-pt.pdf): sha256 + nº de páginas.
Saída 0 = servido idêntico ao canônico; saída 1 = divergência ou
falha, com a linha de ALERTA pronta para o monitor/cron capturar.
A URL nunca é impressa (ela não vai em log — regra da rota
/bonus/ebook). Agendamento sugerido: junto da vigilância diária já
existente do projeto; quem agenda é o deploy, este script não muda
nada em produção nem na entrega ao comprador.
"""
import os
import sys

from entrega_email import verificar_conteudo_ebook_pt


def main():
    ok, motivo, d = verificar_conteudo_ebook_pt()
    if ok:
        print(f"EBOOK_PT OK: servido = canonico "
              f"(sha256 {d['servido_sha256'][:12]}…, "
              f"{d['servido_paginas']} paginas)")
        return 0
    print(f"ALERTA EBOOK_PT: {motivo} | esperado sha256 "
          f"{d['esperado_sha256'][:12]}…/{d['esperado_paginas']} pags, "
          f"servido sha256 "
          f"{(d['servido_sha256'] or '—')[:12]}…/"
          f"{d['servido_paginas']} pags")
    return 1


if __name__ == "__main__":
    sys.exit(main())
