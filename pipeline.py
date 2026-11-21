from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import pandas as pd
import requests
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
RAW_DIR = DATA_DIR / "raw"
EXTRACTED_DIR = DATA_DIR / "extracted"
EXPORT_DIR = DATA_DIR / "exports"
STAGING_DIR = DATA_DIR / "staging"
MANIFEST_PATH = DATA_DIR / "source_manifest.csv"

RECIFE_IBGE_CODE = "2611606"

SOURCES = {
    "ibge_populacao_bairros": {
        "type": "zip",
        "url": (
            "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/"
            "Agregados_por_Bairro_csv/Agregados_por_bairros_basico_BR_20260520.zip"
        ),
        "filename": "Agregados_por_bairros_basico_BR_20260520.zip",
    },
    "ibge_setores_pe": {
        "type": "file",
        "url": (
            "https://geoftp.ibge.gov.br/organizacao_do_territorio/"
            "malhas_territoriais/malhas_de_setores_censitarios__divisoes_intramunicipais/"
            "censo_2022/setores/gpkg/UF/PE/PE_setores_CD2022.gpkg"
        ),
        "filename": "PE_setores_CD2022.gpkg",
    },
    "sinisa_2025": {
        "type": "zip",
        "url": (
            "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/"
            "saneamento/sinisa/resultados-sinisa/SINISA_Resultados_Ref2024.zip"
        ),
        "filename": "SINISA_Resultados_Ref2024.zip",
    },
    "aneel_tarifas": {
        "type": "file",
        "url": (
            "https://dadosabertos.aneel.gov.br/dataset/5a583f3e-1646-4f67-bf0f-69db4203e89e/"
            "resource/fcf2906c-7c32-4b9b-a637-054e7a5234f4/download/"
            "tarifas-homologadas-distribuidoras-energia-eletrica.csv"
        ),
        "filename": "tarifas_aneel.csv",
    },
}

APAC_ADUTORAS_QUERY = (
    "https://geoportal.apac.pe.gov.br/server/rest/services/"
    "CAMADAS_BANCO_APACGEO/Sistemas_Integrados_Abastecimento/MapServer/1/query"
)

RECIFE_CKAN_PACKAGE_SHOW = "https://dados.recife.pe.gov.br/api/3/action/package_show"
RECIFE_CKAN_DATASET = "area-urbana"


def ensure_dirs() -> None:
    for path in (RAW_DIR, EXTRACTED_DIR, EXPORT_DIR, STAGING_DIR):
        path.mkdir(parents=True, exist_ok=True)


def slug(value: str, max_len: int = 55) -> str:
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "_", value).strip("_")
    return (value or "dados")[:max_len]


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(source: str, url: str, path: Path) -> None:
    row = pd.DataFrame([
        {
            "source": source,
            "url": url,
            "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
            "local_path": str(path),
            "size_bytes": path.stat().st_size if path.exists() else None,
            "sha256": sha256_file(path) if path.exists() and path.is_file() else None,
        }
    ])
    if MANIFEST_PATH.exists():
        previous = pd.read_csv(MANIFEST_PATH)
        row = pd.concat([previous, row], ignore_index=True)
    row.to_csv(MANIFEST_PATH, index=False)


def download_file(name: str, url: str, filename: str, refresh: bool = False) -> Path:
    dest_dir = RAW_DIR / name
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / filename

    if dest.exists() and not refresh:
        print(f"[cache] {name}: {dest}")
        return dest

    print(f"[download] {name}: {url}")
    headers = {"User-Agent": "Mozilla/5.0 pipeline-academica-otimizacao-agua/1.0"}
    temporary = dest.with_name(dest.name + ".part")
    try:
        with requests.get(url, stream=True, timeout=180, headers=headers) as response:
            response.raise_for_status()
            with temporary.open("wb") as f:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
        temporary.replace(dest)
    finally:
        temporary.unlink(missing_ok=True)

    write_manifest(name, url, dest)
    return dest


def extract_zip(name: str, zip_path: Path, refresh: bool = False) -> Path:
    target = EXTRACTED_DIR / name
    if target.exists() and refresh:
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)

    if not any(target.iterdir()):
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)
    return target


def get_engine():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError(
            "DATABASE_URL não configurada. Ex.: "
            "postgresql+psycopg2://postgres:senha@localhost:5432/agua_recife"
        )
    return create_engine(db_url, future=True)


