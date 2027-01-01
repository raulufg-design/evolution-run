# Evolution Run — Motor Científico

API (FastAPI) que gera planilhas de treinamento periodizadas em PDF.
O site (Bubble) envia a ficha do aluno e o código de acesso comprado;
a API valida o código, calcula zonas, volumes e polimento e devolve o PDF.

## Como rodar

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Em desenvolvimento local, sem `DATABASE_URL`, a API só sobe com
`PERMITIR_SQLITE=1` (ver "Códigos de acesso" abaixo): sem a variável,
a inicialização falha de propósito para não ressuscitar códigos
queimados num banco vazio.

## Códigos de acesso — leia com atenção

Os códigos **não ficam mais no repositório**. O controle é feito num
banco de dados, através de `codigos_store.py`:

- **Produção: Postgres no Supabase** (plano gratuito, sem expiração).
  Ativo quando a variável de ambiente `DATABASE_URL` está definida.
  As conexões do Postgres vêm de um pool (`psycopg_pool`, min 1 /
  max 5) criado uma vez por processo.
- **Desenvolvimento: SQLite local** (`codes.db`, caminho via
  `CODIGOS_DB_PATH`). É o fallback quando `DATABASE_URL` não está
  definida **e** `PERMITIR_SQLITE=1` está definido. Sem `DATABASE_URL`
  e sem `PERMITIR_SQLITE=1`, a API se recusa a subir (M6a): um SQLite
  vazio faria o seed recriar os mesmos 1000 códigos e ressuscitar
  códigos já vendidos e queimados. O arquivo nunca é commitado (veja
  o `.gitignore`).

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
     passo acima). **Obrigatória em produção**: sem ela (e sem
     `PERMITIR_SQLITE=1`), a API nem sobe. Nunca commite esse valor.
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
   - (Recomendado) `PRODUTO_ESPERADO` com o nome exato do produto
     vendido (ex.: o nome cadastrado na Hotmart/Asaas; aceita lista
     separada por vírgula). Sem ela, a validação é fail-closed: só
     passa produto com "planilha" + ("corrida" ou "evolution").
   - (Opcional) `ALERTA_EMAIL_DESTINO` com o e-mail que recebe o
     alerta de venda pendente de entrega (sem o código).
   - (Opcional) `MONITOR_TOKEN` com o segredo próprio do
     monitoramento: é ele que autoriza, pelo header `X-Monitor-Token`,
     a consulta de contagem em `GET /admin/codigos_disponiveis` (ver
     "Monitoramento" abaixo). Enquanto `MONITOR_TOKEN` não existir no
     ambiente, vale a ponte de migração: o header `X-Admin-Token` com
     o `ADMIN_TOKEN` do painel. Token em query (`?token=`) NÃO é
     aceito desde o Bloco 4 (A-SEG1 v3) — só header.
   - (Opcional, Lote F3) `ADMIN_SESSION_SECRET` com o segredo
     próprio da sessão/CSRF do painel: criado ele, cookies de
     sessão e tokens CSRF passam a ser assinados com ele, e o
     `ADMIN_TOKEN` volta a ser só a senha de login (a verificação
     ainda aceita a assinatura legada derivada do `ADMIN_TOKEN`,
     contada na superfície `admin_sessao` do contador de pontes —
     sessões vivem 12 h, então a ponte se aposenta em 24–48 h).
     Sem ele, o comportamento é exatamente o anterior.
   - (Opcional, Lote F3) Chaves de corte das pontes legadas —
     padrão: aceita; o valor `0` corta só aquela origem, sem
     deploy de código: `REDOWNLOAD_ACEITA_LEGADO_GMAIL`,
     `REDOWNLOAD_ACEITA_LEGADO_ADMIN` e
     `EBOOK_ACEITA_LEGADO_ADMIN`. O painel (seção de Links)
     mostra o uso legado separado por origem
     (`legada_admin` × `legada_gmail`); corte só com o contador
     daquela origem zerado no período.
   - (Opcional, Lote F3) Segredos anteriores para rotação — só
     verificam, nunca assinam: `ADMIN_SESSION_SECRET_PREVIOUS`,
     `REDOWNLOAD_SECRET_PREVIOUS` e `EBOOK_LINK_SECRET_PREVIOUS`
     (roteiro em "Rotação de segredos" abaixo).
   - (Opcional) `EMAIL_REMETENTE` com o Gmail da loja que envia o
     código ao comprador (ex.: o e-mail novo da loja). Sem ele (ou sem
     `GMAIL_APP_PASSWORD`), o código é reservado mas o e-mail não é
     enviado — a venda fica como envio pendente (ver "Venda automática").
   - (Opcional) `GMAIL_APP_PASSWORD` com a senha de app de 16
     caracteres do Google para o `EMAIL_REMETENTE` (exige verificação
     em duas etapas ativa na conta; nunca commite esse valor).
   - (Opcional) `EBOOK_URL` com o link de download do e-book
     "Guia do Corredor" (ex.: link do Google Drive). Sem ela, o e-mail
     de entrega sai sem o link do e-book.
   - (Opcional) `CODIGOS_DB_PATH` com o caminho do banco SQLite,
     usado só quando não há `DATABASE_URL`. O padrão é `codes.db`
     na raiz do serviço.
