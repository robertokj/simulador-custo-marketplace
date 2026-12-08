"""Custo real de compra por unidade, com destino sempre no Paraná."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .regras import Regras

UF_DESTINO = "PR"


class Regime(str, Enum):
    SIMPLES = "Simples Nacional"
    PRESUMIDO = "Lucro Presumido"
    REAL = "Lucro Real"


@dataclass(frozen=True)
class Cotacao:
    """Valores por unidade, em R$. Percentuais em fração (0.10 = 10%).

    mva_original: None quando o produto não tem ST (use mva.resolver_mva).
    credito_icms_simples: % de crédito informado na nota de fornecedor do Simples.
    st_retido_anteriormente: ST já recolhida antes na cadeia (CST 60 ou CSOSN 500): sem ST e sem crédito.
    """

    fornecedor: str
    uf: str
    regime_fornecedor: Regime
    preco: float
    ncm: str
    importado: bool = False
    ipi: float = 0.0
    frete: float = 0.0
    despesas: float = 0.0
    mva_original: float | None = None
    credito_icms_simples: float = 0.0
    st_retido_anteriormente: bool = False


@dataclass(frozen=True)
class ItemCusto:
    rotulo: str
    valor: float
    natureza: str  # "custo" ou "credito"


@dataclass(frozen=True)
class Custo:
    aliquota_icms: float
    icms_proprio: float
    tem_st: bool
    mva_ajustada: float | None
    base_st: float
    icms_st: float
    valor_ipi: float
    credito_icms: float
    credito_pis_cofins: float
    custo_real: float
    composicao: tuple[ItemCusto, ...]


def aliquota_icms_operacao(cotacao: Cotacao, regras: Regras) -> float:
    if cotacao.uf.upper() == UF_DESTINO:
        return regras.icms.interna
    if cotacao.importado:
        return regras.icms.interestadual_importado
    return regras.icms.interestadual_nacional


def mva_ajustada(mva_original: float, aliquota_inter: float, aliquota_intra: float) -> float:
    return (1 + mva_original) * (1 - aliquota_inter) / (1 - aliquota_intra) - 1


def calcular_custo(cotacao: Cotacao, regime_empresa: Regime, regras: Regras) -> Custo:
    """Custo real por unidade e o detalhamento do que entrou no custo e do que virou crédito."""
    aliquota = aliquota_icms_operacao(cotacao, regras)
    interna = regras.icms.interna
    valor_operacao = cotacao.preco + cotacao.frete + cotacao.despesas
    # Fornecedor do Simples também tem o ICMS próprio deduzido do ST pela alíquota normal (LC 123, art. 13, § 6º).
    icms_proprio = valor_operacao * aliquota
    valor_ipi = valor_operacao * cotacao.ipi

    tem_st = cotacao.mva_original is not None
    mva_aj = None
    base_st = icms_st = 0.0
    if tem_st:
        interestadual = cotacao.uf.upper() != UF_DESTINO
        mva_aj = mva_ajustada(cotacao.mva_original, aliquota, interna) if interestadual else cotacao.mva_original
        base_st = (valor_operacao + valor_ipi) * (1 + mva_aj)
        icms_st = max(base_st * interna - icms_proprio, 0.0)

    credito_icms = _credito_icms(cotacao, regime_empresa, tem_st or cotacao.st_retido_anteriormente, icms_proprio)
    credito_pis_cofins = _credito_pis_cofins(regime_empresa, valor_operacao + valor_ipi - icms_proprio, regras)

    composicao = [
        ItemCusto("Preço da cotação", cotacao.preco, "custo"),
        ItemCusto("Frete", cotacao.frete, "custo"),
        ItemCusto("Outras despesas", cotacao.despesas, "custo"),
        ItemCusto("IPI", valor_ipi, "custo"),
        ItemCusto("ICMS-ST", icms_st, "custo"),
        ItemCusto("Crédito de ICMS", credito_icms, "credito"),
        ItemCusto("Crédito de PIS/Cofins", credito_pis_cofins, "credito"),
    ]
    custo_real = sum(i.valor for i in composicao if i.natureza == "custo") - credito_icms - credito_pis_cofins

    return Custo(
        aliquota_icms=aliquota,
        icms_proprio=icms_proprio,
        tem_st=tem_st,
        mva_ajustada=mva_aj,
        base_st=base_st,
        icms_st=icms_st,
        valor_ipi=valor_ipi,
        credito_icms=credito_icms,
        credito_pis_cofins=credito_pis_cofins,
        custo_real=custo_real,
        composicao=tuple(i for i in composicao if i.valor or i.rotulo == "Preço da cotação"),
    )


def _credito_icms(cotacao: Cotacao, regime_empresa: Regime, tem_st: bool, icms_proprio: float) -> float:
    # Com ST a cadeia se encerra na entrada: a revenda sai sem débito, então não há crédito a aproveitar.
    if regime_empresa is Regime.SIMPLES or tem_st:
        return 0.0
    if cotacao.regime_fornecedor is Regime.SIMPLES:
        return cotacao.preco * cotacao.credito_icms_simples
    return icms_proprio


def _credito_pis_cofins(regime_empresa: Regime, base: float, regras: Regras) -> float:
    """Só o Lucro Real credita PIS e Cofins; a CBS substitui os dois a partir de 2027.

    Base sem o ICMS destacado (Lei 14.592/2023) e, por conservadorismo, sem o ICMS-ST.
    """
    if regime_empresa is not Regime.REAL:
        return 0.0
    return base * regras.pis_cofins
