import json
from pathlib import Path

import geopandas as gpd
import openpyxl
import pandas as pd
import pytest
from shapely.geometry import box

from agua.academic import build_academic_network
from agua.network import DataError
from agua.optimization import solve
from agua.real_data import extract_sinisa, normalized_name, parse_number, spatial_excel
from agua.scenarios import apply_scenario


@pytest.mark.parametrize("value,expected", [("239.95", 239.95), ("1.234,56", 1234.56),
                                           (",00", 0), ("Não calculado (divisão por zero)", None),
                                           (None, None), (float("nan"), None)])
def test_localized_number_and_missing_values(value, expected):
    assert parse_number(value) == expected


def sinisa_fixture(path, shift=0, duplicate=False):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "indicadores"
    sheet.append(["Título"] + [None] * 19)
    sheet.append(["Ano de referência 2024", "SINISA_AGUA_Indicadores_Base Municipal_2024.xlsx"])
    for _ in range(shift):
        sheet.append(["Outra linha de título"])
    sheet.append(["Código IBGE", "Consumo médio", "Não disponível"])
    sheet.append([None, "l/hab/dia", "%"])
    sheet.append(["cod_IBGE", "IAG2006", "IAG0003"])
    sheet.append(["2611606", 239.95, "Não calculado (divisão por zero)"])
    sheet.append(["2609600", 100, 20])
    if duplicate:
        sheet.append(["2611606", 239.95, "Não calculado (divisão por zero)"])
    book.save(path)


@pytest.mark.parametrize("shift", [0, 4])
def test_sinisa_header_detection_and_exact_municipal_selection(tmp_path, shift):
    path = tmp_path / "sinisa.xlsx"
    sinisa_fixture(path, shift)
    indicators, _ = extract_sinisa(path)
    assert len(indicators) == 2
    assert indicators[0]["code"] == "IAG2006"
    assert indicators[0]["value"] == 239.95
    assert indicators[0]["cell"] == f"B{6 + shift}"
    assert indicators[1]["value"] is None
    assert "Não calculado" in indicators[1]["raw"]


def test_ambiguous_municipal_rows_raise_error(tmp_path):
    path = tmp_path / "sinisa.xlsx"
    sinisa_fixture(path, duplicate=True)
    with pytest.raises(DataError, match="esperada uma linha"):
        extract_sinisa(path)


def test_truncated_excel_geometry_is_recovered_by_id(tmp_path):
    (tmp_path / "exports").mkdir()
    (tmp_path / "staging").mkdir()
    pd.DataFrame({"id": ["B", "A"], "geometry_wkt": [box(1, 0, 2, 1).wkt, "POLYGON ((TRUNCATED"]}).to_excel(
        tmp_path / "exports/shapes.xlsx", index=False
    )
    original = gpd.GeoDataFrame({"id": ["A", "B"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=4326)
    original.to_file(tmp_path / "staging/shapes.gpkg", driver="GPKG")
    result, note = spatial_excel(tmp_path, "shapes", "id", "EPSG:4326")
    assert note["recovered_geometries"] == 1
    assert result.set_index("id").loc["A", "geometry"].equals(box(0, 0, 1, 1))
    assert note["recovery_sha256"]


def test_truncated_geometry_without_original_is_not_silently_discarded(tmp_path):
    (tmp_path / "exports").mkdir()
    pd.DataFrame({"id": ["A"], "geometry_wkt": ["POLYGON ((TRUNCATED"]}).to_excel(
        tmp_path / "exports/shapes.xlsx", index=False
    )
    with pytest.raises(DataError, match="falta"):
        spatial_excel(tmp_path, "shapes", "id", "EPSG:4326")


def test_explicit_neighborhood_alias():
    assert normalized_name("COHAB - Ibura de Cima") == normalized_name("Cohab")
    assert normalized_name("Várzea") == "VARZEA"


def test_academic_network_uses_data_totals_and_marks_assumptions():
    parameters = json.loads((Path(__file__).resolve().parents[1] / "config/academic_recife.json").read_text())
    bundle = {"stats": {"demand_m3_h": 60, "production_m3_h": 100, "energy_kwh_m3": .3, "energy_brl_kwh": .6},
              "sources": [{"file": "fixture.xlsx", "sha256": "fixture"}], "assumptions": [],
              "neighborhoods": [{"id": f"B{i}", "ibge_code": str(i), "name": f"Bairro {i}", "rpa": i,
                                 "population": 100, "demand_m3_h": 10, "x": 1000 * i, "y": 1000 * i}
                                for i in range(1, 7)]}
    network, scenarios = build_academic_network(bundle, parameters)
    assert network.nodes.demand_m3_h.sum() == pytest.approx(60)
    assert network.nodes.supply_m3_h.sum() == pytest.approx(100)
    assert network.metadata["model_scope"] == "ACADEMICO_COM_HIPOTESES"
    assert network.metadata["reference_loss_fraction"] == pytest.approx(.4)
    assert solve(network).summary["total_produced_m3_h"] == pytest.approx(100)
    assert solve(apply_scenario(network, scenarios[0])).summary["total_shortage_m3_h"] == pytest.approx(6)
    assert solve(apply_scenario(network, scenarios[1])).summary["total_produced_m3_h"] < 100
    assert set(network.edges.source_type) == {"HIPOTETICO", "ESTIMADO"}
