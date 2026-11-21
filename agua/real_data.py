"""Dados reais de Recife: leitura de XLSX, recorte municipal e rastreabilidade."""
from __future__ import annotations

import calendar
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import geopandas as gpd
import numpy as np
import openpyxl
import pandas as pd
from shapely import wkt
from shapely.geometry import mapping

from .network import DataError, numeric


MUNICIPALITY = "2611606"
YEAR = 2024
NAME_ALIASES = {"COHAB - IBURA DE CIMA": "COHAB"}


def normalized_name(value) -> str:
    result = "".join(c for c in unicodedata.normalize("NFKD", str(value).upper())
                     if not unicodedata.combining(c)).strip()
    return NAME_ALIASES.get(result, result)


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_number(value):
    """Ausente/não calculado permanece ausente; nunca vira zero."""
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return None
    if isinstance(value, str):
        value = value.strip()
        if "," in value:
            value = value.replace(".", "").replace(",", ".")
    try:
        number = float(value)
        return number if np.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def extract_sinisa(path: Path, municipality: str = MUNICIPALITY) -> tuple[list[dict], dict]:
    """Localiza códigos de indicadores, independentemente das linhas de título."""
    indicators, tables = [], {}
    with closing(openpyxl.load_workbook(path, read_only=True, data_only=True)) as book:
        for sheet in book:
            if sheet.max_column < 20:
                continue
            iterator = sheet.iter_rows(values_only=True)
            prefix = []
            code_row = None
            for i, row in enumerate(iterator, 1):
                prefix.append(row)
                if any(str(v).strip() == "cod_IBGE" for v in row):
                    code_row = i
                    break
                if i >= 30:
                    break
            if code_row is None:
                continue
            origin = next((str(v) for row in prefix for v in row
                           if isinstance(v, str) and v.startswith("SINISA_AGUA_") and "Base Municipal" in v), None)
            if origin is None:
                continue
            # O ano deve ser verificado no conteúdo, não deduzido do nome do arquivo.
            if not any("Ano de referência 2024" in str(v) for row in prefix for v in row):
                raise DataError(f"SINISA/{sheet.title}: ano diferente do recorte esperado 2024.")
            codes, units, labels = prefix[-1], prefix[-2], prefix[-3]
            position = next(i for i, value in enumerate(codes) if str(value).strip() == "cod_IBGE")
            matches = [(row_index, row) for row_index, row in enumerate(iterator, code_row + 1)
                       if str(row[position]).strip().removesuffix(".0") == municipality]
            if len(matches) != 1:
                raise DataError(f"SINISA/{sheet.title}: esperada uma linha municipal, encontradas {len(matches)}.")
            row_index, row = matches[0]
            values = {}
            for col, raw_code in enumerate(codes):
                code = str(raw_code).strip()
                if not re.fullmatch(r"(?:IAG|IFA|GTA|GFI|DFE)\d{4}", code):
                    continue
                raw = row[col]
                values[code] = parse_number(raw)
                indicators.append({"code": code, "name": str(labels[col] or code).strip(),
                                   "unit": str(units[col] or "").strip(), "value": parse_number(raw),
                                   "raw": str(raw) if raw is not None else "Não informado",
                                   "year": YEAR, "sheet": sheet.title, "row": row_index,
                                   "cell": f"{openpyxl.utils.get_column_letter(col + 1)}{row_index}",
                                   "original_file": origin, "source_type": "OBSERVADO_OFICIAL"})
            tables[origin] = values
    codes = [item["code"] for item in indicators]
    duplicates = pd.Series(codes).duplicated()
    if duplicates.any():
        # DFE pode ocorrer em mais de uma tabela; indicadores conflitantes nunca são ocultados.
        grouped = {}
        for item in indicators:
            previous = grouped.get(item["code"])
            if previous and previous["value"] != item["value"]:
                raise DataError(f"Valores municipais conflitantes para {item['code']} no SINISA.")
            grouped.setdefault(item["code"], item)
        indicators = list(grouped.values())
    if not indicators:
        raise DataError("Não foram encontradas tabelas municipais do SINISA na planilha.")
    return indicators, tables


