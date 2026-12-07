"""Ponto de entrada da interface: custo, preços por canal e comparação de cotações."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .custo import Cotacao, Custo, Regime, calcular_custo
from .preco import Precificacao, SemPrecoViavel, analisar_preco, preco_minimo, preco_sugerido
from .regras import Canal, Regras
from .simples import aliquota_efetiva_simples


@dataclass(frozen=True)
class Empresa:
    """aliquota_venda só vale fora do Simples; no Simples ela sai do RBT12."""

    regime: Regime
    rbt12: float = 0.0
    aliquota_venda: float = 0.0


@dataclass(frozen=True)
class Venda:
    """Como o produto vai ser anunciado.

    unidades_kit: unidades vendidas juntas num único anúncio. O kit paga comissão sobre o
    preço do kit e uma única tarifa fixa e um único frete, pela faixa de preço do kit.
    frete_vendedor: substitui o frete da tabela do canal (kit pesa mais que a unidade).
    precos_avaliados: cenário ("Meu preço", "Concorrente") -> preço do anúncio por id de canal.
    """

    margem: float
    unidades_kit: int = 1
    frete_vendedor: float | None = None
    precos_avaliados: dict[str, dict[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class ResultadoCanal:
    canal_id: str
    canal: str
    sugerido: Precificacao | None
    preco_minimo: float | None
    avaliacoes: dict[str, Precificacao] = field(default_factory=dict)
    erro: str = ""


@dataclass(frozen=True)
class Simulacao:
    cotacao: Cotacao
    custo: Custo
    imposto_venda: float
    unidades_kit: int
    canais: tuple[ResultadoCanal, ...]


@dataclass(frozen=True)
class Comparacao:
    simulacoes: tuple[Simulacao, ...]
    melhor: int = 0


def imposto_venda(empresa: Empresa, regras: Regras) -> float:
    if empresa.regime is Regime.SIMPLES:
        return aliquota_efetiva_simples(empresa.rbt12, regras)
    return empresa.aliquota_venda


def simular(cotacao: Cotacao, empresa: Empresa, regras: Regras, venda: Venda) -> Simulacao:
    """Preços e lucros por canal, sempre do anúncio inteiro (o kit, quando houver)."""
    if venda.unidades_kit < 1:
        raise ValueError("O kit precisa ter pelo menos 1 unidade")
    custo = calcular_custo(cotacao, empresa.regime, regras)
    custo_anuncio = custo.custo_real * venda.unidades_kit
    imposto = imposto_venda(empresa, regras)
    resultados = []
    for canal_original in regras.canais:
        canal = _com_frete(canal_original, venda.frete_vendedor)
        avaliacoes = {
            cenario: analisar_preco(precos[canal.id], custo_anuncio, canal, imposto)
            for cenario, precos in venda.precos_avaliados.items()
            if precos.get(canal.id)
        }
        try:
            sugerido = preco_sugerido(custo_anuncio, canal, imposto, venda.margem)
            minimo = preco_minimo(custo_anuncio, canal, imposto)
            resultados.append(ResultadoCanal(canal.id, canal.nome, sugerido, minimo, avaliacoes))
        except SemPrecoViavel as erro:
            resultados.append(ResultadoCanal(canal.id, canal.nome, None, None, avaliacoes, str(erro)))
    return Simulacao(cotacao, custo, imposto, venda.unidades_kit, tuple(resultados))


def comparar(cotacoes: list[Cotacao], empresa: Empresa, regras: Regras, venda: Venda) -> Comparacao:
    """A melhor cotação é a de menor custo real: com o mesmo preço de venda ela dá
    a maior margem em todos os canais, e com a mesma margem, o menor preço."""
    if not 1 <= len(cotacoes) <= 3:
        raise ValueError("Compare de 1 a 3 cotações")
    simulacoes = tuple(simular(c, empresa, regras, venda) for c in cotacoes)
    melhor = min(range(len(simulacoes)), key=lambda i: simulacoes[i].custo.custo_real)
    return Comparacao(simulacoes, melhor)


def _com_frete(canal: Canal, frete: float | None) -> Canal:
    if frete is None:
        return canal
    # Frete informado vale onde o canal cobra frete do vendedor; faixas sem frete continuam sem.
    faixas = tuple(replace(f, frete=frete) if f.frete else f for f in canal.faixas)
    return replace(canal, faixas=faixas)


@dataclass(frozen=True)
class UnidadeVsKit:
    """Venda avulsa e venda em kit no mesmo canal, ambas por unidade.

    Usa o preço informado quando houver; sem ele, o preço sugerido para a margem pedida.
    """

    canal_id: str
    canal: str
    unidade: Precificacao | None
    kit_por_unidade: Precificacao | None
    preco_informado_unidade: bool
    preco_informado_kit: bool

    @property
    def ganho_por_unidade(self) -> float | None:
        if self.unidade is None or self.kit_por_unidade is None:
            return None
        return self.kit_por_unidade.lucro - self.unidade.lucro


def unidade_vs_kit(
    cotacao: Cotacao,
    empresa: Empresa,
    regras: Regras,
    margem: float,
    unidades_kit: int,
    preco_unidade: float | None = None,
    preco_kit: float | None = None,
    frete_kit: float | None = None,
) -> tuple[UnidadeVsKit, ...]:
    if unidades_kit < 2:
        raise ValueError("O kit precisa ter pelo menos 2 unidades")
    avulsa = simular(cotacao, empresa, regras, Venda(margem, 1, None, _em_todos(regras, preco_unidade)))
    kit = simular(cotacao, empresa, regras, Venda(margem, unidades_kit, frete_kit, _em_todos(regras, preco_kit)))
    return tuple(
        UnidadeVsKit(
            canal_id=u.canal_id,
            canal=u.canal,
            unidade=u.avaliacoes.get("informado", u.sugerido),
            kit_por_unidade=_por_unidade(k.avaliacoes.get("informado", k.sugerido), unidades_kit),
            preco_informado_unidade=bool(preco_unidade),
            preco_informado_kit=bool(preco_kit),
        )
        for u, k in zip(avulsa.canais, kit.canais)
    )


def _em_todos(regras: Regras, preco: float | None) -> dict[str, dict[str, float]]:
    return {"informado": {c.id: preco for c in regras.canais}} if preco else {}


def _por_unidade(p: Precificacao | None, unidades: int) -> Precificacao | None:
    if p is None:
        return None
    return Precificacao(
        canal=p.canal,
        preco=p.preco / unidades,
        custo=p.custo / unidades,
        comissao=p.comissao / unidades,
        tarifa_fixa=p.tarifa_fixa / unidades,
        frete=p.frete / unidades,
        imposto=p.imposto / unidades,
        lucro=p.lucro / unidades,
        margem=p.margem,
    )
