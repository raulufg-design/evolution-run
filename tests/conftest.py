"""Configuração comum da suíte de testes do evolution-run.

- Coloca a raiz do projeto no sys.path para que `import main`,
  `import codigos_store` e `import gerar_codigos` funcionem com
  `python -m pytest tests/ -v` rodado a partir da raiz do repo.
- Garante que os testes NUNCA toquem no Postgres de produção nem no
  codes.db do repositório: DATABASE_URL é removida e cada teste recebe
  um SQLite novo em tmp_path (fixture autouse `banco_teste`).
- Usa apenas códigos de teste inventados (EVO-TEST-*); nenhum código
  real, seed real ou código VIP real aparece aqui.
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Antes de qualquer import de codigos_store: sem Postgres e com um
# caminho descartável (a fixture por teste substitui pelo tmp_path).
os.environ.pop("DATABASE_URL", None)
os.environ["CODIGOS_DB_PATH"] = str(Path("/tmp") / "evo-tests-codes.db")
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


@pytest.fixture(autouse=True)
def _limpar_replay_webhook():
    try:
        import main as _main
        _main._REPLAY_WEBHOOK.clear()
    except Exception:
        pass
    yield