def spatial_excel(data_dir: Path, name: str, key: str, crs: str) -> tuple[gpd.GeoDataFrame, dict]:
    path = data_dir / "exports" / f"{name}.xlsx"
    frame = pd.read_excel(path, dtype={key: str})
    if key not in frame or "geometry_wkt" not in frame or frame[key].duplicated().any():
        raise DataError(f"{path.name}: IDs duplicados ou colunas de geometria ausentes.")
    geometry, broken = [], []
    for i, value in enumerate(frame.geometry_wkt):
        try:
            geom = wkt.loads(value)
            if geom is None or geom.is_empty or not geom.is_valid:
                raise ValueError("Geometria inválida")
        except Exception:
            geom = None
            broken.append(i)
        geometry.append(geom)
    correction = {"file": path.name, "recovered_geometries": len(broken)}
    if broken:
        # Excel limita células a 32.767 caracteres: o GPKG preservado pela pipeline é a fonte completa.
        backup = data_dir / "staging" / f"{name}.gpkg"
        if not backup.exists():
            raise DataError(f"{path.name}: {len(broken)} geometrias inválidas/truncadas; falta {backup}.")
        original = gpd.read_file(backup).to_crs(crs)
        original[key] = original[key].astype(str)
        if original[key].duplicated().any():
            raise DataError(f"{backup.name}: IDs duplicados no backup geográfico.")
        original = original.set_index(key)
        for i in broken:
            identifier = str(frame.iloc[i][key])
            if identifier not in original.index:
                raise DataError(f"Geometria original não encontrada: {identifier} em {backup.name}.")
            geometry[i] = original.loc[identifier, "geometry"]
        correction["recovery_file"] = str(backup)
        correction["recovery_sha256"] = fingerprint(backup)
    result = gpd.GeoDataFrame(frame.drop(columns="geometry_wkt"), geometry=geometry, crs=crs)
    if result.geometry.isna().any() or not result.geometry.is_valid.all():
        raise DataError(f"{name}: persistem geometrias inválidas após consulta ao arquivo original.")
    return result, correction


def frame_records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", force_ascii=False, date_format="iso"))


