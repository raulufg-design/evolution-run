"""Abas laterais, atenção, busca global e recuperação da planilha."""

from fastapi.testclient import TestClient

import fundacao_store as fs
import main


def _client_logado(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-abas")
    client = TestClient(main.app, base_url="https://testserver")
    resp = client.post(
        "/admin/entrar",
        data={"email": "raul.ufg@gmail.com", "senha": "senha-teste-abas"})
    assert resp.status_code == 200
    return client


def _plano_salvo(nome="Maria Recuperação"):
    return fs.salvar_plano_gerado(
        {"nome": nome, "distancia": "10km", "tempo_atual": "55:00",
         "tempo_alvo": "50:00", "experiencia": "intermediario",
         "data_prova": "2027-03-07"},
        {"zonas": {"Z2": "6:30-6:50"}, "semanas_totais": 1,
         "semanas": [{"semana": 1, "fase": "Base", "volume": 20,
                      "treinos": [["Segunda", "Rodagem leve 5 km"]]}]},
        "funil-abas", "teste")


def test_abas_laterais_atencao_e_busca_global(monkeypatch):
    _plano_salvo()
    fs.salvar_lead("Maria Recuperação", "maria@exemplo.com", "", "quiz",
                   {}, {}, True, "consentimento", "funil-abas")
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    for trecho in ("class='lateral'", "data-aba='planilhas'",
                   "data-aba='metas'", "Precisa de atenção",
                   "Busca global", "Baixar PDF"):
        assert trecho in resp.text
    busca = client.get("/admin", params={"q": "maria@exemplo.com"})
    assert "Maria Recuperação" in busca.text
    assert "Limpar busca" in busca.text


def test_download_pdf_recuperacao_exige_login(monkeypatch):
    plano_id = _plano_salvo("João Download")
    monkeypatch.setenv("ADMIN_TOKEN", "senha-teste-abas")
    anonimo = TestClient(main.app, base_url="https://testserver")
    resp = anonimo.get(f"/admin/plano/{plano_id}/pdf")
    assert resp.headers["content-type"].startswith("text/html")
    assert b"%PDF" not in resp.content

    client = _client_logado(monkeypatch)
    resp = client.get(f"/admin/plano/{plano_id}/pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content.startswith(b"%PDF")
    assert "attachment" in resp.headers["content-disposition"]


def test_reenvio_sem_config_email_orienta_download(monkeypatch):
    plano_id = _plano_salvo("Ana Reenvio")
    monkeypatch.delenv("EMAIL_REMETENTE", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    client = _client_logado(monkeypatch)
    import re
    detalhe = client.get(f"/admin/plano/{plano_id}").text
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", detalhe).group(1)
    resp = client.post(f"/admin/plano/{plano_id}/reenviar",
                       data={"email": "ana@exemplo.com"},
                       follow_redirects=False)
    assert resp.status_code == 403  # sem token CSRF, não reenvia
    # Bloco 4 (PRG-1): o POST não responde mais a página (200) —
    # redireciona 303 para o detalhe, que mostra o aviso pelo
    # parâmetro ?aviso=falha. O destino final, seguido, é o mesmo
    # feedback de antes.
    resp = client.post(f"/admin/plano/{plano_id}/reenviar",
                       data={"email": "ana@exemplo.com", "csrf": csrf},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == \
        f"/admin/plano/{plano_id}?aviso=falha"
    resp = client.post(f"/admin/plano/{plano_id}/reenviar",
                       data={"email": "ana@exemplo.com", "csrf": csrf})
    assert resp.status_code == 200
    assert "Não consegui enviar" in resp.text
    detalhe = client.get(f"/admin/plano/{plano_id}")
    assert "Recuperar para o aluno" in detalhe.text
    assert "Reenviar PDF por e-mail" in detalhe.text


def test_painel_celular_perfil_expansivel_sem_rolagem_lateral(monkeypatch):
    client = _client_logado(monkeypatch)
    resp = client.get("/admin")
    assert resp.status_code == 200
    for trecho in ("class='perfil-mobile'", "aria-expanded='false'",
                   "aria-controls='painel-opcoes'",
                   "id='painel-opcoes'", "class='perfil-atual'",
                   ".lateral.menu-aberto .opcoes{display:flex}",
                   "html,body{overflow-x:hidden",
                   ".perfil-mobile{display:flex"):
        assert trecho in resp.text
    assert ".lateral nav{flex-direction:row;overflow-x:auto" not in resp.text
    assert ".layout{display:grid;grid-template-columns:248px" in resp.text
