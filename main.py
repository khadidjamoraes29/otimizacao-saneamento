"""Interface de linha de comando do projeto de otimização."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from sqlalchemy.exc import SQLAlchemyError

from agua.network import DataError, Network
from agua.optimization import solve
from agua.preparation import prepare, read_table
from agua.reporting import export_run
from agua.scenarios import apply_scenario, load_scenarios


ROOT = Path(__file__).resolve().parent


def run_optimization(args, demo: bool = False) -> int:
    base = Network.load(ROOT / "examples" / "documento" if demo else args.input)
    scenario_file = ROOT / "examples" / "documento" / "scenarios.json" if demo else args.scenarios
    scenarios = load_scenarios(scenario_file) if scenario_file else []
    networks = [base] + [apply_scenario(base, scenario) for scenario in scenarios]
    names = ["base"] + [s["name"] for s in scenarios]
    results = [solve(network, name, args.allow_shortage) for network, name in zip(networks, names, strict=True)]
    run = export_run(networks, results, args.output, plots=not args.no_plots)
    if args.postgres:
        from agua.database import save_run

        save_run(networks, results, run)
    for result in results:
        s = result.summary
        cost = f"{s['cost_per_h']:.3f}" if s["cost_per_h"] is not None else "não aplicável (inviável)"
        print(f"{s['scenario']}: {s['status']} | custo/h: {cost} | "
              f"atendimento: {s['coverage_pct']:.2f}% | déficit: {s['total_shortage_m3_h']:.3f} m³/h")
        for warning in s["warnings"]:
            print(f"  Aviso: {warning}")
    print(f"Relatório: {(Path(args.output) / 'report.html').resolve()}")
    return 0 if demo or all(r.summary["status"] != "infeasible" for r in results) else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Otimização do fluxo de água: preparação, cenários e relatórios.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("demo", "Executa a rede e os cenários do documento, sem baixar dados."),
                            ("solve", "Otimiza uma rede preparada.")):
        command = commands.add_parser(name, help=help_text)
        if name == "solve":
            command.add_argument("--input", required=True, type=Path, help="Pasta com nodes.csv e edges.csv")
            command.add_argument("--scenarios", type=Path, help="Arquivo JSON com cenários adicionais")
        command.add_argument("--output", type=Path, default=Path("results") / name)
        command.add_argument("--allow-shortage", action="store_true", help="Aceita solução parcial com menor déficit")
        command.add_argument("--no-plots", action="store_true", help="Omite figuras PNG/PDF")
        command.add_argument("--postgres", action="store_true", help="Também grava histórico no DATABASE_URL")
    command = commands.add_parser("prepare", help="Transforma dados da pipeline e cadastro operacional.")
    command.add_argument("--config", required=True, type=Path)
    command.add_argument("--output", type=Path, default=Path("data/model"))
    command = commands.add_parser("validate", help="Valida o contrato da rede e informa problemas de conectividade.")
    command.add_argument("--input", required=True, type=Path)
    command = commands.add_parser("inspect", help="Lista colunas e amostras para configurar a preparação.")
    command.add_argument("path", type=Path)
    command.add_argument("--sheet", default=None)
    command.add_argument("--header", type=int, default=0, help="Linha de cabeçalho, contando a partir de zero")
    command.add_argument("--sep", default=",")
    command.add_argument("--encoding", default="utf-8")
    command = commands.add_parser("dashboard", help="Gera interface HTML com as planilhas reais de Recife.")
    command.add_argument("--data-dir", type=Path, default=Path("data"))
    command.add_argument("--output", type=Path, default=Path("results/recife"))
    mode = command.add_mutually_exclusive_group()
    mode.add_argument("--academic-model", action="store_true", help="Inclui rede acadêmica com hipóteses identificadas")
    mode.add_argument("--network", type=Path, help="Pasta com uma rede operacional já preparada")
    command.add_argument("--parameters", type=Path, help="Parâmetros JSON da rede acadêmica")
    command.add_argument("--scenarios", type=Path, help="Cenários JSON para --network")
    args = parser.parse_args(argv)
    try:
        if args.command == "dashboard":
            from agua.dashboard import build_dashboard

            if args.parameters and not args.academic_model:
                raise DataError("--parameters requer --academic-model.")
            if args.scenarios and not args.network:
                raise DataError("--scenarios requer --network; a rede acadêmica usa seus próprios parâmetros.")
            path = build_dashboard(args.data_dir, args.output, args.academic_model, args.parameters,
                                   args.network, args.scenarios)
            print(f"Interface HTML: {path}")
            print("Abra o arquivo no navegador. Dados e interações funcionam sem internet.")
            return 0
        if args.command in {"solve", "demo"}:
            return run_optimization(args, demo=args.command == "demo")
        if args.command == "prepare":
            network = prepare(args.config, args.output)
            print(f"Rede preparada: {args.output.resolve()} ({len(network.nodes)} nós, {len(network.edges)} trechos)")
        elif args.command == "validate":
            network = Network.load(args.input)
            print(f"Contrato válido: {len(network.nodes)} nós, {len(network.edges)} trechos. "
                  f"Demanda: {network.nodes.demand_m3_h.sum():.3f} m³/h. "
                  "A viabilidade completa é verificada pelo comando solve.")
        else:
            if args.path.suffix.lower() == ".json":
                print(json.dumps(json.loads(args.path.read_text(encoding="utf-8")), ensure_ascii=False, indent=2))
                return 0
            if args.path.suffix.lower() in {".xlsx", ".xls"}:
                import pandas as pd

                with pd.ExcelFile(args.path) as book:
                    print(f"Abas: {book.sheet_names}")
            table = read_table({"path": str(args.path.resolve()), "sheet": args.sheet or 0,
                                "header": args.header, "sep": args.sep, "encoding": args.encoding}, Path.cwd())
            print(f"Linhas: {len(table)}\nColunas: {list(table.columns)}")
            print(table.head(5).to_string(index=False))
            return 0
        for warning in network.warnings():
            print(f"Aviso: {warning}")
        return 0
    except (DataError, OSError, ValueError, KeyError, RuntimeError, SQLAlchemyError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