3. Na inicialização, a API popula o banco sozinha com os 1000 códigos
   do seed, se o banco ainda estiver vazio. Não precisa de Shell nem
   de plano pago para isso. Confira a contagem no endpoint protegido
   `GET /admin/codigos_disponiveis` com o header `X-Monitor-Token`
   (ver "Monitoramento"): deve mostrar 1000.
4. Se precisar popular o banco manualmente (Render Shell, plano pago):
   - Suba a lista de venda para um local acessível por link
     (ex.: Google Drive com link de download **restrito e com
     expiração** — nunca um link público permanente) e rode:
     ```bash
     python gerar_codigos.py --import-url <link-da-lista>
     ```
   - Ou rode `python gerar_codigos.py` no Shell para gerar um lote novo
     (a lista gerada fica no servidor; baixe-a pelo Shell antes de sair).
5. Confira quantos códigos estão disponíveis:
   ```bash
   python -c "from codigos_store import contar_disponiveis; print(contar_disponiveis())"
   ```

## Monitoramento

- `GET /health` devolve `{"status": "ok", "db": true}` (banco
  respondendo, sem contagem nem dado) para monitor externo/Render.
- `GET /admin/codigos_disponiveis` com o header `X-Monitor-Token`
  (segredo `MONITOR_TOKEN`, Bloco 4/A-SEG1 v3) devolve
  `{"status": "ok", "codigos_disponiveis": N}`. Token em query
  (`?token=`) não é aceito — só header. Enquanto `MONITOR_TOKEN` não
  existir no ambiente, a ponte de migração aceita o header
  `X-Admin-Token` com o `ADMIN_TOKEN`; criado o `MONITOR_TOKEN`, a
  ponte cai. Sem nenhum token configurado, rejeita tudo com 401.

> **Atenção — disco efêmero:** no plano gratuito do Render, os arquivos
> do serviço (incluindo um eventual `codes.db` do SQLite) são perdidos
> a cada novo deploy ou reinício. Com o Postgres do Supabase isso não
> acontece: os códigos (inclusive os já usados) sobrevivem a deploys e
> reinícios. O aviso só vale se a API estiver rodando sem `DATABASE_URL`,
> no SQLite.

## Rotação de segredos (Lote F3)

Roteiro para rotacionar um segredo próprio sem quebrar link nem
sessão já emitidos (só nomes de variáveis — nunca valores no
código, no README ou em log):

1. Mova o valor atual do segredo para a variável irmã
   `<NOME>_PREVIOUS` (ex.: `REDOWNLOAD_SECRET` →
   `REDOWNLOAD_SECRET_PREVIOUS`) e gere um valor novo em
   `<NOME>`. Assinatura nova nasce só do valor novo; a
   verificação aceita os dois durante a janela.
2. Aguarde a janela máxima da superfície: sessão do painel
   12 h; e-book e re-download 30 dias; tokens de pós-venda
   90 dias (estes usam a família do `REDOWNLOAD_SECRET`).
3. Remova a variável `<NOME>_PREVIOUS`.

Aposentadoria das pontes legadas (D-B4-1 + F3), nesta ordem:

1. Sessão: 24–48 h após criar `ADMIN_SESSION_SECRET`, toda
   sessão legada já expirou (12 h).
