"""Preço de venda por canal: sugerido para uma margem e análise de um preço dado.

Comissão, imposto e margem incidem sobre o preço de venda. Tarifa fixa e frete
dependem da faixa de preço, por isso o cálculo testa cada faixa.
"""

from __future__ import annotations

from dataclasses import dataclass

from .regras import Canal, FaixaCanal

CENTAVO = 0.01


class SemPrecoViavel(ValueError):
    pass


@dataclass(frozen=True)
class Precificacao:
    canal: str
    preco: float
    custo: float
    comissao: float
    tarifa_fixa: float
    frete: float
    imposto: float
    lucro: float
    margem: float


def preco_sugerido(custo: float, canal: Canal, imposto: float, margem: float) -> Precificacao:
    """Menor preço que entrega pelo menos a margem pedida (fração do preço).

    Quando a fórmula cai num vão entre faixas, o preço sobe para o início da faixa seguinte
    e a margem resultante fica acima da pedida.
    """
    candidatos = []
    for inicio, faixa in _faixas_com_inicio(canal):
        divisor = 1 - faixa.comissao - imposto - margem
        if divisor <= 0:
            continue
        preco = (custo + faixa.tarifa_fixa + faixa.frete) / divisor
        if preco < inicio:
            preco = inicio
        if faixa.ate is None or preco <= faixa.ate:
            candidatos.append(preco)
    if not candidatos:
        raise SemPrecoViavel(
            f"{canal.nome}: comissão, imposto e margem somam 100% ou mais em todas as faixas"
        )
    return analisar_preco(min(candidatos), custo, canal, imposto)


def analisar_preco(preco: float, custo: float, canal: Canal, imposto: float) -> Precificacao:
    """Lucro e margem reais de vender a um preço, por exemplo o do concorrente."""
    if preco <= 0:
        raise ValueError("O preço precisa ser maior que zero")
    faixa = _faixa_do_preco(canal, preco)
    comissao = preco * faixa.comissao
    valor_imposto = preco * imposto
    lucro = preco - custo - comissao - faixa.tarifa_fixa - faixa.frete - valor_imposto
    return Precificacao(
        canal=canal.nome,
        preco=preco,
        custo=custo,
        comissao=comissao,
        tarifa_fixa=faixa.tarifa_fixa,
        frete=faixa.frete,
        imposto=valor_imposto,
        lucro=lucro,
        margem=lucro / preco,
    )


def preco_minimo(custo: float, canal: Canal, imposto: float) -> float:
    """Menor preço sem prejuízo no canal."""
    return preco_sugerido(custo, canal, imposto, margem=0.0).preco


def _faixas_com_inicio(canal: Canal) -> list[tuple[float, FaixaCanal]]:
    resultado, inicio = [], 0.0
    for faixa in canal.faixas:
        resultado.append((inicio, faixa))
        if faixa.ate is not None:
            inicio = faixa.ate + CENTAVO
    return resultado


def _faixa_do_preco(canal: Canal, preco: float) -> FaixaCanal:
    for faixa in canal.faixas:
        if faixa.ate is None or preco <= faixa.ate + 1e-9:
            return faixa
    raise AssertionError("A última faixa do canal sempre fica sem limite")
