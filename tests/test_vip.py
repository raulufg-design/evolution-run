"""Testes dos códigos VIP reutilizáveis (main.py).

Os VIPs vêm da variável de ambiente CODIGOS_VIP, validam sempre e
nunca queimam. Usa apenas códigos VIP de teste inventados.
"""

import pytest
from fastapi import HTTPException

import codigos_store as cs
import main


VIP_ENV = "VIP-TEST-1111, VIP-TEST-2222"


@pytest.fixture(autouse=True)
def vip_env(monkeypatch):
    monkeypatch.setenv("CODIGOS_VIP", VIP_ENV)
    yield


def test_validar_codigo_acesso_aceita_vip():
    assert main.validar_codigo_acesso("VIP-TEST-1111") == "VIP-TEST-1111"
    assert main.validar_codigo_acesso("VIP-TEST-2222") == "VIP-TEST-2222"


def test_validar_codigo_acesso_aceita_vip_em_minusculas():
    assert main.validar_codigo_acesso("vip-test-1111") == "VIP-TEST-1111"


def test_validar_codigo_acesso_aceita_vip_com_espacos():
    assert main.validar_codigo_acesso("  vip-test-2222  ") == "VIP-TEST-2222"


def test_queimar_codigo_acesso_nao_consome_vip():
    assert main.validar_codigo_acesso("VIP-TEST-1111") == "VIP-TEST-1111"
    main.queimar_codigo_acesso("VIP-TEST-1111", "Atleta Teste")
    # VIP continua válido quantas vezes for usado.
    assert main.validar_codigo_acesso("VIP-TEST-1111") == "VIP-TEST-1111"
    main.queimar_codigo_acesso("VIP-TEST-1111", "Atleta Teste")
    assert main.validar_codigo_acesso("vip-test-1111") == "VIP-TEST-1111"


def test_queimar_vip_nao_toca_nos_codigos_de_venda():
    cs.inserir_codigos(["EVO-TEST-0001"])
    assert cs.contar_disponiveis() == 1
    main.queimar_codigo_acesso("VIP-TEST-1111", "Atleta Teste")
    assert cs.contar_disponiveis() == 1


def test_validar_codigo_acesso_rejeita_vip_fora_da_lista():
    with pytest.raises(HTTPException) as excinfo:
        main.validar_codigo_acesso("VIP-TEST-9999")
    assert excinfo.value.status_code == 401


def test_validar_codigo_acesso_rejeita_codigo_invalido():
    with pytest.raises(HTTPException) as excinfo:
        main.validar_codigo_acesso("EVO-TEST-9999")
    assert excinfo.value.status_code == 401


def test_codigo_de_venda_continua_validando_e_queimando():
    cs.inserir_codigos(["EVO-TEST-0001"])
    assert main.validar_codigo_acesso("EVO-TEST-0001") == "EVO-TEST-0001"
    main.queimar_codigo_acesso("EVO-TEST-0001", "Atleta Teste")
    # Ao contrário do VIP, o código de venda é consumido.
    assert cs.contar_disponiveis() == 0
