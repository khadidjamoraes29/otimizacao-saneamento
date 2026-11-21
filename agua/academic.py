"""Rede de planejamento explicitamente hipotética, calibrada com indicadores reais."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .network import DataError, Network


def build_academic_network(bundle: dict, parameters: dict) -> tuple[Network, list[dict]]:
    required = {"hub_capacity_factor", "local_capacity_factor", "alternative_capacity_factor",
                "distribution_brl_m3_km", "improved_loss_fraction", "demand_growth", "energy_increase"}
    if required - set(parameters):
        raise DataError(f"Parâmetros acadêmicos ausentes: {sorted(required - set(parameters))}")
    for key in required:
        value = parameters[key]
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise DataError(f"Parâmetro acadêmico inválido: {key}")
    if not 0 <= parameters["improved_loss_fraction"] < 1:
        raise DataError("A perda do cenário deve estar entre 0 e 1, exclusive.")
    data = pd.DataFrame(bundle["neighborhoods"])
    stats = bundle["stats"]
    demand, production = stats["demand_m3_h"], stats["production_m3_h"]
    loss = 1 - demand / production
    energy_cost = stats["energy_kwh_m3"] * stats["energy_brl_kwh"]
    hubs, nodes, edges = {}, [], []
    for rpa, group in data.groupby("rpa"):
        hubs[int(rpa)] = {"id": f"RPA_{int(rpa)}", "x": float(np.average(group.x, weights=group.population)),
                          "y": float(np.average(group.y, weights=group.population)),
                          "share": float(group.demand_m3_h.sum() / demand)}
    source = {"id": "ENTRADA_RECIFE", "name": "Entrada municipal agregada", "type": "supply",
              "supply_m3_h": production, "demand_m3_h": 0,
              "x": float(data.x.min() - 8000), "y": float(data.y.max() + 3000),
              "source": "GTA1001 convertido em média horária; adotado como limite de cenário",
              "source_type": "ESTIMADO"}
    nodes.append(source)
    for rpa, hub in hubs.items():
        nodes.append({"id": hub["id"], "name": f"Centro abstrato da RPA {rpa}", "type": "transit",
                      "supply_m3_h": 0, "demand_m3_h": 0, "x": hub["x"], "y": hub["y"],
                      "source": "Centro populacional de planejamento; não é uma estação cadastrada", "source_type": "HIPOTETICO"})
        edges.append({"id": f"ENTRADA_RPA_{rpa}", "from_node": source["id"], "to_node": hub["id"],
                      "capacity_m3_h": production * hub["share"] * parameters["hub_capacity_factor"],
                      "cost_per_m3": energy_cost, "loss_fraction": loss, "active": True,
                      "source": "Capacidade assumida por participação populacional; custo IAG2023 × IFA2007",
                      "source_type": "ESTIMADO"})
    for row in data.itertuples():
        nodes.append({"id": row.id, "name": row.name, "type": "demand", "supply_m3_h": 0,
                      "demand_m3_h": row.demand_m3_h, "x": row.x, "y": row.y,
                      "source": "População IBGE 2022 e volumes municipais SINISA 2024", "source_type": "ESTIMADO"})
        own = hubs[row.rpa]
        alternatives = [hub for rpa, hub in hubs.items() if rpa != row.rpa]
        other = min(alternatives, key=lambda h: math.hypot(row.x - h["x"], row.y - h["y"]))
        for hub, factor, label in ((own, parameters["local_capacity_factor"], "LOCAL"),
                                   (other, parameters["alternative_capacity_factor"], "ALTERNATIVA")):
            distance = math.hypot(row.x - hub["x"], row.y - hub["y"]) / 1000
            edges.append({"id": f"{label}_{row.ibge_code}", "from_node": hub["id"], "to_node": row.id,
                          "capacity_m3_h": row.demand_m3_h * factor,
                          "cost_per_m3": distance * parameters["distribution_brl_m3_km"],
                          "loss_fraction": 0, "active": True, "distance_km": distance,
                          "source": "Conexão abstrata; distância em linha reta; capacidade e custo por km assumidos",
                          "source_type": "HIPOTETICO"})
    metadata = {"name": "Recife — planejamento acadêmico com dados reais", "model_scope": "ACADEMICO_COM_HIPOTESES",
                "cost_unit": "BRL/m3", "parameters": parameters, "source_files": bundle["sources"],
                "reference_loss_fraction": loss, "reference_energy_cost_brl_m3": energy_cost,
                "assumptions": bundle["assumptions"] + [
                    "Uma fonte municipal agregada, seis centros abstratos de RPA e 94 bairros; não é o cadastro da COMPESA.",
                    "Oferta limitada à produção média observada, que não informa a capacidade máxima real.",
                    "Perda de referência calibrada por 1 - (GTA1211 + GTA1207) / GTA1001, aplicada uma vez antes da distribuição.",
                    "Capacidades e conexões são hipóteses. A camada APAC não foi convertida em ligações operacionais.",
                    "Custo energético estimado com médias municipais IAG2023 × IFA2007, sem aplicação automática de tarifas ANEEL.",
                    "Custos de distribuição usam distância em linha reta e coeficiente hipotético; não incluem investimentos."]}
    network = Network(pd.DataFrame(nodes), pd.DataFrame(edges), metadata)
    inlet_ids = [e["id"] for e in edges if e["from_node"] == source["id"]]
    scenarios = [
        {"name": "Demanda +10%", "demand_multiplier": parameters["demand_growth"]},
        {"name": "Perdas de 35%", "edges": {key: {"loss_fraction": parameters["improved_loss_fraction"]} for key in inlet_ids}},
        {"name": "Interrupção na RPA 4", "edges": {"ENTRADA_RPA_4": {"active": False}}},
        {"name": "Energia +20%", "edges": {key: {"cost_per_m3": energy_cost * parameters["energy_increase"]} for key in inlet_ids}},
    ]
    # Os títulos acompanham a configuração caso os fatores sejam editados.
    scenarios[0]["name"] = f"Demanda {(parameters['demand_growth'] - 1) * 100:+g}%"
    scenarios[1]["name"] = f"Perdas de {parameters['improved_loss_fraction'] * 100:g}%"
    scenarios[3]["name"] = f"Energia {(parameters['energy_increase'] - 1) * 100:+g}%"
    return network, scenarios
