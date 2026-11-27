# Otimização do fluxo de água — Recife

Projeto de Pesquisa Operacional baseado em **fluxo de custo mínimo**. Inclui coleta de dados, preparação da rede, otimização, cenários e relatórios. O exemplo de `Projeto_Otimizacao_Fluxo_Agua.docx` está implementado e pode ser executado sem baixar dados ou configurar banco.

O modelo usa Programação Linear contínua com **SciPy/HiGHS**, que acompanha a instalação do SciPy. A oferta é um limite máximo; a demanda deve ser atendida integralmente. Redes inviáveis recebem um diagnóstico de menor déficit. Não se trata de um simulador hidráulico de pressão e perda de carga.

## Usar as planilhas reais e abrir a interface HTML

Com a `.venv` já instalada e as planilhas da coleta em `data/exports/`:

```bash
source .venv/bin/activate
# Complemento necessário para coletas antigas, cuja malha IBGE não contém população:
python pipeline.py --target excel --sources populacao
python main.py dashboard --academic-model
```

Abra **`results/recife/index.html`** no navegador. O arquivo funciona sem servidor e sem internet. O painel inclui:

- Mapa dos 94 bairros, seleção, zoom, busca, filtro por RPA e camada regional de adutoras.
- População observada, densidade, setores únicos e demanda estimada por bairro.
- Comparação dos cenários de referência, aumento de demanda, redução de perdas, interrupção e aumento de energia.
- Aba **Cálculos e método**: fórmulas com valores das planilhas, rateio por bairro, hipóteses da rede, explicação da Programação Linear e conferência de custos, perdas e balanços por cenário, trecho e nó. Inclui um exercício interativo de vazão para uso em aula.
- Consulta às tarifas ANEEL por data, subgrupo, modalidade e unidade, sem misturar energia e demanda contratada.
- Indicadores SINISA de Recife com código, unidade, aba e célula de origem; download das planilhas e das seleções.

**Os dados são reais; a rede de `--academic-model` é uma abstração de planejamento.** Ela usa uma fonte agregada, centros abstratos de RPA e ligações hipotéticas. A oferta de cenário usa a produção média observada, não uma capacidade máxima medida. Demandas por bairro são rateadas pela população. Capacidades, ligações e parte dos custos não constam das planilhas e ficam identificados como hipóteses. A camada APAC não é apresentada como cadastro operacional da COMPESA.

Para visualizar somente os dados observados e as demandas estimadas, sem gerar essa rede:

```bash
python main.py dashboard --output results/dados_recife
```

Para usar um cadastro próprio já preparado:

```bash
python main.py dashboard --network data/model --scenarios config/meus_cenarios.json
```

O painel usa os arquivos de `data/exports/` a cada geração. Após editar ou atualizar as planilhas, execute o comando novamente e recarregue o HTML. Não é uma conexão automática com o Excel. Os parâmetros acadêmicos estão em `config/academic_recife.json`; podem ser alterados e passados com `--parameters`.

Os dados consolidados ficam em `results/recife/data/dados_reais_recife.xlsx`; a rede em `results/recife/model/`; os resultados do solver em `results/recife/optimization/`. Consulte a [metodologia dos dados reais e do painel](docs/painel.md).

## Executar o exemplo do documento

Python 3.11 ou superior; validado com Python 3.13.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py demo
```

No Windows, use `python -m venv .venv` e `.venv\Scripts\activate`. Se a `.venv` já existir, basta ativá-la e instalar as dependências.

Abra **`results/demo/report.html`** no navegador. Cada cenário tem CSV, Excel, resumo JSON, figura PNG/PDF e uma cópia dos dados utilizados. O relatório funciona localmente, sem servidor.

| Cenário | Custo por hora¹ | Atendimento | Déficit (m³/h) |
| --- | ---: | ---: | ---: |
| Base | 827,00 | 100% | 0 |
| Demanda +20% | inviável | 92,59%² | 40 |
| Interrupção R→E | inviável | 44,44%² | 250 |
| Capacidade R→E ampliada para 500 m³/h | 807,00 | 100% | 0 |
| Custos de saída de E +30% | 931,10 | 100% | 0 |

¹ Unidades relativas do exemplo, não reais. ² Melhor atendimento parcial do diagnóstico, não uma solução viável para a demanda integral.

No cenário-base, os fluxos são R→A = 0, R→C = 50, R→E = 400, E→A = 150, E→B = 120 e E→C = 130 m³/h. São produzidos 450 dos 500 m³/h disponíveis.

## Fluxo de trabalho com os dados coletados

```text
Fontes públicas → pipeline.py → raw / staging / exports
                                  ↓
                  cadastro operacional + parâmetros declarados
                                  ↓
                      main.py prepare → nodes / edges
                                  ↓
                    main.py solve → cenários e relatórios
