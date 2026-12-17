import io

from PIL import Image

from fora_caixa_top3 import (Avaliacao, gerar_cartao_semana1, html_folheavel,
                             link_compartilhar_whatsapp, moderar, paginas_folheaveis,
                             pode_exibir, registrar_resposta, revogar)

AMOSTRA = {
    "distancia": "21 km",
    "semana": {"numero": 1, "fase": "Base", "treinos": [
        {"dia": "Segunda", "treino": "8 km leve", "visivel": True},
        {"dia": "Quarta", "treino": "10 km com limiar", "visivel": True},
        {"dia": "Domingo", "visivel": False, "treino": "SEGREDO-PAGO 24 km"},
    ], "bloqueados": {"quantidade": 3, "dias": ["Sexta", "Sábado", "Domingo"]}},
}


def test_cartao_feed_e_stories():
    for formato, tamanho in (("feed", (1080, 1350)), ("stories", (1080, 1920))):
        png = gerar_cartao_semana1(AMOSTRA, formato)
        img = Image.open(io.BytesIO(png))
        assert img.size == tamanho
        assert b"SEGREDO" not in png


def test_link_whatsapp_sem_dado_sensivel():
    url = link_compartilhar_whatsapp(AMOSTRA)
    assert url.startswith("https://wa.me/?text=")
    assert "21" in url


def test_prova_social_so_com_consentimento_e_aprovacao():
    av = Avaliacao("comprador-teste")
    registrar_resposta(av, "Treino encaixou na minha rotina.", True, "Maria S.")
    assert not pode_exibir(av)  # ainda sem moderação
    moderar(av, True)
    assert pode_exibir(av)
    revogar(av)
    assert not pode_exibir(av)


def test_prova_social_sem_consentimento_nunca_exibe():
    av = Avaliacao("comprador-teste")
    registrar_resposta(av, "Ótimo.", False)
    moderar(av, True)
    assert not pode_exibir(av)
    assert av.nome_exibicao == ""


def test_folheavel_nao_vaza_semana_paga():
    paginas = paginas_folheaveis(AMOSTRA, 16)
    assert len(paginas) == 16
    assert paginas[0]["bloqueada"] is False
    assert all(p["bloqueada"] and not p["treinos"] for p in paginas[1:])
    html = html_folheavel(AMOSTRA, 16)
    assert "SEGREDO" not in html and "24 km" not in html
    assert "Semana 16" in html
