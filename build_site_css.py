"""F1 (Fase 3, 2026-12-19): compila o CSS da vitrine PT, sem runtime de CDN.

Uso (sempre que venda.html, gerar.html ou vertente.html mudarem):

    python3 build_site_css.py

O que faz:
  1. roda o Tailwind CLI (npx tailwindcss) sobre site.src.css -> site.css
     minificado, com content = venda.html + gerar.html + vertente.html
     (tailwind.config.js);
  2. calcula o sha256 curto do site.css gerado;
  3. regrava o ?v=<hash> nos <link href="/site.css?v=..."> das tres paginas
     (cache-busting: CSS novo nunca serve com nome velho).

Pre-requisito (uma vez por maquina): npm install  (le package.json).
A trava permanente e tests/test_f1_css_compilado.py: classe usada sem
regra no site.css, hash divergente ou volta do CDN/fonts externos = falha.
"""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PAGINAS = ["venda.html", "gerar.html", "vertente.html"]
PADRAO_LINK = re.compile(r'href="/site\.css\?v=[0-9a-f]*"')


def main() -> int:
    cmd = [
        "npx", "tailwindcss",
        "-i", "site.src.css",
        "-o", "site.css",
        "--minify",
    ]
    print("+", " ".join(cmd))
    r = subprocess.run(cmd, cwd=RAIZ)
    if r.returncode != 0:
        print("Tailwind CLI falhou; site.css nao foi atualizado.", file=sys.stderr)
        return r.returncode

    css = (RAIZ / "site.css").read_bytes()
    hash_curto = hashlib.sha256(css).hexdigest()[:12]
    for nome in PAGINAS:
        p = RAIZ / nome
        html = p.read_text(encoding="utf-8")
        novo, n = PADRAO_LINK.subn(f'href="/site.css?v={hash_curto}"', html)
        if n != 1:
            print(f"ERRO: {nome} deveria ter exatamente 1 link /site.css?v= "
                  f"(achei {n}). A pagina esta no formato esperado do F1?",
                  file=sys.stderr)
            return 1
        if novo != html:
            p.write_text(novo, encoding="utf-8")
        print(f"{nome}: ?v={hash_curto}")
    print(f"site.css: {len(css)} bytes, sha256[:12]={hash_curto}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