```

As fontes territoriais e os indicadores não constituem, sozinhos, uma rede operacional. É necessário cadastrar fontes, estações, conexões dirigidas, oferta, capacidades e custos. A geometria de adutoras da APAC serve de apoio ao cadastro; o programa não cria conexões hidráulicas a partir de cruzamentos visuais nem presume sentido de operação.

### 1. Coletar

```bash
python pipeline.py --target excel --sources all
# Ou começar pelas camadas territoriais:
python pipeline.py --target excel --sources ibge recife apac
```

Fontes já configuradas: setores censitários e população por bairro do IBGE 2022, bairros do Recife, APAC/PERH-PE, SINISA referência 2024 e tarifas ANEEL. `--sources all` também coleta o complemento de população. Os endereços externos podem mudar; a execução e os testes locais não dependem de sua disponibilidade.

Todos os destinos (`excel`, `postgres`, `both`) geram também arquivos locais para transformação:

- `data/raw/`: arquivos baixados; downloads interrompidos não substituem o cache válido.
- `data/extracted/`: arquivos extraídos do SINISA.
- `data/staging/`: GeoPackage com CRS para dados espaciais e CSV para tabelas.
- `data/staging/catalog.json`: arquivos, colunas, quantidade de linhas, CRS e hashes.
- `data/exports/`: planilhas XLSX quando solicitado.
- `data/source_manifest.csv`: URLs, datas de coleta e hashes dos arquivos de origem.

As tabelas SINISA em staging têm nome com sufixo hash para evitar colisões entre arquivos/abas. Cada CSV preserva todas as linhas da aba lida. O XLSX consolidado é uma conveniência limitada a 200 abas e um milhão de linhas por aba; use staging ou o original para dados completos. Cabeçalhos de planilhas públicas podem ocupar várias linhas: configure `header` ao ler o arquivo original quando necessário.

Use `--refresh` para baixar novamente; a APAC também usa cache local. Não é necessário coletar todas as fontes para rodar um modelo já preparado.

### 2. Inspecionar e cadastrar a rede

```bash
python main.py inspect data/staging/catalog.json
python main.py inspect data/staging/ibge_setores_recife_2022.gpkg
python main.py inspect data/staging/recife_bairros.gpkg
python main.py inspect data/exports/sinisa_2025_agua_raw.xlsx
```

`inspect` aceita `--sheet NOME_DA_ABA`, `--header 4`, `--sep ';'` e `--encoding latin-1`. A contagem da linha de cabeçalho começa em zero.

```bash
mkdir -p data/operational
cp config/nodes.template.csv data/operational/nodes.csv
cp config/edges.template.csv data/operational/edges.csv
cp config/recife.example.json config/recife.json
```

Preencha os CSVs de cadastro e ajuste `config/recife.json` às colunas efetivamente coletadas. O arquivo de exemplo contém marcadores `SUBSTITUA_...`; não é uma rede real pronta. Os caminhos nele são relativos à pasta da configuração. Se usar outro `DATA_DIR`, ajuste também os caminhos de entrada na configuração.

O consumo de 150 L/pessoa/dia da configuração é uma **hipótese didática explícita**: substitua pelo indicador selecionado ou por uma hipótese justificada. Não é apresentado como dado oficial do Recife. Se a malha IBGE não trouxer população, associe uma tabela de agregados do Censo por código de setor conforme o [guia de dados](docs/dados.md).

### 3. Preparar, validar e resolver

```bash
python main.py prepare --config config/recife.json --output data/model
python main.py validate --input data/model
python main.py solve --input data/model --output results/recife
```

`prepare` pode calcular demandas por população, estimar capacidades por diâmetro/velocidade e calcular custos por consumo específico de energia e tarifa. Essas transformações só são ativadas quando configuradas. Parâmetros, fontes e hashes dos arquivos ficam em `metadata.json`.

Para testar **toda a preparação** antes da coleta, há um exemplo pequeno com população hipotética que reproduz as demandas do documento:

```bash
python main.py prepare --config examples/preparacao/config.json --output data/model_demo
python main.py validate --input data/model_demo
python main.py solve --input data/model_demo --output results/preparacao
```

Se já tiver demandas, capacidades e custos prontos, crie diretamente `nodes.csv` e `edges.csv` e execute `solve`, sem passar por `prepare`.

## Contrato da rede

CSV em UTF-8, separado por vírgulas, com ponto decimal. IDs são textuais, únicos e preservados como texto.

| Arquivo | Campos obrigatórios |
| --- | --- |
| `nodes.csv` | `id`, `type`, `supply_m3_h`, `demand_m3_h` |
| `edges.csv` | `id`, `from_node`, `to_node`, `capacity_m3_h`, `cost_per_m3` |

Tipos de nó: `supply` (fonte), `transit` (intermediário), `demand` (consumidor). Apenas fontes têm oferta positiva e apenas consumidores têm demanda positiva. Todos os valores devem ser finitos e não negativos.

Campos opcionais: `name`, `source`, `source_type`; `x`/`y` nos nós para posicionar a figura; `active` (`true`/`false`, padrão `true`) e `loss_fraction` (de 0 inclusive a 1 exclusive, padrão 0) nos trechos. Custos e demandas não recebem valores padrão. Arcos paralelos são aceitos se seus IDs forem distintos.

Use `source_type` para indicar `OBSERVADO_OFICIAL`, `INFORMADO`, `ESTIMADO` ou `HIPOTETICO`. Campos operacionais sem proveniência declarada são marcados como `INFORMADO`. Um cálculo a partir de dados oficiais continua sendo uma estimativa.

## Cenários

```bash
python main.py solve --input examples/documento \
  --scenarios examples/documento/scenarios.json --output results/cenarios