2. Gmail primeiro: com o contador `legada_gmail` zerado por
   7 dias no painel, vire `REDOWNLOAD_ACEITA_LEGADO_GMAIL=0`.
3. `ADMIN_TOKEN` nas pontes: com `legada_admin` (re-download) e
   a legada do e-book zeradas por 30 dias, vire
   `REDOWNLOAD_ACEITA_LEGADO_ADMIN=0` e
   `EBOOK_ACEITA_LEGADO_ADMIN=0`.
4. Remoção definitiva do código das pontes: lote de limpeza até
   21/03/2027, antecipável quando os três cortes estiverem
   virados e o contador seguir zerado.

> **Nunca** rotacione `ADMIN_TOKEN` nem a senha de app do Gmail
> antes do fim das pontes legadas: rotacionar quebra na hora
> todos os links legados ainda vivos. A rotação deles é o
> último passo, depois da remoção das pontes.

## Regeneração do PDF (janela de 30 minutos)

Um código EVO já usado continua válido por **30 minutos após o primeiro
uso, só para o mesmo atleta**: se a geração falhar ou o aluno fechar a
página sem baixar, ele pode gerar o PDF de novo com o mesmo código, sem
gastar outro — desde que o nome do atleta seja o mesmo da primeira
geração (comparação sem caixa e sem espaços nas pontas). Outro nome
dentro da janela recebe 401.

- `validar()` aceita o código se `usado=0`, ou se `usado=1` e `usado_em`
  estiver dentro dos últimos 30 minutos. A comparação é feita no SQL de
  cada dialeto (SQLite: `datetime(usado_em, '+30 minutes') >
  datetime('now')`; Postgres: `usado_em > NOW() - INTERVAL '30 minutes'`).
  `usado_em` é gravado em UTC nos dois bancos.
- `queimar()` devolve `True` sem alterar `usado_em` quando o código já
  está dentro da janela **e o atleta é o mesmo** — **a janela não se
  estende a cada regeneração**.
  Fora da janela, ou com outro atleta, um código já usado devolve `False` (401 no endpoint).
- Nada muda no endpoint: `POST /gerar_planilha` valida e queima como
  antes; a segunda geração dentro de 30 min passa naturalmente. O site
  mostra a janela de 30 minutos na tela e nas instruções pós-geração.

## Entrega do ciclo único (calendário e relógio)

Quem comprou e **já gerou a planilha** baixa, na mesma página do
gerador, com o mesmo código e nome — sem queimar código novo e sem a
janela de 30 minutos (`codigos_store.validar_exportacao`: só libera
se o código já gerou para aquele atleta; código ainda não gerado e a
amostra grátis não liberam nada), o **mesmo ciclo comprado** em
outros formatos. Só entrega do ciclo específico, sem readaptação
(decisão do Raul, 12/12/2026):

- `POST /exportar/calendario.ics` — calendário do ciclo (RFC 5545,
  lembrete 12 h antes, horário flutuante).
- `POST /exportar/garmin.zip` — um `.FIT` de treino por sessão +
  LEIA-ME. Uso: copiar via USB para `GARMIN/NewFiles`. O Garmin
  Connect **não** importa treino planejado por arquivo; compatibilidade
  varia por modelo/firmware (não testado em relógio físico).
- `POST /exportar/coros.txt` — folha guiada de montagem (a COROS não
  importa arquivo de treino planejado): ordem, duração e pace de cada
  passo para montar no app/Training Hub e sincronizar.

A semente de variação do plano é reproduzível (hash de código+ficha),
então PDF e downloads descrevem exatamente o mesmo ciclo. Rate limit
de 10/min por IP nos endpoints `/exportar/*`; o código vai no corpo
do POST, nunca na URL.

## Venda automática (webhooks Hotmart e Asaas)

A cada compra aprovada, a API reserva sozinha um código EVO ainda não
usado e registra a venda na tabela `vendas` (`id, email, nome, codigo,
produto, transacao, criado_em, email_enviado, email_enviado_em`, nos
dois dialetos). A reserva é atômica
(`codigos_store.reservar_codigo`): dois webhooks concorrentes nunca
levam o mesmo código, e a reentrega do mesmo `transacao` devolve a
reserva original sem gastar outro código.

