"""Transformações explícitas entre as tabelas da pipeline e a rede operacional."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

import pandas as pd

from .network import DataError, Network, numeric


def read_table(spec: dict, base: Path) -> pd.DataFrame:
    """Lê arquivos ou uma tabela PostgreSQL, sem adivinhar indicadores/cabeçalhos."""
    if "table" in spec:
        from pipeline import get_engine

        table, schema = spec["table"], spec.get("schema", "raw")
        if not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s) for s in (table, schema)):
            raise DataError("Tabela/schema inválido.")
        engine = get_engine()
        try:
            frame = pd.read_sql_table(table, engine, schema=schema)
        finally:
            engine.dispose()
    else:
        if "path" not in spec:
            raise DataError("Informe path ou table para cada conjunto de dados.")
        path = (base / spec["path"]).resolve()
        if path.suffix.lower() == ".csv":
            frame = pd.read_csv(path, sep=spec.get("sep", ","), encoding=spec.get("encoding", "utf-8"),
                                header=spec.get("header", 0), dtype=object)
        elif path.suffix.lower() in {".xlsx", ".xls"}:
            frame = pd.read_excel(path, sheet_name=spec.get("sheet", 0),
                                  header=spec.get("header", 0), dtype=object)
        elif path.suffix.lower() in {".gpkg", ".geojson", ".shp"}:
            import geopandas as gpd

            frame = gpd.read_file(path, **({"layer": spec["layer"]} if "layer" in spec else {}))
        else:
            raise DataError(f"Formato de entrada não suportado: {path.suffix}")
    frame = frame.rename(columns=spec.get("rename", {}))
    for col, value in spec.get("filters", {}).items():
        if col not in frame:
            raise DataError(f"Coluna de filtro inexistente: {col}. Disponíveis: {list(frame.columns)}")
        frame = frame.loc[frame[col].astype(str).str.strip() == str(value).strip()]
    return frame.reset_index(drop=True)


def parameter(spec: dict, base: Path, label: str) -> float:
    """Um valor declarado ou um indicador selecionado em exatamente uma linha."""
    if not isinstance(spec, dict) or not spec.get("source") or not spec.get("source_type"):
        raise DataError(f"{label}: informe source e source_type junto com value ou dataset/column.")
    if ("value" in spec) == ("dataset" in spec):
        raise DataError(f"{label}: informe somente value ou somente dataset/column.")
    if "value" in spec:
        raw = spec["value"]
    else:
        frame = read_table(spec.get("dataset", {}), base)
        col = spec.get("column")
        if col not in frame:
            raise DataError(f"{label}: indicador {col!r} ausente. Colunas: {list(frame.columns)}")
        if len(frame) != 1:
            raise DataError(f"{label}: os filtros selecionaram {len(frame)} linhas; selecione exatamente uma.")
        raw = frame.iloc[0][col]
    if isinstance(raw, str):
        if spec.get("thousands"):
            raw = raw.replace(spec["thousands"], "")
        raw = raw.replace(spec.get("decimal", "."), ".")
    try:
        result = float(raw) * float(spec.get("scale", 1))
    except (TypeError, ValueError) as exc:
        raise DataError(f"{label}: valor não numérico: {raw!r}") from exc
    if not math.isfinite(result) or result < 0:
        raise DataError(f"{label}: o valor deve ser finito e não negativo.")
    return result


def read_geo(spec: dict, base: Path):
    import geopandas as gpd

    frame = read_table(spec, base)
    if not isinstance(frame, gpd.GeoDataFrame):
        col = spec.get("geometry_column", "geometry_wkt")
        if col not in frame or not spec.get("crs"):
            raise DataError("Tabelas com WKT exigem geometry_column e crs na configuração.")
        frame = gpd.GeoDataFrame(frame, geometry=gpd.GeoSeries.from_wkt(frame[col]), crs=spec["crs"])
    if frame.empty or frame.crs is None:
        raise DataError("A camada geográfica está vazia ou sem CRS.")
    if frame.geometry.isna().any() or frame.geometry.is_empty.any() or not frame.geometry.is_valid.all():
        raise DataError("A camada contém geometrias vazias/inválidas; revise antes de agregar a população.")
    if not frame.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise DataError("A agregação da população requer polígonos de setores e bairros.")
    return frame


def population_by_neighborhood(config: dict, base: Path) -> pd.DataFrame:
    """Atribui cada setor a um bairro por ponto interno; nunca duplica população."""
    import geopandas as gpd

    sectors = read_geo(config["sectors"], base)
    neighborhoods = read_geo(config["neighborhoods"], base)
    population_col = config["population_column"]
    sector_id = config.get("sector_id_column", "CD_SETOR")
    if "population_table" in config:
        counts = read_table(config["population_table"], base)
        key = config.get("population_sector_id_column", sector_id)
        if sector_id not in sectors or key not in counts or population_col not in counts:
            raise DataError("Revise as colunas de identificação e população na tabela de setores.")
        sectors[sector_id] = sectors[sector_id].astype(str)
        counts[key] = counts[key].astype(str)
        if sectors[sector_id].duplicated().any() or counts[key].duplicated().any():
            raise DataError("IDs duplicados ao relacionar população e setores censitários.")
        sectors = sectors.drop(columns=[population_col], errors="ignore").merge(
            counts[[key, population_col]], left_on=sector_id, right_on=key, how="left", validate="one_to_one"
        )
    if population_col not in sectors:
        raise DataError(f"População {population_col!r} ausente na malha. Informe population_table "
                        "com os agregados do Censo; geometria sozinha não informa população.")
    neighborhood_id = config["neighborhood_id_column"]
    neighborhood_name = config.get("neighborhood_name_column", neighborhood_id)
    if neighborhood_id not in neighborhoods or neighborhood_name not in neighborhoods:
        raise DataError(f"Colunas de bairro ausentes. Disponíveis: {list(neighborhoods.columns)}")
    ids = neighborhoods[neighborhood_id]
    if ids.isna().any() or ids.astype(str).str.strip().eq("").any() or ids.astype(str).duplicated().any():
        raise DataError("IDs de bairros devem ser únicos e preenchidos.")
    # Operações espaciais em um mesmo sistema projetado local.
    projected_crs = neighborhoods.estimate_utm_crs()
    sectors = sectors.to_crs(projected_crs)
    neighborhoods = neighborhoods.to_crs(projected_crs)
    points = gpd.GeoDataFrame(
        {"population": numeric(sectors[population_col], population_col)},
        geometry=sectors.geometry.representative_point(), crs=projected_crs,
    )
    areas = gpd.GeoDataFrame(
        {"node_id": config.get("node_prefix", "bairro_") + ids.astype(str).str.strip(),
         "name": neighborhoods[neighborhood_name].astype(str)},
        geometry=neighborhoods.geometry, crs=projected_crs,
    )
    joined = gpd.sjoin(points, areas[["node_id", "geometry"]], how="left", predicate="intersects")
    if joined.index.duplicated().any():
        raise DataError("Há setores associados a mais de um bairro; revise as sobreposições da malha.")
    if joined.node_id.isna().any():
        raise DataError(f"{joined.node_id.isna().sum()} setores ficaram sem bairro; revise cobertura/CRS.")
    population = joined.groupby("node_id").population.sum()
    output = pd.DataFrame(areas.drop(columns="geometry"))
    output["population"] = output.node_id.map(population).fillna(0)
    return output


def input_fingerprints(config: dict, base: Path) -> list[dict]:
    """Registra hashes dos arquivos efetivamente referenciados na configuração."""
    found = {}

    def visit(value):
        if isinstance(value, dict):
            if isinstance(value.get("path"), str):
                path = (base / value["path"]).resolve()
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                found[str(path)] = {"path": str(path), "sha256": digest.hexdigest()}
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(config)
    return list(found.values())


def prepare(config_path: str | Path, output: str | Path) -> Network:
    config_path = Path(config_path).resolve()
    base = config_path.parent
    config = json.loads(config_path.read_text(encoding="utf-8"))
    allowed = {"nodes", "edges", "demand", "capacity", "cost", "metadata"}
    if set(config) - allowed:
        raise DataError(f"Chaves desconhecidas na preparação: {sorted(set(config) - allowed)}")
    nodes = read_table(config["nodes"], base)
    edges = read_table(config["edges"], base)
    if "id" not in nodes:
        raise DataError("nodes: coluna id ausente.")
    if nodes.id.isna().any():
        raise DataError("nodes.id: identificadores vazios.")
    nodes["id"] = nodes.id.astype(str).str.strip()
    resolved = {}
    demands = None
    if "demand" in config:
        demand_config = config["demand"]
        method = demand_config.get("method")
        if method == "population_spatial":
            demands = population_by_neighborhood(demand_config, base)
        elif method == "population_table":
            demands = read_table(demand_config["population_table"], base)
        else:
            raise DataError("demand.method: use population_spatial ou population_table.")
        if not {"node_id", "population"}.issubset(demands.columns):
            raise DataError("A tabela de população deve conter node_id e population; use rename se necessário.")
        if demands.empty or demands.node_id.isna().any():
            raise DataError("A tabela de população está vazia ou contém node_id ausente.")
        demands["node_id"] = demands.node_id.astype(str).str.strip()
        if demands.node_id.duplicated().any() or demands.node_id.eq("").any():
            raise DataError("node_id vazio/duplicado na tabela de população.")
        consumption = parameter(demand_config["consumption_l_person_day"], base, "consumption_l_person_day")
        peak = parameter(demand_config["peak_factor"], base, "peak_factor") if "peak_factor" in demand_config else 1.0
        if consumption <= 0 or peak <= 0:
            raise DataError("Consumo per capita e fator de pico devem ser positivos.")
        resolved.update(consumption_l_person_day=consumption, peak_factor=peak)
        demands["population"] = numeric(demands.population, "population")
        demands["demand_m3_h"] = demands.population * consumption * peak / 24_000
        missing = set(demands.node_id) - set(nodes.id)
        if missing and not demand_config.get("create_nodes", False):
            raise DataError(f"Demandas sem nó na rede: {sorted(missing)}. Cadastre os nós ou use create_nodes.")
        if missing:
            extra = demands.loc[demands.node_id.isin(missing)].copy().rename(columns={"node_id": "id"})
            extra["type"], extra["supply_m3_h"] = "demand", 0.0
            if "name" not in extra:
                extra["name"] = extra.id
            nodes = pd.concat([nodes, extra], ignore_index=True)
        matched = nodes.id.isin(demands.node_id)
        if (nodes.loc[matched, "type"] != "demand").any():
            raise DataError("População foi associada a um nó que não é do tipo demand.")
        if ((nodes.type == "demand") & ~matched).any():
            raise DataError("Há nós de demanda sem população na preparação; revise o recorte e os IDs.")
        nodes["demand_m3_h"] = pd.to_numeric(nodes.demand_m3_h, errors="raise").astype(float)
        nodes.loc[matched, "demand_m3_h"] = nodes.loc[matched, "id"].map(demands.set_index("node_id").demand_m3_h)
        nodes.loc[matched, "population"] = nodes.loc[matched, "id"].map(demands.set_index("node_id").population)
        nodes.loc[matched, "demand_source"] = "População × consumo per capita × fator de pico / 24000"
        nodes.loc[matched, "source_type"] = "ESTIMADO"

    if "capacity" in config:
        cap = config["capacity"]
        diameter_col = cap["diameter_mm_column"]
        if diameter_col not in edges:
            raise DataError(f"Coluna de diâmetro ausente: {diameter_col}")
        speed = parameter(cap["velocity_m_s"], base, "velocity_m_s")
        if speed <= 0:
            raise DataError("A velocidade de referência deve ser positiva.")
        resolved["velocity_m_s"] = speed
        diameter = numeric(edges[diameter_col], diameter_col)
        edges["capacity_m3_h"] = math.pi * (diameter / 1000) ** 2 / 4 * speed * 3600
        edges["capacity_source"] = "Estimativa geométrica Q = pi * (D/1000)^2 / 4 * v * 3600"
        edges["source_type"] = "ESTIMADO"

    if "cost" in config:
        cost = config["cost"]
        energy_col = cost["specific_energy_kwh_m3_column"]
        if energy_col not in edges:
            raise DataError(f"Consumo específico de energia ausente: {energy_col}")
        tariff = parameter(cost["tariff_brl_kwh"], base, "tariff_brl_kwh")
        resolved["tariff_brl_kwh"] = tariff
        edges["cost_per_m3"] = numeric(edges[energy_col], energy_col) * tariff
        if "other_cost_per_m3_column" in cost:
            col = cost["other_cost_per_m3_column"]
            if col not in edges:
                raise DataError(f"Coluna de outros custos ausente: {col}")
            edges["cost_per_m3"] += numeric(edges[col], col)
        edges["cost_source"] = "Energia específica (kWh/m3) × tarifa (R$/kWh) + outros custos"
        edges["source_type"] = "ESTIMADO"

    for frame in (nodes, edges):
        for column, default in (("source", "Cadastro operacional informado"), ("source_type", "INFORMADO")):
            if column not in frame:
                frame[column] = default
            frame[column] = frame[column].fillna(default)
    metadata = {**config.get("metadata", {}), "preparation_config": config,
                "resolved_parameters": resolved, "input_files": input_fingerprints(config, base)}
    if "cost" in config:
        metadata["cost_unit"] = "BRL/m3"
    network = Network(nodes, edges, metadata)
    network.save(output)
    if demands is not None:
        demands.to_csv(Path(output) / "demand_preparation.csv", index=False)
    return network
