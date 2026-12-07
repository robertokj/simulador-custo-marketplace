"""Alíquota efetiva do Simples Nacional, Anexo I (comércio)."""

from __future__ import annotations

from .regras import Regras


class ForaDoSimples(ValueError):
    pass


def aliquota_efetiva_simples(rbt12: float, regras: Regras) -> float:
    """Fração sobre a receita, a partir do faturamento bruto dos últimos 12 meses."""
    if rbt12 <= 0:
        # Empresa em início de atividade paga a alíquota nominal da primeira faixa.
        return regras.simples[0].aliquota_nominal
    for faixa in regras.simples:
        if rbt12 <= faixa.rbt12_ate:
            return (rbt12 * faixa.aliquota_nominal - faixa.parcela_deduzir) / rbt12
    raise ForaDoSimples(f"RBT12 de R$ {rbt12:,.2f} passa do limite do Simples Nacional")
