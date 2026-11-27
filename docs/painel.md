# Dados reais de Recife e interface HTML

O comando `python main.py dashboard --academic-model` lê seis planilhas reais em `data/exports/`. Ele prepara o recorte municipal, resolve os cenários e gera `results/recife/index.html`, com todos os dados, estilos e scripts necessários à interação. Downloads de arquivos associados ficam nas subpastas. Para compartilhar, copie a pasta `results/recife` inteira.

## O que vem de cada planilha

| Planilha | Uso |
| --- | --- |
| `ibge_populacao_bairros_2022.xlsx` | População oficial dos 94 bairros, variável V0001 |
| `ibge_setores_recife_2022.xlsx` | Códigos de setor e bairro; contagem de setores únicos |
| `recife_bairros.xlsx` | Nome, RPA e malha geográfica dos bairros |
| `sinisa_2025_agua_raw.xlsx` | Indicadores e volumes de Recife, código municipal 2611606, referência 2024 |
| `apac_adutoras_perh_2022.xlsx` | Contexto geográfico regional das adutoras |
| `aneel_tarifas_pernambuco.xlsx` | Consulta das tarifas, com enquadramento, unidade e vigência |

A população não estava na malha de setores inicialmente baixada. A fonte adicional é o [agregado básico por bairro do IBGE](https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/Agregados_por_Bairro_csv/Agregados_por_bairros_basico_BR_20260520.zip), com significado da variável conferido no [dicionário oficial](https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/dicionario_de_dados_agregados_por_setores_censitarios_20261113.xlsx). A pipeline registra o download no manifesto e gera seu XLSX.

O programa associa as malhas e a população por nomes normalizados e valida a correspondência um-para-um. A diferença `Cohab - Ibura de Cima` / `Cohab` é tratada por um alias explícito. Dados faltantes ou bairros ambíguos geram erro, sem rateio silencioso.

## Tratamentos identificados na coleta atual

- SINISA: as linhas iniciais contêm títulos. O código localiza `cod_IBGE`, lê os códigos dos indicadores e exige uma única linha municipal. Não usa médias de todos os municípios nem soma dados municipais com os do prestador regional.
- Valores “não calculados” permanecem ausentes, com o texto original disponível na interface.
- A planilha da malha contém 2.836 registros, correspondentes a 2.835 códigos únicos de setor. A contagem usa o código, sem duplicar o registro repetido.
- Foram recuperadas sete geometrias de bairros e quatro geometrias de adutoras inválidas ou truncadas no Excel. O Excel tem limite de 32.767 caracteres por célula; as geometrias completas foram recuperadas por ID nos GeoPackages da mesma coleta. A recuperação e o hash do arquivo utilizado ficam registrados no JSON do painel.
- Áreas, distâncias e comprimentos são calculados em SIRGAS 2000 / UTM 25S (EPSG:31985). O desenho usa coordenadas geográficas, com simplificação apenas para exibição.
- A camada APAC original tem abrangência estadual. O painel mostra somente os trechos que intersectam o entorno de 15 km de Recife, recortados para visualização. Isso não indica que todos esses trechos abasteçam o município.

## Demanda utilizada no projeto

O consumo municipal nas economias e o volume autorizado não faturado são preservados separadamente e somados para definir o volume de referência entregue:

```text
horas em 2024 = 366 × 24 = 8.784
produção média = GTA1001 × 1.000 / 8.784
consumo nas economias = GTA1211 × 1.000 / 8.784
autorizado não faturado = GTA1207 × 1.000 / 8.784
demanda municipal de referência = consumo + autorizado não faturado
demanda do bairro = demanda municipal × população do bairro / população total dos bairros
```

Os volumes SINISA estão em **mil m³/ano**. O cálculo usa o ano bissexto de referência. O consumo per capita publicado (`IAG2006`) é exibido sem recalcular ou substituir seu valor.

Na coleta atual, o rateio soma 12.395,51 m³/h de demanda de referência. A população de 2022 soma 1.488.920 pessoas; ela serve como peso territorial, não como população medida em 2024. As demandas por bairro são **estimadas**, não observações de consumo local. A população atendida e a população residente informadas no SINISA são apresentadas como indicadores de 2024, sem serem confundidas com o Censo 2022.

## Rede acadêmica opcional

As planilhas não contêm conexões operacionais, capacidades por trecho nem custos por tubulação. Por isso, `--academic-model` declara uma rede de planejamento com:

