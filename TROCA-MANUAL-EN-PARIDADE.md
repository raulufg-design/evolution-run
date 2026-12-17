# Troca do manual EN servido — PREPARADA, NÃO ATIVA (2026-12-17)

## Estado
- O pós-venda EN hoje serve o manual enxuto gerado por `gerar_manual_en.py`
  a partir de `runners-guide-en.md` (2.048 palavras, 7 páginas, estrutura própria).
- O guia paridade (tradução integral do Guia do Corredor PT: 7.314 palavras,
  34 páginas, mesmos 33 blocos/capítulos) está pronto e aprovado em prévia:
  - Fonte: `runners-guide-en-parity.md` (neste repositório)
  - Build: `build_ebook_en.py` + `ciclo_barras_en.png` (mesmo pipeline
    WeasyPrint/CSS/mídias do e-book PT)
  - PDF pronto: `runners-guide-en-parity.pdf` (neste repositório)
- **Nada mudou no que é servido.** A ativação exige a palavra do Raul após
  ele ver a prévia em `~/workspace/your_files/ebook-en-paridade-total-2026-12-17/`.

## Como ativar (quando o Raul aprovar)
1. Aplicar `troca-manual-en.patch` (na pasta da prévia) em `main.py`:
   - `_link_ebook_assinado("en")` passa a validar a existência de
     `runners-guide-en-parity.pdf` (em vez de só o fonte enxuto).
   - `_manual_en_pdf()` passa a devolver os bytes do PDF paridade quando
     ele existir; sem ele, mantém o caminho atual (fallback seguro).
2. Rodar a suíte de testes do repositório.
3. Deploy normal (push) e testar ao vivo: gerar token válido, abrir
   `/bonus/ebook?t=...&lang=en` e conferir 34 páginas/nome do arquivo
   `The_Runners_Guide_RaulRomao.pdf`.
4. Enviar um e-mail de código de teste EN e confirmar que o link do bônus
   baixa o guia paridade.

## Rollback
- Apagar/renomear `runners-guide-en-parity.pdf` do repo e fazer deploy:
  `_manual_en_pdf()` volta ao manual enxuto automaticamente pelo fallback.
  O patch pode ficar — ele é condicional à existência do arquivo.

## Arquivos desta preparação
- `runners-guide-en-parity.md` — fonte EN integral
- `runners-guide-en-parity.pdf` — PDF pronto para servir
- `runners-guide-en-parity.pdf.b64` — o mesmo PDF em base64: é esta
  a forma que viaja pelo conector GitHub (padrão do repo); o
  servidor decodifica quando o .pdf cru não está presente
- `build_ebook_en.py` — regenera o HTML do guia (depois WeasyPrint gera o PDF)
- `ciclo_barras_en.png` — gráfico do ciclo em milhas usado no capítulo 1
- `ciclo_barras_en.png.b64` — idem, forma de transporte do binário
- `TROCA-MANUAL-EN-PARIDADE.md` — este documento

## Ativação (17/12/2026, autorizada por Raul)
Patch aplicado em `main.py` (`_link_ebook_assinado` aceita o PDF
paridade ou seu `.b64`; `_manual_en_pdf()` serve o PDF paridade —
cru ou decodificado do `.b64` — quando ele existe). Rollback:
apagar `runners-guide-en-parity.pdf` **e** `runners-guide-en-parity.pdf.b64`
do repo e fazer deploy; o servidor volta ao manual enxuto.
