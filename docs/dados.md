# Preparar os dados coletados

`prepare` usa um JSON com referências aos arquivos e parâmetros escolhidos. Os caminhos são relativos à pasta desse JSON. A saída contém `nodes.csv`, `edges.csv`, `metadata.json` e, quando há cálculo de demanda, `demand_preparation.csv`. A configuração completa, os parâmetros resolvidos e os hashes dos arquivos ficam registrados.

## Papel de cada fonte

| Fonte | Uso no projeto | Informação que ainda exige cadastro/hipótese |
| --- | --- | --- |
| IBGE | População e recortes censitários | População pode exigir tabela de agregados separada da malha |
| Bairros do Recife | Agregar demandas e identificar consumidores | Ligações dos bairros à rede operacional |
| SINISA | Selecionar indicador de consumo ou apoiar uma hipótese | Recorte, ano, unidade e relação com a população adotada |
| APAC | Apoiar identificação de adutoras e percurso | Conectividade operacional, sentido, disponibilidade, capacidade |
| ANEEL | Selecionar componentes tarifários compatíveis | Classe, modalidade, posto, vigência, tributos e energia específica de bombeamento |

Não se calcula uma tarifa pela média indiscriminada de todas as linhas da ANEEL. Não se utiliza automaticamente um indicador SINISA sem selecionar município/prestador, período e unidade. A população total pode diferir da população efetivamente atendida; essa escolha precisa constar nas hipóteses do estudo.

## Leitura de dados

Uma referência pode apontar para CSV, Excel, GeoPackage, GeoJSON ou uma tabela PostgreSQL:

```json
{"path": "../data/staging/arquivo.csv", "sep": ";", "encoding": "utf-8"}
```

```json
{"path": "../data/extracted/sinisa_2025/arquivo.xlsx", "sheet": "Nome exato da aba", "header": 4}
```

```json
{"table": "ibge_setores_recife_2022", "schema": "raw"}
```

`rename` mapeia o nome original para o nome esperado; `filters` seleciona valores exatos depois da renomeação. Valores vazios ou sigilosos de população não são convertidos para zero. Cadastros operacionais e tabelas de população devem usar ponto decimal; indicadores escalares aceitam conversão explícita descrita adiante.

```json
{
  "path": "populacao.csv",
  "rename": {"codigo_no": "node_id", "habitantes": "population"},
  "filters": {"ano": "2022"}
}
```

Para ler geometria WKT exportada em Excel/CSV, informe `geometry_column` e `crs`. Por exemplo, `"geometry_column": "geometry_wkt", "crs": "EPSG:4674"` **somente se esse for o CRS verificado na origem**. A leitura espacial direta de tabelas PostGIS não está implementada; use o GeoPackage de staging ou uma tabela com WKT e CRS explícito.

## Demanda por tabela de população

Em `demand`, use:

```json
{
  "method": "population_table",
  "population_table": {"path": "population.csv"},
  "create_nodes": false,
  "consumption_l_person_day": {
    "value": 150,
    "source": "Hipótese didática a justificar/substituir",
    "source_type": "HIPOTETICO"
  },
  "peak_factor": {
    "value": 1,
    "source": "Condição de demanda média",
    "source_type": "HIPOTETICO"
  }
}
```

O CSV de população precisa de `node_id` e `population`, uma linha por consumidor. `name` é opcional. O cálculo é:

```text
demanda [m³/h] = população × consumo [L/pessoa/dia] × fator_de_pico / 24000
```

O fator de pico padrão é 1. Para demanda real medida, informe diretamente `demand_m3_h` em `nodes.csv` e omita a seção `demand` inteira. Quando ela está presente, todas as demandas são recalculadas; cada consumidor precisa ter população associada. `create_nodes: true` cria os nós consumidores que faltam, mantendo a exigência de cadastrar suas conexões.

## Agregação espacial por bairro

O arquivo `config/recife.example.json` demonstra `method: population_spatial`. Ajuste `population_column`, `neighborhood_id_column` e `neighborhood_name_column` depois de inspecionar os arquivos.

Se a malha tiver apenas geometria, acrescente à seção `demand`:

```json
{
  "population_table": {"path": "../data/operational/populacao_setores.csv"},
  "sector_id_column": "CD_SETOR",
  "population_sector_id_column": "codigo_setor",
  "population_column": "populacao"
}
```

