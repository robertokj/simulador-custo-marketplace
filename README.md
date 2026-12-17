# Simulador de custo de compra e preço de venda em marketplaces

Na compra para revenda, o preço da cotação raramente é o custo real. Depois de ICMS, substituição tributária (ST), IPI e frete, o fornecedor com o menor preço unitário pode sair mais caro, e a margem em cada marketplace só aparece depois que a mercadoria chegou.

O simulador responde antes da compra:

- quanto o produto vai custar de fato, por unidade;
- por quanto vender em cada canal (Mercado Livre Clássico e Premium, Shopee, Amazon, Magalu e loja própria);
- qual de até 3 cotações dá mais margem;
- com o preço que você quer praticar ou o do concorrente, qual a margem real, os descontos de cada plataforma e o preço mínimo sem prejuízo;
- quanto rende vender em kit (por exemplo, 5 unidades num anúncio);
- a partir do XML ou do PDF (DANFE) da NF-e de compra, ou de um pedido no mesmo layout, o custo real e o preço sugerido de cada item, conferindo os impostos destacados na nota.

O destino da mercadoria é sempre o Paraná.

**App:** https://simulador-custo-marketplace-bi6wjtzdo5s7tx4uta3bma.streamlit.app/

> **Aviso:** o resultado é uma simulação. Confirme com o seu contador antes da compra.

## Telas

![Cotações lado a lado](docs/tela-cotacoes.png)

![Custo real e preço por canal](docs/tela-resultados.png)

![Importação de NF-e: custo, preço por canal e conferência](docs/tela-nota.png)

## Como usar

