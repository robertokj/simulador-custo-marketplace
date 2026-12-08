"""Leitura do XML da NF-e (ou de um pedido no mesmo layout) e simulação item a item.

Aceita o arquivo autorizado (nfeProc), a NF-e sem protocolo e pedidos gerados no layout
da NF-e, mesmo sem o grupo de impostos. Valores por item seguem o rateio da própria nota.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .custo import UF_DESTINO, Cotacao, Custo, Regime
from .mva import opcoes_mva
from .regras import LinhaMVA, Regras
from .simulacao import Empresa, Simulacao, Venda, simular

# Resolução do Senado 13/2012: 4% para origens 1, 2, 3 e 8. Origens 6 e 7 (sem similar nacional) ficam fora.
ORIGENS_IMPORTADAS = {1, 2, 3, 8}
# ST já recolhida antes: o comprador não paga ST nem toma crédito.
CST_ST_RETIDO = {"60", "500"}
# CRT 1 = Simples Nacional, 4 = MEI. CRT 2 (excesso de sublimite) destaca ICMS como regime normal.
CRT_SIMPLES = {"1", "4"}
TOLERANCIA_CONFERENCIA = 0.05


class NotaInvalida(ValueError):
    pass


@dataclass(frozen=True)
class ItemNota:
    """Valores totais do item, como vêm na nota. Percentuais em fração."""

    numero: int
    codigo: str
    descricao: str
    ncm: str
    cest: str
    cfop: str
    unidade: str
    quantidade: float
    valor_produtos: float
    desconto: float = 0.0
    frete: float = 0.0
    seguro: float = 0.0
    outras: float = 0.0
    origem: int = 0
    cst: str = ""
    aliquota_icms: float | None = None
    icms: float = 0.0
    mva_st: float | None = None
    base_st: float = 0.0
    icms_st: float = 0.0
    ipi: float = 0.0
    credito_sn: float = 0.0
    tem_impostos: bool = False
    st_rateado: bool = False

    @property
    def importado(self) -> bool:
        return self.origem in ORIGENS_IMPORTADAS

    @property
    def st_retido(self) -> bool:
        return self.cst in CST_ST_RETIDO

    @property
    def valor_operacao(self) -> float:
        return self.valor_produtos - self.desconto + self.frete + self.seguro + self.outras


@dataclass(frozen=True)
class Nota:
    numero: str
    serie: str
    emissao: str
    chave: str
    fornecedor: str
    cnpj: str
    uf: str
    regime_fornecedor: Regime
    uf_destino: str
    itens: tuple[ItemNota, ...]
    valor_total: float
    autorizada: bool
    origem: str = "XML"
    avisos: tuple[str, ...] = ()
    icms_st_total: float = 0.0

    @property
    def tipo(self) -> str:
        return "NF-e autorizada" if self.autorizada else "Pedido ou NF-e sem protocolo"


def ler_documento(conteudo: bytes) -> Nota:
    """XML da NF-e ou PDF do DANFE, pelo conteúdo do arquivo."""
    from .danfe import eh_pdf, ler_danfe

    return ler_danfe(conteudo) if eh_pdf(conteudo) else ler_nfe(conteudo)


def ler_nfe(conteudo: bytes | str) -> Nota:
    texto = conteudo.decode("utf-8", errors="replace") if isinstance(conteudo, bytes) else conteudo
    if "<!DOCTYPE" in texto.upper() or "<!ENTITY" in texto.upper():
        raise NotaInvalida("XML com DOCTYPE ou ENTITY não é aceito")
    try:
        raiz = ET.fromstring(texto.lstrip("﻿").encode("utf-8"))
    except ET.ParseError as erro:
        raise NotaInvalida(f"XML inválido: {erro}") from erro
    for elemento in raiz.iter():
        elemento.tag = elemento.tag.split("}")[-1]

    inf = raiz if raiz.tag == "infNFe" else raiz.find(".//infNFe")
    if inf is None:
        raise NotaInvalida("O arquivo não está no layout da NF-e (falta o grupo infNFe)")
    emit = inf.find("emit")
    if emit is None:
        raise NotaInvalida("A nota não tem o grupo emit (fornecedor)")
    itens = tuple(_ler_item(det) for det in inf.findall("det"))
    if not itens:
        raise NotaInvalida("A nota não tem itens (grupo det)")

    total = _num(inf, "total/ICMSTot/vNF")
    if not total:
        total = sum(i.valor_operacao + i.ipi + i.icms_st for i in itens)
    return Nota(
        numero=_txt(inf, "ide/nNF"),
        serie=_txt(inf, "ide/serie"),
        emissao=(_txt(inf, "ide/dhEmi") or _txt(inf, "ide/dEmi"))[:10],
        chave=inf.get("Id", "").removeprefix("NFe"),
        fornecedor=_txt(emit, "xNome") or _txt(emit, "xFant") or "Fornecedor",
        cnpj=_txt(emit, "CNPJ") or _txt(emit, "CPF"),
        uf=(_txt(emit, "enderEmit/UF") or UF_DESTINO).upper(),
        regime_fornecedor=Regime.SIMPLES if _txt(emit, "CRT") in CRT_SIMPLES else Regime.PRESUMIDO,
        uf_destino=(_txt(inf, "dest/enderDest/UF") or UF_DESTINO).upper(),
        itens=itens,
        valor_total=total,
        autorizada=raiz.find(".//protNFe") is not None,
    )


def _ler_item(det: ET.Element) -> ItemNota:
    prod = det.find("prod")
    if prod is None:
        raise NotaInvalida(f"Item {det.get('nItem')} sem o grupo prod")
    quantidade = _num(prod, "qCom") or _num(prod, "qTrib")
    valor = _num(prod, "vProd") or quantidade * _num(prod, "vUnCom")
    if quantidade <= 0 or valor <= 0:
        raise NotaInvalida(f"Item {det.get('nItem')}: quantidade e valor precisam ser maiores que zero")

    icms = _grupo_icms(det)
    ipi = det.find("imposto/IPI/IPITrib")
    return ItemNota(
        numero=int(det.get("nItem") or 0),
        codigo=_txt(prod, "cProd"),
        descricao=_txt(prod, "xProd"),
        ncm=_txt(prod, "NCM"),
        cest=_txt(prod, "CEST"),
        cfop=_txt(prod, "CFOP"),
        unidade=_txt(prod, "uCom"),
        quantidade=quantidade,
        valor_produtos=valor,
        desconto=_num(prod, "vDesc"),
        frete=_num(prod, "vFrete"),
        seguro=_num(prod, "vSeg"),
        outras=_num(prod, "vOutro"),
        origem=int(_num(icms, "orig")) if icms is not None else 0,
        cst=(_txt(icms, "CST") or _txt(icms, "CSOSN")) if icms is not None else "",
        aliquota_icms=_pct_ou_none(icms, "pICMS"),
        icms=_num(icms, "vICMS"),
        mva_st=_pct_ou_none(icms, "pMVAST"),
        base_st=_num(icms, "vBCST"),
        icms_st=_num(icms, "vICMSST"),
        ipi=_num(ipi, "vIPI"),
        credito_sn=_num(icms, "pCredSN") / 100,
        tem_impostos=det.find("imposto") is not None,
    )


def _grupo_icms(det: ET.Element) -> ET.Element | None:
    grupo = det.find("imposto/ICMS")
    return grupo[0] if grupo is not None and len(grupo) else None


def _txt(no: ET.Element | None, caminho: str) -> str:
    if no is None:
        return ""
    achado = no.find(caminho)
    return (achado.text or "").strip() if achado is not None else ""


def _num(no: ET.Element | None, caminho: str) -> float:
    texto = _txt(no, caminho)
    if not texto:
        return 0.0
    if "," in texto and "." not in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError as erro:
        raise NotaInvalida(f"Valor não numérico em {caminho}: {texto}") from erro


def _pct_ou_none(no: ET.Element | None, caminho: str) -> float | None:
    return _num(no, caminho) / 100 if _txt(no, caminho) else None


@dataclass(frozen=True)
class SugestaoMVA:
    """MVA original proposta para o item e de onde ela veio.

    fonte: "tabela", "nota" (reconstituída da MVA ajustada da nota), "retido" (ST já recolhida),
    "sem ST" ou "escolher" (mais de uma opção na tabela, sem como decidir pela nota).
    """

    mva_original: float | None
    fonte: str
    opcoes: tuple[LinhaMVA, ...] = ()
    mva_da_nota: float | None = None


def mva_original_da_nota(item: ItemNota, nota: Nota, regras: Regras) -> float | None:
    """Desfaz o ajuste da MVA que o fornecedor aplicou na nota."""
    mva_aj = item.mva_st
    if mva_aj is None and item.base_st and item.icms_st:
        mva_aj = item.base_st / (item.valor_operacao + item.ipi) - 1
    if mva_aj is None:
        return None
    if nota.uf == UF_DESTINO:
        return mva_aj
    inter = regras.icms.interestadual_importado if item.importado else regras.icms.interestadual_nacional
    return (1 + mva_aj) * (1 - regras.icms.interna) / (1 - inter) - 1


def sugerir_mva(item: ItemNota, nota: Nota, regras: Regras) -> SugestaoMVA:
    if item.st_retido:
        return SugestaoMVA(None, "retido")
    opcoes = tuple(opcoes_mva(item.ncm, regras))
    if item.cest:
        mesmas = tuple(o for o in opcoes if _so_digitos(o.cest) == _so_digitos(item.cest))
        opcoes = mesmas or opcoes
    # ST rateado do total (PDF) mistura itens com MVAs diferentes: não serve para reconstituir a MVA.
    da_nota = None if item.st_rateado else mva_original_da_nota(item, nota, regras)
    distintas = {o.mva_original for o in opcoes}
    if len(distintas) == 1:
        return SugestaoMVA(opcoes[0].mva_original, "tabela", opcoes, da_nota)
    if opcoes:
        if da_nota is not None:
            perto = min(opcoes, key=lambda o: abs(o.mva_original - da_nota))
            if abs(perto.mva_original - da_nota) <= 0.005:
                return SugestaoMVA(perto.mva_original, "tabela", opcoes, da_nota)
        return SugestaoMVA(None, "escolher", opcoes, da_nota)
    if da_nota is not None:
        return SugestaoMVA(da_nota, "nota", (), da_nota)
    return SugestaoMVA(None, "sem ST")


def _so_digitos(texto: str) -> str:
    return "".join(c for c in texto if c.isdigit())


def cotacao_do_item(
    item: ItemNota, nota: Nota, mva_original: float | None, frete_extra: float = 0.0
) -> Cotacao:
    """Cotação por unidade a partir do item. frete_extra: total do item pago fora da nota (CT-e)."""
    q = item.quantidade
    base_ipi = item.valor_operacao
    return Cotacao(
        fornecedor=nota.fornecedor,
        uf=nota.uf,
        regime_fornecedor=nota.regime_fornecedor,
        preco=(item.valor_produtos - item.desconto) / q,
        ncm=item.ncm,
        importado=item.importado,
        ipi=item.ipi / base_ipi if base_ipi else 0.0,
        frete=(item.frete + frete_extra) / q,
        despesas=(item.seguro + item.outras) / q,
        mva_original=None if item.st_retido else mva_original,
        credito_icms_simples=item.credito_sn,
        st_retido_anteriormente=item.st_retido,
    )


def ratear_por_valor(nota: Nota, total: float) -> list[float]:
    base = sum(i.valor_produtos - i.desconto for i in nota.itens)
    if not total or not base:
        return [0.0] * len(nota.itens)
    return [total * (i.valor_produtos - i.desconto) / base for i in nota.itens]


@dataclass(frozen=True)
class Diferenca:
    imposto: str
    na_nota: float
    simulado: float

    @property
    def diferenca(self) -> float:
        return self.na_nota - self.simulado

    @property
    def confere(self) -> bool:
        return abs(self.diferenca) <= max(TOLERANCIA_CONFERENCIA, abs(self.simulado) * 0.005)


def conferir(item: ItemNota, nota: Nota, custo: Custo) -> tuple[Diferenca, ...]:
    """ICMS próprio, ICMS-ST e IPI da nota contra a simulação, nos totais do item.

    Pedido sem impostos não tem o que conferir. ICMS próprio só existe na nota de regime normal.
    """
    tem_valores = item.icms or item.icms_st or item.ipi
    if not item.tem_impostos or not (nota.autorizada or tem_valores):
        return ()
    q = item.quantidade
    linhas = []
    if nota.regime_fornecedor is not Regime.SIMPLES and not item.st_retido:
        linhas.append(Diferenca("ICMS próprio", item.icms, custo.icms_proprio * q))
    if not item.st_retido and not item.st_rateado:
        linhas.append(Diferenca("ICMS-ST", item.icms_st, custo.icms_st * q))
    linhas.append(Diferenca("IPI", item.ipi, custo.valor_ipi * q))
    return tuple(linhas)


@dataclass(frozen=True)
class SimulacaoItem:
    item: ItemNota
    mva: SugestaoMVA
    simulacao: Simulacao
    conferencia: tuple[Diferenca, ...]

    @property
    def custo_total(self) -> float:
        return self.simulacao.custo.custo_real * self.item.quantidade


@dataclass(frozen=True)
class SimulacaoNota:
    nota: Nota
    itens: tuple[SimulacaoItem, ...]
    pendentes: tuple[ItemNota, ...] = field(default_factory=tuple)

    @property
    def custo_total(self) -> float:
        return sum(i.custo_total for i in self.itens)

    @property
    def conferencia_total(self) -> tuple[Diferenca, ...]:
        """ICMS-ST no total, quando a nota não o detalha por item (PDF do DANFE)."""
        if not any(i.item.st_rateado for i in self.itens) or self.pendentes:
            return ()
        simulado = sum(i.simulacao.custo.icms_st * i.item.quantidade for i in self.itens)
        if not (self.nota.icms_st_total or (self.nota.autorizada and simulado)):
            return ()
        return (Diferenca("ICMS-ST (total da nota)", self.nota.icms_st_total, simulado),)


def simular_nota(
    nota: Nota,
    empresa: Empresa,
    regras: Regras,
    venda: Venda,
    mva_escolhida: dict[int, float | None] | None = None,
    frete_extra: float = 0.0,
) -> SimulacaoNota:
    """Custo real e preço por canal de cada item.

    mva_escolhida: por número do item, a MVA original decidida pelo usuário (None = sem ST).
    Itens com mais de uma opção de MVA e sem escolha ficam em pendentes.
    """
    mva_escolhida = mva_escolhida or {}
    resultados, pendentes = [], []
    for item, extra in zip(nota.itens, ratear_por_valor(nota, frete_extra)):
        sugestao = sugerir_mva(item, nota, regras)
        if item.numero in mva_escolhida:
            mva = mva_escolhida[item.numero]
        elif sugestao.fonte == "escolher":
            pendentes.append(item)
            continue
        else:
            mva = sugestao.mva_original
        cotacao = cotacao_do_item(item, nota, mva, extra)
        simulacao = simular(cotacao, empresa, regras, venda)
        resultados.append(SimulacaoItem(item, sugestao, simulacao, conferir(item, nota, simulacao.custo)))
    return SimulacaoNota(nota, tuple(resultados), tuple(pendentes))