**Entrega do código por e-mail:** após reservar o código, o webhook
envia o código ao comprador por Gmail SMTP (TLS 587, `main.py:
enviar_codigo_por_email`). O e-mail traz o código em destaque, o link
do gerador (`https://raulromao.com.br/gerar`), as instruções
(código de uso único, janela de 30 min para corrigir erro de
digitação, garantia de 15 dias, suporte no WhatsApp) e, quando
`EBOOK_URL` está definida, o link do e-book "Guia do Corredor". Se o
envio falhar (ou não houver configuração/e-mail do comprador), a venda
fica marcada como envio pendente (`email_enviado = 0`) e o webhook
continua devolvendo 200 — o código já está reservado e nada se perde.
A reentrega do mesmo `transacao` não reenvia o e-mail: vendas já
marcadas como enviadas não entram de novo na fila. A fila de envios
pendentes é `codigos_store.listar_envios_pendentes()` (só vendas com
e-mail do comprador); vendas sem e-mail precisam ser entregues por
outro canal (ex.: WhatsApp), porque não há para onde enviar.

**O código nunca volta em nenhuma resposta do webhook** — as respostas
são só `{"status": "ok"}` (ou `{"status": "ignored"}` para eventos que
não são compra/pagamento). Se não houver código disponível, o webhook
responde 503 (sem expor o código) para a plataforma tentar de novo.

### Hotmart — `POST /webhook/hotmart?hottok=...`

- Verificação: o parâmetro de query `hottok` é comparado com a
  variável de ambiente `HOTMART_HOTTOK` (comparação em tempo constante).
  Se a variável não estiver definida, o webhook rejeita tudo com 401 —
  nunca aceita sem token.
- Compra aprovada: `event == "PURCHASE_APPROVED"`. Quando o `event`
  está ausente, vale `data.purchase.status == "approved"` (ou
  `status == "approved"`); com `event` presente e diferente (ex.:
  reembolso), não reserva nada, mesmo com status approved.
  E-mail e nome vêm de `data.buyer.email` / `data.buyer.name` (ou
  `buyer.email` / `buyer.name`); a transação é
  `data.purchase.transaction`.
- Sem ID de transação, a compra é ignorada (`{"status": "ignored"}`):
  sem ele não há como detectar reentrega, e cada reentrega drenaria
  um código novo.
- Com `PRODUTO_ESPERADO` definido, só reservas com o produto esperado
  (`data.product.name`) valem; outro produto é ignorado.
- Eventos que não são compra aprovada respondem 200 sem reservar nada.

### Asaas — `POST /webhook/asaas?token=...`

- Verificação: o token vai na query (`?token=...`) ou no header
  `asaas-access-token`, comparado com `ASAAS_WEBHOOK_TOKEN`. Sem a
  variável definida, rejeita tudo com 401.
- Pagamento confirmado: eventos `PAYMENT_RECEIVED` ou
  `PAYMENT_CONFIRMED`. A transação é `payment.id`; o cliente
  (`payment.customer`, um ID) fica registrado no campo `nome`; o
  e-mail pode não vir no payload — fica vazio quando ausente.
- Sem ID de pagamento, o evento é ignorado (`{"status": "ignored"}`).
- Com `PRODUTO_ESPERADO` definido, só reservas com a descrição
  esperada (`payment.description`) valem; outro produto é ignorado.
  Se o Asaas não trouxer uma descrição confiável, validar pela
  `externalReference` ou pelo valor via consulta à API é uma pendência.
- **E-mail no Asaas:** o e-mail do comprador precisa vir via
  `externalReference` na cobrança (se contiver `@`, ele é usado como
  e-mail) ou por consulta à API do Asaas (próximo passo).

### Próximos passos (nos dois webhooks)

1. **Configurar o webhook na plataforma** (URL pública + token):
   Hotmart em Ferramentas → Webhook; Asaas em Integrações → Webhooks.
2. No Asaas, resolver o e-mail do comprador via `externalReference`
   ou consulta à API quando ele não vier no payload.

## Segurança (auditoria 07/12/2026)

Correções aplicadas da auditoria de segurança de 07/12/2026:

