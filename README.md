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

Os códigos **não ficam mais no repositório**. O controle é feito num
banco de dados, através de `codigos_store.py`:

- **Produção: Postgres no Supabase** (plano gratuito, sem expiração).
  Ativo quando a variável de ambiente `DATABASE_URL` está definida.
- **Desenvolvimento: SQLite local** (`codes.db`, caminho via
  `CODIGOS_DB_PATH`). É o fallback quando `DATABASE_URL` não está
  definida. O arquivo nunca é commitado (veja o `.gitignore`).

- `codigos_store.py` — valida e "queima" códigos no banco. A queima é
  atômica: dois pedidos simultâneos com o mesmo código só conseguem
  usar um; o outro recebe 401.
- `gerar_codigos.py` — gera códigos novos ou importa uma lista existente.
  Funciona contra os dois bancos (Postgres com `DATABASE_URL`, SQLite
  sem ela).

### Por que o Supabase e não o Postgres gratuito do Render?

O Postgres gratuito do Render expira em 90 dias e **apaga os dados**
quando expira. O plano gratuito do Supabase não tem esse prazo: o
banco fica ativo enquanto o projeto existir. Por isso o Postgres de
produção fica no Supabase, e o Render continua só com a API.

### Criar o banco no Supabase

1. Crie uma conta em https://supabase.com e um projeto novo
   (plano Free).
2. No projeto, vá em **Project Settings → Database → Connection string**
   e copie a **URI** do Postgres. Se houver a opção de pooler
   (Connection Pooler, modo Session, porta 6543), use ela.
3. Guarde essa URI: ela é a `DATABASE_URL` do passo de deploy abaixo.
   Ela contém a senha do banco — nunca commite esse valor.
4. O seed e a lista de venda continuam os mesmos já entregues
   (o mesmo `CODIGOS_SEED` e a mesma lista de 1000 códigos).
   Não é preciso gerar códigos novos.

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
2. Defina as variáveis de ambiente no serviço:
   - `DATABASE_URL` com a URI do Postgres do Supabase (copiada no
     passo acima). Sem ela, a API cai para o SQLite em arquivo.
   - `CODIGOS_SEED` com o segredo dos códigos (o mesmo já entregue;
     nunca commite esse valor). Sem ele, o banco nasce vazio e nenhum
     código valida.
   - (Opcional) `CODIGOS_VIP` com os códigos VIP reutilizáveis,
     separados por vírgula (os mesmos da calculadora-paces).
     Diferente dos códigos de venda (EVO-...), os VIP **não queimam**:
     o mesmo código vale para quantas planilhas forem geradas.
   - (Opcional) `CODIGOS_DB_PATH` com o caminho do banco SQLite,
     usado só quando não há `DATABASE_URL`. O padrão é `codes.db`
     na raiz do serviço.
3. Na inicialização, a API popula o banco sozinha com os 1000 códigos
   do seed, se o banco ainda estiver vazio. Não precisa de Shell nem
   de plano pago para isso. Confira em `/health`: o campo
   `codigos_disponiveis` deve mostrar 1000.
4. Se precisar popular o banco manualmente (Render Shell, plano pago):
   - Suba a lista de venda para um local acessível por link
     (ex.: Google Drive com link de download) e rode:
     ```bash
     python gerar_codigos.py --import-url <link-da-lista>
     ```
   - Ou rode `python gerar_codigos.py` no Shell para gerar um lote novo
     (a lista gerada fica no servidor; baixe-a pelo Shell antes de sair).
5. Confira quantos códigos estão disponíveis:
   ```bash
   python -c "from codigos_store import contar_disponiveis; print(contar_disponiveis())"
   ```

> **Atenção — disco efêmero:** no plano gratuito do Render, os arquivos
> do serviço (incluindo um eventual `codes.db` do SQLite) são perdidos
> a cada novo deploy ou reinício. Com o Postgres do Supabase isso não
> acontece: os códigos (inclusive os já usados) sobrevivem a deploys e
> reinícios. O aviso só vale se a API estiver rodando sem `DATABASE_URL`,
> no SQLite.

## Aviso sobre os códigos antigos

Os códigos da lista anterior (`EVO-...`, gerados até 06/12/2026) estão
**inválidos**: nenhum deles existe no novo banco. Eles continuam visíveis
no histórico do Git (o histórico não foi reescrito), mas não servem mais
para gerar planilhas.

## Arquivos

- `main.py` — API FastAPI e geração do PDF.
- `index.html` — formulário do site.
- `codigos_store.py` — banco de códigos (Postgres via `DATABASE_URL` ou SQLite local).
- `gerar_codigos.py` — geração/importação de códigos.
- `requirements.txt` — dependências.
