"""Interface Streamlit do simulador. Execute com: streamlit run app.py"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd
import streamlit as st

from simulador import Cotacao, Empresa, Regime, Venda, carregar_regras, comparar, opcoes_mva, unidade_vs_kit
from simulador.nfe import NotaInvalida, ler_documento, simular_nota, sugerir_mva
from simulador.simples import ForaDoSimples, aliquota_efetiva_simples

PASTA_EXEMPLOS = Path(__file__).resolve().parent / "exemplos"

UFS = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
    "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]
REGIMES = list(Regime)


def brl(valor: float | None) -> str:
    if valor is None:
        return "-"
    if abs(valor) < 0.005:
        valor = 0.0
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def pct(valor: float | None) -> str:
    return "-" if valor is None else f"{valor * 100:.2f}%".replace(".", ",")


def pontos(valor: float) -> str:
    return f"{valor * 100:.2f} p.p.".replace(".", ",", 1)


@st.cache_resource
def regras_carregadas():
    return carregar_regras()


def painel_empresa(regras) -> Empresa | None:
    st.sidebar.header("Empresa")
    regime = st.sidebar.radio("Regime tributário", REGIMES, format_func=lambda r: r.value, key="regime")
    if regime is Regime.SIMPLES:
        rbt12 = st.sidebar.number_input("Faturamento dos últimos 12 meses (RBT12)", 0.0, step=10_000.0, value=600_000.0)
        try:
            aliquota = aliquota_efetiva_simples(rbt12, regras)
        except ForaDoSimples as erro:
            st.sidebar.error(str(erro))
            return None
        st.sidebar.caption(f"Alíquota efetiva do Simples (Anexo I): **{pct(aliquota)}**")
        empresa = Empresa(regime, rbt12=rbt12)
    else:
        aliquota = st.sidebar.number_input("Impostos sobre a venda (%)", 0.0, 60.0, 11.33, step=0.1) / 100
        st.sidebar.caption("Some ICMS, PIS, Cofins, IRPJ e CSLL que incidem sobre a receita.")
        empresa = Empresa(regime, aliquota_venda=aliquota)
    return empresa


@dataclass(frozen=True)
class Kit:
    unidades: int
    preco: float
    frete: float | None


def painel_venda() -> tuple[float, float, Kit | None]:
    st.sidebar.header("Venda")
    margem = st.sidebar.number_input("Margem desejada (% do preço de venda)", 0.0, 90.0, 15.0, step=1.0) / 100
    meu_preco = st.sidebar.number_input(
        "Meu preço de venda (R$)", 0.0, step=1.0, key="meu_preco",
        help="Comparado com o preço sugerido em todos os canais. Deixe 0 para ver só a sugestão.",
    )
    if not st.sidebar.checkbox("Venda por kit", key="venda_kit"):
        return margem, meu_preco, None
    unidades = st.sidebar.number_input("Unidades no kit", 2, 100, 5, step=1, key="kit")
    preco_kit = st.sidebar.number_input(
        "Meu preço para o kit (R$)", 0.0, step=1.0, key="preco_kit",
        help="Deixe 0 para usar o preço sugerido do kit.",
    )
    frete = None
    if st.sidebar.checkbox("Informar o frete do kit", help="O kit pesa mais que a unidade."):
        frete = st.sidebar.number_input(
            "Frete pago pelo vendedor no kit (R$)", 0.0, step=1.0, value=30.0,
            help="Substitui o frete da tabela nos canais que cobram frete do vendedor (Mercado Livre acima de R$ 79).",
        )
    return margem, meu_preco, Kit(int(unidades), preco_kit, frete)


def painel_regras(regras) -> None:
    with st.sidebar.expander("Regras usadas (data e fonte)"):
        for ref in regras.referencias:
            st.markdown(f"**{ref.arquivo}**: {ref.data_referencia}  \n{ref.fonte}")


EXEMPLOS = [("SP", 100.0, 0.0), ("SC", 94.0, 4.5), ("PR", 108.0, 0.0)]


def formulario_cotacao(i: int, regras, regime_empresa: Regime) -> Cotacao | None:
    k = f"c{i}_"
    uf_exemplo, preco_exemplo, frete_exemplo = EXEMPLOS[i]
    fornecedor = st.text_input("Fornecedor", f"Fornecedor {i + 1}", key=k + "forn")
    uf = st.selectbox("UF do fornecedor", UFS, index=UFS.index(uf_exemplo), key=k + "uf")
    regime_forn = st.selectbox("Regime do fornecedor", REGIMES, index=1, format_func=lambda r: r.value, key=k + "rf")
    preco = st.number_input("Preço unitário (R$)", 0.0, step=1.0, value=preco_exemplo, key=k + "preco")
    ncm = st.text_input("NCM", "8544.42.00", key=k + "ncm")
    importado = st.radio("Origem", ["Nacional", "Importado"], horizontal=True, key=k + "orig") == "Importado"
    ipi = st.number_input("IPI (%)", 0.0, 100.0, 0.0, step=0.5, key=k + "ipi") / 100
    frete = st.number_input("Frete por unidade (R$)", 0.0, step=0.5, value=frete_exemplo, key=k + "frete")
    despesas = st.number_input("Outras despesas por unidade (R$)", 0.0, step=0.5, key=k + "desp")

    credito_sn = 0.0
    if regime_forn is Regime.SIMPLES and regime_empresa is not Regime.SIMPLES:
        credito_sn = st.number_input("Crédito de ICMS informado na nota (%)", 0.0, 10.0, 0.0, step=0.1, key=k + "csn") / 100

    mva = escolher_mva(k, ncm, regras)
    if mva is False:
        return None
    return Cotacao(fornecedor, uf, regime_forn, preco, ncm, importado, ipi, frete, despesas, mva, credito_sn)


def escolher_mva(k: str, ncm: str, regras) -> float | None | bool:
    """MVA original escolhida, None quando não há ST, ou False enquanto falta escolher."""
    opcoes = opcoes_mva(ncm, regras)
    manual = st.checkbox("Informar MVA manualmente", key=k + "manual")
    if manual:
        return st.number_input("MVA original (%)", 0.0, 500.0, 40.0, step=0.5, key=k + "mvam") / 100
    if not opcoes:
        st.info("NCM fora da tabela de ST do Paraná: calculado sem ST. Se houver ST, informe a MVA.")
        return None
    rotulos = [f"CEST {o.cest} | {o.segmento}: {o.descricao} (MVA {pct(o.mva_original)})" for o in opcoes]
    if len(opcoes) == 1:
        st.success(f"Tem ST. {rotulos[0]}")
        return opcoes[0].mva_original
    escolha = st.selectbox(
        "Este NCM tem mais de uma opção na tabela. Escolha:", range(len(opcoes)),
        index=None, format_func=lambda j: rotulos[j], key=k + "cest", placeholder="Escolha a opção",
    )
    if escolha is None:
        st.warning("Escolha a opção de MVA para calcular esta cotação.")
        return False
    return opcoes[escolha].mva_original


def precos_concorrente(regras) -> dict[str, float]:
    with st.expander("Modo inverso: preço do concorrente por canal"):
        st.caption("Informe o preço praticado pelo concorrente para ver sua margem real. Deixe 0 para ignorar.")
        colunas = st.columns(len(regras.canais))
        return {
            canal.id: col.number_input(canal.nome, 0.0, step=1.0, key="conc_" + canal.id)
            for col, canal in zip(colunas, regras.canais)
        }


def tabela_custos(comparacao) -> pd.DataFrame:
    linhas = {}
    for i, s in enumerate(comparacao.simulacoes):
        c = s.custo
        nome = s.cotacao.fornecedor + (" (melhor)" if i == comparacao.melhor else "")
        linhas[nome] = {
            "Preço da cotação": brl(s.cotacao.preco),
            "Alíquota ICMS da operação": pct(c.aliquota_icms),
            "ICMS próprio": brl(c.icms_proprio),
            "Tem ST": "Sim" if c.tem_st else "Não",
            "MVA ajustada": pct(c.mva_ajustada),
            "Base do ST": brl(c.base_st) if c.tem_st else "-",
            "ICMS-ST": brl(c.icms_st),
            "IPI": brl(c.valor_ipi),
            "Crédito de ICMS": brl(c.credito_icms),
            "Crédito de PIS/Cofins": brl(c.credito_pis_cofins),
            "Custo real por unidade": brl(c.custo_real),
        }
    return pd.DataFrame(linhas)


def tabela_canais(comparacao, cenarios: list[str]) -> pd.DataFrame:
    linhas = []
    for i, s in enumerate(comparacao.simulacoes):
        for r in s.canais:
            linha = {
                "Cotação": s.cotacao.fornecedor + (" (melhor)" if i == comparacao.melhor else ""),
                "Canal": r.canal,
                "Preço sugerido": brl(r.sugerido.preco) if r.sugerido else r.erro,
                "Lucro sugerido": brl(r.sugerido.lucro) if r.sugerido else "-",
                "Preço mínimo sem prejuízo": brl(r.preco_minimo),
            }
            for cenario in cenarios:
                avaliacao = r.avaliacoes.get(cenario)
                linha[f"Margem ({cenario})"] = pct(avaliacao.margem) if avaliacao else "-"
                linha[f"Lucro ({cenario})"] = brl(avaliacao.lucro) if avaliacao else "-"
            linhas.append(linha)
    return pd.DataFrame(linhas)


def tabela_detalhe(simulacao) -> pd.DataFrame:
    """Sugestão e preços informados lado a lado, com todos os descontos de cada canal."""
    linhas = []
    for r in simulacao.canais:
        cenarios = ([("Sugerido", r.sugerido)] if r.sugerido else []) + list(r.avaliacoes.items())
        for nome, p in cenarios:
            diferenca = p.lucro - r.sugerido.lucro if r.sugerido and nome != "Sugerido" else None
            linhas.append({
                "Canal": r.canal,
                "Cenário": nome,
                "Preço": brl(p.preco),
                "Comissão": brl(p.comissao),
                "Tarifa fixa": brl(p.tarifa_fixa),
                "Frete vendedor": brl(p.frete),
                "Imposto": brl(p.imposto),
                "Custo do produto": brl(p.custo),
                "Lucro": brl(p.lucro),
                "Margem": pct(p.margem),
                "Lucro por unidade": brl(p.lucro / simulacao.unidades_kit),
                "Lucro vs sugerido": brl(diferenca) if diferenca is not None else "-",
            })
    return pd.DataFrame(linhas)


def tabela_kit(linha, unidades: int) -> pd.DataFrame:
    """Um canal: indicadores nas linhas, venda avulsa e kit nas colunas."""
    u, k = linha.unidade, linha.kit_por_unidade
    if u is None or k is None:
        return pd.DataFrame({"Aviso": ["Sem preço viável neste canal"]})

    def encargos(p):
        return p.comissao + p.tarifa_fixa + p.frete + p.imposto

    indicadores = [
        ("Preço por unidade", u.preco, k.preco, brl),
        ("Custo por unidade", u.custo, k.custo, brl),
        ("Encargos por unidade", encargos(u), encargos(k), brl),
        ("Lucro por unidade", u.lucro, k.lucro, brl),
        ("Margem", u.margem, k.margem, pct),
        ("Lucro total do anúncio", u.lucro, k.lucro * unidades, brl),
    ]
    return pd.DataFrame(
        {
            "Unidade": [fmt(a) for _, a, _, fmt in indicadores],
            f"Kit de {unidades}": [fmt(b) for _, _, b, fmt in indicadores],
            "Diferença (kit − unidade)": [
                "" if nome == "Lucro total do anúncio"
                else pontos(b - a) if nome == "Margem"
                else fmt(b - a)
                for nome, a, b, fmt in indicadores
            ],
        },
        index=[nome for nome, *_ in indicadores],
    )


def main() -> None:
    st.set_page_config(page_title="Simulador de custo e preço de venda", layout="wide")
    regras = regras_carregadas()
    st.title("Simulador de custo de compra e preço de venda")
    datas = sorted({r.data_referencia for r in regras.referencias})
    st.warning(
        "Resultado de simulação. Confirme com o seu contador antes da compra. "
        f"Regras com data de referência de {datas[0]} a {datas[-1]} (detalhes na barra lateral). Destino: Paraná."
    )

    empresa = painel_empresa(regras)
    margem, meu_preco, kit = painel_venda()
    painel_regras(regras)
    if empresa is None:
        return

    modo = st.radio(
        "O que simular", ["Cotações", "NF-e ou pedido (XML ou PDF)"], horizontal=True, key="modo",
        help="Cotações: digite até 3 ofertas. NF-e ou pedido: suba o XML e veja custo e preço de cada item.",
    )
    if modo == "Cotações":
        pagina_cotacoes(empresa, regras, margem, meu_preco, kit)
    else:
        pagina_nota(empresa, regras, margem)

    with st.expander("Observações dos canais"):
        for canal in regras.canais:
            st.markdown(f"**{canal.nome}**: {canal.observacao}")


def pagina_cotacoes(empresa: Empresa, regras, margem: float, meu_preco: float, kit: Kit | None) -> None:
    quantidade = st.radio("Cotações a comparar", [1, 2, 3], index=1, horizontal=True)
    colunas = st.columns(quantidade)
    cotacoes = []
    for i, col in enumerate(colunas):
        with col:
            st.subheader(f"Cotação {i + 1}")
            cotacoes.append(formulario_cotacao(i, regras, empresa.regime))

    meus = {canal.id: meu_preco for canal in regras.canais}
    concorrente = precos_concorrente(regras)
    if any(c is None for c in cotacoes):
        return

    avaliados = {nome: precos for nome, precos in [("Meu preço", meus), ("Concorrente", concorrente)] if any(precos.values())}
    venda = Venda(margem, 1, None, avaliados)
    comparacao = comparar(cotacoes, empresa, regras, venda)
    melhor = comparacao.simulacoes[comparacao.melhor]
    if quantidade > 1:
        st.success(
            f"Melhor opção: **{melhor.cotacao.fornecedor}**, custo real de {brl(melhor.custo.custo_real)} por unidade."
        )

    st.subheader("Custo real por unidade")
    st.table(tabela_custos(comparacao))

    st.subheader(f"Preço por canal: venda da unidade, margem de {pct(margem)}, imposto de {pct(melhor.imposto_venda)}")
    st.dataframe(tabela_canais(comparacao, list(avaliados)), width="stretch", hide_index=True)

    st.subheader("Detalhe por canal: sugerido x meu preço")
    nomes = [s.cotacao.fornecedor for s in comparacao.simulacoes]
    escolhida = st.selectbox("Cotação", range(len(nomes)), index=comparacao.melhor, format_func=lambda i: nomes[i]) if len(nomes) > 1 else 0
    if not avaliados:
        st.caption("Informe seu preço na barra lateral para comparar com a sugestão.")
    st.dataframe(tabela_detalhe(comparacao.simulacoes[escolhida]), width="stretch", hide_index=True)

    if kit:
        st.subheader(f"Unidade x kit de {kit.unidades}: custo e lucro por unidade")
        origem_unidade = "meu preço" if meu_preco else "preço sugerido"
        origem_kit = "meu preço do kit" if kit.preco else "preço sugerido do kit"
        st.caption(
            f"Cotação: {nomes[escolhida]}. Unidade pelo {origem_unidade}; kit pelo {origem_kit}. "
            "Encargos = comissão + tarifa fixa + frete do vendedor + imposto. O kit paga uma tarifa fixa e um frete."
        )
        linhas = unidade_vs_kit(
            cotacoes[escolhida], empresa, regras, margem, kit.unidades,
            preco_unidade=meu_preco or None, preco_kit=kit.preco or None, frete_kit=kit.frete,
        )
        for aba, linha in zip(st.tabs([l.canal for l in linhas]), linhas):
            with aba:
                st.table(tabela_kit(linha, kit.unidades))


FONTES_MVA = {
    "tabela": "Tabela de ST do PR",
    "nota": "Reconstituída da nota (NCM fora da tabela)",
    "retido": "ST já retida antes (CST 60 / CSOSN 500)",
    "sem ST": "Sem ST",
    "escolher": "Escolha: mais de uma opção na tabela",
}


def ler_xml_da_tela() -> tuple[bytes, str] | None:
    arquivo = st.file_uploader(
        "XML ou PDF da NF-e de compra, ou do pedido no layout da NF-e", type=["xml", "pdf"], key="xml_nota",
        help="XML: nota autorizada, NF-e sem protocolo ou pedido no mesmo layout. "
        "PDF: DANFE ou pedido impresso no layout do DANFE, gerado pelo sistema (PDF digitalizado não tem texto).",
    )
    if arquivo is not None:
        return arquivo.getvalue(), arquivo.name
    exemplos = sorted([*PASTA_EXEMPLOS.glob("*.xml"), *PASTA_EXEMPLOS.glob("*.pdf")])
    escolha = st.selectbox(
        "Ou use um arquivo de exemplo (fictício)", [None, *exemplos], key="xml_exemplo",
        format_func=lambda p: "Nenhum" if p is None else p.name,
    )
    return (escolha.read_bytes(), escolha.name) if escolha else None


def escolher_mva_itens(nota, regras, chave: str) -> dict[int, float | None]:
    """MVA original por item, editável. Item com várias opções e sem valor fica pendente."""
    sugestoes = {i.numero: sugerir_mva(i, nota, regras) for i in nota.itens}
    base = pd.DataFrame([
        {
            "Item": i.numero,
            "Produto": i.descricao,
            "NCM": i.ncm,
            "CST/CSOSN": i.cst or "-",
            "Situação": FONTES_MVA[sugestoes[i.numero].fonte],
            "MVA original na nota (%)": _pct_num(sugestoes[i.numero].mva_da_nota),
            "MVA original (%)": _pct_num(sugestoes[i.numero].mva_original),
        }
        for i in nota.itens
    ])
    st.caption(
        "A MVA vem da tabela de ST do Paraná pelo NCM. Corrija na coluna **MVA original (%)** se precisar; "
        "deixe vazia para calcular sem ST. A MVA da nota é a ajustada pelo fornecedor, convertida de volta para a original."
    )
    editada = st.data_editor(
        base, key=f"mva_{chave}", hide_index=True, width="stretch",
        disabled=[c for c in base.columns if c != "MVA original (%)"],
        column_config={"MVA original (%)": st.column_config.NumberColumn(min_value=0.0, max_value=500.0, step=0.01, format="%.2f")},
    )
    escolhas = {}
    for item, valor in zip(nota.itens, editada["MVA original (%)"]):
        vazio = valor is None or pd.isna(valor)
        if vazio and sugestoes[item.numero].fonte == "escolher":
            opcoes = "; ".join(f"CEST {o.cest}: MVA {pct(o.mva_original)}" for o in sugestoes[item.numero].opcoes)
            st.warning(f"Item {item.numero} ({item.ncm}) tem mais de uma opção de MVA: {opcoes}. Informe a MVA na tabela.")
            continue
        escolhas[item.numero] = None if vazio else float(valor) / 100
    return escolhas


def _pct_num(valor: float | None) -> float | None:
    return None if valor is None else round(valor * 100, 2)


def tabela_custo_itens(resultado) -> pd.DataFrame:
    linhas = []
    for r in resultado.itens:
        c, cot, q = r.simulacao.custo, r.simulacao.cotacao, r.item.quantidade
        linhas.append({
            "Item": r.item.numero,
            "Produto": r.item.descricao,
            "Qtd": f"{q:g}",
            "Preço unit.": brl(cot.preco),
            "Frete e despesas unit.": brl(cot.frete + cot.despesas),
            "IPI unit.": brl(c.valor_ipi),
            "ICMS-ST unit.": brl(c.icms_st),
            "Créditos unit.": brl(c.credito_icms + c.credito_pis_cofins),
            "Custo real unit.": brl(c.custo_real),
            "Custo real total": brl(r.custo_total),
        })
    return pd.DataFrame(linhas)


def tabela_precos_itens(resultado, campo: str) -> pd.DataFrame:
    linhas = []
    for r in resultado.itens:
        linha = {"Item": r.item.numero, "Produto": r.item.descricao, "Custo real unit.": brl(r.simulacao.custo.custo_real)}
        for canal in r.simulacao.canais:
            if campo == "sugerido":
                linha[canal.canal] = brl(canal.sugerido.preco) if canal.sugerido else "-"
            else:
                linha[canal.canal] = brl(canal.preco_minimo)
        linhas.append(linha)
    return pd.DataFrame(linhas)


def tabela_conferencia(resultado) -> pd.DataFrame:
    return pd.DataFrame([
        linha_conferencia(r.item.numero, r.item.descricao, d) for r in resultado.itens for d in r.conferencia
    ])


def tabela_conferencia_total(resultado) -> pd.DataFrame:
    return pd.DataFrame([linha_conferencia("Total", "Todos os itens", d) for d in resultado.conferencia_total])


def linha_conferencia(item, produto: str, d) -> dict:
    if d.confere:
        situacao = "Confere"
    elif d.imposto.startswith("ICMS-ST") and not d.na_nota:
        situacao = "ST não destacada: o comprador recolhe na entrada"
    else:
        situacao = "Diferente: confira com o fornecedor ou o contador"
    return {
        "Item": str(item),
        "Produto": produto,
        "Imposto": d.imposto,
        "Na nota": brl(d.na_nota),
        "Simulado": brl(d.simulado),
        "Diferença": brl(d.diferenca),
        "Situação": situacao,
    }


def confirmar_fornecedor_pdf(nota):
    """O DANFE não informa o regime do emitente, e um pedido em PDF pode vir sem a chave com a UF."""
    st.caption("Lido do PDF. Confira a UF e o regime do fornecedor: eles definem a alíquota de ICMS e os créditos.")
    col_uf, col_regime = st.columns(2)
    uf = col_uf.selectbox(
        "UF do fornecedor", UFS, index=UFS.index(nota.uf) if nota.uf in UFS else None,
        placeholder="Escolha a UF", key="pdf_uf",
    )
    regime = col_regime.selectbox(
        "Regime do fornecedor", REGIMES, index=REGIMES.index(nota.regime_fornecedor),
        format_func=lambda r: r.value, key="pdf_regime",
    )
    if uf is None:
        st.warning("Não achei a UF do fornecedor no PDF. Escolha a UF para calcular.")
        return None
    return replace(nota, uf=uf, regime_fornecedor=regime)


def csv_resultado(resultado) -> bytes:
    linhas = []
    for r in resultado.itens:
        c = r.simulacao.custo
        linha = {
            "item": r.item.numero, "codigo": r.item.codigo, "produto": r.item.descricao, "ncm": r.item.ncm,
            "quantidade": r.item.quantidade, "custo_real_unit": round(c.custo_real, 2),
            "icms_st_unit": round(c.icms_st, 2), "ipi_unit": round(c.valor_ipi, 2),
        }
        for canal in r.simulacao.canais:
            linha[f"preco_sugerido_{canal.canal_id}"] = round(canal.sugerido.preco, 2) if canal.sugerido else None
            linha[f"preco_minimo_{canal.canal_id}"] = round(canal.preco_minimo, 2) if canal.preco_minimo else None
        linhas.append(linha)
    return pd.DataFrame(linhas).to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")


def pagina_nota(empresa: Empresa, regras, margem: float) -> None:
    st.caption("Meu preço e venda por kit valem no modo Cotações. Aqui o simulador usa a margem da barra lateral.")
    lido = ler_xml_da_tela()
    if lido is None:
        return
    conteudo, nome = lido
    try:
        nota = ler_documento(conteudo)
    except NotaInvalida as erro:
        st.error(f"Não foi possível ler {nome}: {erro}")
        return
    if nota.origem == "PDF":
        nota = confirmar_fornecedor_pdf(nota)
        if nota is None:
            return
    for aviso in nota.avisos:
        st.info(aviso)

    st.markdown(
        f"**{nota.tipo}** {nota.numero or '-'} / série {nota.serie or '-'}, emitida em {nota.emissao or '-'}  \n"
        f"Fornecedor: **{nota.fornecedor}** ({nota.uf}, {'Simples Nacional' if nota.regime_fornecedor is Regime.SIMPLES else 'regime normal'})"
    )
    if nota.uf_destino != "PR":
        st.warning(f"Destino da nota: {nota.uf_destino}. O simulador calcula sempre com destino no Paraná.")
    frete_extra = st.number_input(
        "Frete pago fora da nota (CT-e ou FOB), total em R$", 0.0, step=10.0, key="frete_extra",
        help="Rateado entre os itens pelo valor. Entra na base do IPI e do ST, como o frete da nota.",
    )

    escolhas = escolher_mva_itens(nota, regras, f"{nome}_{len(conteudo)}")
    resultado = simular_nota(nota, empresa, regras, Venda(margem), escolhas, frete_extra)
    if not resultado.itens:
        return

    colunas = st.columns(4)
    colunas[0].metric("Valor da nota", brl(nota.valor_total))
    colunas[1].metric("Custo real total", brl(resultado.custo_total))
    colunas[2].metric("Itens simulados", f"{len(resultado.itens)} de {len(nota.itens)}")
    diferencas = sum(not d.confere for r in resultado.itens for d in r.conferencia)
    colunas[3].metric("Diferenças na conferência", diferencas)

    st.subheader("Custo real por item")
    st.dataframe(tabela_custo_itens(resultado), width="stretch", hide_index=True)

    imposto = resultado.itens[0].simulacao.imposto_venda
    st.subheader(f"Preço sugerido por canal: margem de {pct(margem)}, imposto de {pct(imposto)}")
    st.dataframe(tabela_precos_itens(resultado, "sugerido"), width="stretch", hide_index=True)
    with st.expander("Preço mínimo sem prejuízo por canal"):
        st.dataframe(tabela_precos_itens(resultado, "minimo"), width="stretch", hide_index=True)

    conferencia = pd.concat([tabela_conferencia(resultado), tabela_conferencia_total(resultado)], ignore_index=True)
    if not conferencia.empty:
        st.subheader("Conferência: impostos da nota x simulação")
        st.dataframe(conferencia, width="stretch", hide_index=True)
    elif not nota.autorizada:
        st.caption("Pedido sem impostos destacados: a simulação usa as regras do PR, sem conferência.")

    st.download_button(
        "Baixar resultado (CSV)", csv_resultado(resultado), file_name=f"simulacao-{Path(nome).stem}.csv", mime="text/csv",
    )


main()
