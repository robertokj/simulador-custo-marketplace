"""Interface Streamlit do simulador. Execute com: streamlit run app.py"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import streamlit as st

from simulador import Cotacao, Empresa, Regime, Venda, carregar_regras, comparar, opcoes_mva, unidade_vs_kit
from simulador.simples import ForaDoSimples, aliquota_efetiva_simples

UFS = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
    "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]
REGIMES = list(Regime)


def brl(valor: float | None) -> str:
    if valor is None:
        return "-"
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
        st.stop()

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

    with st.expander("Observações dos canais"):
        for canal in regras.canais:
            st.markdown(f"**{canal.nome}**: {canal.observacao}")


main()
