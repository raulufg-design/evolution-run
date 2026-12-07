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
   - (Opcional) `HOTMART_HOTTOK` com o token do webhook da Hotmart
     (ver "Venda automática" abaixo). Sem ele, o webhook rejeita tudo.
   - (Opcional) `ASAAS_WEBHOOK_TOKEN` com o token do webhook do Asaas
     (ver "Venda automática" abaixo). Sem ele, o webhook rejeita tudo.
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

## Regeneração do PDF (janela de 30 minutos)

Um código EVO já usado continua válido por **30 minutos após o primeiro
uso**: se a geração falhar ou o aluno fechar a página sem baixar, ele
pode gerar o PDF de novo com o mesmo código, sem gastar outro.

- `validar()` aceita o código se `usado=0`, ou se `usado=1` e `usado_em`
  estiver dentro dos últimos 30 minutos. A comparação é feita no SQL de
  cada dialeto (SQLite: `datetime(usado_em, '+30 minutes') >
  datetime('now')`; Postgres: `usado_em > NOW() - INTERVAL '30 minutes'`).
  `usado_em` é gravado em UTC nos dois bancos.
- `queimar()` devolve `True` sem alterar `usado_em` quando o código já
  está dentro da janela — **a janela não se estende a cada regeneração**.
  Fora da janela, um código já usado devolve `False` (401 no endpoint).
- Nada muda no endpoint: `POST /gerar_planilha` valida e queima como
  antes; a segunda geração dentro de 30 min passa naturalmente.

## Venda automática (webhooks Hotmart e Asaas)

A cada compra aprovada, a API reserva sozinha um código EVO ainda não
usado e registra a venda na tabela `vendas` (`id, email, nome, codigo,
produto, transacao, criado_em`, nos dois dialetos). A reserva é atômica
(`codigos_store.reservar_codigo`): dois webhooks concorrentes nunca
levam o mesmo código, e a reentrega do mesmo `transacao` devolve a
reserva original sem gastar outro código.

**O código nunca volta em nenhuma resposta do webhook** — as respostas
são só `{"status": "ok"}` (ou `{"status": "ignored"}` para eventos que
não são compra/pagamento). Se não houver código disponível, o webhook
responde 503 (sem expor o código) para a plataforma tentar de novo.

### Hotmart — `POST /webhook/hotmart?hottok=...`

- Verificação: o parâmetro de query `hottok` é comparado com a
  variável de ambiente `HOTMART_HOTTOK` (comparação em tempo constante).
  Se a variável não estiver definida, o webhook rejeita tudo com 401 —
  nunca aceita sem token.
- Compra aprovada: `event == "PURCHASE_APPROVED"`, ou
  `data.purchase.status == "approved"`, ou `status == "approved"`.
  E-mail e nome vêm de `data.buyer.email` / `data.buyer.name` (ou
  `buyer.email` / `buyer.name`); a transação é
  `data.purchase.transaction`.
- Eventos que não são compra aprovada respondem 200 sem reservar nada.

### Asaas — `POST /webhook/asaas?token=...`

- Verificação: o token vai na query (`?token=...`) ou no header
  `asaas-access-token`, comparado com `ASAAS_WEBHOOK_TOKEN`. Sem a
  variável definida, rejeita tudo com 401.
- Pagamento confirmado: eventos `PAYMENT_RECEIVED` ou
  `PAYMENT_CONFIRMED`. A transação é `payment.id`; o cliente
  (`payment.customer`, um ID) fica registrado no campo `nome`; o
  e-mail pode não vir no payload — fica vazio quando ausente.
- **E-mail no Asaas:** o e-mail do comprador precisa vir via
  `externalReference` na cobrança (se contiver `@`, ele é usado como
  e-mail) ou por consulta à API do Asaas (próximo passo).

### Próximos passos (nos dois webhooks)

1. **Entrega do código por e-mail ao comprador** — hoje o código fica
   só registrado na tabela `vendas`, sem exposição. Falta o envio
   (e-mail transacional ou a própria automação da Hotmart/Asaas).
2. **Configurar o webhook na plataforma** (URL pública + token):
   Hotmart em Ferramentas → Webhook; Asaas em Integrações → Webhooks.
3. No Asaas, resolver o e-mail do comprador via `externalReference`
   ou consulta à API quando ele não vier no payload.

## Unificação do motor de cálculo

A API (`main.py`) e a calculadora (`calculadora-paces/app.py`) têm cada
uma a sua cópia do motor de cálculo. A função
`obter_recomendacao_dias` já foi copiada para `main.py` com **os mesmos
textos** da calculadora, mas o resto do motor ainda diverge:

### O que é idêntico hoje