- **Rate limiting por IP (A1):** 10 req/min em `POST /gerar_planilha`,
  30 req/min em `GET /health`, 20 req/min em `/webhook/*` (janela
  deslizante em memória; acima disso, 429 com `Retry-After`). O IP vem
  do `X-Forwarded-For` (Render) ou do peer direto.
- **Pool de conexões (A1):** o Postgres usa `psycopg_pool` (min 1 /
  max 5) em vez de uma conexão nova por operação; sem o pacote, cai
  para o comportamento anterior.
- **Regeneração vinculada ao atleta (M1):** ver "Regeneração do PDF".
- **Webhooks (M2/M3/M4):** transação vazia é ignorada sem reservar;
  produto validado contra `PRODUTO_ESPERADO`; Hotmart exige
  `event == "PURCHASE_APPROVED"` (status approved só vale sem event).
- **Falha sem DATABASE_URL (M6a):** a API não sobe sem `DATABASE_URL`,
  salvo com `PERMITIR_SQLITE=1` explícito.
- **Nome do arquivo (B1):** o `Content-Disposition` usa nome
  sanitizado (só `[A-Za-z0-9_-]`, máx. 60 caracteres) entre aspas; o
  modelo limita `nome` a 80 e `codigo_acesso` a 32 caracteres.
- **/health (B2):** status + `db`; a contagem foi para
  `GET /admin/codigos_disponiveis`, protegido pelo header
  `X-Monitor-Token` (`MONITOR_TOKEN`; ponte `X-Admin-Token` só
  enquanto ele não existir — ver "Monitoramento").
- **Docs desligadas (B3):** `/docs`, `/redoc` e `/openapi.json`
  devolvem 404.
- **Cabeçalhos de segurança (B4):** HSTS, `nosniff`, `X-Frame-Options:
  DENY`, `Referrer-Policy` e CSP básica em todas as respostas. A CSP
  permite o Tailwind via CDN e o script inline do formulário
  (`unsafe-inline`); se o Bubble passar a embutir esta página num
  iframe, o `X-Frame-Options: DENY` precisará ser revisto. Não há
  CORS: o formulário chama a API same-origin.
- **CLI sem códigos de exemplo (B5):** `gerar_codigos.py` não imprime
  mais códigos; a lista de venda deve transitar por link restrito e
  com expiração.
- **Higiene (B7):** `requests` removido do `requirements.txt`
  (não era importado); `grafico_temp.png` removido do repo.

### Pendência de decisão — derivação dos códigos (M6b)

Os códigos do seed ainda são derivados com `random.Random(seed)`
(Mersenne Twister, não CSPRNG). A auditoria recomendou trocar por
HMAC-SHA256(seed, contador), mas isso **invalidaria a lista de 999
códigos de venda já entregue** (a lista é exatamente a derivação
atual do seed), então a troca **não foi feita**. Decisão pendente
do Raul: trocar a derivação (e gerar/entregar uma lista nova) ou
manter a atual. Enquanto isso, o seed continua sendo um segredo do
servidor e nunca vai para o GitHub.

## Constantes do motor (decisões de treino — validar com o treinador)

Os valores abaixo são conservadores e vivem no topo de `main.py`
(espelhados em `calculadora-paces/app.py`). Foram escolhidos na
correção das falhas da auditoria de 07/12/2026 (F1–F14):

| Constante | Valor | Falha |
|---|---|---|
| Pace plausível por distância | 2:30 a 12:00 min/km (alvo e atual) | F5 |
| Prazo mínimo até a prova | 3/5/10 km: 4 sem.; 15/21 km: 8 sem.; 42 km: 12 sem. | F9 |
| Teto de volume semanal | Iniciante 80, Intermediário 120, Avançado 160 km/sem | F4 |
| Teto do longão (um dia) | 3 km: 12, 5 km: 16, 10 km: 20, 15 km: 24, 21 km: 28, 42 km: 32 km | F4 |
| Semanas exibidas no máximo | 24 (as primeiras; com aviso no PDF para gerar outra quando faltarem 24 sem.) | F1 |
| Polimento | nunca excede o volume base (piso 3 km, sem piso fixo de 10 km) | F3 |
| Volume de entrada | 5–200 km/sem (unificado com a calculadora) | — |
| Volume mínimo por nº de dias | volume >= nº de dias de treino (1 km/dia) | F2 |

