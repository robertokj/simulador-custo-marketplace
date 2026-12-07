import pytest

from simulador import Cotacao, Regime, calcular_custo
from simulador.custo import mva_ajustada

MVA_CABOS = 0.36


def cotacao(**campos):
    base = dict(
        fornecedor="Fornecedor A",
        uf="SP",
        regime_fornecedor=Regime.PRESUMIDO,
        preco=100.0,
        ncm="8544.42.00",
        ipi=0.10,
        frete=5.0,
        mva_original=MVA_CABOS,
    )
    base.update(campos)
    return Cotacao(**base)


def test_mva_ajustada_calculada_a_mao():
    # (1,36 x 0,88) / 0,805 - 1
    assert mva_ajustada(0.36, 0.12, 0.195) == pytest.approx(0.486708, abs=1e-6)


def test_st_interestadual_calculado_a_mao(regras):
    custo = calcular_custo(cotacao(), Regime.PRESUMIDO, regras)
    assert custo.aliquota_icms == pytest.approx(0.12)
    assert custo.icms_proprio == pytest.approx(12.60)
    assert custo.valor_ipi == pytest.approx(10.50)
    assert custo.base_st == pytest.approx(171.7148, abs=1e-4)
    assert custo.icms_st == pytest.approx(20.8844, abs=1e-4)
    assert custo.credito_icms == 0
    assert custo.custo_real == pytest.approx(136.3844, abs=1e-4)


def test_nota_ficticia_confere_com_simulacao(regras):
    """Nota fictícia: 10 cabos de R$ 125,00, frete de R$ 37,50, fornecedor de SP, sem IPI.

    Valores destacados na nota: vBC 1.287,50, vICMS 154,50, vBCST 1.914,14, vICMSST 218,76.
    """
    unidade = calcular_custo(
        cotacao(preco=125.0, frete=3.75, ipi=0.0), Regime.SIMPLES, regras
    )
    assert round(unidade.icms_proprio * 10, 2) == 154.50
    assert round(unidade.base_st * 10, 2) == 1914.14
    assert round(unidade.icms_st * 10, 2) == 218.76


def test_importado_usa_4_por_cento(regras):
    custo = calcular_custo(cotacao(importado=True), Regime.PRESUMIDO, regras)
    assert custo.aliquota_icms == pytest.approx(0.04)
    assert custo.mva_ajustada == pytest.approx(mva_ajustada(0.36, 0.04, 0.195))


def test_fornecedor_do_parana_usa_aliquota_interna_e_mva_original(regras):
    custo = calcular_custo(cotacao(uf="PR"), Regime.PRESUMIDO, regras)
    assert custo.aliquota_icms == pytest.approx(0.195)
    assert custo.mva_ajustada == pytest.approx(0.36)
    assert custo.icms_st == pytest.approx(115.5 * 1.36 * 0.195 - 105 * 0.195)


def test_sem_st_regime_normal_credita_icms(regras):
    custo = calcular_custo(cotacao(mva_original=None), Regime.PRESUMIDO, regras)
    assert not custo.tem_st
    assert custo.icms_st == 0
    assert custo.credito_icms == pytest.approx(12.60)
    assert custo.custo_real == pytest.approx(115.5 - 12.60)


def test_sem_st_no_simples_icms_fica_no_custo(regras):
    custo = calcular_custo(cotacao(mva_original=None), Regime.SIMPLES, regras)
    assert custo.credito_icms == 0
    assert custo.custo_real == pytest.approx(115.5)


def test_fornecedor_do_simples_credita_percentual_da_nota(regras):
    custo = calcular_custo(
        cotacao(mva_original=None, regime_fornecedor=Regime.SIMPLES, credito_icms_simples=0.0125),
        Regime.PRESUMIDO,
        regras,
    )
    assert custo.credito_icms == pytest.approx(1.25)


def test_pis_cofins_so_credita_no_lucro_real(regras):
    real = calcular_custo(cotacao(), Regime.REAL, regras)
    presumido = calcular_custo(cotacao(), Regime.PRESUMIDO, regras)
    assert presumido.credito_pis_cofins == 0
    assert real.credito_pis_cofins == pytest.approx((115.5 - 12.60) * 0.0925)
    assert real.custo_real == pytest.approx(presumido.custo_real - real.credito_pis_cofins)


def test_composicao_soma_o_custo_real(regras):
    custo = calcular_custo(cotacao(mva_original=None), Regime.REAL, regras)
    total = sum(i.valor if i.natureza == "custo" else -i.valor for i in custo.composicao)
    assert total == pytest.approx(custo.custo_real)
