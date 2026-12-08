from pathlib import Path

import pytest

from simulador import Empresa, Regime, Venda
from simulador.danfe import LINHA_ITEM, _item_da_linha, _montar_nota
from simulador.nfe import NotaInvalida, ler_documento, simular_nota

EXEMPLOS = Path(__file__).resolve().parent.parent / "exemplos"
SIMPLES = Empresa(Regime.SIMPLES, rbt12=600_000)


def ler(nome):
    return ler_documento((EXEMPLOS / nome).read_bytes())


def test_danfe_le_cabecalho_pela_chave_e_pelos_quadros():
    nota = ler("danfe-exemplo-sp.pdf")
    assert nota.origem == "PDF" and nota.autorizada
    assert (nota.numero, nota.serie, nota.uf, nota.cnpj) == ("1234", "1", "SP", "11222333000181")
    assert nota.fornecedor == "DISTRIBUIDORA EXEMPLO DE INFORMATICA LTDA (FICTICIA)"
    assert nota.uf_destino == "PR" and nota.emissao == "2026-12-01"
    assert nota.valor_total == pytest.approx(8454.81)
    assert nota.icms_st_total == pytest.approx(1205.96)
    assert nota.avisos


def test_danfe_le_itens_com_descricao_em_duas_linhas():
    itens = ler("danfe-exemplo-sp.pdf").itens
    assert [i.ncm for i in itens] == ["85044040", "85444200", "84716053"]
    assert itens[0].descricao == "NOBREAK 1200VA BIVOLT (EXEMPLO)"
    assert itens[2].origem == 2 and itens[2].cst == "00" and itens[2].desconto == 48
    assert itens[0].ipi == pytest.approx(444.60) and itens[0].aliquota_icms == pytest.approx(0.12)


def test_frete_do_total_volta_para_o_item_pela_base_do_icms():
    assert [i.frete for i in ler("danfe-exemplo-sp.pdf").itens] == pytest.approx([60, 20, 20])


def test_pdf_e_xml_da_mesma_nota_dao_o_mesmo_custo(regras):
    pdf = simular_nota(ler("danfe-exemplo-sp.pdf"), SIMPLES, regras, Venda(0.15))
    xml = simular_nota(ler("nfe-exemplo-sp.xml"), SIMPLES, regras, Venda(0.15))
    for a, b in zip(pdf.itens, xml.itens):
        assert a.simulacao.custo.custo_real == pytest.approx(b.simulacao.custo.custo_real, abs=0.01)
    assert all(d.confere for i in pdf.itens for d in i.conferencia)
    total, = pdf.conferencia_total
    assert total.confere


def test_pedido_em_pdf_sem_protocolo_e_fornecedor_do_simples(regras):
    nota = ler("pedido-exemplo-sc.pdf")
    assert not nota.autorizada
    assert nota.regime_fornecedor is Regime.SIMPLES and nota.uf == "SC"
    assert nota.valor_total == pytest.approx(3920)
    resultado = simular_nota(nota, SIMPLES, regras, Venda(0.15))
    assert len(resultado.itens) == 3 and not resultado.conferencia_total
    assert all(not i.conferencia for i in resultado.itens)


def test_linha_de_item_sem_coluna_de_desconto():
    achado = LINHA_ITEM.match("AB-1 FONTE 12V 2A 85044010 0102 5102 PC 3,0000 10,0000 30,00 30,00 3,60 0,00 12,00 0,00")
    item = _item_da_linha(achado)
    assert item["cst"] == "102" and item["origem"] == 0
    assert (item["quantidade"], item["valor_produtos"], item["icms"], item["desconto"]) == (3, 30, 3.6, 0)


def test_pdf_sem_texto_ou_sem_tabela_de_produtos():
    with pytest.raises(NotaInvalida, match="tabela de produtos"):
        _montar_nota("RECEBEMOS DE X OS PRODUTOS", [("RECEBEMOS DE X OS PRODUTOS", [])])
    with pytest.raises(NotaInvalida, match="PDF ilegível"):
        ler_documento(b"%PDF-1.4 quebrado")


def test_xml_continua_pelo_mesmo_caminho():
    assert ler("nfe-exemplo-sp.xml").origem == "XML"
