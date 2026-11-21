from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from agua.network import DataError, Network
from agua.optimization import solve
from agua.scenarios import apply_scenario, load_scenarios


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def network():
    return Network.load(ROOT / "examples/documento")


def simple_network(supply=20, demand=10, loss=0, capacity=20, cost=2):
    return Network(pd.DataFrame([
        {"id": "S", "type": "supply", "supply_m3_h": supply, "demand_m3_h": 0},
        {"id": "D", "type": "demand", "supply_m3_h": 0, "demand_m3_h": demand},
    ]), pd.DataFrame([
        {"id": "SD", "from_node": "S", "to_node": "D", "capacity_m3_h": capacity,
         "cost_per_m3": cost, "loss_fraction": loss}
    ]))


def test_document_known_optimum_and_balances(network):
    result = solve(network)
    assert result.summary["status"] == "optimal"
    assert result.summary["cost_per_h"] == pytest.approx(827)
    assert result.summary["total_produced_m3_h"] == pytest.approx(450)
    expected = {"R_A": 0, "R_C": 50, "R_E": 400, "E_A": 150, "E_B": 120, "E_C": 130}
    assert result.edges.set_index("id").flow_m3_h.to_dict() == pytest.approx(expected)
    # Verificação independente nos relatórios, incluindo oferta não utilizada.
    n = result.nodes
    assert np.allclose(n.inflow_m3_h + n.produced_m3_h, n.outflow_m3_h + n.served_m3_h)
    assert (result.edges.flow_m3_h <= result.edges.capacity_m3_h + 1e-8).all()


def test_outage_is_infeasible_and_preserves_base(network):
    alternate = apply_scenario(network, {"name": "outage", "edges": {"R_E": {"active": False}}})
    result = solve(alternate)
    assert result.summary["status"] == "infeasible"
    assert result.summary["cost_per_h"] is None
    assert result.summary["flow_interpretation"] == "diagnostic_only"
    assert result.summary["total_shortage_m3_h"] == pytest.approx(250)
    assert result.edges.set_index("id").loc["R_E", "flow_m3_h"] == 0
    assert network.edges.active.all()
    assert solve(alternate, allow_shortage=True).summary["status"] == "partial"


def test_demand_and_capacity_scenarios(network):
    growth = apply_scenario(network, {"demand_multiplier": 1.2})
    assert solve(growth).summary["total_shortage_m3_h"] == pytest.approx(40)
    expansion = apply_scenario(network, {"edges": {"R_E": {"capacity_m3_h": 500}}})
    assert solve(expansion).summary["cost_per_h"] == pytest.approx(807)


def test_losses_change_required_production():
    result = solve(simple_network(loss=.2))
    assert result.summary["total_produced_m3_h"] == pytest.approx(12.5)
    assert result.summary["total_losses_m3_h"] == pytest.approx(2.5)
    assert result.summary["cost_per_h"] == pytest.approx(25)


def test_losses_can_make_apparently_sufficient_supply_infeasible():
    result = solve(simple_network(supply=10, loss=.2))
    assert result.summary["status"] == "infeasible"
    assert result.summary["total_shortage_m3_h"] == pytest.approx(2)


def test_shortage_is_minimized_even_when_service_is_expensive():
    result = solve(simple_network(supply=6, cost=1e8), allow_shortage=True)
    assert result.summary["total_served_m3_h"] == pytest.approx(6)
    assert result.summary["total_shortage_m3_h"] == pytest.approx(4)


def test_parallel_edges_use_cheaper_route_first():
    network = simple_network(capacity=6)
    network.edges = pd.concat([network.edges, pd.DataFrame([{
        **network.edges.iloc[0].to_dict(), "id": "SD2", "capacity_m3_h": 10, "cost_per_m3": 3
    }])], ignore_index=True)
    result = solve(Network(network.nodes, network.edges))
    assert result.summary["cost_per_h"] == pytest.approx(24)


def test_empty_edges_produces_valid_deficit_diagnostic():
    network = simple_network()
    result = solve(Network(network.nodes, network.edges.iloc[:0]))
    assert result.summary["total_shortage_m3_h"] == pytest.approx(10)


def test_zero_demand_does_not_force_production():
    result = solve(simple_network(demand=0))
    assert result.summary["total_produced_m3_h"] == pytest.approx(0)
    assert result.summary["coverage_pct"] == 100


@pytest.mark.parametrize("column,value", [("capacity_m3_h", -1), ("cost_per_m3", float("nan")),
                                         ("cost_per_m3", -1), ("loss_fraction", 1),
                                         ("loss_fraction", float("inf")), ("active", "talvez"),
                                         ("to_node", "UNKNOWN"), ("to_node", "S")])
def test_bad_edge_values_rejected(column, value):
    network = simple_network()
    edges = network.edges.astype(object)
    edges.loc[0, column] = value
    with pytest.raises(DataError):
        Network(network.nodes, edges)


def test_duplicate_ids_rejected(network):
    with pytest.raises(DataError, match="duplicados"):
        Network(network.nodes, pd.concat([network.edges, network.edges.iloc[[0]]]))


def test_consumer_cannot_generate_water(network):
    nodes = network.nodes.copy()
    nodes.loc[nodes.id == "A", "supply_m3_h"] = 10
    with pytest.raises(DataError, match="Somente nós supply"):
        Network(nodes, network.edges)


def test_scenario_typo_and_unknown_ids_rejected(network):
    with pytest.raises(DataError):
        apply_scenario(network, {"demand_multipler": 2})
    with pytest.raises(DataError):
        apply_scenario(network, {"edges": {"unknown": {"active": False}}})
    with pytest.raises(DataError):
        apply_scenario(network, {"demand_multiplier": -1})


def test_add_edge_without_optional_columns(network):
    alternate = apply_scenario(network, {"add_edges": [
        {"id": "R_B", "from_node": "R", "to_node": "B", "capacity_m3_h": 120, "cost_per_m3": 0.1}
    ]})
    assert solve(alternate).summary["cost_per_h"] < 827
    assert len(network.edges) == 6


def test_reserved_scenario_name_rejected(tmp_path):
    path = tmp_path / "scenarios.json"
    path.write_text('[{"name": "base"}]')
    with pytest.raises(DataError):
        load_scenarios(path)
