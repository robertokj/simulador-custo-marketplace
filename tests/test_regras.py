import pytest
import yaml

from simulador import Cotacao, Regime, calcular_custo, carregar_regras, preco_sugerido
from simulador.regras import RegrasInvalidas


def test_todo_arquivo_tem_data_e_fonte(regras):
    assert regras.referencias
    for ref in regras.referencias:
        assert ref.data_referencia and ref.fonte


def test_mudar_aliquota_interna_muda_o_custo_sem_mexer_no_codigo(pasta_regras):
    cotacao = Cotacao("A", "SP", Regime.PRESUMIDO, 100.0, "8544.42.00", mva_original=0.36)
    antes = calcular_custo(cotacao, Regime.SIMPLES, carregar_regras(pasta_regras)).custo_real

    arquivo = pasta_regras / "icms_pr.yaml"
    doc = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    doc["aliquota_interna"] = 21.0
    arquivo.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    depois = calcular_custo(cotacao, Regime.SIMPLES, carregar_regras(pasta_regras)).custo_real
    assert depois > antes


def test_mudar_comissao_muda_o_preco_sem_mexer_no_codigo(pasta_regras):
    antes = preco_sugerido(100.0, carregar_regras(pasta_regras).canal("amazon"), 0.08, 0.15).preco

    arquivo = pasta_regras / "canais.yaml"
    doc = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    amazon = next(c for c in doc["canais"] if c["id"] == "amazon")
    amazon["faixas"][0]["comissao"] = 15.0
    arquivo.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    depois = preco_sugerido(100.0, carregar_regras(pasta_regras).canal("amazon"), 0.08, 0.15).preco
    assert depois > antes


def test_mudar_mva_na_tabela_muda_a_busca(pasta_regras):
    arquivo = pasta_regras / "mva_pr.csv"
    arquivo.write_text(arquivo.read_text(encoding="utf-8").replace(",36,", ",50,"), encoding="utf-8")
    from simulador import resolver_mva

    assert resolver_mva("8544.42.00", carregar_regras(pasta_regras)) == pytest.approx(0.50)


def test_arquivo_sem_fonte_e_recusado(pasta_regras):
    arquivo = pasta_regras / "icms_pr.yaml"
    doc = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    del doc["fonte"]
    arquivo.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(RegrasInvalidas):
        carregar_regras(pasta_regras)
