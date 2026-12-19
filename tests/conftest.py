"""Configuração comum da suíte de testes do evolution-run.

- Coloca a raiz do projeto no sys.path para que `import main`,
  `import codigos_store` e `import gerar_codigos` funcionem com
  `python -m pytest tests/ -v` rodado a partir da raiz do repo.
- Garante que os testes NUNCA toquem no Postgres de produção nem no
  codes.db do repositório: DATABASE_URL é removida e cada teste recebe
  um SQLite novo em tmp_path (fixture autouse `banco_teste`).
- Usa apenas códigos de teste inventados (EVO-TEST-*); nenhum código
  real, seed real ou código VIP real aparece aqui.
- Item 4 (19/12/2026): o banco descartável de apoio (o que as
  fixtures de escopo de módulo enxergam antes do patch por teste) é
  ISOLADO POR PROCESSO — um diretório temporário novo por execução
  do pytest. O caminho fixo antigo (/tmp/evo-tests-codes.db)
  persistia entre corridas e o código EVO-TEST-F2L2-ED ficava
  marcado como usado, quebrando o setup do módulo editorial em
  toda corrida seguinte (incidente corrigido à mão 4+ vezes).
  Isolado por processo, nenhuma corrida herda estado de outra e
  duas suítes simultâneas não dividem o mesmo arquivo.
- Item 4 (19/12/2026): a sessão materializa os ativos que só
  existem como .b64 versionado (og-en.jpg e
  runners-guide-en-parity.pdf) usando o MESMO helper do app
  (main._garantir_arquivo_b64) — num clone limpo a suíte se
  autoabastece, sem passo manual e sem versionar binário novo.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Antes de qualquer import de codigos_store: sem Postgres e com um
# caminho descartável (a fixture por teste substitui pelo tmp_path).
os.environ.pop("DATABASE_URL", None)
_DIR_BANCO_APOIO = Path(tempfile.mkdtemp(prefix="evo-tests-codes-"))
os.environ["CODIGOS_DB_PATH"] = str(_DIR_BANCO_APOIO / "codes.db")
# M6a — a API se recusa a subir sem DATABASE_URL, salvo com
# PERMITIR_SQLITE=1: os testes usam SQLite e definem a variável aqui.
os.environ.setdefault("PERMITIR_SQLITE", "1")


@pytest.fixture(autouse=True)
def banco_teste(tmp_path, monkeypatch):
    """Cada teste usa um SQLite vazio e isolado em tmp_path."""
    import codigos_store

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(
        codigos_store, "DB_PATH", str(tmp_path / "codes.db")
    )
    # Rate limiting é por IP em memória e compartilhado entre testes:
    # zera o registro para nenhum teste herdar o limite de outro.
    import main

    main._limpar_limites_taxa()
    yield tmp_path


@pytest.fixture(scope="session", autouse=True)
def _materializar_ativos_b64():
    """Item 4: materializa og-en.jpg e runners-guide-en-parity.pdf
    dos .b64 versionados, como o app faz na primeira chamada
    (main._garantir_arquivo_b64 confere o disco contra o .b64 e
    redecodifica se divergir). Sem isto, num clone limpo dois
    testes que leem o arquivo do disco falham até alguém abrir a
    rota correspondente no app."""
    import main

    for nome in ("og-en.jpg", "runners-guide-en-parity.pdf"):
        main._garantir_arquivo_b64(nome)
    yield


@pytest.fixture(autouse=True)
def _limpar_replay_webhook():
    try:
        import main as _main
        _main._REPLAY_WEBHOOK.clear()
    except Exception:
        pass
    yield
