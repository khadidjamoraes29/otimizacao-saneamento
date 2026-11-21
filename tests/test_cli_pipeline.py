import json
from pathlib import Path

import pandas as pd
import pytest

import pipeline
from main import main


ROOT = Path(__file__).resolve().parents[1]


def test_cli_demo_exports_comparison_and_inputs(tmp_path):
    assert main(["demo", "--no-plots", "--output", str(tmp_path)]) == 0
    comparison = json.loads((tmp_path / "comparison.json").read_text())
    assert len(comparison) == 5
    assert comparison[0]["cost_per_h"] == pytest.approx(827)
    assert (tmp_path / "00/input/nodes.csv").exists()
    assert "diagnóstico" in (tmp_path / "report.html").read_text()
    assert len(pd.read_excel(tmp_path / "00/results.xlsx", sheet_name="trechos")) == 6


def test_cli_infeasible_exit_code_and_missing_data(tmp_path):
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text('[{"name":"impossivel","supply_multiplier":0}]')
    assert main(["solve", "--input", str(ROOT / "examples/documento"), "--scenarios", str(scenarios),
                 "--output", str(tmp_path / "out"), "--no-plots"]) == 2
    assert main(["validate", "--input", str(tmp_path / "absent")]) == 1


def test_staging_catalog_retains_full_table(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "STAGING_DIR", tmp_path)
    frame = pd.DataFrame({"municipio": ["Recife"], "consumo": [150]})
    path = pipeline.save_staging(frame, "sinisa_test")
    assert pd.read_csv(path).consumo.iloc[0] == 150
    catalog = json.loads((tmp_path / "catalog.json").read_text())
    assert catalog["sinisa_test"]["rows"] == 1
    assert catalog["sinisa_test"]["sha256"]


def test_failed_download_preserves_valid_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "RAW_DIR", tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    cached = source / "data.csv"
    cached.write_text("original")

    class BrokenResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield b"incomplete"
            raise RuntimeError("interrupted")

    monkeypatch.setattr(pipeline.requests, "get", lambda *a, **kw: BrokenResponse())
    with pytest.raises(RuntimeError):
        pipeline.download_file("source", "https://example.invalid/data", "data.csv", refresh=True)
    assert cached.read_text() == "original"
    assert not (source / "data.csv.part").exists()


def test_apac_cache_produces_spatial_staging_without_network(tmp_path, monkeypatch):
    import geopandas as gpd

    monkeypatch.setattr(pipeline, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(pipeline, "STAGING_DIR", tmp_path / "staging")
    monkeypatch.setattr(pipeline, "EXPORT_DIR", tmp_path / "exports")
    pipeline.EXPORT_DIR.mkdir()
    cached = pipeline.RAW_DIR / "apac_adutoras/adutoras.geojson"
    cached.parent.mkdir(parents=True)
    cached.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"codigo": 1}, "geometry": {
            "type": "LineString", "coordinates": [[-35, -8, None], [-34.9, -8.1, None]]}}
    ]}))
    monkeypatch.setattr(pipeline, "fetch_apac_features", lambda: pytest.fail("O cache deveria evitar a rede"))
    result = pipeline.ingest_apac("excel")
    assert len(result) == 1
    saved = gpd.read_file(pipeline.STAGING_DIR / "apac_adutoras_perh_2022.gpkg")
    assert saved.crs.to_epsg() == 4674
    assert not saved.geometry.has_z.any()
    # Nova gravação no mesmo staging deve substituir, não duplicar a camada.
    pipeline.save_staging(result, "apac_adutoras_perh_2022")
    assert len(gpd.read_file(pipeline.STAGING_DIR / "apac_adutoras_perh_2022.gpkg")) == 1


def test_apac_service_errors_are_not_treated_as_empty_data(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"error": {"code": 500, "message": "service unavailable"}}

    monkeypatch.setattr(pipeline.requests.Session, "get", lambda *a, **kw: Response())
    with pytest.raises(RuntimeError, match="API APAC retornou erro"):
        pipeline.fetch_apac_features()