def load_real_data(data_dir: str | Path, output: str | Path) -> dict:
    data_dir, output = Path(data_dir).resolve(), Path(output).resolve()
    exports = data_dir / "exports"
    names = ["ibge_setores_recife_2022", "recife_bairros", "apac_adutoras_perh_2022",
             "sinisa_2025_agua_raw", "aneel_tarifas_pernambuco", "ibge_populacao_bairros_2022"]
    missing = [f"{name}.xlsx" for name in names if not (exports / f"{name}.xlsx").exists()]
    if missing:
        raise DataError(f"Planilhas ausentes: {missing}. Execute python pipeline.py --target excel --sources all "
                        "(ou --sources populacao para complementar a coleta anterior).")
    neighborhoods, repair_neighborhoods = spatial_excel(data_dir, "recife_bairros", "CBAIRRCODI", "EPSG:4326")
    pipelines, repair_pipelines = spatial_excel(data_dir, "apac_adutoras_perh_2022", "objectid", "EPSG:4674")
    sectors = pd.read_excel(exports / "ibge_setores_recife_2022.xlsx", dtype={"CD_BAIRRO": str, "CD_SETOR": str})
    sector_features = len(sectors)
    if sectors.groupby("CD_SETOR").CD_BAIRRO.nunique().gt(1).any():
        raise DataError("Um mesmo código de setor censitário está associado a bairros diferentes.")
    sectors = sectors.drop_duplicates("CD_SETOR")
    population = pd.read_excel(exports / "ibge_populacao_bairros_2022.xlsx", dtype={"CD_BAIRRO": str, "CD_MUN": str})
    population = population.loc[population.CD_MUN.eq(MUNICIPALITY)].copy()
    population["populacao"] = numeric(population.populacao, "População IBGE")
    population["join_name"] = population.NM_BAIRRO.map(normalized_name)
    neighborhoods["join_name"] = neighborhoods.EBAIRRNOMEOF.map(normalized_name)
    if population.join_name.duplicated().any() or neighborhoods.join_name.duplicated().any():
        raise DataError("Nomes de bairro ambíguos na associação entre Prefeitura e IBGE.")
    if set(neighborhoods.join_name) != set(population.join_name):
        raise DataError(f"Bairros sem correspondência entre população e malha: "
                        f"{sorted(set(neighborhoods.join_name) ^ set(population.join_name))}")
    neighborhoods = neighborhoods.merge(population[["join_name", "CD_BAIRRO", "populacao"]],
                                         on="join_name", validate="one_to_one")
    indicators, _ = extract_sinisa(exports / "sinisa_2025_agua_raw.xlsx")
    lookup = {indicator["code"]: indicator for indicator in indicators}

    def required(code):
        value = lookup.get(code, {}).get("value")
        if value is None or value < 0:
            raise DataError(f"Indicador obrigatório {code} ausente/inválido no SINISA municipal.")
        return value

    hours = (366 if calendar.isleap(YEAR) else 365) * 24
    production = required("GTA1001") * 1000 / hours
    billed_consumption = required("GTA1211") * 1000 / hours
    authorized = required("GTA1207") * 1000 / hours
    total_demand = billed_consumption + authorized
    if total_demand <= 0 or production < total_demand or population.populacao.sum() <= 0:
        raise DataError("O balanço de volumes municipal não permite a preparação do cenário proposto.")
    projected = neighborhoods.to_crs(31985)
    centroids = projected.geometry.representative_point()
    centers = gpd.GeoSeries(centroids, crs=31985).to_crs(4326)
    rows = pd.DataFrame({
        "id": "bairro_" + neighborhoods.CD_BAIRRO,
        "ibge_code": neighborhoods.CD_BAIRRO,
        "city_code": neighborhoods.CBAIRRCODI,
        "name": neighborhoods.EBAIRRNOMEOF,
        "rpa": neighborhoods.CRPAAACODI.astype(int),
        "population": neighborhoods.populacao,
        "area_km2": projected.area / 1e6,
        "sector_count": neighborhoods.CD_BAIRRO.map(sectors.groupby("CD_BAIRRO").size()).fillna(0).astype(int),
        "demand_m3_h": neighborhoods.populacao / neighborhoods.populacao.sum() * total_demand,
        "longitude": centers.x, "latitude": centers.y,
        "x": centroids.x, "y": centroids.y,
        "population_source": "IBGE Censo 2022 / agregado oficial por bairro / V0001",
        "demand_source": "Rateio populacional de (GTA1211 + GTA1207) do SINISA 2024",
        "demand_source_type": "ESTIMADO",
    })
    rows["density"] = rows.population / rows.area_km2
    stats = {"population": int(rows.population.sum()), "population_year": 2022,
             "neighborhood_count": len(rows), "sector_count": len(sectors), "sector_feature_count": sector_features,
             "rpa_count": int(rows.rpa.nunique()),
             "sinisa_year": YEAR, "hours_in_year": hours,
             "resident_population_sinisa": required("DFE0001"),
             "served_population": required("GTA0019"), "coverage_pct": required("IAG0001"),
             "loss_pct": required("IAG2013"), "production_m3_h": production,
             "consumption_m3_h": billed_consumption, "authorized_unbilled_m3_h": authorized,
             "demand_m3_h": total_demand, "consumption_l_person_day": required("IAG2006"),
             "energy_kwh_m3": required("IAG2023"), "energy_brl_kwh": required("IFA2007"),
             "network_km": required("GTA1102"), "pipeline_count_state": len(pipelines)}
    # Simplificação só para desenho. Cálculos de área/comprimento usam a geometria original.
    shapes = projected.geometry.simplify(18, preserve_topology=True)
    shapes = gpd.GeoSeries(shapes, crs=31985).to_crs(4326)
    features = [{"type": "Feature", "properties": {"id": rows.iloc[i].id}, "geometry": mapping(geom)}
                for i, geom in enumerate(shapes)]
    pipelines_projected = pipelines.to_crs(31985)
    region = projected.geometry.union_all().buffer(15_000)
    nearby = pipelines_projected.loc[pipelines_projected.intersects(region)].copy()
    nearby["length_km"] = nearby.length / 1000
    nearby.geometry = nearby.geometry.intersection(region).simplify(30, preserve_topology=True)
    nearby = nearby.to_crs(4326)
    pipeline_features = [{"type": "Feature", "properties": {"id": str(row.objectid), "name": str(row.nome),
                         "status": str(row.get("situação", "Não informado")), "length_km": row.length_km},
                         "geometry": mapping(row.geometry)} for _, row in nearby.iterrows()]
    stats["pipeline_count_region"] = len(nearby)
    tariffs = pd.read_excel(exports / "aneel_tarifas_pernambuco.xlsx")
    for col in ("VlrTUSD", "VlrTE"):
        tariffs[col] = tariffs[col].map(parse_number)
    tariff_fields = ["SigAgente", "DatInicioVigencia", "DatFimVigencia", "DscBaseTarifaria", "DscSubGrupo",
                     "DscModalidadeTarifaria", "DscClasse", "DscSubClasse", "DscDetalhe", "NomPostoTarifario",
                     "DscUnidadeTerciaria", "VlrTUSD", "VlrTE"]
    tariffs = tariffs[tariff_fields].copy()
    tariffs.insert(0, "source_row", tariffs.index + 2)
    # A soma é informativa e restrita à energia; demanda em kW nunca é convertida em R$/kWh.
    energy_rows = tariffs.DscUnidadeTerciaria.eq("MWh")
    tariffs["energy_brl_kwh"] = np.where(energy_rows, (tariffs.VlrTUSD + tariffs.VlrTE) / 1000, np.nan)
    sources = [{"file": f"{name}.xlsx", "sha256": fingerprint(exports / f"{name}.xlsx"),
                "size_bytes": (exports / f"{name}.xlsx").stat().st_size} for name in names]
    bundle = {"generated_at": datetime.now(timezone.utc).isoformat(), "municipality": "Recife", "ibge_code": MUNICIPALITY,
              "stats": stats, "neighborhoods": frame_records(rows), "indicators": indicators,
              "geography": {"type": "FeatureCollection", "features": features},
              "pipelines": {"type": "FeatureCollection", "features": pipeline_features},
              "tariffs": frame_records(tariffs), "sources": sources,
              "geometry_recovery": [repair_neighborhoods, repair_pipelines],
              "assumptions": [
                  "População observada no Censo 2022; volumes e indicadores municipais no SINISA de referência 2024.",
                  "Demanda por bairro estimada pelo peso da população de 2022 no volume consumido + autorizado não faturado de 2024.",
                  "A conversão dos volumes anuais considera 366 dias (2024 bissexto); não descreve picos horários.",
                  "A camada APAC é regional e não informa capacidades, custos nem a conectividade operacional de Recife.",
                  "COHAB - Ibura de Cima (Prefeitura) foi associado explicitamente a COHAB (IBGE).",
                  f"Setores contados por código único: {len(sectors)} códigos em {sector_features} registros da malha.",
                  "Geometrias truncadas pelo limite de células do Excel foram recuperadas por ID nos GeoPackages da mesma coleta.",
              ]}
    output.mkdir(parents=True, exist_ok=True)
    rows.to_csv(output / "neighborhoods.csv", index=False)
    pd.DataFrame(indicators).to_csv(output / "sinisa_recife.csv", index=False)
    with pd.ExcelWriter(output / "dados_reais_recife.xlsx", engine="openpyxl") as writer:
        rows.to_excel(writer, sheet_name="bairros", index=False)
        pd.DataFrame(indicators).to_excel(writer, sheet_name="sinisa_recife", index=False)
        tariffs.to_excel(writer, sheet_name="tarifas", index=False)
        pd.DataFrame(sources).to_excel(writer, sheet_name="fontes", index=False)
        pd.DataFrame({"hipotese_ou_tratamento": bundle["assumptions"]}).to_excel(writer, sheet_name="metodologia", index=False)
    (output / "data.json").write_text(json.dumps(bundle, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return bundle