Outras regras do motor: a soma dos dias de treino é **exatamente** o
volume semanal (método do maior resto); o dia de qualidade soma
exatamente o volume exibido (aq + parte + desaq); o 2º dia de
qualidade nunca cai no dia pré-longo; o tempo alvo precisa ser mais
rápido que o atual; o parser de tempo é estrito (MM:SS ou HH:MM:SS,
segundos 00–59, sem negativos nem decimais ambíguos).

## Unificação do motor de cálculo

A API (`main.py`) e a calculadora (`calculadora-paces/app.py`) têm cada
uma a sua cópia do motor de cálculo. Em 07/12/2026 as cópias foram
alinhadas (correção das falhas F1–F14 da auditoria), com a calculadora
como versão canônica onde havia divergência:

### O que é idêntico hoje

- `converter_para_minutos`, `formatar_pace`,
  `semanas_polimento_por_distancia`, `encontrar_dia_pre_longo`,
  `escolher_estimulos_qualidade`, `distribuir_volumes_proporcionais`,
  `planejar_semanas`, `montar_estrutura_qualidade`,
  `escolher_dia_qualidade_2`: mesma lógica nos dois apps.
- `obter_recomendacao_dias`: textos idênticos.
- Zonas de pace e fatores por distância (`{3: 1.06, 5: 1.0, 10: 0.93,
  15: 0.90, 21.097: 0.88, 42.195: 0.84}`): iguais.
- Regra do longo específico (bloco em pace de prova de 25% do volume,
  20% para iniciante; desaquecimento de 15%): igual — só o texto
  exibido difere ("Longo Esp." na API, "Longo Específico (Xkm)" na
  calculadora).
- Limites de entrada: volume 5–200 km/sem nos dois apps.
- Gráfico em `BytesIO` (memória) nos dois apps; PDF em fpdf2 + fonte
  DejaVu nos dois (a calculadora também já usa fpdf2 + DejaVu).
- Volume total exibido: soma do efetivamente prescrito nos dois apps
  (depois da correção F7, é igual ao volume semanal planejado).

### O que foi alinhado para a calculadora (canônica)

- **`escolher_estimulos_qualidade`:** pools de 5 primários + 2
  secundários na Fase Específica, com anti-duplicata, e os textos da
  calculadora no Polimento e na Base.
- **`distribuir_volumes_proporcionais`:** peso do longo 0,36 para
  Iniciante (antes 0,38 na API); demais dias com pesos 0,95/0,82
  alternados, dia forte 1,35 (1,15 no Polimento); ajustes finais
  (evita dois leves iguais; rebaixa o pré-longo).
- **Gráfico:** a API migrou do arquivo único em `/tmp` para `BytesIO`.

### O que continua diferente (intencional)

- **Códigos VIP:** a API lê só a variável `CODIGOS_VIP`; a calculadora
  lê a variável e depois `st.secrets`.
- **Projeção de tempos (Riegel):** só existe na seção gratuita da
  calculadora.

### Plano (próximo passo — NÃO feito agora)

Extrair um pacote compartilhado **`evolution_core`** com as funções
puras e as constantes (`converter_para_minutos`, `formatar_pace`,
`obter_recomendacao_dias`, `semanas_polimento_por_distancia`,
`escolher_estimulos_qualidade`, `encontrar_dia_pre_longo`,
`distribuir_volumes_proporcionais`, `planejar_semanas`, `distancias`,
fatores de pace) e usá-lo nos dois apps. **Por que depois e não agora:**
a auditoria de 07/12/2026 recomendou corrigir primeiro as falhas
altas (F1–F5) nas duas cópias — feito nesta versão — e só então
extrair o core, para não congelar os bugs num pacote compartilhado
(um bug no core quebraria os dois deploys ao mesmo tempo). Os dois apps
fazem deploy independente, então a extração não foi feita agora.

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

254 testes (dez/2026): códigos, VIP, validação, seed, recomendação,
motor (força bruta do invariante soma = volume, tetos, polimento,
prazos, paces), geração real do PDF e segurança (rate limiting, pool,
regeneração vinculada ao atleta, webhooks, filename, /health,
docs, cabeçalhos, M6a). Os testes nunca tocam no
Postgres de produção nem em códigos reais (ver `tests/conftest.py`).

