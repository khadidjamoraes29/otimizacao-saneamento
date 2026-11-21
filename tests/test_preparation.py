import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from agua.network import DataError, Network
from agua.preparation import parameter, population_by_neighborhood, prepare
from agua.optimization import solve


ROOT = Path(__file__).resolve().parents[1]


def test_population_preparation_reproduces_example(tmp_path):
    network = prepare(ROOT / "examples/preparacao/config.json", tmp_path / "model")
    assert solve(network).summary["cost_per_h"] == pytest.approx(827)
    assert network.nodes.set_index("id").loc["A", "demand_m3_h"] == pytest.approx(150)
    assert network.metadata["input_files"][0]["sha256"]
    assert Network.load(tmp_path / "model").nodes.demand_m3_h.sum() == 450


def make_geo(tmp_path):
    sectors = gpd.GeoDataFrame({"id": ["001", "002"], "population": [2400, 4800]},
                               geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=4326)
    areas = gpd.GeoDataFrame({"code": ["A", "B"], "name": ["Bairro A", "Bairro B"]},
                             geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=4326)
    sectors.to_file(tmp_path / "sectors.gpkg", driver="GPKG")
    areas.to_file(tmp_path / "areas.gpkg", driver="GPKG")
    return {"sectors": {"path": "sectors.gpkg"}, "neighborhoods": {"path": "areas.gpkg"},
            "population_column": "population", "neighborhood_id_column": "code",
            "neighborhood_name_column": "name", "node_prefix": ""}


def test_spatial_aggregation_preserves_population(tmp_path):
    config = make_geo(tmp_path)
    result = population_by_neighborhood(config, tmp_path)
    assert result.population.sum() == 7200
    assert result.set_index("node_id").population.to_dict() == {"A": 2400, "B": 4800}


def test_overlapping_neighborhoods_are_rejected(tmp_path):
    config = make_geo(tmp_path)
    gpd.GeoDataFrame({"code": ["A", "B"], "name": ["A", "B"]},
                     geometry=[box(0, 0, 2, 1), box(0, 0, 2, 1)], crs=4326).to_file(
        tmp_path / "areas.gpkg", driver="GPKG"
    )
    with pytest.raises(DataError, match="mais de um bairro"):
        population_by_neighborhood(config, tmp_path)


def test_unmatched_sectors_are_not_silently_discarded(tmp_path):
    config = make_geo(tmp_path)
    gpd.GeoDataFrame({"code": ["A"], "name": ["A"]}, geometry=[box(0, 0, 1, 1)], crs=4326).to_file(
        tmp_path / "areas.gpkg", driver="GPKG"
    )
    with pytest.raises(DataError, match="sem bairro"):
        population_by_neighborhood(config, tmp_path)


def test_missing_population_requires_census_table(tmp_path):
    config = make_geo(tmp_path)
    config["population_column"] = "not_available"
    with pytest.raises(DataError, match="population_table"):
        population_by_neighborhood(config, tmp_path)


def test_indicator_selection_and_unit_conversion(tmp_path):
    pd.DataFrame({"municipio": ["Recife", "Olinda"], "tarifa": ["750,50", "800,00"]}).to_csv(
        tmp_path / "tariffs.csv", index=False
    )
    spec = {"source": "Fixture", "source_type": "HIPOTETICO", "column": "tarifa", "decimal": ",", "scale": .001,
            "dataset": {"path": "tariffs.csv", "filters": {"municipio": "Recife"}}}
    assert parameter(spec, tmp_path, "tariff") == pytest.approx(.7505)
    spec["dataset"].pop("filters")
    with pytest.raises(DataError, match="exatamente uma"):
        parameter(spec, tmp_path, "tariff")


def test_capacity_energy_and_generated_demand_nodes(tmp_path):
    pd.DataFrame([{"id": "S", "type": "supply", "supply_m3_h": 1000, "demand_m3_h": 0}]).to_csv(
        tmp_path / "nodes.csv", index=False
    )
    pd.DataFrame([{"id": "SD", "from_node": "S", "to_node": "D", "diameter": 100, "energy": .5}]).to_csv(
        tmp_path / "edges.csv", index=False
    )
    pd.DataFrame([{"node_id": "D", "population": 2400}]).to_csv(tmp_path / "population.csv", index=False)
    def p(value):
        return {"value": value, "source": "Fixture", "source_type": "HIPOTETICO"}
    config = {"nodes": {"path": "nodes.csv"}, "edges": {"path": "edges.csv"},
              "demand": {"method": "population_table", "population_table": {"path": "population.csv"},
                         "consumption_l_person_day": p(100), "create_nodes": True},
              "capacity": {"diameter_mm_column": "diameter", "velocity_m_s": p(1)},
              "cost": {"specific_energy_kwh_m3_column": "energy", "tariff_brl_kwh": p(.8)}}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    network = prepare(path, tmp_path / "model")
    assert network.edges.capacity_m3_h.iloc[0] == pytest.approx(28.27433388)
    assert network.edges.cost_per_m3.iloc[0] == pytest.approx(.4)
    assert solve(network).summary["cost_per_h"] == pytest.approx(4)
