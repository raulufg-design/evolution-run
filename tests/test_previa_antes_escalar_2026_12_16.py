"""Prévia correções antes de escalar (16/12): regressões."""
import os
from datetime import date, timedelta
from pathlib import Path

import main
from fastapi.testclient import TestClient

client = TestClient(main.app, raise_server_exceptions=False)
VENDA = Path("venda.html").read_text(encoding="utf-8")


def ficha_payload(**kw):
    base = dict(codigo_acesso="TESTE", nome="Atleta", distancia="21 km",
                tempo_atual="1:50:00", tempo_alvo="1:42:00",
                experiencia="Intermediário", volume_semanal=45,
                data_prova=(date.today() + timedelta(weeks=16)).isoformat(),
                dias_treino=["Terça", "Quinta", "Sábado", "Domingo"],
                dia_longo="Domingo", idade=35)
    base.update(kw)
    return base


def test_idade_omitida_nao_passa():
    payload = ficha_payload()
    del payload["idade"]
    r = client.post("/conferir_ficha", json=payload)
    assert r.status_code == 422
    assert "idade" in r.json()["detail"].lower()


def test_mensagem_18_mais_visivel():
    r = client.post("/conferir_ficha", json=ficha_payload(idade=17))
    assert r.status_code == 422
    assert "maiores de 18 anos" in r.json()["detail"]


def test_amostra_sem_undefined_qualidade_km():
    # Regressão verificação noturna 16/12 23:48: "undefined km de
    # qualidade". Servidor não envia qualidade_km (B6) e a página
    # não pode imprimir o campo ausente.
    assert "r8020.qualidade_km != null" in VENDA
    assert "String(r8020.qualidade_km).replace" in VENDA  # só atrás do guard


def test_bonus_link_assinado(monkeypatch):
    monkeypatch.setenv("EBOOK_URL", "https://exemplo.invalid/guia.pdf")
    monkeypatch.setenv("EBOOK_LINK_SECRET", "segredo-de-teste")
    import entrega_email
    monkeypatch.setattr(entrega_email, "verificar_ebook_url",
                        lambda url=None, buscar=None: (True, "HTTP 200"))
    link = main._link_ebook_assinado()
    assert link.startswith("https://raulromao.com.br/bonus/ebook?t=")
    assert "exemplo.invalid" not in link
    token = link.split("t=")[1]
    r = client.get(f"/bonus/ebook?t={token}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://exemplo.invalid/guia.pdf"
    corpo = main._corpo_email_html("Raul", "TESTE-0000", link)
    assert "temporariamente indisponível" not in corpo
    assert "/bonus/ebook?t=" in corpo


def test_bonus_fallback_so_em_falha_verificada(monkeypatch):
    monkeypatch.delenv("EBOOK_URL", raising=False)
    assert main._link_ebook_assinado() == ""
    r = client.get("/bonus/ebook?t=1.adulterado", follow_redirects=False)
    assert r.status_code == 410


def test_quiz_sem_duplicacao_passo1_e_cta_antes_captura():
    assert "Passo 1 de 3" not in VENDA
    assert VENDA.index("elResultado.appendChild(ctas)") < \
        VENDA.index("elResultado.appendChild(blocoLeadQE(d))")


def test_harness_existe_e_ci_sem_noop():
    assert Path("harness_matriz.py").exists()
    ci = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python harness_matriz.py" in ci
    assert "if [ -f harness_matriz.py ]" not in ci
