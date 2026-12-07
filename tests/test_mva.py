import pytest

from simulador import EscolhaNecessaria, opcoes_mva, resolver_mva
from simulador.regras import LinhaMVA


def test_ncm_encontrado_por_prefixo(regras):
    opcoes = opcoes_mva("8544.42.00", regras)
    assert [o.cest for o in opcoes] == ["12.007.00"]
    assert resolver_mva("85444200", regras) == pytest.approx(0.36)


def test_ncm_fora_da_tabela_nao_tem_st(regras):
    # Notebooks saíram da ST no Paraná em 01/03/2026 (Decreto 12.828/2026).
    assert resolver_mva("8471.30.12", regras) is None


def test_mva_manual_prevalece(regras):
    assert resolver_mva("8471.30.12", regras, mva_manual=0.5) == 0.5


@pytest.fixture
def regras_ambiguas(regras):
    from dataclasses import replace

    autopecas = LinhaMVA("8536", "01.003.00", "Interruptores para uso automotivo", 0.7178, "Autopeças", "teste")
    return replace(regras, mva=regras.mva + (autopecas,))


def test_ncm_com_varias_opcoes_obriga_escolha(regras_ambiguas):
    with pytest.raises(EscolhaNecessaria) as erro:
        resolver_mva("8536.50.90", regras_ambiguas)
    assert {o.cest for o in erro.value.opcoes} == {"12.004.00", "01.003.00"}
    assert resolver_mva("8536.50.90", regras_ambiguas, cest_escolhido="01.003.00") == pytest.approx(0.7178)