- Uma entrada municipal agregada, cuja oferta de cenário é limitada à produção média observada. Essa média não é uma capacidade física máxima.
- Seis centros abstratos de RPA, posicionados por centro populacional dos bairros; não são estações reais.
- Um consumidor por bairro, com demanda estimada a partir dos dados reais.
- Uma ligação local por bairro e uma alternativa ao centro de outra RPA mais próximo. São conexões hipotéticas, com distância em linha reta.
- Limites de fluxo calculados por fatores declarados em `config/academic_recife.json`.
- Perda de referência `1 - (GTA1211 + GTA1207) / GTA1001`, aplicada uma única vez nas entradas das RPAs. O indicador IAG2013 permanece disponível separadamente, pois seu valor publicado é arredondado.
- Custo energético de referência `IAG2023 × IFA2007`, produto de médias municipais, utilizado como estimativa nos arcos de entrada. O custo adicional de distribuição por km é uma hipótese explícita.

O solver é o mesmo do restante do projeto e verifica conservação, oferta, capacidades e atendimento integral. Quando inviável, reporta o menor déficit e o custo do atendimento parcial apenas como diagnóstico. A alocação desse déficit não inclui prioridades nem equidade entre bairros.

As alterações do cenário de perda ou capacidade representam condições hipotéticas já implantadas. Seus resultados não incluem o investimento necessário para viabilizá-las, nem constituem recomendação operacional.

Para substituir essa abstração por uma rede informada, use:

```bash
python main.py dashboard --network data/model --scenarios config/meus_cenarios.json
```

A rede informada é resolvida como fornecida: seus nós não são associados automaticamente às geometrias dos bairros. A visualização territorial continua mostrando os dados das planilhas; a aba de otimização mostra os resultados desse cadastro.

## Tarifas e proveniência

Registros ANEEL em MWh podem ter `(TUSD + TE) / 1000` exibido em R$/kWh. Registros de demanda em kW não recebem essa conversão. Base econômica e tarifa de aplicação permanecem em linhas distintas. A data de referência inicial é a data de geração do painel; o usuário pode consultar o histórico.

Nenhuma linha ANEEL é aplicada automaticamente ao custo da rede. É necessário conhecer o enquadramento tarifário e os componentes da fatura para fazer essa escolha.

`data/dashboard.json` registra fontes, hashes, indicadores com célula/aba, recuperação de geometrias, hipóteses e resultados. `data/dados_reais_recife.xlsx` reúne as tabelas consolidadas. `model/` guarda os nós, trechos, parâmetros e cenários; `optimization/` guarda os resultados reproduzíveis de cada cenário.

## Cálculos e método para uso em aula

A aba **Cálculos e método** (`index.html#calculations`) apresenta a conversão de volumes anuais, o rateio populacional de um bairro selecionável e as células SINISA utilizadas. Quando há uma rede acadêmica, explica também a construção das capacidades, das perdas e dos custos usando os parâmetros efetivamente incluídos no painel.

O modelo matemático mostra a função objetivo, o balanço por nó e os limites das variáveis. A explicação do solver acompanha a implementação: atendimento integral com custo mínimo; se inviável, primeiro déficit mínimo e depois custo mínimo com esse déficit fixado. O painel não mostra iterações internas do HiGHS.

Na memória de cálculo, os seletores de cenário, trecho e nó permitem conferir os resultados exportados. As somas de custo e conservação global são refeitas a partir dos fluxos; o balanço de cada nó usa as entradas após perdas. O exercício de vazão altera somente a conta de um trecho, sem reotimizar ou modificar a solução. Os cálculos usam precisão completa e a tela arredonda apenas a apresentação.

Sem uma rede, continuam disponíveis a preparação e a explicação matemática, com aviso de ausência de resultados. Em uma rede fornecida pelo usuário, as fórmulas da construção acadêmica ficam ocultas: os resultados usam os valores do cadastro, e o rateio territorial não é apresentado como demanda desse cadastro.

## Atualizar e verificar

Ao atualizar as planilhas, rode `python main.py dashboard --academic-model` novamente e recarregue o arquivo HTML. O painel não altera as planilhas originais e não acompanha edições em tempo real.

Os filtros, mapas, tabelas, seletores de cenário e exportações CSV funcionam sem rede. Os cenários são calculados em Python durante a geração; mudar o seletor consulta um resultado já calculado. Para mudar parâmetros, edite o JSON de configuração e gere o painel novamente.
