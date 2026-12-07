import shutil

import pytest

from simulador.regras import PASTA_PADRAO, carregar_regras


@pytest.fixture(scope="session")
def regras():
    return carregar_regras()


@pytest.fixture
def pasta_regras(tmp_path):
    """Cópia editável das tabelas reais."""
    destino = tmp_path / "regras"
    shutil.copytree(PASTA_PADRAO, destino)
    return destino
