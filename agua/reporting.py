"""Relatórios locais e exportações reproduzíveis, sem servidor web."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import importlib.metadata
import json
import os
from pathlib import Path
from uuid import uuid4

import pandas as pd

from .network import Network
from .optimization import Result


def write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def plot_network(result: Result, output: Path) -> None:
    os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parent.parent / ".mplconfig"))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch
    import networkx as nx
    import numpy as np

    nodes, edges = result.nodes, result.edges
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(nodes.id)
    graph.add_edges_from((r.from_node, r.to_node, r.id) for r in edges.itertuples())
    if {"x", "y"}.issubset(nodes.columns) and nodes[["x", "y"]].apply(pd.to_numeric, errors="coerce").notna().all().all():
        positions = {r.id: (float(r.x), float(r.y)) for r in nodes.itertuples()}
    else:
        positions = nx.spring_layout(graph, seed=42, weight=None)
    fig, ax = plt.subplots(figsize=(12, 8), layout="constrained")
    colors = nodes.type.map({"supply": "#25766b", "transit": "#e2aa3b", "demand": "#699aca"})
    nx.draw_networkx_nodes(graph, positions, node_color=colors.tolist(), node_size=1100, ax=ax,
                           edgecolors="white", linewidths=2)
    labels = {r.id: f"{r.id}\n{r.served_m3_h:.1f}/{r.demand_m3_h:.1f}" if r.type == "demand" else r.id
              for r in nodes.itertuples()}
    nx.draw_networkx_labels(graph, positions, labels=labels, font_size=9, ax=ax)
    counts = {}
    totals = {}
    for row in edges.itertuples():
        key = tuple(sorted([row.from_node, row.to_node]))
        totals[key] = totals.get(key, 0) + 1
    for row in edges.itertuples():
        key = tuple(sorted([row.from_node, row.to_node]))
        order = counts.get(key, 0)
        counts[key] = order + 1
        curve = (order - (totals[key] - 1) / 2) * 0.26
        # Curvatura em orientação canônica para separar também arcos opostos.
        if row.from_node != key[0]:
            curve *= -1
        start, end = np.array(positions[row.from_node]), np.array(positions[row.to_node])
        color = "#b64a3c" if row.saturated else "#526b7c"
        if not row.active:
            color = "#aaaaaa"
        arrow = FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=16,
                                shrinkA=23, shrinkB=23, connectionstyle=f"arc3,rad={curve}",
                                linewidth=1 + row.utilization_pct / 45, color=color,
                                linestyle="-" if row.active else "--", zorder=1)
        ax.add_patch(arrow)
        if len(edges) <= 60:
            delta = end - start
            mid = (start + end) / 2 + curve * np.array([delta[1], -delta[0]]) / 2
            ax.text(*mid, f"{row.id}: {row.flow_m3_h:.1f}/{row.effective_capacity_m3_h:.1f}",
                    fontsize=8, ha="center", va="center", zorder=4,
                    bbox={"facecolor": "white", "alpha": .92, "edgecolor": "none", "pad": 2})
    suffix = " — diagnóstico de atendimento parcial" if result.summary["status"] == "infeasible" else ""
    ax.set_title(f"{result.summary['scenario']}{suffix}\nFluxo / capacidade em m³/h", fontsize=15)
    ax.text(.5, -.03, "Verde: fonte • Amarelo: intermediário • Azul: consumo • Vermelho: trecho saturado\n"
            "Nos consumidores: atendido / demanda. Posição esquemática; não é simulação hidráulica.",
            transform=ax.transAxes, ha="center", fontsize=9)
    ax.margins(.2)
    ax.axis("off")
    fig.savefig(output / "network.png", dpi=160)
    fig.savefig(output / "network.pdf")
    plt.close(fig)


def export_run(networks: list[Network], results: list[Result], output: str | Path,
               plots: bool = True) -> dict:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    run = {"run_id": str(uuid4()), "created_at_utc": datetime.now(timezone.utc).isoformat(),
           "versions": {pkg: importlib.metadata.version(pkg) for pkg in ("numpy", "pandas", "scipy")},
           "scenarios": []}
    summaries = []
    sections = []
    for i, (network, result) in enumerate(zip(networks, results, strict=True)):
        # Diretórios numerados evitam colisão e nomes de cenário usados como caminhos.
        relative = f"{i:02d}"
        folder = output / relative
        folder.mkdir(parents=True, exist_ok=True)
        network.save(folder / "input")
        write_json(folder / "summary.json", result.summary)
        result.nodes.to_csv(folder / "nodes.csv", index=False)
        result.edges.to_csv(folder / "edges.csv", index=False)
        with pd.ExcelWriter(folder / "results.xlsx", engine="openpyxl") as writer:
            pd.DataFrame([{k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                           for k, v in result.summary.items()}]).to_excel(writer, sheet_name="resumo", index=False)
            result.nodes.to_excel(writer, sheet_name="nos", index=False)
            result.edges.to_excel(writer, sheet_name="trechos", index=False)
        if plots:
            plot_network(result, folder)
        run["scenarios"].append({"name": result.summary["scenario"], "directory": relative})
        summaries.append(result.summary)
        is_diagnostic = result.summary["status"] == "infeasible"
        notice = ("<p class='warning'>Atendimento integral inviável. As tabelas e a figura mostram apenas "
                  "o diagnóstico de menor déficit; não representam uma solução viável do problema original.</p>"
                  if is_diagnostic else "")
        image = f"<img src='{relative}/network.png' alt='Fluxos por trecho'>" if plots else ""
        warnings = "".join(f"<li>{escape(item)}</li>" for item in result.summary["warnings"])
        node_columns = ["id", "demand_m3_h", "produced_m3_h", "served_m3_h", "shortage_m3_h"]
        edge_columns = ["id", "from_node", "to_node", "flow_m3_h", "effective_capacity_m3_h",
                        "utilization_pct", "lost_m3_h", "transport_cost_per_h"]
        sections.append(f"<section><h2>{escape(result.summary['scenario'])}</h2>{notice}<ul>{warnings}</ul>"
                        f"{image}<p><a href='{relative}/results.xlsx'>Planilha Excel</a> · "
                        f"<a href='{relative}/summary.json'>Resumo JSON</a></p><h3>Nós</h3>"
                        f"<div class='table'>{result.nodes[node_columns].to_html(index=False, float_format=lambda x: f'{x:.3f}')}</div>"
                        f"<h3>Trechos</h3><div class='table'>{result.edges[edge_columns].to_html(index=False, float_format=lambda x: f'{x:.3f}')}</div></section>")
    comparison = pd.DataFrame(summaries).drop(columns=["warnings", "solver_message", "saturated_edges"])
    comparison.to_csv(output / "comparison.csv", index=False)
    comparison.to_excel(output / "comparison.xlsx", index=False, engine="openpyxl")
    write_json(output / "run.json", run)
    write_json(output / "comparison.json", summaries)
    columns = ["scenario", "status", "cost_per_h", "diagnostic_cost_per_h", "total_demand_m3_h",
               "total_served_m3_h", "total_shortage_m3_h", "coverage_pct"]
    table = comparison[columns].to_html(index=False, na_rep="—", float_format=lambda x: f"{x:.3f}")
    unit = escape(str(networks[0].metadata["cost_unit"]))
    html = ("<!doctype html><html lang='pt-BR'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>Otimização do abastecimento</title><style>"
            "body{font:16px system-ui,sans-serif;color:#233745;background:#f3f6f7;margin:0}"
            "main{max-width:1250px;margin:auto;padding:32px}section{background:white;padding:24px;margin:24px 0;border-radius:12px}"
            "h1,h2{color:#205f59}img{width:100%;max-width:1000px}table{border-collapse:collapse;font-size:13px;width:100%}"
            "td,th{padding:9px;border:1px solid #dce5e7;text-align:right}th{background:#e8f0ef}"
            ".table{overflow-x:auto}.warning{background:#fff0dc;padding:16px}a{color:#206b8b}"
            "</style><main><h1>Otimização do fluxo de água</h1>"
            f"<p>Execução {run['run_id']} · {run['created_at_utc']}</p>"
            "<p>Modelo linear de capacidade e custo. Demandas em m³/h; oferta é um limite máximo. "
            f"Custo unitário: {unit}. O custo total soma fluxo × custo unitário e corresponde a uma hora.</p>"
            "<p>Uma demanda estimada por população não é uma medição de consumo. A rede não calcula pressão, "
            "perda de carga, nível de reservatório ou operação dinâmica de bombas. Trechos saturados indicam "
            "limites atingidos; isoladamente não demonstram retorno de um investimento.</p>"
            f"<h2>Comparação de cenários</h2><div class='table'>{table}</div>"
            "<p>optimal: atendimento integral; infeasible: somente diagnóstico; partial: atendimento parcial autorizado. "
            "Custos de cenários com volumes atendidos diferentes não são diretamente comparáveis.</p>"
            + "".join(sections) + "</main></html>")
    (output / "report.html").write_text(html, encoding="utf-8")
    return run