def prepare_database(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS raw"))
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS staging"))
        try:
            # Um erro de permissão na extensão não deve abortar a transação externa.
            with conn.begin_nested():
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        except Exception as exc:
            print(f"[aviso] Não foi possível criar/verificar PostGIS: {exc}")


def to_postgres(df: pd.DataFrame, table: str, engine, schema: str = "raw") -> None:
    table = slug(table, max_len=58)
    print(f"[postgres] {schema}.{table}: {len(df):,} linhas")

    if isinstance(df, gpd.GeoDataFrame) and "geometry" in df.columns:
        try:
            df.to_postgis(table, engine, schema=schema, if_exists="replace", index=False)
            return
        except Exception as exc:
            print(f"[aviso] to_postgis falhou ({exc}). Salvando geometria como WKT.")
            df = df.copy()
            df["geometry_wkt"] = df.geometry.to_wkt()
            df = pd.DataFrame(df.drop(columns="geometry"))

    df.to_sql(table, engine, schema=schema, if_exists="replace", index=False, chunksize=10_000)


def dataframe_for_excel(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df, gpd.GeoDataFrame) and "geometry" in df.columns:
        result = pd.DataFrame(df.drop(columns="geometry")).copy()
        result["geometry_wkt"] = df.geometry.to_wkt()
        return result
    return pd.DataFrame(df).copy()


def save_staging(df: pd.DataFrame, name: str) -> Path:
    """Contrato local disponível em qualquer --target; preserva CRS e todas as linhas."""
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    name = slug(name, max_len=100)
    spatial = isinstance(df, gpd.GeoDataFrame) and "geometry" in df and not df.empty
    out = STAGING_DIR / f"{name}{'.gpkg' if spatial else '.csv'}"
    if spatial:
        df.to_file(out, layer=name, driver="GPKG", index=False)
    else:
        dataframe_for_excel(df).to_csv(out, index=False)
    catalog_path = STAGING_DIR / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else {}
    catalog[name] = {
        "path": str(out.resolve()), "rows": len(df), "columns": list(df.columns),
        "crs": str(df.crs) if spatial else None,
        "prepared_at_utc": datetime.now(timezone.utc).isoformat(),
        "sha256": sha256_file(out),
    }
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[staging] {out}: {len(df):,} linhas")
    return out


def export_xlsx(df: pd.DataFrame, filename: str, base_sheet: str = "dados") -> Path:
    out = EXPORT_DIR / f"{slug(filename)}.xlsx"
    data = dataframe_for_excel(df)
    max_rows = 1_000_000
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        if len(data) == 0:
            data.to_excel(writer, sheet_name=base_sheet[:31], index=False)
        else:
            for idx, start in enumerate(range(0, len(data), max_rows), start=1):
                chunk = data.iloc[start:start + max_rows]
                sheet = base_sheet if idx == 1 else f"{base_sheet}_{idx}"
                chunk.to_excel(writer, sheet_name=sheet[:31], index=False)
    print(f"[excel] {out}")
    return out


def ingest_ibge(target: str, engine=None, refresh: bool = False) -> gpd.GeoDataFrame:
    cfg = SOURCES["ibge_setores_pe"]
    path = download_file("ibge_setores_pe", cfg["url"], cfg["filename"], refresh)
    gdf = gpd.read_file(path)

    if "CD_MUN" not in gdf.columns:
        raise KeyError(f"CD_MUN não encontrado. Colunas: {list(gdf.columns)}")

    cd_mun = gdf["CD_MUN"].astype(str).str.replace(r"\.0$", "", regex=True)
    recife = gdf.loc[cd_mun.eq(RECIFE_IBGE_CODE)].copy()

    rename = {"V0001": "populacao", "V0002": "domicilios_total", "V0007": "domicilios_part_ocupados"}
    recife = recife.rename(columns={k: v for k, v in rename.items() if k in recife.columns})
    recife["fonte"] = "IBGE Censo 2022 - Malha de Setores Censitarios"
    recife["tipo_fonte"] = "OBSERVADO_OFICIAL"

    save_staging(recife, "ibge_setores_recife_2022")

    if target in ("postgres", "both"):
        to_postgres(recife, "ibge_setores_recife_2022", engine)
    if target in ("excel", "both"):
        export_xlsx(recife, "ibge_setores_recife_2022")
    return recife


def ingest_ibge_population(target: str, engine=None, refresh: bool = False) -> pd.DataFrame:
    """Agregado oficial por bairro. V0001 = total de pessoas no dicionário básico."""
    cfg = SOURCES["ibge_populacao_bairros"]
    archive = download_file("ibge_populacao_bairros", cfg["url"], cfg["filename"], refresh)
    with zipfile.ZipFile(archive) as zipped:
        files = [name for name in zipped.namelist() if name.lower().endswith(".csv")]
        if len(files) != 1:
            raise ValueError("Esperado um CSV no agregado de população por bairro do IBGE.")
        with zipped.open(files[0]) as stream:
            frame = pd.read_csv(stream, sep=";", encoding="latin-1", dtype=str)
    recife = frame.loc[frame.CD_MUN.eq(RECIFE_IBGE_CODE)].copy()
    if recife.empty or recife.CD_BAIRRO.duplicated().any():
        raise ValueError("População por bairro: recorte de Recife vazio ou com códigos duplicados.")
    recife = recife.rename(columns={"v0001": "populacao", "v0002": "domicilios_total"})
    recife["populacao"] = pd.to_numeric(recife.populacao, errors="raise")
    recife["fonte"] = "IBGE Censo 2022 - Agregados por bairros, básico, revisão 20/05/2026"
    recife["tipo_fonte"] = "OBSERVADO_OFICIAL"
    save_staging(recife, "ibge_populacao_bairros_2022")
    if target in ("postgres", "both"):
        to_postgres(recife, "ibge_populacao_bairros_2022", engine)
    if target in ("excel", "both"):
        export_xlsx(recife, "ibge_populacao_bairros_2022")
    return recife


def fetch_apac_features() -> list[dict]:
    features = []
    offset = 0
    page_size = 1000
    previous_page = None
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 pipeline-academica-otimizacao-agua/1.0"})

    while True:
        params = {
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            # A camada da APAC possui Z e M habilitados. Alguns registros
            # retornam valores nulos nessas dimensões extras, o que causa
            # erro no Shapely/GeoPandas. Para o modelo de rede precisamos
            # apenas de X/Y.
            "returnZ": "false",
            "returnM": "false",
            "outSR": 4674,
            "f": "geojson",
            "resultOffset": offset,
            "resultRecordCount": page_size,
        }
        response = session.get(APAC_ADUTORAS_QUERY, params=params, timeout=120)
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            raise RuntimeError(f"A API APAC retornou erro: {payload['error']}")
        batch = payload.get("features", [])
        fingerprint = hashlib.sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()
        if batch and fingerprint == previous_page:
            raise RuntimeError("A API APAC repetiu a página; paginação não confiável.")
        previous_page = fingerprint
        features.extend(batch)
        if not batch or (len(batch) < page_size and not payload.get("exceededTransferLimit")):
            break
        offset += len(batch)

    session.close()
    return features


def ingest_apac(target: str, engine=None, refresh: bool = False) -> gpd.GeoDataFrame:
    raw_path = RAW_DIR / "apac_adutoras" / "adutoras.geojson"
    if raw_path.exists() and not refresh:
        features = json.loads(raw_path.read_text(encoding="utf-8"))["features"]
        print(f"[cache] apac_adutoras: {raw_path}")
    else:
        features = fetch_apac_features()
        geojson = {"type": "FeatureCollection", "features": features}
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = raw_path.with_suffix(".part")
        temporary.write_text(json.dumps(geojson, ensure_ascii=False), encoding="utf-8")
        temporary.replace(raw_path)
        write_manifest("apac_adutoras", APAC_ADUTORAS_QUERY, raw_path)

    # Defesa adicional: reduz cada vértice para XY e remove vértices
    # incompletos antes de entregar as geometrias ao Shapely.
    clean_features = []
    skipped_features = 0

    for feature in features:
        geometry = feature.get("geometry")
        if not geometry:
            skipped_features += 1
            continue

        geom_type = geometry.get("type")
        coords = geometry.get("coordinates")

        def valid_xy(point):
            return (
                isinstance(point, (list, tuple))
                and len(point) >= 2
                and point[0] is not None
                and point[1] is not None
            )

        if geom_type == "LineString":
            cleaned = [[p[0], p[1]] for p in (coords or []) if valid_xy(p)]
            if len(cleaned) < 2:
                skipped_features += 1
                continue
            geometry["coordinates"] = cleaned

        elif geom_type == "MultiLineString":
            cleaned_lines = []
            for line in (coords or []):
                cleaned = [[p[0], p[1]] for p in line if valid_xy(p)]
                if len(cleaned) >= 2:
                    cleaned_lines.append(cleaned)
            if not cleaned_lines:
                skipped_features += 1
                continue
            geometry["coordinates"] = cleaned_lines

        clean_features.append(feature)

    if skipped_features:
        print(f"[apac] {skipped_features} feição(ões) sem geometria XY válida foram ignoradas")

    gdf = (
        gpd.GeoDataFrame.from_features(clean_features, crs="EPSG:4674")
        if clean_features
        else gpd.GeoDataFrame()
    )
    if not gdf.empty:
        gdf["fonte"] = "APAC PERH/PE 2022 - Sistemas Integrados de Abastecimento / Adutoras"
        gdf["tipo_fonte"] = "OBSERVADO_OFICIAL"

    save_staging(gdf, "apac_adutoras_perh_2022")

    if target in ("postgres", "both"):
        to_postgres(gdf, "apac_adutoras_perh_2022", engine)
    if target in ("excel", "both"):
        export_xlsx(gdf, "apac_adutoras_perh_2022")
    return gdf


def _get_recife_resource(resource_name_contains: str = "Bairros do Recife", preferred_format: str = "GeoJSON") -> dict:
    response = requests.get(
        RECIFE_CKAN_PACKAGE_SHOW,
        params={"id": RECIFE_CKAN_DATASET},
        timeout=60,
        headers={"User-Agent": "Mozilla/5.0 pipeline-academica-otimizacao-agua/1.0"},
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success"):
        raise RuntimeError("A API CKAN do Recife retornou success=false")

    resources = payload["result"]["resources"]
    candidates = [
        r for r in resources
        if resource_name_contains.lower() in (r.get("name") or "").lower()
        and preferred_format.lower() == (r.get("format") or "").lower()
    ]
    if not candidates:
        raise LookupError(
            f"Recurso '{resource_name_contains}' em {preferred_format} não encontrado. "
            f"Disponíveis: {[(r.get('name'), r.get('format')) for r in resources]}"
        )
    return candidates[0]


def ingest_recife_bairros(target: str, engine=None, refresh: bool = False) -> gpd.GeoDataFrame:
    resource = _get_recife_resource("Bairros do Recife", "GeoJSON")
    url = resource["url"]
    path = download_file("recife_bairros", url, "bairros_recife.geojson", refresh)
    gdf = gpd.read_file(path)
    gdf["fonte"] = "Portal de Dados Abertos da Prefeitura do Recife - Area urbana"
    gdf["tipo_fonte"] = "OBSERVADO_OFICIAL"

    save_staging(gdf, "recife_bairros")

    if target in ("postgres", "both"):
        to_postgres(gdf, "recife_bairros", engine)
    if target in ("excel", "both"):
        export_xlsx(gdf, "recife_bairros")
    return gdf


def ingest_aneel(target: str, engine=None, refresh: bool = False) -> pd.DataFrame:
    cfg = SOURCES["aneel_tarifas"]
    path = download_file("aneel_tarifas", cfg["url"], cfg["filename"], refresh)

    # O arquivo é grande. Lemos em chunks e filtramos por referências a Pernambuco/CELPE/Neoenergia.
    chunks = []
    for chunk in pd.read_csv(path, sep=";", encoding="utf-8", dtype=str, chunksize=100_000, low_memory=False):
        searchable_cols = [c for c in ["SigAgente", "SigAgenteAcessante", "DscDetalhe", "DscClasse"] if c in chunk.columns]
        if not searchable_cols:
            chunks.append(chunk)
            continue
        mask = pd.Series(False, index=chunk.index)
        for col in searchable_cols:
            mask |= chunk[col].fillna("").str.contains("PERNAMBUCO|CELPE|NEOENERGIA PE", case=False, regex=True)
        selected = chunk.loc[mask]
        if not selected.empty:
            chunks.append(selected)

    df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
    df["fonte"] = "ANEEL - Tarifas homologadas das distribuidoras"
    df["tipo_fonte"] = "OBSERVADO_OFICIAL"

    save_staging(df, "aneel_tarifas_pernambuco")

    if target in ("postgres", "both"):
        to_postgres(df, "aneel_tarifas_pernambuco", engine)
    if target in ("excel", "both"):
        export_xlsx(df, "aneel_tarifas_pernambuco")
    return df


def iter_tabular_files(folder: Path) -> Iterable[Path]:
    for ext in ("*.xlsx", "*.xls", "*.csv"):
        yield from folder.rglob(ext)


def ingest_sinisa(target: str, engine=None, refresh: bool = False) -> list[str]:
    cfg = SOURCES["sinisa_2025"]
    zip_path = download_file("sinisa_2025", cfg["url"], cfg["filename"], refresh)
    folder = extract_zip("sinisa_2025", zip_path, refresh)

    imported = []
    excel_out = EXPORT_DIR / "sinisa_2025_agua_raw.xlsx"
    writer = pd.ExcelWriter(excel_out, engine="openpyxl") if target in ("excel", "both") else None
    excel_sheet_count = 0

    try:
        for file in iter_tabular_files(folder):
            file_slug = slug(file.stem, 30)

            if file.suffix.lower() in (".xlsx", ".xls"):
                try:
                    book = pd.ExcelFile(file)
                except Exception as exc:
                    print(f"[aviso] Não foi possível abrir {file.name}: {exc}")
                    continue

                for sheet in book.sheet_names:
                    try:
                        df = pd.read_excel(file, sheet_name=sheet)
                    except Exception as exc:
                        print(f"[aviso] Falha em {file.name}/{sheet}: {exc}")
                        continue
                    if df.empty:
                        continue
                    df["arquivo_origem"] = file.name
                    df["aba_origem"] = sheet
                    df["fonte"] = "SINISA 2025 - ano de referencia 2024"
                    df["tipo_fonte"] = "OBSERVADO_OFICIAL"
                    suffix = hashlib.sha256(f"{file.relative_to(folder)}/{sheet}".encode()).hexdigest()[:8]
                    table = f"sinisa_{file_slug}_{slug(sheet, 10)}_{suffix}"
                    save_staging(df, table)

                    if target in ("postgres", "both"):
                        to_postgres(df, table, engine)
                    if writer is not None and excel_sheet_count < 200:
                        sheet_out = f"{slug(f'{file_slug}_{sheet}', 22)}_{suffix}"
                        df.head(1_000_000).to_excel(writer, sheet_name=sheet_out[:31], index=False)
                        excel_sheet_count += 1
                    imported.append(table)

            elif file.suffix.lower() == ".csv":
                for sep in (";", ","):
                    try:
                        df = pd.read_csv(file, sep=sep, encoding="utf-8", low_memory=False)
                        if df.shape[1] > 1:
                            break
                    except UnicodeDecodeError:
                        df = pd.read_csv(file, sep=sep, encoding="latin-1", low_memory=False)
                        if df.shape[1] > 1:
                            break
                if df.empty:
                    continue
                df["arquivo_origem"] = file.name
                df["fonte"] = "SINISA 2025 - ano de referencia 2024"
                df["tipo_fonte"] = "OBSERVADO_OFICIAL"
                suffix = hashlib.sha256(str(file.relative_to(folder)).encode()).hexdigest()[:8]
                table = f"sinisa_{file_slug}_{suffix}"
                save_staging(df, table)
                if target in ("postgres", "both"):
                    to_postgres(df, table, engine)
                if writer is not None and excel_sheet_count < 200:
                    df.head(1_000_000).to_excel(writer, sheet_name=f"{file_slug[:22]}_{suffix}", index=False)
                    excel_sheet_count += 1
                imported.append(table)
    finally:
        if writer is not None:
            if excel_sheet_count == 0:
                pd.DataFrame({"aviso": ["Nenhuma tabela importada. Verifique os arquivos de origem."]}).to_excel(
                    writer, sheet_name="aviso", index=False
                )
            writer.close()
            print(f"[excel] {excel_out}")

    return imported


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline de ingestao - Otimizacao do Fluxo de Agua / Recife")
    parser.add_argument("--target", choices=["postgres", "excel", "both"], default="excel")
    parser.add_argument("--refresh", action="store_true", help="Baixa novamente os arquivos mesmo se houver cache")
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=["ibge", "populacao", "sinisa", "apac", "recife", "aneel", "all"],
        default=["all"],
    )
    args = parser.parse_args()

    ensure_dirs()
    selected = {"ibge", "populacao", "sinisa", "apac", "recife", "aneel"} if "all" in args.sources else set(args.sources)

    engine = None
    if args.target in ("postgres", "both"):
        engine = get_engine()
        prepare_database(engine)

    if "ibge" in selected:
        ingest_ibge(args.target, engine, args.refresh)
    if "populacao" in selected:
        ingest_ibge_population(args.target, engine, args.refresh)
    if "sinisa" in selected:
        ingest_sinisa(args.target, engine, args.refresh)
    if "apac" in selected:
        ingest_apac(args.target, engine, args.refresh)
    if "recife" in selected:
        ingest_recife_bairros(args.target, engine, args.refresh)
    if "aneel" in selected:
        ingest_aneel(args.target, engine, args.refresh)

    print("\nPipeline concluida.")
    print(f"Manifesto: {MANIFEST_PATH}")
    print(f"Exports:   {EXPORT_DIR}")
    print(f"Staging:   {STAGING_DIR / 'catalog.json'}")


if __name__ == "__main__":
    main()
