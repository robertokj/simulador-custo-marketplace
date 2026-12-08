from pathlib import Path

import pytest

from simulador import Empresa, Regime, Venda, calcular_custo
from simulador.nfe import (
    NotaInvalida,
    cotacao_do_item,
    ler_nfe,
    mva_original_da_nota,
    ratear_por_valor,
    simular_nota,
    sugerir_mva,
)
from simulador.preco import analisar_preco

EXEMPLOS = Path(__file__).resolve().parent.parent / "exemplos"
SIMPLES = Empresa(Regime.SIMPLES, rbt12=600_000)
PRESUMIDO = Empresa(Regime.PRESUMIDO, aliquota_venda=0.1133)


@pytest.fixture(scope="module")
def nota_sp():
    return ler_nfe((EXEMPLOS / "nfe-exemplo-sp.xml").read_bytes())


@pytest.fixture(scope="module")
def pedido_sc():
    return ler_nfe((EXEMPLOS / "pedido-exemplo-sc.xml").read_bytes())


def nota_minima(icms: str, emit_uf: str = "SP", crt: str = "3", prod_extra: str = "") -> str:
    return f"""<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe1">
      <ide><nNF>9</nNF><serie>1</serie></ide>
      <emit><xNome>FORNECEDOR TESTE</xNome><enderEmit><UF>{emit_uf}</UF></enderEmit><CRT>{crt}</CRT></emit>
      <det nItem="1"><prod><cProd>X</cProd><xProd>PRODUTO</xProd><NCM>85444200</NCM><CFOP>5405</CFOP>
        <uCom>UN</uCom><qCom>2</qCom><vUnCom>50</vUnCom><vProd>100.00</vProd>{prod_extra}</prod>
        <imposto><ICMS>{icms}</ICMS></imposto></det></infNFe></NFe>"""


def test_le_cabecalho_e_itens_da_nfe_autorizada(nota_sp):
    assert nota_sp.autorizada
    assert nota_sp.uf == "SP"
    assert nota_sp.uf_destino == "PR"
    assert nota_sp.regime_fornecedor is Regime.PRESUMIDO
    assert nota_sp.numero == "1234"
    assert [i.ncm for i in nota_sp.itens] == ["85044040", "85444200", "84716053"]
    nobreak, _, mouse = nota_sp.itens
    assert nobreak.quantidade == 10 and nobreak.valor_produtos == 4500
    assert nobreak.cst == "10" and nobreak.mva_st == pytest.approx(0.6179)
    assert nobreak.ipi == pytest.approx(444.60)
    assert mouse.importado and mouse.desconto == 48
    assert mouse.aliquota_icms == pytest.approx(0.04)


def test_pedido_sem_protocolo_e_sem_impostos(pedido_sc):
    assert not pedido_sc.autorizada
    assert pedido_sc.regime_fornecedor is Regime.SIMPLES
    assert all(not i.tem_impostos for i in pedido_sc.itens)
    assert pedido_sc.valor_total == pytest.approx(30 * 45 + 100 * 9.9 + 20 * 79)


def test_simulacao_confere_com_impostos_da_nota(nota_sp, regras):
    resultado = simular_nota(nota_sp, SIMPLES, regras, Venda(0.15))
    assert not resultado.pendentes
    for item in resultado.itens:
        assert item.conferencia
        assert all(d.confere for d in item.conferencia), item.conferencia


def test_custo_por_unidade_usa_rateio_da_nota(nota_sp, regras):
    mouse = nota_sp.itens[2]
    cotacao = cotacao_do_item(mouse, nota_sp, None)
    assert cotacao.preco == pytest.approx((1280 - 48) / 40)
    assert cotacao.frete == pytest.approx(20 / 40)
    custo = calcular_custo(cotacao, Regime.SIMPLES, regras)
    assert custo.aliquota_icms == pytest.approx(0.04)
    assert custo.custo_real == pytest.approx(31.30)


def test_mva_original_reconstituida_da_nota(nota_sp, regras):
    nobreak = nota_sp.itens[0]
    assert mva_original_da_nota(nobreak, nota_sp, regras) == pytest.approx(0.48, abs=1e-4)


