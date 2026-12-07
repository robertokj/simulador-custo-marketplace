"""Leitura das tabelas de regras em regras/.

Os arquivos guardam percentuais em % (19.5); aqui tudo vira fração (0.195).
Todo arquivo precisa de data de referência e fonte, que a interface exibe.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

PASTA_PADRAO = Path(__file__).resolve().parent.parent / "regras"


class RegrasInvalidas(ValueError):
    pass


@dataclass(frozen=True)
class Referencia:
    arquivo: str
    data_referencia: str
    fonte: str


@dataclass(frozen=True)
class AliquotasIcms:
    interna: float
    interestadual_nacional: float
    interestadual_importado: float


@dataclass(frozen=True)
class FaixaSimples:
    rbt12_ate: float
    aliquota_nominal: float
    parcela_deduzir: float


@dataclass(frozen=True)
class LinhaMVA:
    ncm: str
    cest: str
    descricao: str
    mva_original: float
    segmento: str
    fonte: str


@dataclass(frozen=True)
class FaixaCanal:
    ate: float | None
    comissao: float
    tarifa_fixa: float
    frete: float


@dataclass(frozen=True)
class Canal:
    id: str
    nome: str
    faixas: tuple[FaixaCanal, ...]
    observacao: str = ""


@dataclass(frozen=True)
class Regras:
    icms: AliquotasIcms
    pis_cofins: float
    simples: tuple[FaixaSimples, ...]
    mva: tuple[LinhaMVA, ...]
    canais: tuple[Canal, ...]
    referencias: tuple[Referencia, ...]

    def canal(self, canal_id: str) -> Canal:
        for canal in self.canais:
            if canal.id == canal_id:
                return canal
        raise KeyError(f"Canal não cadastrado: {canal_id}")


def carregar_regras(pasta: Path | str = PASTA_PADRAO) -> Regras:
    pasta = Path(pasta)
    referencias: list[Referencia] = []

    icms_doc = _ler_yaml(pasta / "icms_pr.yaml", referencias)
    icms = AliquotasIcms(
        interna=_pct(icms_doc["aliquota_interna"]),
        interestadual_nacional=_pct(icms_doc["interestadual_nacional"]),
        interestadual_importado=_pct(icms_doc["interestadual_importado"]),
    )

    pis_doc = _ler_yaml(pasta / "pis_cofins.yaml", referencias)
    pis_cofins = _pct(pis_doc["pis"]) + _pct(pis_doc["cofins"])

    simples_linhas = _ler_csv(pasta / "simples_anexo1.csv", referencias)
    simples = tuple(
        FaixaSimples(
            rbt12_ate=float(l["rbt12_ate"]),
            aliquota_nominal=_pct(l["aliquota_nominal"]),
            parcela_deduzir=float(l["parcela_deduzir"]),
        )
        for l in sorted(simples_linhas, key=lambda l: float(l["rbt12_ate"]))
    )

    mva = tuple(
        LinhaMVA(
            ncm=_so_digitos(l["ncm"]),
            cest=l["cest"],
            descricao=l["descricao"],
            mva_original=_pct(l["mva_original"]),
            segmento=l["segmento"],
            fonte=l["fonte"],
        )
        for l in _ler_csv(pasta / "mva_pr.csv", referencias)
    )

    canais_doc = _ler_yaml(pasta / "canais.yaml", referencias, por_item="canais")
    canais = tuple(_montar_canal(c) for c in canais_doc["canais"])

    return Regras(icms, pis_cofins, simples, mva, canais, tuple(referencias))


def _montar_canal(doc: dict) -> Canal:
    faixas = tuple(
        FaixaCanal(
            ate=None if f["ate"] is None else float(f["ate"]),
            comissao=_pct(f["comissao"]),
            tarifa_fixa=float(f["tarifa_fixa"]),
            frete=float(f["frete"]),
        )
        for f in doc["faixas"]
    )
    limites = [f.ate for f in faixas]
    if limites[-1] is not None or None in limites[:-1] or limites[:-1] != sorted(limites[:-1]):
        raise RegrasInvalidas(
            f"Canal {doc['id']}: faixas devem estar em ordem crescente e só a última sem limite"
        )
    return Canal(doc["id"], doc["nome"], faixas, doc.get("observacao", ""))


def _ler_yaml(caminho: Path, referencias: list[Referencia], por_item: str | None = None) -> dict:
    with open(caminho, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    blocos = doc[por_item] if por_item else [doc]
    for bloco in blocos:
        nome = f"{caminho.name} ({bloco['nome']})" if por_item else caminho.name
        referencias.append(_referencia(nome, bloco))
    return doc


def _ler_csv(caminho: Path, referencias: list[Referencia]) -> list[dict]:
    with open(caminho, encoding="utf-8", newline="") as f:
        linhas = list(csv.DictReader(f))
    if not linhas:
        raise RegrasInvalidas(f"{caminho.name} está vazio")
    datas = sorted({l.get("data_referencia") or "" for l in linhas})
    fontes = sorted({l.get("fonte") or "" for l in linhas})
    referencias.append(_referencia(caminho.name, {"data_referencia": datas[-1], "fonte": "; ".join(fontes)}))
    return linhas


def _referencia(nome: str, bloco: dict) -> Referencia:
    data, fonte = bloco.get("data_referencia"), bloco.get("fonte")
    if not data or not fonte:
        raise RegrasInvalidas(f"{nome}: informe data_referencia e fonte")
    if isinstance(data, date):
        data = data.isoformat()
    return Referencia(nome, str(data), str(fonte))


def _pct(valor) -> float:
    return float(valor) / 100


def _so_digitos(texto: str) -> str:
    return "".join(c for c in texto if c.isdigit())
