"""Busca de MVA por NCM na tabela de substituição tributária do Paraná."""

from __future__ import annotations

from .regras import LinhaMVA, Regras


class EscolhaNecessaria(ValueError):
    """O NCM tem mais de uma opção na tabela e nenhuma foi escolhida."""

    def __init__(self, opcoes: list[LinhaMVA]):
        self.opcoes = opcoes
        super().__init__(f"NCM com {len(opcoes)} opções de MVA: escolha uma")


def opcoes_mva(ncm: str, regras: Regras) -> list[LinhaMVA]:
    """Linhas cujo NCM da tabela é prefixo do NCM do produto.

    A tabela usa posições (8544) ou subposições (850440x) que cobrem vários códigos de 8 dígitos.
    """
    digitos = "".join(c for c in ncm if c.isdigit())
    if not digitos:
        return []
    return [linha for linha in regras.mva if digitos.startswith(linha.ncm)]


def resolver_mva(
    ncm: str,
    regras: Regras,
    cest_escolhido: str | None = None,
    mva_manual: float | None = None,
) -> float | None:
    """MVA original (fração) a usar na cotação, ou None quando o produto não tem ST.

    A MVA manual prevalece sobre a tabela. Com várias opções, exige o CEST escolhido.
    """
    if mva_manual is not None:
        return mva_manual
    opcoes = opcoes_mva(ncm, regras)
    if not opcoes:
        return None
    if cest_escolhido is not None:
        for linha in opcoes:
            if linha.cest == cest_escolhido:
                return linha.mva_original
        raise ValueError(f"CEST {cest_escolhido} não é opção para o NCM {ncm}")
    if len({(l.cest, l.mva_original) for l in opcoes}) > 1:
        raise EscolhaNecessaria(opcoes)
    return opcoes[0].mva_original