## Aviso sobre os códigos antigos

Os códigos da lista anterior (`EVO-...`, gerados até 06/12/2026) estão
**inválidos**: nenhum deles existe no novo banco. Eles continuam visíveis
no histórico do Git (o histórico não foi reescrito), mas não servem mais
para gerar planilhas.

## Arquivos

- `main.py` — API FastAPI e geração do PDF (fpdf2 + fonte DejaVu em
  `fonts/`, com acentos; gráfico em `BytesIO`, sem arquivo em disco).
- `fonts/` — fontes DejaVu Sans (regular e bold) embutidas no repo
  para o PDF Unicode. Não remover: sem elas o PDF não é gerado.
- `index.html` — formulário do site.
- `codigos_store.py` — banco de códigos (Postgres via `DATABASE_URL` ou SQLite local) e tabela `vendas` dos webhooks.
- `gerar_codigos.py` — geração/importação de códigos.
- `requirements.txt` — dependências (fpdf2 2.8.x, pydantic v2, FastAPI).
- `requirements-dev.txt` — só para testes (pytest, httpx).
- `tests/` — suíte pytest (ver seção Testes).


## Auditoria 13/12/2026 — correções de bastidor

- **C1 Exportação vinculada ao plano:** a geração grava o hash da
  ficha no código; calendário/Garmin/COROS só exportam a MESMA ficha
  (horário do calendário e variação de nome não travam). Ficha
  divergente é ciclo novo e pede novo código. A regeneração de
  30 min também exige a mesma ficha.
- **C2 Venda pendente nunca em silêncio:** falha de SMTP gera log
  `ALERTA VENDA_PENDENTE`, pendência destacada no topo do painel com
  botão "Reenviar agora", alerta opcional por e-mail
  (`ALERTA_EMAIL_DESTINO`) e reenvio automático em thread própria com
  backoff (1min, 5min, 15min, 1h, 6h, 24h) e claim atômico no banco
  (um só envio por vez, inclusive após restart).
- **A1** Webhook: banco em threadpool, e-mail em background — SMTP
  lento não congela a API. Idem reenvio de PDF no painel.
- **A2** `UNIQUE` parcial em `vendas(transacao)` + reserva com
  conflito tratado: reentrega simultânea devolve o mesmo código.
- **A3** Reembolso/chargeback/cancelamento (Hotmart e Asaas) revoga
  código, regeneração e exportações da transação.
- **A4** Ciclo >24 semanas: PDF/exportações dizem com datas que
  cobrem as 24 primeiras semanas sem polimento/prova; o calendário
  marca o dia de gerar o ciclo final.
- **A5** Nome da compra diferente do formulário não trava a primeira
  geração; nome compatível ignora acentos e nome do meio.
- **A6** CI no GitHub Actions (pytest + lint + Postgres de teste) em
  push/PR; `render.yaml` versionado (segredos `sync: false`) e
  Python pinado em 3.12 (`.python-version`).
- **A9** Painel: lockout progressivo (5 falhas = 15 min, dobrando)
  e log de acessos visível no painel.
- **A15 Retenção (LGPD):** leads e eventos expiram em 12 meses; a
  ficha do plano (dor/lesão/idade) é anonimizada em 24 meses;
  rascunho do navegador expira em 7 dias e tem botão de apagar.
  Vendas/códigos não são apagados pela retenção.
- Médias/baixas: HEAD funciona, 422/404 amigáveis sem ecoar entrada,
  `/health` com `db`, rate limit usa o último IP do
  `X-Forwarded-For` (o que o proxy viu), produto fail-closed,
  versão do motor impressa no PDF, amostra determinística sem
  vazar volume bloqueado, contraste/aria-pressed/teclado pontuais.

## Porteira B-4 (armada em 01/01/2027)

O segredo `RENDER_DEPLOY_HOOK_URL` está gravado no GitHub e o Auto-Deploy
do serviço `evolution-run` está DESLIGADO no Render (provado por releitura
da API: `autoDeploy: "no"`). Push na `main` publica SOMENTE pelo job
`deploy` do CI, depois da suíte inteira verde — suíte vermelha não
publica. O commit que introduziu esta nota é a prova viva da virada:
nenhum deploy pode nascer dele sem passar pelo hook.