Os nomes acima são exemplos de configuração, não uma garantia do esquema dos arquivos públicos. A junção por código de setor deve ser um-para-um; populações faltantes impedem a preparação. Preserve os códigos como texto no cadastro.

Cada setor é atribuído a um bairro pelo ponto interno de seu polígono, depois da reprojeção para um sistema UTM local. Essa é uma **aproximação de alocação territorial**: um setor que cruza a divisa recebe um único bairro; a população não é rateada por área. A população total é preservada. Setores sem bairro ou associados a vários bairros geram erro para revisão, evitando descarte ou contagem dupla silenciosos. Registre diferenças de data/recorte entre as malhas no estudo.

## Indicador selecionado no SINISA ou ANEEL

Um parâmetro pode ter `value` explícito ou ser extraído de uma tabela. Exemplo estrutural para substituir `consumption_l_person_day`:

```json
{
  "dataset": {
    "path": "../data/staging/NOME_REAL_DA_TABELA_SINISA.csv",
    "filters": {"COLUNA_DO_MUNICIPIO": "2611606", "COLUNA_DO_PRESTADOR": "PRESTADOR_ESCOLHIDO"}
  },
  "column": "COLUNA_DO_CONSUMO_L_HAB_DIA",
  "decimal": ",",
  "thousands": ".",
  "scale": 1,
  "source": "SINISA: informar arquivo, indicador, recorte e ano",
  "source_type": "OBSERVADO_OFICIAL"
}
```

Os filtros devem selecionar **exatamente uma linha**. Zero ou várias linhas geram erro. `decimal` e `thousands` só devem ser configurados conforme a representação do campo; `scale` converte a unidade. Um valor de tarifa em R$/MWh requer `scale: 0.001` para obter R$/kWh. `source_type` descreve a origem do parâmetro; as demandas e os custos derivados recebem marcação de estimativa.

## Capacidades e custos

O caminho preferencial é informar `capacity_m3_h` e `cost_per_m3` de cada trecho com sua fonte. Quando essas quantidades ainda não existem, é possível ativar estimativas explicitamente.

Uma seção `capacity` no nível principal **recalcula todas as capacidades**:

```json
{
  "diameter_mm_column": "diameter_mm",
  "velocity_m_s": {"value": 1, "source": "Velocidade adotada para análise de sensibilidade", "source_type": "HIPOTETICO"}
}
```

```text
capacidade [m³/h] = π × (diâmetro_mm / 1000)² / 4 × velocidade_m_s × 3600
```

Esse cálculo é geométrico e não verifica pressão, perda de carga ou restrições de bombeamento. Não classifique o resultado como capacidade operacional medida. Para uma mistura de trechos medidos e estimados, prepare previamente as capacidades por linha e omita a seção global `capacity`.

Uma seção `cost` **recalcula todos os custos** a partir de energia específica e tarifa:

```json
{
  "specific_energy_kwh_m3_column": "specific_energy_kwh_m3",
  "tariff_brl_kwh": {"value": 0.8, "source": "Tarifa hipotética; substituir por seleção justificada", "source_type": "HIPOTETICO"},
  "other_cost_per_m3_column": "other_cost_per_m3"
}
```

`other_cost_per_m3_column` é opcional. A energia específica, em kWh/m³, precisa vir de medição ou hipótese declarada. Não é fornecida automaticamente pelo arquivo tarifário.

```text
custo [R$/m³] = energia específica [kWh/m³] × tarifa [R$/kWh] + outros custos [R$/m³]
```

O parâmetro `tariff_brl_kwh` também aceita `dataset`/`column`/`filters`. Se o cálculo precisar de soma de componentes, prepare e documente esse escalar antes de usá-lo. A ferramenta não escolhe enquadramento tarifário nem resolve a estrutura completa de uma fatura.

## Perdas e rastreabilidade

`loss_fraction` é uma fração por trecho: `0.05` representa 5%. Não repita automaticamente uma perda municipal agregada em todos os trechos: perdas sucessivas se acumulam ao longo de uma rota. Não infle a demanda por perdas e aplique simultaneamente a mesma perda nos arcos, pois isso conta a perda duas vezes.

Cada execução salva uma cópia da rede de cada cenário e as versões do solver em `run.json`. O preparo registra SHA-256 dos arquivos referenciados. Leituras diretas do PostgreSQL registram a configuração da tabela; a cópia da rede preserva o resultado preparado, mas não representa um snapshot de todas as tabelas de origem. Para rastreabilidade dos dados brutos, prefira os arquivos de staging associados ao manifesto.
