"""Contrato de dados e validação da rede, independente da coleta."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

import numpy as np
import pandas as pd


class DataError(ValueError):
    """Dados ausentes ou incompatíveis com o modelo."""


def numeric(series: pd.Series, label: str, minimum: float = 0) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce")
    invalid = ~np.isfinite(values) | (values < minimum)
    if invalid.any():
        raise DataError(f"{label}: valores inválidos nas linhas {list(series.index[invalid][:10])}; "
                        f"use números finitos >= {minimum} e ponto decimal.")
    return values.astype(float)


def boolean(value: object) -> bool:
    if str(value).strip().lower() in {"true", "1", "sim"}:
        return True
    if str(value).strip().lower() in {"false", "0", "nao", "não"}:
        return False
    raise DataError(f"Status inválido: {value!r}. Use true/false.")


@dataclass
class Network:
    nodes: pd.DataFrame
    edges: pd.DataFrame
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.nodes = self.nodes.copy().reset_index(drop=True)
        self.edges = self.edges.copy().reset_index(drop=True)
        self.metadata = dict(self.metadata)
        for frame, required, name in (
            (self.nodes, {"id", "type", "demand_m3_h", "supply_m3_h"}, "nodes"),
            (self.edges, {"id", "from_node", "to_node", "capacity_m3_h", "cost_per_m3"}, "edges"),
        ):
            missing = required - set(frame.columns)
            if missing:
                raise DataError(f"{name}: colunas ausentes: {sorted(missing)}")
            for col in [c for c in ("id", "from_node", "to_node", "type") if c in frame]:
                if frame[col].isna().any() or frame[col].astype(str).str.strip().eq("").any():
                    raise DataError(f"{name}.{col}: identificadores vazios.")
                frame[col] = frame[col].astype(str).str.strip()
            if frame.id.duplicated().any():
                raise DataError(f"{name}: IDs duplicados: {frame.loc[frame.id.duplicated(), 'id'].tolist()}")
            for col, default in (("source", "Informado pelo usuário"), ("source_type", "INFORMADO")):
                if col not in frame:
                    frame[col] = default
        if self.nodes.empty:
            raise DataError("A rede deve conter pelo menos um nó.")
        types = self.nodes.type
        if not types.isin(["supply", "transit", "demand"]).all():
            raise DataError("nodes.type: use supply, transit ou demand.")
        for col in ("demand_m3_h", "supply_m3_h"):
            self.nodes[col] = numeric(self.nodes[col], f"nodes.{col}")
        for col in ("capacity_m3_h", "cost_per_m3"):
            self.edges[col] = numeric(self.edges[col], f"edges.{col}")
        if ((types != "supply") & (self.nodes.supply_m3_h > 0)).any():
            raise DataError("Somente nós supply podem ter oferta positiva.")
        if ((types != "demand") & (self.nodes.demand_m3_h > 0)).any():
            raise DataError("Somente nós demand podem ter demanda positiva.")
        if "name" not in self.nodes:
            self.nodes["name"] = self.nodes.id
        self.nodes["name"] = self.nodes.name.fillna(self.nodes.id)
        if "loss_fraction" not in self.edges:
            self.edges["loss_fraction"] = 0.0
        self.edges["loss_fraction"] = numeric(self.edges.loss_fraction, "edges.loss_fraction")
        if (self.edges.loss_fraction >= 1).any():
            raise DataError("loss_fraction deve ser >= 0 e < 1 (fração, não porcentagem).")
        if "active" not in self.edges:
            self.edges["active"] = True
        self.edges["active"] = self.edges.active.map(boolean)
        endpoints = set(self.edges.from_node) | set(self.edges.to_node)
        missing_nodes = endpoints - set(self.nodes.id)
        if missing_nodes:
            raise DataError(f"Trechos referenciam nós inexistentes: {sorted(missing_nodes)}")
        if (self.edges.from_node == self.edges.to_node).any():
            raise DataError("Trechos com origem igual ao destino não são permitidos.")
        self.metadata.setdefault("flow_unit", "m3/h")
        self.metadata.setdefault("cost_unit", "unidade de custo/m3")

    def save(self, directory: str | Path) -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.nodes.to_csv(directory / "nodes.csv", index=False)
        self.edges.to_csv(directory / "edges.csv", index=False)
        (directory / "metadata.json").write_text(
            json.dumps(self.metadata, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
        )

    @classmethod
    def load(cls, directory: str | Path) -> Network:
        directory = Path(directory)
        meta = directory / "metadata.json"
        return cls(
            pd.read_csv(directory / "nodes.csv", dtype={"id": str}),
            pd.read_csv(directory / "edges.csv", dtype={"id": str, "from_node": str, "to_node": str}),
            json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {},
        )

    def warnings(self) -> list[str]:
        import networkx as nx

        warnings = []
        total = float(self.nodes.demand_m3_h.sum())
        supply = float(self.nodes.supply_m3_h.sum())
        if supply < total:
            warnings.append(f"Oferta total {supply:g} m³/h inferior à demanda {total:g} m³/h.")
        graph = nx.DiGraph()
        graph.add_nodes_from(self.nodes.id)
        graph.add_edges_from(
            (row.from_node, row.to_node) for row in self.edges.itertuples()
            if row.active and row.capacity_m3_h > 0
        )
        reachable = set()
        for source in self.nodes.loc[self.nodes.supply_m3_h > 0, "id"]:
            reachable |= {source} | nx.descendants(graph, source)
        unreachable = self.nodes.loc[
            (self.nodes.demand_m3_h > 0) & ~self.nodes.id.isin(reachable), "id"
        ].tolist()
        if unreachable:
            warnings.append(f"Nós de demanda sem caminho ativo desde uma fonte: {unreachable}")
        if self.edges.loss_fraction.gt(0).any():
            warnings.append("Perdas fixas por trecho ativadas: esta é uma extensão linear do fluxo de custo mínimo.")
        return warnings
