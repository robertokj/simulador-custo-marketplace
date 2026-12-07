import pytest

from simulador import Empresa, Regime, Venda, analisar_preco, comparar, preco_minimo, preco_sugerido, simular
from simulador.custo import Cotacao
from simulador.preco import CENTAVO
from simulador.simples import ForaDoSimples, aliquota_efetiva_simples

IMPOSTO = 0.0845
CUSTOS = [3.0, 12.0, 25.0, 40.0, 55.0, 70.0, 100.0, 180.0, 450.0, 2000.0]
MARGENS = [0.0, 0.05, 0.15, 0.30]


@pytest.mark.parametrize("margem", MARGENS)
@pytest.mark.parametrize("custo", CUSTOS)
def test_preco_sugerido_entrega_a_margem_pedida_em_todos_os_canais(regras, custo, margem):
    for canal in regras.canais:
        resultado = preco_sugerido(custo, canal, IMPOSTO, margem)
        inicios_de_faixa = {round(f.ate + CENTAVO, 2) for f in canal.faixas if f.ate is not None}
        if round(resultado.preco, 2) in inicios_de_faixa:
            # Fórmula caiu num vão entre faixas: o preço sobe para o início da faixa seguinte.
            assert resultado.margem >= margem - 1e-9, canal.nome
        else:
            assert resultado.margem == pytest.approx(margem, abs=1e-9), canal.nome
        um_centavo_abaixo = analisar_preco(resultado.preco - CENTAVO, custo, canal, IMPOSTO)
        assert um_centavo_abaixo.margem < margem, canal.nome


def test_faixa_muda_a_tarifa(regras):
    shopee = regras.canal("shopee")
    barato = analisar_preco(50.0, 10.0, shopee, 0.0)
    caro = analisar_preco(150.0, 10.0, shopee, 0.0)
    assert (barato.tarifa_fixa, barato.comissao) == (4.0, pytest.approx(10.0))
    assert (caro.tarifa_fixa, caro.comissao) == (20.0, pytest.approx(21.0))


def test_modo_inverso_mostra_prejuizo_abaixo_do_custo(regras):
    for canal in regras.canais:
        resultado = analisar_preco(90.0, 100.0, canal, IMPOSTO)
        assert resultado.margem < 0
        assert resultado.lucro < 0


def test_preco_minimo_zera_o_lucro(regras):
    canal = regras.canal("ml_classico")
    minimo = preco_minimo(130.0, canal, IMPOSTO)
    assert analisar_preco(minimo, 130.0, canal, IMPOSTO).lucro == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize(
    "rbt12, esperada",
    [(0, 0.04), (150_000, 0.04), (360_000, 0.0565), (1_000_000, 0.0845), (4_800_000, 0.11125)],
)
def test_aliquota_efetiva_simples(regras, rbt12, esperada):
    assert aliquota_efetiva_simples(rbt12, regras) == pytest.approx(esperada)


def test_rbt12_acima_do_limite(regras):
    with pytest.raises(ForaDoSimples):
        aliquota_efetiva_simples(5_000_000, regras)


def test_comparacao_destaca_menor_custo_real(regras):
    sem_st_barato = Cotacao("A", "SC", Regime.PRESUMIDO, 100.0, "8544.42.00", mva_original=0.36)
    com_desconto = Cotacao("B", "SP", Regime.PRESUMIDO, 95.0, "8544.42.00", ipi=0.15, frete=8.0, mva_original=0.36)
    no_parana = Cotacao("C", "PR", Regime.PRESUMIDO, 104.0, "8544.42.00", mva_original=0.36)
    empresa = Empresa(Regime.SIMPLES, rbt12=1_000_000)
    resultado = comparar([sem_st_barato, com_desconto, no_parana], empresa, regras, Venda(margem=0.15))
    custos = [s.custo.custo_real for s in resultado.simulacoes]
    assert resultado.melhor == custos.index(min(custos))
    assert len(resultado.simulacoes[0].canais) == len(regras.canais)


COTACAO = Cotacao("A", "SP", Regime.PRESUMIDO, 40.0, "8471.60.53")
EMPRESA = Empresa(Regime.SIMPLES, rbt12=1_000_000)


def canal(simulacao, canal_id):
    return next(r for r in simulacao.canais if r.canal_id == canal_id)


def test_meu_preco_e_concorrente_sao_avaliados_por_canal(regras):
    venda = Venda(
        margem=0.15,
        precos_avaliados={"Meu preço": {"shopee": 89.90, "amazon": 79.90}, "Concorrente": {"shopee": 60.0}},
    )
    shopee = canal(simular(COTACAO, EMPRESA, regras, venda), "shopee")
    assert set(shopee.avaliacoes) == {"Meu preço", "Concorrente"}
    meu = shopee.avaliacoes["Meu preço"]
    assert meu.preco == 89.90
    assert meu.tarifa_fixa == 16.0
    assert meu.lucro == pytest.approx(89.90 * (1 - 0.14 - 0.0845) - 16.0 - 40.0)
    assert "Concorrente" not in canal(simular(COTACAO, EMPRESA, regras, venda), "amazon").avaliacoes


def test_kit_multiplica_o_custo_e_paga_uma_tarifa_fixa(regras):
    kit = simular(COTACAO, EMPRESA, regras, Venda(margem=0.15, unidades_kit=5))
    shopee = canal(kit, "shopee")
    assert shopee.sugerido.custo == pytest.approx(200.0)
    assert shopee.sugerido.tarifa_fixa == 26.0
    assert shopee.sugerido.margem == pytest.approx(0.15)
    unitario = canal(simular(COTACAO, EMPRESA, regras, Venda(margem=0.15)), "shopee")
    assert shopee.sugerido.preco < 5 * unitario.sugerido.preco


def test_frete_informado_substitui_o_frete_da_tabela(regras):
    venda = Venda(margem=0.15, unidades_kit=5, frete_vendedor=35.0)
    resultado = simular(COTACAO, EMPRESA, regras, venda)
    assert canal(resultado, "ml_classico").sugerido.frete == 35.0
    assert canal(resultado, "shopee").sugerido.frete == 0


def test_unidade_vs_kit_divide_tudo_pelas_unidades(regras):
    from simulador import unidade_vs_kit

    linhas = unidade_vs_kit(COTACAO, EMPRESA, regras, 0.15, 5, preco_unidade=89.90, preco_kit=399.0)
    shopee = next(l for l in linhas if l.canal_id == "shopee")
    assert shopee.unidade.preco == 89.90
    assert shopee.unidade.tarifa_fixa == 16.0
    assert shopee.kit_por_unidade.preco == pytest.approx(399.0 / 5)
    assert shopee.kit_por_unidade.custo == pytest.approx(40.0)
    assert shopee.kit_por_unidade.tarifa_fixa == pytest.approx(26.0 / 5)
    lucro_kit = 399.0 * (1 - 0.14 - 0.0845) - 26.0 - 200.0
    assert shopee.kit_por_unidade.lucro == pytest.approx(lucro_kit / 5)
    assert shopee.ganho_por_unidade == pytest.approx(lucro_kit / 5 - shopee.unidade.lucro)


def test_unidade_vs_kit_sem_preco_usa_o_sugerido(regras):
    from simulador import unidade_vs_kit

    for linha in unidade_vs_kit(COTACAO, EMPRESA, regras, 0.15, 3):
        assert not linha.preco_informado_unidade
        assert linha.unidade.margem == pytest.approx(0.15, abs=1e-9) or linha.unidade.margem > 0.15
        assert linha.kit_por_unidade.margem >= 0.15 - 1e-9
