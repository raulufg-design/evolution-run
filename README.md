# Evolution Run — Motor Científico

API (FastAPI) que gera planilhas de treinamento periodizadas em PDF.
O site (Bubble) envia a ficha do aluno e o código de acesso comprado;
a API valida o código, calcula zonas, volumes e polimento e devolve o PDF.

## Como rodar

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

## Códigos de acesso — leia com atenção

Os códigos **não ficam mais no repositório**. O controle é feito num banco
SQLite (`codes.db`), que vive só no servidor e nunca é commitado
(veja o `.gitignore`).

- `codigos_store.py` — valida e "queima" códigos no SQLite. A queima é
  atômica: dois pedidos simultâneos com o mesmo código só conseguem
  usar um; o outro recebe 401.
- `gerar_codigos.py` — gera códigos novos ou importa uma lista existente.

### Gerar códigos novos

```bash
# Gera 1000 códigos, grava no banco e exporta a lista de venda local
python gerar_codigos.py

# Outra quantidade / outro arquivo de lista
python gerar_codigos.py --quantidade 500 --saida lista_codigos_venda.txt
```

A lista `lista_codigos_venda.txt` é gerada **localmente** para cadastrar
na Hotmart/Asaas. Ela não vai para o GitHub.

### Popular o banco com uma lista já existente

```bash
# A partir de um arquivo local
python gerar_codigos.py --import lista_codigos_venda_NOVA.txt

# A partir de uma URL (útil no Render Shell)
python gerar_codigos.py --import-url https://...
```

## Deploy no Render

1. Faça o deploy normalmente a partir deste repositório.
2. Defina a variável de ambiente `CODIGOS_SEED` com o segredo dos
   códigos (nunca commite esse valor). Sem ele, o banco nasce vazio
   e nenhum código valida.
3. (Opcional) Defina a variável de ambiente `CODIGOS_DB_PATH`
   com o caminho do banco. O padrão é `codes.db` na raiz do serviço.
4. Na inicialização, a API popula o banco sozinha com os 1000 códigos
   do seed, se o banco ainda estiver vazio. Não precisa de Shell nem
   de plano pago para isso. Confira em `/health`: o campo
   `codigos_disponiveis` deve mostrar 1000.
5. Se precisar popular o banco manualmente (Render Shell, plano pago):
   - Suba a lista de venda para um local acessível por link
     (ex.: Google Drive com link de download) e rode:
     ```bash
     python gerar_codigos.py --import-url <link-da-lista>
     ```
   - Ou rode `python gerar_codigos.py` no Shell para gerar um lote novo
     (a lista gerada fica no servidor; baixe-a pelo Shell antes de sair).
6. Confira quantos códigos estão disponíveis:
   ```bash
   python -c "from codigos_store import contar_disponiveis; print(contar_disponiveis())"
   ```

> **Atenção — disco efêmero:** no plano gratuito do Render, os arquivos
> do serviço (incluindo o `codes.db`) são perdidos a cada novo deploy ou
> reinício. Isso significa que códigos já usados poderiam voltar a valer.
> Próximo passo recomendado: disco persistente do Render ou Postgres
> para guardar os códigos (não implementado aqui).

## Aviso sobre os códigos antigos

Os códigos da lista anterior (`EVO-...`, gerados até 06/12/2026) estão
**inválidos**: nenhum deles existe no novo banco. Eles continuam visíveis
no histórico do Git (o histórico não foi reescrito), mas não servem mais
para gerar planilhas.

## Arquivos

- `main.py` — API FastAPI e geração do PDF.
- `index.html` — formulário do site.
- `codigos_store.py` — banco SQLite de códigos.
- `gerar_codigos.py` — geração/importação de códigos.
- `requirements.txt` — dependências.
