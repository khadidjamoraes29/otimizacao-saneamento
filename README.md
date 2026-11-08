# Pipeline de dados — Otimização do Fluxo de Água / Recife

Pipeline inicial de ingestão para o projeto de fluxo de custo mínimo.

## Fontes incluídas

- IBGE Censo 2022: setores censitários de Pernambuco; a pipeline filtra Recife (código 2611606).
- SINISA 2025: resultados com ano de referência 2024.
- APAC / PERH-PE 2022: camada de adutoras do serviço Sistemas Integrados de Abastecimento.
- Prefeitura do Recife: Bairros do Recife via API CKAN.
- ANEEL: tarifas homologadas das distribuidoras, filtrando referências a Pernambuco/CELPE/Neoenergia PE.

## Instalação

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
# source .venv/bin/activate

pip install -r requirements.txt
```

## Apenas Excel

Use XLSX, não XLS. O formato XLS antigo limita a planilha a 65.536 linhas.

```bash
python pipeline.py --target excel --sources all
```

Os arquivos serão gerados em `data/exports/`.

## PostgreSQL/PostGIS

Crie o banco, por exemplo:

```sql
CREATE DATABASE agua_recife;
```

Depois conecte ao banco e execute `init.sql`. Copie `.env.example` para `.env` e configure a conexão.

```bash
python pipeline.py --target postgres --sources all
```

Para salvar simultaneamente no banco e em XLSX:

```bash
python pipeline.py --target both --sources all
```

## Rodar só uma fonte

```bash
python pipeline.py --target both --sources ibge apac
```

## Atualização forçada

```bash
python pipeline.py --target both --sources all --refresh
```

## Organização das camadas

- `data/raw`: arquivos exatamente como baixados.
- `data/extracted`: conteúdo de arquivos ZIP.
- `data/exports`: saídas XLSX.
- PostgreSQL `raw`: tabelas ingeridas sem transformação substantiva.
- PostgreSQL `staging`: reservado para limpeza e padronização.
- PostgreSQL `model`: reservado para `nodes`, `edges`, demandas, capacidades e custos usados pelo PuLP.
- `data/source_manifest.csv`: URL, data de download, tamanho e SHA-256 para rastreabilidade.

## Próxima etapa recomendada

Não alimente o PuLP diretamente das tabelas `raw`. Crie depois um segundo script de transformação que gere, no schema `model`:

- `model.nodes`: fontes, nós intermediários e nós de demanda;
- `model.edges`: origem, destino, capacidade, custo unitário, perdas e status;
- `model.scenarios`: alterações de capacidade/custo/oferta/demanda;
- `model.parameters`: parâmetros globais e respectivas fontes.

Assim a ingestão permanece independente do modelo de otimização.