**No navegador:** [abra o app publicado no Streamlit Community Cloud](https://simulador-custo-marketplace-bi6wjtzdo5s7tx4uta3bma.streamlit.app/), sem instalar nada.

**Na sua máquina** (Python 3.11 ou superior):

```bash
pip install -r requirements-dev.txt
streamlit run app.py
pytest
```

1. Na barra lateral, escolha o regime da empresa. No Simples, informe o faturamento dos últimos 12 meses (RBT12); nos outros regimes, a alíquota total de impostos sobre a venda.
2. Defina a margem desejada, em % do preço de venda.
3. Preencha de 1 a 3 cotações: fornecedor, UF, regime do fornecedor, preço, NCM, origem, IPI, frete e outras despesas por unidade.
4. O simulador busca o NCM na tabela de ST do Paraná. Se houver mais de uma opção, escolha o CEST. Se o NCM não estiver na tabela, o cálculo sai sem ST, ou você informa a MVA manualmente.
5. Na barra lateral, abaixo da margem, digite **Meu preço de venda**. O detalhe por canal mostra a sugestão e o seu preço lado a lado: comissão, tarifa fixa, frete, imposto, lucro, margem e a diferença de lucro.
6. Para vender em kit, marque **Venda por kit** e informe as unidades e o seu preço para o kit (0 usa o preço sugerido). A tabela "Unidade x kit" compara custo, encargos, lucro e margem da venda avulsa com os de cada unidade dentro do kit. Se o kit pesa mais, informe o frete do kit.
7. Opcional: informe o preço do concorrente em cada canal.

### Importar NF-e ou pedido (XML ou PDF)

1. No topo, escolha **NF-e ou pedido (XML ou PDF)** e suba o arquivo. Vale o XML autorizado (nfeProc), a NF-e sem protocolo, o pedido exportado no layout da NF-e (mesmo sem impostos) e o PDF do DANFE ou do pedido impresso nesse layout. A pasta `exemplos/` tem notas e pedidos fictícios nos dois formatos.
   - **PDF:** precisa ser o PDF gerado pelo sistema, com texto; nota digitalizada não é lida. O DANFE não traz o regime do emitente nem o ST e o frete por item: confirme UF e regime na tela; frete, seguro e outras despesas voltam ao item pela base do ICMS, e o ICMS-ST é conferido no total da nota. Para conferir o ST item a item, use o XML.
2. O simulador lê fornecedor, UF, regime (CRT), e de cada item: NCM, CEST, quantidade, valor, desconto, frete, seguro, outras despesas, origem, CST ou CSOSN, ICMS, ST, IPI e crédito do Simples.
3. A MVA de cada item vem da tabela de ST do Paraná. Se o NCM não está na tabela mas a nota tem ST, a MVA ajustada da nota é convertida de volta para a original. Itens com CST 60 ou CSOSN 500 (ST já retida) ficam sem ST e sem crédito. Corrija qualquer MVA na própria tabela da tela.
4. Se o frete foi pago fora da nota (CT-e, FOB), informe o total: ele é rateado entre os itens pelo valor.
5. O resultado mostra o custo real por item, o preço sugerido e o preço mínimo em cada canal, e a conferência do ICMS próprio, do ICMS-ST e do IPI da nota contra a simulação. ST não destacada aparece como recolhimento do comprador na entrada. O botão **Baixar resultado (CSV)** exporta tudo.

## Regras de cálculo

Abreviações: P = preço da cotação, F = frete, D = outras despesas. Percentuais em fração.

**Alíquota de ICMS da operação:** 12% para mercadoria nacional vinda de outro estado, 4% para importada, alíquota interna do Paraná (19,5%) para fornecedor paranaense.

**MVA ajustada** (compra interestadual com ST):

```
MVA_aj = (1 + MVA_orig) × (1 − ALQ_inter) / (1 − ALQ_intra) − 1
```

Em compra dentro do Paraná, usa a MVA original.

**ICMS-ST**, com ICMS próprio = ALQ_inter × (P + F + D):

```
ICMS-ST = (P + IPI + F + D) × (1 + MVA_aj) × ALQ_intra − ICMS_próprio
```

**Custo real por unidade:**

```
C = P + F + D + IPI + ICMS-ST − créditos
```

| Regime da empresa | Crédito de ICMS | Crédito de PIS/Cofins |
| --- | --- | --- |
| Simples Nacional | não | não |
| Lucro Presumido | sim, sem ST | não |
| Lucro Real | sim, sem ST | sim, 9,25% |

- Com ST não há crédito de ICMS: o imposto da cadeia é pago na entrada e a revenda sai sem débito.
- Fornecedor do Simples: o crédito de ICMS é o percentual informado na nota sobre o valor do produto.
- PIS e Cofins: base sem o ICMS destacado (Lei 14.592/2023) e, por conservadorismo, sem o ICMS-ST. Essa regra fica isolada porque a CBS substitui os dois a partir de 2027.

**Alíquota efetiva do Simples Nacional** (Anexo I, comércio):

```
alíquota efetiva = (RBT12 × alíquota nominal − parcela a deduzir) / RBT12
```

**Preço de venda sugerido por canal:**

```
preço = (C + tarifa fixa + frete do vendedor) / (1 − comissão − imposto − margem)
```

Comissão, imposto e margem incidem sobre o preço de venda. Tarifa fixa, frete e às vezes a comissão dependem da faixa de preço, e o preço depende deles: o simulador calcula o preço em cada faixa e fica com o menor resultado que cai dentro da própria faixa. Quando a fórmula cai num vão entre faixas, o preço sobe para o início da faixa seguinte e a margem fica um pouco acima da pedida.

**Modo inverso:** com o preço do concorrente, lucro = preço − C − comissão − tarifa fixa − frete − imposto, e margem = lucro / preço. O preço mínimo sem prejuízo é o preço sugerido com margem zero.

**Kit:** o anúncio vende N unidades por um único preço. Custo do kit = N × C. Comissão e imposto incidem sobre o preço do kit, e a tarifa fixa e o frete são cobrados uma vez, pela faixa de preço do kit. O frete informado na barra lateral substitui o da tabela nos canais que cobram frete do vendedor. O lucro por unidade é o lucro do kit dividido por N.

**Melhor cotação:** a de menor custo real. Com o mesmo preço de venda ela dá a maior margem em todos os canais.

### Premissas

- Frete e despesas entram na base do ICMS e do IPI (cobrados na própria nota do fornecedor).
- O IPI é custo: o comércio varejista não se credita do IPI.
- Fora do escopo: ST para outros estados de destino, DIFAL na venda ao consumidor final, ISS e emissão de documentos fiscais.

## Tabelas de regras

Tudo o que muda com o tempo fica em `regras/`, nunca no código. Trocar um valor ali muda o resultado sem alterar código (há teste para isso). Cada arquivo tem data de referência e fonte, mostradas na tela.

| Arquivo | Conteúdo |
| --- | --- |
| `icms_pr.yaml` | alíquota interna do Paraná e interestaduais |
| `mva_pr.csv` | NCM, CEST, descrição, MVA original, segmento, data e fonte |
| `simples_anexo1.csv` | faixas do Anexo I do Simples Nacional |
| `pis_cofins.yaml` | alíquotas de crédito no Lucro Real |
| `canais.yaml` | comissão, tarifa fixa e frete do vendedor por faixa de preço de cada canal |

Os NCMs em `mva_pr.csv` funcionam como prefixo: `8544` cobre todos os códigos que começam por 8544.

### Tabela de MVA da versão 1

Segmento completo: **Materiais elétricos** (RICMS/PR, Anexo IX, Seção XVII), que inclui itens comuns no varejo de informática: cabos (8544), fontes, carregadores e nobreaks (8504.40), tomadas, plugues e conectores (8536).

Produtos eletrônicos, eletroeletrônicos e eletrodomésticos (notebooks, computadores, periféricos, celulares, monitores, TVs) **saíram da ST no Paraná em 01/03/2026** (Decreto 12.828/2026, que revogou a Seção XXIII do Anexo IX). Por isso não estão na tabela, e o simulador calcula esses itens sem ST.

### Tarifas dos canais

Valores de referência públicos para informática e eletrônicos, consultados em dezembro de 2026. Comissões variam por categoria e o frete do Mercado Livre varia por peso e reputação: ajuste `canais.yaml` para a sua conta.

## Estrutura do código

```
app.py                  interface Streamlit
simulador/
  regras.py             leitura e validação das tabelas de regras
  mva.py                busca de MVA por NCM e escolha entre opções
  custo.py              ICMS, MVA ajustada, ICMS-ST, créditos e custo real
  simples.py            alíquota efetiva do Simples Nacional
  preco.py              preço sugerido por canal, modo inverso, preço mínimo
  simulacao.py          junta custo e preços por canal e compara cotações
  nfe.py                leitura do XML da NF-e ou pedido, MVA por item e conferência
  danfe.py              leitura do PDF do DANFE ou do pedido no mesmo layout
exemplos/               NF-e e pedido fictícios, em XML e PDF, para testar a importação
tests/                  pytest, um arquivo por módulo
```

## Dados

O repositório só tem exemplos fictícios. Nenhuma nota, cotação ou preço real de empresa.

## Versões

- **v1.0:** simulação de cotações, busca de MVA por NCM, comparação entre fornecedores e preço sugerido por canal.
- **Importação de NF-e e DANFE (já disponível no app):** leitura do XML ou do PDF da NF-e ou do pedido, custo real e preço sugerido por item, e conferência do ICMS próprio, do ICMS-ST e do IPI destacados na nota.
- **v2.0 (planejada):** atualização automática da tabela de MVA a partir das resoluções da Secretaria da Fazenda e análise do catálogo por planilha.
