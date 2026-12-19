"""Item 4 da nova fila (19/12/2026) — travas da higiene da suíte.

Duas fragilidades recorrentes viram regra verificável:

1. Banco descartável compartilhado: o caminho fixo
   /tmp/evo-tests-codes.db persistia entre corridas e o código
   EVO-TEST-F2L2-ED ficava marcado como usado, quebrando o setup
   do módulo editorial em toda corrida seguinte (corrigido à mão
   4+ vezes). O conftest agora isola o banco de apoio por processo
   (diretório temporário único por execução do pytest).
2. Clone limpo sem materialização: og-en.jpg e
   runners-guide-en-parity.pdf só existem como .b64 versionado;
   dois testes liam o arquivo do disco e falhavam até alguém
   materializá-los à mão. A sessão agora materializa os dois com o
   helper do próprio app (main._garantir_arquivo_b64).
"""
import base64
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_banco_de_apoio_isolado_por_processo():
    """O caminho do banco de apoio NUNCA é o fixo histórico: cada
    processo de pytest nasce com um diretório novo, então nenhuma
    corrida herda código marcado como usado de outra."""
    caminho = os.environ.get("CODIGOS_DB_PATH", "")
    assert caminho != "/tmp/evo-tests-codes.db"
    assert "evo-tests-codes-" in caminho, caminho
    assert caminho.endswith("codes.db"), caminho


def test_ativos_b64_materializados_na_sessao():
    """Os dois ativos existem em disco e são byte a byte o decode
    dos .b64 versionados — a sessão se autoabastece como o app."""
    for nome in ("og-en.jpg", "runners-guide-en-parity.pdf"):
        arquivo = ROOT / nome
        assert arquivo.is_file(), f"{nome} não materializado"
        esperado = base64.b64decode(
            (ROOT / (nome + ".b64")).read_text(encoding="ascii"))
        assert arquivo.read_bytes() == esperado, nome