def test_ncm_fora_da_tabela_com_st_na_nota_usa_mva_da_nota(regras):
    xml = nota_minima(
        "<ICMS10><orig>0</orig><CST>10</CST><vBC>100.00</vBC><pICMS>12.00</pICMS><vICMS>12.00</vICMS>"
        "<pMVAST>50.00</pMVAST><vBCST>150.00</vBCST><pICMSST>19.50</pICMSST><vICMSST>17.25</vICMSST></ICMS10>"
    ).replace("85444200", "84716053")
    nota = ler_nfe(xml)
    sugestao = sugerir_mva(nota.itens[0], nota, regras)
    assert sugestao.fonte == "nota"
    custo = calcular_custo(cotacao_do_item(nota.itens[0], nota, sugestao.mva_original), Regime.SIMPLES, regras)
    assert custo.icms_st * 2 == pytest.approx(17.25, abs=0.01)


def test_st_retido_anteriormente_nao_gera_st_nem_credito(regras):
    nota = ler_nfe(nota_minima("<ICMS60><orig>0</orig><CST>60</CST></ICMS60>", emit_uf="PR"))
    item = nota.itens[0]
    assert sugerir_mva(item, nota, regras).fonte == "retido"
    custo = calcular_custo(cotacao_do_item(item, nota, 0.36), Regime.PRESUMIDO, regras)
    assert custo.icms_st == 0
    assert custo.credito_icms == 0
    assert custo.custo_real == pytest.approx(50)


def test_st_nao_destacada_aparece_como_diferenca(regras):
    nota = ler_nfe(nota_minima(
        "<ICMS00><orig>0</orig><CST>00</CST><vBC>100.00</vBC><pICMS>12.00</pICMS><vICMS>12.00</vICMS></ICMS00>"
    ))
    resultado = simular_nota(nota, SIMPLES, regras, Venda(0.15))
    st = next(d for d in resultado.itens[0].conferencia if d.imposto == "ICMS-ST")
    assert st.na_nota == 0 and st.simulado > 0 and not st.confere


def test_fornecedor_do_simples_credito_informado_na_nota(regras):
    nota = ler_nfe(nota_minima(
        "<ICMSSN101><orig>0</orig><CSOSN>101</CSOSN><pCredSN>2.56</pCredSN><vCredICMSSN>2.56</vCredICMSSN></ICMSSN101>",
        crt="1",
    ).replace("85444200", "84716053"))
    assert nota.regime_fornecedor is Regime.SIMPLES
    custo = calcular_custo(cotacao_do_item(nota.itens[0], nota, None), Regime.PRESUMIDO, regras)
    assert custo.credito_icms == pytest.approx(50 * 0.0256)


def test_preco_sugerido_de_cada_item_entrega_a_margem(nota_sp, regras):
    resultado = simular_nota(nota_sp, PRESUMIDO, regras, Venda(0.20))
    for item in resultado.itens:
        custo = item.simulacao.custo.custo_real
        for canal in item.simulacao.canais:
            if canal.sugerido:
                analise = analisar_preco(canal.sugerido.preco, custo, regras.canal(canal.canal_id), 0.1133)
                assert analise.margem >= 0.20 - 1e-9


def test_escolha_do_usuario_prevalece(nota_sp, regras):
    sem_st = simular_nota(nota_sp, SIMPLES, regras, Venda(0.15), {1: None})
    assert sem_st.itens[0].simulacao.custo.icms_st == 0


def test_frete_extra_rateado_pelo_valor(nota_sp):
    rateio = ratear_por_valor(nota_sp, 100.0)
    assert sum(rateio) == pytest.approx(100)
    assert rateio[0] > rateio[2] > rateio[1]


@pytest.mark.parametrize(
    "conteudo, mensagem",
    [
        ("isto não é xml", "XML inválido"),
        ("<root/>", "infNFe"),
        ('<!DOCTYPE x [<!ENTITY a "b">]><NFe/>', "DOCTYPE"),
    ],
)
def test_arquivo_invalido(conteudo, mensagem):
    with pytest.raises(NotaInvalida, match=mensagem):
        ler_nfe(conteudo)


def test_xml_sem_namespace_e_com_virgula_decimal(regras):
    xml = nota_minima("<ICMS00><orig>0</orig><CST>00</CST></ICMS00>").replace(
        ' xmlns="http://www.portalfiscal.inf.br/nfe"', ""
    ).replace("<vProd>100.00</vProd>", "<vProd>100,00</vProd>")
    nota = ler_nfe(xml)
    assert nota.itens[0].valor_produtos == 100
