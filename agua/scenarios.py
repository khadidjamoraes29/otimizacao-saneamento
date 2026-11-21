"""Cada cenário parte da rede-base; alterações nunca se acumulam entre cenários."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .network import DataError, Network


def load_scenarios(path: str | Path) -> list[dict]:
    scenarios = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(scenarios, list):
        raise DataError("O arquivo de cenários deve conter uma lista JSON.")
    names = {"base"}
    for scenario in scenarios:
        if not isinstance(scenario, dict) or not isinstance(scenario.get("name"), str):
            raise DataError("Cada cenário deve ter um name textual.")
        name = scenario["name"]
        if not name.strip() or name in names:
            raise DataError(f"Nome de cenário vazio, repetido ou reservado: {name!r}")
        names.add(name)
    return scenarios


def apply_scenario(base: Network, scenario: dict) -> Network:
    allowed = {"name", "description", "demand_multiplier", "supply_multiplier",
               "capacity_multiplier", "cost_multiplier", "nodes", "edges", "add_edges"}
    if set(scenario) - allowed:
        raise DataError(f"Chaves desconhecidas no cenário: {sorted(set(scenario) - allowed)}")
    nodes, edges = base.nodes.copy(), base.edges.copy()
    for key, frame, column in (
        ("demand_multiplier", nodes, "demand_m3_h"),
        ("supply_multiplier", nodes, "supply_m3_h"),
        ("capacity_multiplier", edges, "capacity_m3_h"),
        ("cost_multiplier", edges, "cost_per_m3"),
    ):
        try:
            multiplier = float(scenario.get(key, 1))
        except (ValueError, TypeError) as exc:
            raise DataError(f"{key} deve ser um número finito >= 0.") from exc
        if not math.isfinite(multiplier) or multiplier < 0:
            raise DataError(f"{key} deve ser um número finito >= 0.")
        frame[column] *= multiplier
    for key, frame, editable in (
        ("nodes", nodes, {"demand_m3_h", "supply_m3_h"}),
        ("edges", edges, {"capacity_m3_h", "cost_per_m3", "loss_fraction", "active"}),
    ):
        changes = scenario.get(key, {})
        if not isinstance(changes, dict):
            raise DataError(f"{key}: use um objeto com IDs e alterações.")
        for identifier, updates in changes.items():
            if identifier not in set(frame.id):
                raise DataError(f"{key}: ID desconhecido no cenário: {identifier}")
            if not isinstance(updates, dict) or set(updates) - editable:
                raise DataError(f"{key}.{identifier}: campos permitidos: {sorted(editable)}")
            for column, value in updates.items():
                frame.loc[frame.id == identifier, column] = value
    if "add_edges" in scenario:
        import pandas as pd

        additions = scenario["add_edges"]
        if not isinstance(additions, list):
            raise DataError("add_edges deve ser uma lista de trechos completos.")
        if additions:
            # Validação separada preenche os opcionais antes da concatenação.
            new = Network(nodes, pd.DataFrame(additions), base.metadata)
            edges = pd.concat([edges, new.edges], ignore_index=True)
    metadata = {**base.metadata, "scenario": scenario}
    return Network(nodes, edges, metadata)
