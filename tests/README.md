# Suíte de testes — como rodar

Comando único (o mesmo nesta VM e no CI):

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/ -q
```

## O padrão é Postgres (inversão de 30/12/2026)

A suíte roda contra **Postgres real** por padrão — o dialeto de
produção. A classe SQLite×Postgres quebrou em produção mais de
uma vez antes de qualquer teste local enxergar (os dois defeitos
do dia da triagem C1 são o exemplo nomeado), porque o loop onde
os lotes nascem rodava no dialeto errado.

Como o banco aparece, por ambiente:

- **Local, sem `TEST_DATABASE_URL`:** o `tests/conftest.py` sobe
  um servidor Postgres **descartável** via `pgserver` (fixado no
  `requirements-dev.txt`) num diretório temporário do sistema e
  aponta `TEST_DATABASE_URL` pra ele. Nada é instalado no sistema
  e nada persiste entre execuções (o diretório de dados é
  removido na saída). Se o pgserver não estiver instalado ou
  falhar ao subir, o conftest imprime um AVISO e a suíte degrada
  pro SQLite convidado — confira o topo da saída: degradação
  silenciosa foi exatamente o defeito que a B-2 corrigiu no CI.
- **CI:** o workflow define `TEST_DATABASE_URL` apontando pro
  serviço `postgres:16` ao lado; o conftest não sobe nada.
- **Reset, não rollback:** o isolamento entre testes é um
  `TRUNCATE` de todas as tabelas a cada teste. Transação externa
  com rollback não isola neste código — as lojas comitam pelas
  próprias conexões do pool.

## O convidado: SQLite

O SQLite só roda onde ele é o assunto:

- Testes marcados com `@pytest.mark.sqlite` — os que validam a
  própria camada de dialeto ou o arquivo SQLite em si
  (alvo: menos de 20). Nenhum teste de rota de escrita roda em
  SQLite.
- A suíte inteira no modo antigo, pra comparação ou emergência:
  `EVO_TESTES_SQLITE=1 python -m pytest tests/ -q`
  (nesse modo os arquivos de Postgres pulam, como pulavam antes
  da inversão).

## Os arquivos de Postgres

- `tests/test_postgres_ci.py` — as regressões nomeadas da classe
  (fundação, triagem, pool) com reset fundo (derruba e recria o
  schema). No CI, um passo dedicado roda este arquivo e o de
  contratos e **falha se qualquer um pular**.
- `tests/test_postgres_contratos_escrita.py` — os contratos de
  escrita das lojas e das rotas públicas contra o banco real
  (pós-venda, administração, higiene, retenção, webhooks,
  geração com triagem).

## Plano B (two-tier), documentado

Se a suíte local em Postgres passar de **~2× o tempo** da suíte
em SQLite medida na mesma máquina e nas mesmas condições, o
desenho degrada pra two-tier: Postgres continua padrão no CI e
nos lotes que tocam escrita; o loop rápido local usa
`EVO_TESTES_SQLITE=1`. A medição que vale é a do relatório do
lote da inversão (antes × depois, mesma VM, mesma carga).
