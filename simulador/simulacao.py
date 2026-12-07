"""Ponto de entrada da interface: custo, preços por canal e comparação de cotações."""

from __future__ import annotations

from dataclasses import dataclass, field

from .custo import Cotacao, Custo, Regime, calcular_custo
from .preco import Precificacao, SemPrecoViavel, analisar_preco, preco_minimo, preco_sugerido
from .regras import Regras
from .simples import aliquota_efetiva_simples


@dataclass(frozen=True)
class Empresa:
    """aliquota_venda só vale fora do Simples; no Simples ela sai do RBT12."""

    regime: Regime
    rbt12: float = 0.0
    aliquota_venda: float = 0.0


@dataclass(frozen=True)
class ResultadoCanal:
    canal_id: str
    canal: str
    sugerido: Precificacao | None
    preco_minimo: float | None
    concorrente: Precificacao | None = None
    erro: str = ""


@dataclass(frozen=True)
class Simulacao:
    cotacao: Cotacao
    custo: Custo
    imposto_venda: float
    canais: tuple[ResultadoCanal, ...]


@dataclass(frozen=True)
class Comparacao:
    simulacoes: tuple[Simulacao, ...]
    melhor: int = field(default=0)


def imposto_venda(empresa: Empresa, regras: Regras) -> float:
    if empresa.regime is Regime.SIMPLES:
        return aliquota_efetiva_simples(empresa.rbt12, regras)
    return empresa.aliquota_venda


def simular(
    cotacao: Cotacao,
    empresa: Empresa,
    regras: Regras,
    margem: float,
    precos_concorrente: dict[str, float] | None = None,
) -> Simulacao:
    """precos_concorrente: preço por id de canal para o modo inverso."""
    custo = calcular_custo(cotacao, empresa.regime, regras)
    imposto = imposto_venda(empresa, regras)
    precos_concorrente = precos_concorrente or {}
    resultados = []
    for canal in regras.canais:
        concorrente = None
        if precos_concorrente.get(canal.id):
            concorrente = analisar_preco(precos_concorrente[canal.id], custo.custo_real, canal, imposto)
        try:
            sugerido = preco_sugerido(custo.custo_real, canal, imposto, margem)
            minimo = preco_minimo(custo.custo_real, canal, imposto)
            resultados.append(ResultadoCanal(canal.id, canal.nome, sugerido, minimo, concorrente))
        except SemPrecoViavel as erro:
            resultados.append(ResultadoCanal(canal.id, canal.nome, None, None, concorrente, str(erro)))
    return Simulacao(cotacao, custo, imposto, tuple(resultados))


def comparar(
    cotacoes: list[Cotacao],
    empresa: Empresa,
    regras: Regras,
    margem: float,
    precos_concorrente: dict[str, float] | None = None,
) -> Comparacao:
    """A melhor cotação é a de menor custo real: com o mesmo preço de venda ela dá
    a maior margem em todos os canais, e com a mesma margem, o menor preço."""
    if not 1 <= len(cotacoes) <= 3:
        raise ValueError("Compare de 1 a 3 cotações")
    simulacoes = tuple(simular(c, empresa, regras, margem, precos_concorrente) for c in cotacoes)
    melhor = min(range(len(simulacoes)), key=lambda i: simulacoes[i].custo.custo_real)
    return Comparacao(simulacoes, melhor)