```

Cada cenário começa na rede-base. Os multiplicadores globais são aplicados primeiro; as alterações por ID são aplicadas depois. Campos e IDs desconhecidos são rejeitados.

```json
[
  {"name": "demanda_10pct", "demand_multiplier": 1.1},
  {"name": "manutencao", "edges": {"R_E": {"active": false}}},
  {"name": "oferta_reduzida", "nodes": {"R": {"supply_m3_h": 400}}},
  {"name": "energia", "cost_multiplier": 1.2}
]
```

Também há `supply_multiplier`, `capacity_multiplier` e `add_edges` (lista de novos trechos com os mesmos campos de `edges.csv`). Um custo agregado só representa energia se essa interpretação estiver justificada nos dados. Uma ampliação compara custos operacionais; o investimento não é incluído automaticamente.

O modo padrão exige atendimento integral. Quando inviável, mantém `status=infeasible`, custo principal nulo e exporta o diagnóstico em campos próprios. Para aceitar explicitamente atendimento parcial:

```bash
python main.py solve --input data/model --allow-shortage --output results/parcial
```

Nesse modo, o solver primeiro minimiza o déficit total e depois minimiza o custo entre as soluções com esse mesmo déficit. Não há penalidade arbitrária capaz de tornar o corte de água mais vantajoso que o atendimento. A alocação do déficit entre bairros não inclui prioridades ou critérios de equidade.

`validate` verifica estrutura e conectividade; somente `solve` verifica a viabilidade com capacidades e perdas. Códigos de saída: `0` execução bem-sucedida, `1` erro de entrada/execução, `2` pelo menos um cenário estrito inviável. `demo` retorna `0` quando conclui seus cenários, inclusive os deliberadamente inviáveis. `--no-plots` dispensa figuras.

## PostgreSQL/PostGIS opcional

Crie o banco `agua_recife`, execute `init.sql` conectado a ele e configure `.env` a partir de `.env.example`.

```bash
python pipeline.py --target both --sources all
python main.py solve --input data/model --output results/recife --postgres
```

A ingestão mantém suas tabelas no schema `raw`. A preparação pode ler essas tabelas usando `table`/`schema` em lugar de `path`. Arquivos locais continuam disponíveis em staging mesmo quando a saída escolhida é PostgreSQL.

`--postgres` acrescenta versões completas da rede em `model.networks` e o histórico em `results.runs`, `results.scenarios`, `results.nodes` e `results.edges`, identificados por `run_id` e cenário. As estruturas variáveis são preservadas em campos JSON textuais. A gravação de uma execução ocorre em uma transação, sem substituir execuções anteriores. As tabelas são criadas na primeira gravação. O banco não é necessário para preparação, otimização ou relatórios locais.

## Arquivos e testes

```text
main.py                 Comandos dashboard, demo, inspect, prepare, validate e solve
pipeline.py             Coleta, cache, manifesto e staging
agua/network.py         Contrato e validação da rede
agua/preparation.py     Demanda, capacidade, custo e proveniência
agua/optimization.py    Programação Linear e diagnóstico de déficit
agua/scenarios.py       Alterações independentes da rede-base
agua/reporting.py       HTML, CSV, Excel, JSON e figuras PNG/PDF
agua/database.py        Histórico opcional no PostgreSQL
agua/real_data.py       Leitura das planilhas reais e consolidação de Recife
agua/academic.py        Rede de planejamento com hipóteses identificadas
agua/dashboard.py       Geração do HTML autônomo e seus dados
web/                    HTML, CSS e JavaScript do painel
examples/               Rede do documento e preparação demonstrativa
config/                 Configuração e cadastros a preencher para Recife
tests/                  Modelo, transformações, CLI e integração da pipeline
```

```bash
python -m pytest -q
```

Os testes usam dados locais/sintéticos e verificam ótimo conhecido, conservação, capacidades, perdas, redes desconectadas, déficit, cenários, agregação espacial, conversão de unidades e proteção do cache. Não acessam serviços públicos nem exigem banco.

Para verificar a interface no navegador, opcionalmente instale as dependências de desenvolvimento e o Chromium:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/check_dashboard.py
```

Esse teste usa o painel já gerado com `--academic-model` e verifica mapa, filtros, cenários, downloads e layout móvel. `--browser CAMINHO` permite usar um Chromium existente.

Consulte a [formulação matemática](docs/modelo.md) e o [guia de preparação dos dados](docs/dados.md). Referências de implementação: [SciPy/HiGHS](https://docs.scipy.org/doc/scipy/reference/optimize.linprog-highs.html) e [junção espacial GeoPandas](https://geopandas.org/en/stable/docs/reference/api/geopandas.sjoin.html).
