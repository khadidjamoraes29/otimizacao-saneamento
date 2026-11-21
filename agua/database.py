"""Persistência opcional; a execução local não depende de PostgreSQL."""
from __future__ import annotations

import json

import pandas as pd
from sqlalchemy import text

from .network import Network
from .optimization import Result


def save_run(networks: list[Network], results: list[Result], run: dict) -> None:
    from pipeline import get_engine

    engine = get_engine()
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS model"))
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS results"))
            # JSON conserva os contratos de histórico mesmo com colunas opcionais novas.
            model_rows, node_rows, edge_rows, summaries = [], [], [], []
            for network, result in zip(networks, results, strict=True):
                common = {"run_id": run["run_id"], "scenario": result.summary["scenario"]}
                model_rows.append({**common, "metadata_json": json.dumps(network.metadata, ensure_ascii=False),
                                   "nodes_json": network.nodes.to_json(orient="records", force_ascii=False),
                                   "edges_json": network.edges.to_json(orient="records", force_ascii=False)})
                summaries.append({**common, "status": result.summary["status"],
                                  "summary_json": json.dumps(result.summary, ensure_ascii=False)})
                for frame, destination in ((result.nodes, node_rows), (result.edges, edge_rows)):
                    for record in json.loads(frame.to_json(orient="records", force_ascii=False)):
                        destination.append({**common, "id": record["id"],
                                            "data_json": json.dumps(record, ensure_ascii=False)})
            tables = [("model", "networks", model_rows), ("results", "scenarios", summaries),
                      ("results", "nodes", node_rows), ("results", "edges", edge_rows),
                      ("results", "runs", [{"run_id": run["run_id"], "created_at_utc": run["created_at_utc"],
                                             "metadata_json": json.dumps(run, ensure_ascii=False)}])]
            for schema, name, rows in tables:
                if rows:
                    pd.DataFrame(rows).to_sql(name, connection, schema=schema, if_exists="append", index=False)
    finally:
        engine.dispose()