- `converter_para_minutos`, `formatar_pace`,
  `semanas_polimento_por_distancia` e `encontrar_dia_pre_longo`:
  mesma lógica nos dois apps.
- `obter_recomendacao_dias`: textos idênticos (copiados em 06/12/2026).
- Zonas de pace e fatores por distância (`{3: 1.06, 5: 1.0, 10: 0.93,
  15: 0.90, 21.097: 0.88, 42.195: 0.84}`): iguais.
- Regra do longo específico (bloco em pace de prova de 25% do volume,
  20% para iniciante; desaquecimento de 15%): igual — só o texto
  exibido difere ("Longo Esp." na API, "Longo Específico (Xkm)" na
  calculadora).

### Divergências encontradas

- **`escolher_estimulos_qualidade` — textos e tamanho dos pools:**
  - Polimento e Base têm o mesmo ciclo, mas a redação das descrições
    difere (ex.: API "Ativação: 2km..." / calculadora "Ativação de
    Ritmo: 2km Limiar...").
  - Fase Específica (3/5/10 km): a API tem 3 estímulos primários e 1
    secundário; a calculadora tem 5 primários e 2 secundários (inclui
    "Tiros 1000m (Sustentação)" e "Fartlek Específico", mais "Limiar
    Fracionado 3x1000m") e evita repetir o secundário igual ao primário.
  - Fase Específica (15/21/42 km): a API tem 3 + 1; a calculadora tem
    5 + 2 (inclui "Tiros 400m + Rampa" e "Fartlek de Prova", mais
    "Tiros 200m + Rampa").
- **`distribuir_volumes_proporcionais` — travas e pesos:**
  - Peso do longo: base igual (Avançado 0,35; Intermediário 0,36;
    Iniciante até 0,38), mas a calculadora trava o longo do iniciante
    em 44% do volume e garante ao menos 2 km para os demais dias; a
    API não tem essas travas.
  - Demais dias: a API usa peso fixo 0,90; a calculadora alterna
    0,95/0,82 por posição e reduz o dia forte para 1,15 no Polimento.
  - A calculadora ainda ajusta os volumes no fim (evita dois dias
    leves com o mesmo volume; rebaixa o pré-longo para o menor volume
    leve); a API não faz esses ajustes.
- **Volume total:** a API soma os volumes planejados; a calculadora
  recalcula o total após ajustar os volumes reais dos dias forte e de
  qualidade 2 (aquecimento + parte + desaquecimento), então os totais
  podem divergir entre os dois apps.
- **Gráfico:** a API agora salva um arquivo único por requisição em
  `/tmp` e o apaga depois de embutir no PDF; a calculadora usa
  `BytesIO` em memória (abordagem melhor — a API deve migrar para ela).
- **PDF:** mesmo layout; a API agora usa fpdf2 + fonte DejaVu (acentos
  corretos) e a calculadora ainda usa fpdf clássico + `limpa_texto`.
- **Códigos VIP:** a API lê só a variável `CODIGOS_VIP`; a calculadora
  lê a variável e depois `st.secrets`.

### Plano (próximo passo — NÃO feito agora)

Extrair um pacote compartilhado **`evolution_core`** com as funções
puras e as constantes (`converter_para_minutos`, `formatar_pace`,
`obter_recomendacao_dias`, `semanas_polimento_por_distancia`,
`escolher_estimulos_qualidade`, `encontrar_dia_pre_longo`,
`distribuir_volumes_proporcionais`, `distancias`, fatores de pace) e
usá-lo nos dois apps. Antes de extrair, decidir qual versão de cada
divergência é a canônica — a recomendação é a da calculadora, mais
completa nos pools de estímulos e nas travas de volume. Os dois apps
fazem deploy independente, então a extração não foi feita agora.

## Aviso sobre os códigos antigos

Os códigos da lista anterior (`EVO-...`, gerados até 06/12/2026) estão
**inválidos**: nenhum deles existe no novo banco. Eles continuam visíveis
no histórico do Git (o histórico não foi reescrito), mas não servem mais
para gerar planilhas.

## Arquivos

- `main.py` — API FastAPI e geração do PDF (fpdf2 + fonte DejaVu em
  `fonts/`, com acentos; gráfico em arquivo único por requisição).
- `fonts/` — fontes DejaVu Sans (regular e bold) embutidas no repo
  para o PDF Unicode. Não remover: sem elas o PDF não é gerado.
- `index.html` — formulário do site.
- `codigos_store.py` — banco de códigos (Postgres via `DATABASE_URL` ou SQLite local) e tabela `vendas` dos webhooks.
- `gerar_codigos.py` — geração/importação de códigos.
- `requirements.txt` — dependências (fpdf2 2.8.x, pydantic v2, FastAPI).
