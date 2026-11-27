"""Gera um painel HTML autônomo com dados reais e resultados do solver."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

from .academic import build_academic_network
from .network import Network
from .optimization import solve
from .real_data import frame_records, load_real_data
from .reporting import export_run
from .scenarios import apply_scenario, load_scenarios


ROOT = Path(__file__).resolve().parents[1]


def build_dashboard(data_dir: Path, output: Path, academic: bool = False,
                    parameters_path: Path | None = None, network_path: Path | None = None,
                    scenarios_path: Path | None = None) -> Path:
    output = output.resolve()
    bundle = load_real_data(data_dir, output / "data")
    bundle["optimization"] = None
    network, scenarios = None, []
    if academic:
        parameters_path = parameters_path or ROOT / "config/academic_recife.json"
        parameters = json.loads(parameters_path.read_text(encoding="utf-8"))
        network, scenarios = build_academic_network(bundle, parameters)
    elif network_path:
        network = Network.load(network_path)
        scenarios = load_scenarios(scenarios_path) if scenarios_path else []
    if network is not None:
        networks = [network] + [apply_scenario(network, scenario) for scenario in scenarios]
        names = ["Referência"] + [scenario["name"] for scenario in scenarios]
        results = [solve(current, name) for current, name in zip(networks, names, strict=True)]
        export_run(networks, results, output / "optimization", plots=False)
        bundle["optimization"] = {
            "scope": network.metadata.get("model_scope", "CADASTRO_INFORMADO"),
            "assumptions": network.metadata.get("assumptions", []),
            "parameters": network.metadata.get("parameters", {}),
            "node_count": len(network.nodes), "edge_count": len(network.edges),
            "scenarios": [{"summary": result.summary, "nodes": frame_records(result.nodes),
                           "edges": frame_records(result.edges)} for result in results],
        }
        network.save(output / "model")
        (output / "model/scenarios.json").write_text(json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8")
    source_output = output / "sources"
    source_output.mkdir(parents=True, exist_ok=True)
    for source in bundle["sources"]:
        shutil.copy2(data_dir / "exports" / source["file"], source_output / source["file"])
    template = (ROOT / "web/dashboard.html").read_text(encoding="utf-8")
    css = (ROOT / "web/dashboard.css").read_text(encoding="utf-8")
    script = (ROOT / "web/calculations.js").read_text(encoding="utf-8") + "\n"
    script += (ROOT / "web/dashboard.js").read_text(encoding="utf-8")
    payload = json.dumps(bundle, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    html = template.replace("/* DASHBOARD_CSS */", css).replace("/* DASHBOARD_JS */", script)
    html = html.replace("DASHBOARD_DATA_JSON", payload)
    target = output / "index.html"
    target.write_text(html, encoding="utf-8")
    (output / "data/dashboard.json").write_text(json.dumps(bundle, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return target
