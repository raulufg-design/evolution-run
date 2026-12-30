"""Trava da correção B-7 (30/12/2026) — versao_motor gravada.

Defeito (Avaliação Master Dev, B-7/D-9): a fundação tinha uma
SEGUNDA constante de versão, congelada em
"motor-2026-12-13-auditoria" desde 13/12, e era ela que ia pra
coluna versao_motor de planos_gerados quando o chamador não
passava versão — e o único chamador de produção (a geração em
main.py) não passa. O motor real declara a própria versão em
cerebro_software.VERSAO_MOTOR (1.5.0). Resultado: todo plano
gerado desde 13/12 registrou uma versão que não era a dele,
corrompendo a rastreabilidade de qual motor gerou qual plano.

Correção: a gravação lê a FONTE ÚNICA — cerebro_software.
VERSAO_MOTOR — na hora de gravar. A versão esperada nestes
testes é LIDA DA FONTE, nunca digitada: se o motor subir de
versão, a trava acompanha sozinha.
"""

import cerebro_software as cerebro
import fundacao_store as fs


def _salvar_sem_versao():
    return fs.salvar_plano_gerado(
        {"nome": "Trava B7"}, {"semanas": []}, "funil-b7")


def _registro(plano_id):
    for plano in fs.listar_planos_gerados():
        if plano["id"] == plano_id:
            return plano
    raise AssertionError(f"plano {plano_id} não encontrado")


def test_plano_gravado_carrega_versao_real_do_motor():
    plano_id = _salvar_sem_versao()
    assert _registro(plano_id)["versao_motor"] == cerebro.VERSAO_MOTOR


def test_gravacao_le_a_fonte_na_hora_de_gravar(monkeypatch):
    # Se a gravação copiasse a versão pra uma constante própria,
    # este teste falharia: a versão registrada tem que ser a que
    # a fonte declara NO MOMENTO da gravação.
    monkeypatch.setattr(cerebro, "VERSAO_MOTOR", "0.0.0-trava-b7")
    plano_id = _salvar_sem_versao()
    assert _registro(plano_id)["versao_motor"] == "0.0.0-trava-b7"


def test_fonte_unica_fundacao_referencia_o_cerebro():
    # O nome legado em fundacao_store só pode existir como
    # referência à fonte do cérebro — nunca como string própria.
    assert fs.VERSAO_MOTOR == cerebro.VERSAO_MOTOR


def test_versao_explicita_do_chamador_segue_respeitada():
    # Guarda: quem passa a versão explicitamente continua
    # gravando exatamente ela (a semântica do parâmetro não muda).
    plano_id = fs.salvar_plano_gerado(
        {"nome": "Trava B7"}, {"semanas": []}, "funil-b7",
        versao_motor="1.2.0")
    assert _registro(plano_id)["versao_motor"] == "1.2.0"
