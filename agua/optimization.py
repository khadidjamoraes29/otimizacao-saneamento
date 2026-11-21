"""Fluxo contínuo de custo mínimo com HiGHS e diagnóstico lexicográfico."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, vstack

from .network import Network


@dataclass
class Result:
    summary: dict
    nodes: pd.DataFrame
    edges: pd.DataFrame


def solve(network: Network, name: str = "base", allow_shortage: bool = False) -> Result:
    """Oferta é um limite máximo; demanda integral é obrigatória por padrão.

    Se inviável, resolve duas PLs para diagnóstico: primeiro minimiza o déficit
    total, depois o custo com esse déficit fixado. Não usa penalidade arbitrária.
    """
    nodes, edges = network.nodes, network.edges
    n, m = len(nodes), len(edges)
    lookup = {node: i for i, node in enumerate(nodes.id)}
    # Variáveis: fluxo de cada arco, produção em cada nó, déficit em cada nó.
    rows, cols, values = [], [], []
    for j, edge in enumerate(edges.itertuples()):
        rows.extend([lookup[edge.from_node], lookup[edge.to_node]])
        cols.extend([j, j])
        values.extend([-1.0, 1.0 - edge.loss_fraction])
    for i in range(n):
        rows.extend([i, i])
        cols.extend([m + i, m + n + i])
        values.extend([1.0, 1.0])
    a_eq = coo_matrix((values, (rows, cols)), shape=(n, m + 2 * n)).tocsr()
    demand = nodes.demand_m3_h.to_numpy()
    capacities = np.where(edges.active, edges.capacity_m3_h, 0.0)
    bounds = ([(0, cap) for cap in capacities]
              + [(0, cap) for cap in nodes.supply_m3_h]
              + [(0, 0)] * n)
    costs = np.r_[edges.cost_per_m3.to_numpy(), np.zeros(2 * n)]
    options = {"primal_feasibility_tolerance": 1e-8, "dual_feasibility_tolerance": 1e-8}
    solution = linprog(costs, A_eq=a_eq, b_eq=demand, bounds=bounds, method="highs", options=options)
    integral_feasible = bool(solution.success)
    if solution.status == 2:
        bounds[-n:] = [(0, d) for d in demand]
        shortage_objective = np.r_[np.zeros(m + n), np.ones(n)]
        first = linprog(shortage_objective, A_eq=a_eq, b_eq=demand,
                        bounds=bounds, method="highs", options=options)
        if not first.success:
            raise RuntimeError(f"Falha no diagnóstico de déficit: {first.message}")
        a_relaxed = vstack([a_eq, coo_matrix(shortage_objective.reshape(1, -1))]).tocsr()
        solution = linprog(costs, A_eq=a_relaxed, b_eq=np.r_[demand, first.fun],
                           bounds=bounds, method="highs", options=options)
    if not solution.success:
        raise RuntimeError(f"O solver não concluiu a otimização (status {solution.status}): {solution.message}")

    x = solution.x.copy()
    x[x == 0] = 0.0  # Evita exibir -0.0 sem arredondar fluxos positivos.
    residual = np.asarray(a_eq @ x - demand)
    # Verificação independente antes de exportar qualquer solução.
    violation = max([0.0] + [max(lo - v, v - hi) for v, (lo, hi) in zip(x, bounds)])
    if np.max(np.abs(residual)) > 1e-6 or violation > 1e-6:
        raise RuntimeError("O solver retornou uma solução fora da tolerância de conservação/capacidade.")

    out_edges = edges.copy()
    out_edges["effective_capacity_m3_h"] = capacities
    out_edges["flow_m3_h"] = x[:m]
    out_edges["delivered_m3_h"] = x[:m] * (1 - edges.loss_fraction)
    out_edges["lost_m3_h"] = x[:m] * edges.loss_fraction
    out_edges["utilization_pct"] = np.divide(
        100 * x[:m], capacities, out=np.zeros(m), where=capacities > 0
    )
    out_edges["saturated"] = (capacities > 0) & np.isclose(x[:m], capacities, atol=1e-6, rtol=0)
    out_edges["transport_cost_per_h"] = x[:m] * edges.cost_per_m3
    out_nodes = nodes.copy()
    out_nodes["produced_m3_h"] = x[m:m + n]
    out_nodes["shortage_m3_h"] = x[m + n:]
    out_nodes["served_m3_h"] = demand - x[m + n:]
    out_nodes["inflow_m3_h"] = nodes.id.map(out_edges.groupby("to_node").delivered_m3_h.sum()).fillna(0)
    out_nodes["outflow_m3_h"] = nodes.id.map(out_edges.groupby("from_node").flow_m3_h.sum()).fillna(0)
    out_nodes["balance_residual_m3_h"] = residual
    total_demand = float(demand.sum())
    shortage = float(out_nodes.shortage_m3_h.sum())
    status = "optimal" if integral_feasible else ("partial" if allow_shortage else "infeasible")
    summary = {
        "scenario": name,
        "status": status,
        "full_demand_feasible": integral_feasible,
        "flow_interpretation": "solution" if status != "infeasible" else "diagnostic_only",
        "cost_per_h": float(solution.fun) if status != "infeasible" else None,
        "diagnostic_cost_per_h": float(solution.fun) if status == "infeasible" else None,
        "cost_unit": network.metadata["cost_unit"],
        "total_demand_m3_h": total_demand,
        "total_supply_capacity_m3_h": float(nodes.supply_m3_h.sum()),
        "total_produced_m3_h": float(out_nodes.produced_m3_h.sum()),
        "total_served_m3_h": total_demand - shortage,
        "total_shortage_m3_h": shortage,
        "coverage_pct": 100 * (total_demand - shortage) / total_demand if total_demand else 100.0,
        "total_losses_m3_h": float(out_edges.lost_m3_h.sum()),
        "saturated_edges": out_edges.loc[out_edges.saturated, "id"].tolist(),
        "max_balance_residual_m3_h": float(np.max(np.abs(residual))),
        "warnings": network.warnings(),
        "solver": "scipy.optimize.linprog / HiGHS",
        "solver_message": solution.message,
    }
    return Result(summary, out_nodes, out_edges)
