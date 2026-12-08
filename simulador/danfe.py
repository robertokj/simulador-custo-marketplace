"""Leitura do PDF do DANFE (ou de um pedido impresso no mesmo layout).

O DANFE não traz tudo o que o XML traz: frete, seguro, outras despesas e ICMS-ST vêm só no
total da nota e são rateados entre os itens. PDF digitalizado (imagem) não tem texto e é recusado.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass

from .custo import UF_DESTINO, Regime
from .nfe import ItemNota, Nota, NotaInvalida

MAX_PAGINAS = 30
UF_POR_CODIGO = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA", "22": "PI",
    "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE", "29": "BA", "31": "MG", "32": "ES",
    "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}
CST_COM_ST = {"10", "30", "70", "201", "202", "203"}
NUMERO_BR = r"\d{1,3}(?:\.\d{3})*,\d+"
LINHA_ITEM = re.compile(
    r"^(?P<codigo>\S+)\s+(?P<descricao>.*?)\s*(?P<ncm>\d{8})\s+(?P<cst>\d/?\d{2,3})\s+(?P<cfop>\d\.?\d{3})\s+"
    rf"(?P<unidade>[A-Za-z][\w.]{{0,5}})\s+(?P<numeros>(?:{NUMERO_BR}\s*)+)$"
)
AVISO_RATEIO = (
    "No PDF, frete, seguro, outras despesas e ICMS-ST vêm só no total da nota. O simulador distribuiu esses valores "
    "entre os itens e confere o ST no total. Para conferir item a item, use o XML."
)


@dataclass(frozen=True)
class _Celula:
    texto: str
    x0: float
    x1: float
    topo: float
    base: float


def eh_pdf(conteudo: bytes) -> bool:
    return conteudo.lstrip()[:5] == b"%PDF-"


def ler_danfe(conteudo: bytes) -> Nota:
    try:
        import pdfplumber
    except ImportError as erro:
        raise NotaInvalida("Leitura de PDF indisponível: instale o pdfplumber") from erro
    try:
        with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
            if len(pdf.pages) > MAX_PAGINAS:
                raise NotaInvalida(f"PDF com mais de {MAX_PAGINAS} páginas")
            paginas = [(p.extract_text() or "", p.extract_words(x_tolerance=1.5)) for p in pdf.pages]
    except NotaInvalida:
        raise
    except Exception as erro:
        raise NotaInvalida(f"PDF ilegível: {erro}") from erro
    texto = "\n".join(t for t, _ in paginas)
    if not texto.strip():
        raise NotaInvalida("O PDF não tem texto (parece digitalizado). Use o PDF gerado pelo sistema ou o XML")
    return _montar_nota(texto, paginas)


def _montar_nota(texto: str, paginas: list[tuple[str, list[dict]]]) -> Nota:
    itens_brutos = [i for t, _ in paginas for i in _itens_da_pagina(t)]
    if not itens_brutos:
        raise NotaInvalida(
            "Não encontrei a tabela de produtos no layout do DANFE (código, descrição, NCM, CST, CFOP, unidade, "
            "quantidade e valores). Envie o XML ou um PDF no layout padrão do DANFE"
        )
    normal = _normalizar(texto)
    totais, cabecalho = _valores_rotulados(paginas[0][1])
    chave = _chave(texto)
    uf = UF_POR_CODIGO.get(chave[:2], "") if chave else _uf_no_endereco(texto)
    simples = any(len(i["cst"]) == 3 for i in itens_brutos)
    itens = _ratear(itens_brutos, totais)
    total_nota = totais.get("total") or sum(i.valor_operacao + i.ipi for i in itens) + totais.get("icms_st", 0.0)
    return Nota(
        numero=str(int(chave[25:34])) if chave else _primeiro(r"N[º°O]\.?\s*:?\s*([\d.]+)", normal).replace(".", ""),
        serie=str(int(chave[22:25])) if chave else _primeiro(r"SERIE\s*:?\s*(\d+)", normal),
        emissao=_data_iso(cabecalho.get("emissao", "")),
        chave=chave,
        fornecedor=_emitente(texto),
        cnpj=chave[6:20] if chave else "",
        uf=uf,
        regime_fornecedor=Regime.SIMPLES if simples else Regime.PRESUMIDO,
        uf_destino=cabecalho.get("uf_destino") or UF_DESTINO,
        itens=itens,
        valor_total=total_nota,
        autorizada=bool(re.search(r"PROTOCOLO DE AUTORIZA\w*(?: DE USO)?\D{0,80}\d{15}", normal)),
        origem="PDF",
        avisos=(AVISO_RATEIO,) if any(totais.get(k) for k in ("frete", "seguro", "outras", "icms_st")) else (),
        icms_st_total=totais.get("icms_st", 0.0),
    )


def _itens_da_pagina(texto: str) -> list[dict]:
    itens: list[dict] = []
    dentro = False
    for linha in texto.splitlines():
        normal = _normalizar(linha)
        if not dentro:
            dentro = "NCM" in normal and ("CFOP" in normal or "CST" in normal)
            continue
        if "DADOS ADICIONAIS" in normal or "ISSQN" in normal:
            break
        achado = LINHA_ITEM.match(linha.strip())
        if achado:
            itens.append(_item_da_linha(achado))
        elif itens and linha.strip() and not re.search(NUMERO_BR, linha):
            itens[-1]["descricao"] = f"{itens[-1]['descricao']} {linha.strip()}".strip()
    return itens


def _item_da_linha(achado: re.Match) -> dict:
    numeros = [_br(n) for n in re.findall(NUMERO_BR, achado["numeros"])]
    if len(numeros) < 3:
        raise NotaInvalida(f"Item {achado['codigo']}: faltam quantidade, valor unitário e valor total")
    item = {
        "codigo": achado["codigo"],
        "descricao": achado["descricao"].strip(),
        "ncm": achado["ncm"],
        "origem": int(achado["cst"][0]),
        "cst": achado["cst"].replace("/", "")[1:],
        "cfop": achado["cfop"].replace(".", ""),
        "unidade": achado["unidade"],
        "quantidade": numeros[0],
        "valor_produtos": numeros[2],
        "desconto": 0.0, "icms": 0.0, "ipi": 0.0, "aliquota_icms": None, "base_icms": 0.0,
    }
    # Layout padrão: QUANT, V.UNIT, V.TOTAL, [V.DESC], BC ICMS, V.ICMS, V.IPI, ALÍQ.ICMS, ALÍQ.IPI.
    if len(numeros) >= 8:
        item.update(base_icms=numeros[-5], icms=numeros[-4], ipi=numeros[-3], aliquota_icms=numeros[-2] / 100)
        if len(numeros) >= 9:
            item["desconto"] = numeros[3]
    return item


def _ratear(brutos: list[dict], totais: dict[str, float]) -> tuple[ItemNota, ...]:
    valores = [b["valor_produtos"] - b["desconto"] for b in brutos]
    base = sum(valores) or 1.0
    sem_desconto_no_item = not any(b["desconto"] for b in brutos)

    def parte(chave: str, peso: float, total_peso: float) -> float:
        return totais.get(chave, 0.0) * peso / total_peso if total_peso else 0.0

    # A base do ICMS do item já inclui o frete, o seguro e as outras despesas rateados pelo emissor.
    acessorias = [max(b["base_icms"] - v, 0.0) for b, v in zip(brutos, valores)]
    total_acessorias = sum(totais.get(k, 0.0) for k in ("frete", "seguro", "outras"))
    if total_acessorias and abs(sum(acessorias) - total_acessorias) <= 0.01 * len(brutos):
        pesos_acessorias, base_acessorias = acessorias, sum(acessorias)
    else:
        pesos_acessorias, base_acessorias = valores, base

    com_st = [i for i, b in enumerate(brutos) if b["cst"] in CST_COM_ST] or list(range(len(brutos)))
    peso_st = {i: valores[i] + brutos[i]["ipi"] for i in com_st}
    soma_st = sum(peso_st.values())
    itens = []
    for i, b in enumerate(brutos):
        desconto = parte("desconto", b["valor_produtos"], sum(x["valor_produtos"] for x in brutos)) if sem_desconto_no_item else b["desconto"]
        itens.append(ItemNota(
            numero=i + 1,
            codigo=b["codigo"],
            descricao=b["descricao"],
            ncm=b["ncm"],
            cest="",
            cfop=b["cfop"],
            unidade=b["unidade"],
            quantidade=b["quantidade"],
            valor_produtos=b["valor_produtos"],
            desconto=desconto,
            frete=parte("frete", pesos_acessorias[i], base_acessorias),
            seguro=parte("seguro", pesos_acessorias[i], base_acessorias),
            outras=parte("outras", pesos_acessorias[i], base_acessorias),
            origem=b["origem"],
            cst=b["cst"],
            aliquota_icms=b["aliquota_icms"],
            icms=b["icms"],
            base_st=parte("base_st", peso_st.get(i, 0.0), soma_st),
            icms_st=parte("icms_st", peso_st.get(i, 0.0), soma_st),
            ipi=b["ipi"],
            tem_impostos=True,
            st_rateado=True,
        ))
    return tuple(itens)


def _valores_rotulados(palavras: list[dict]) -> tuple[dict[str, float], dict[str, str]]:
    """Valores dos quadros do DANFE: o rótulo fica no alto do quadro e o valor logo abaixo."""
    linhas = _linhas(palavras)
    totais: dict[str, float] = {}
    cabecalho: dict[str, str] = {}
    depois_destinatario = False
    for n, celulas in enumerate(linhas):
        textos = [_normalizar(c.texto) for c in celulas]
        if any("DESTINATARIO" in t for t in textos):
            depois_destinatario = True
        if any("DADOS DO PRODUTO" in t for t in textos):
            break
        abaixo = [c for l in linhas[n + 1:n + 3] for c in l if 0 < c.topo - celulas[0].base < 25]
        for k, (rotulo, texto) in enumerate(zip(celulas, textos)):
            fim = celulas[k + 1].x0 - 3 if k + 1 < len(celulas) else float("inf")
            valores = [c.texto for c in abaixo if rotulo.x0 - 3 <= c.x0 and c.x1 <= fim + 3]
            if not valores:
                continue
            chave = _chave_total(texto)
            numero = next((v for v in valores if re.fullmatch(NUMERO_BR, v)), None)
            if chave and numero is not None and chave not in totais:
                totais[chave] = _br(numero)
            elif texto.startswith(("DATA DA EMISSAO", "DATA DE EMISSAO")) and "emissao" not in cabecalho:
                cabecalho["emissao"] = valores[0]
            elif texto == "UF" and depois_destinatario and "uf_destino" not in cabecalho:
                cabecalho["uf_destino"] = valores[0][:2].upper()
    return totais, cabecalho


def _chave_total(t: str) -> str | None:
    st = "SUBST" in t or re.search(r"\bS\.?\s?T\.?(\s|$)", t) is not None
    if "BASE" in t and "ICMS" in t:
        return "base_st" if st else "base_icms"
    if "ICMS" in t and st:
        return "icms_st"
    if re.match(r"(VALOR|V\.)\s*(DO\s+)?ICMS$", t):
        return "icms"
    if "TOTAL DA NOTA" in t:
        return "total"
    if "TOTAL" in t and "PRODUTOS" in t:
        return "produtos"
    if "FRETE" in t and "CONTA" not in t and "MODALIDADE" not in t:
        return "frete"
    if "SEGURO" in t:
        return "seguro"
    if "DESCONTO" in t:
        return "desconto"
    if "OUTRAS DESPESAS" in t:
        return "outras"
    if "IPI" in t and ("TOTAL" in t or re.match(r"(VALOR|V\.)\s*(DO\s+)?IPI$", t)) and "DEVOL" not in t:
        return "ipi"
    return None


def _linhas(palavras: list[dict]) -> list[list[_Celula]]:
    linhas: list[list[dict]] = []
    for p in sorted(palavras, key=lambda p: (round(p["top"]), p["x0"])):
        if linhas and abs(linhas[-1][0]["top"] - p["top"]) <= 2:
            linhas[-1].append(p)
        else:
            linhas.append([p])
    resultado = []
    for linha in linhas:
        celulas: list[list[dict]] = []
        for p in sorted(linha, key=lambda p: p["x0"]):
            if celulas and p["x0"] - celulas[-1][-1]["x1"] <= 4:
                celulas[-1].append(p)
            else:
                celulas.append([p])
        resultado.append([
            _Celula(" ".join(w["text"] for w in c), c[0]["x0"], c[-1]["x1"], min(w["top"] for w in c), max(w["bottom"] for w in c))
            for c in celulas
        ])
    return resultado


def _chave(texto: str) -> str:
    for achado in re.finditer(r"(?:\d{4}[ .]?){10}\d{4}", texto):
        digitos = re.sub(r"\D", "", achado.group())
        if len(digitos) == 44 and digitos[:2] in UF_POR_CODIGO and digitos[20:22] in ("55", "65"):
            return digitos
    return ""


def _emitente(texto: str) -> str:
    achado = re.search(r"RECEBEMOS DE\s+(.+?)\s+OS PRODUTOS", texto, re.IGNORECASE | re.DOTALL)
    if achado:
        return " ".join(achado.group(1).split())
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    for n, linha in enumerate(linhas[:-1]):
        if "EMITENTE" in _normalizar(linha):
            return linhas[n + 1]
    return "Fornecedor"


def _uf_no_endereco(texto: str) -> str:
    topo = _normalizar(texto).split("DESTINATARIO")[0]
    achados = re.findall(r"[-/]\s*([A-Z]{2})\b", topo)
    return next((uf for uf in achados if uf in UF_POR_CODIGO.values()), "")


def _primeiro(padrao: str, texto: str) -> str:
    achado = re.search(padrao, texto)
    return achado.group(1) if achado else ""


def _data_iso(texto: str) -> str:
    achado = re.search(r"(\d{2})/(\d{2})/(\d{4})", texto)
    return f"{achado[3]}-{achado[2]}-{achado[1]}" if achado else ""


def _br(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.upper().split())
