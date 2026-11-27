"""Verificação opcional de navegação e interações em Chromium, sem serviço externo."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check_calculations(page, screenshots):
    """Confere a apresentação contra a saída do solver, inclusive os casos inviáveis."""
    data = json.loads(page.locator("#dashboard-data").text_content())
    page.locator('[data-page="calculations"]').click()
    expect(page.locator("#page-calculations")).to_be_visible()
    expect(page.locator("#calc-source-table tbody tr")).to_have_count(5)
    neighborhoods = data["neighborhoods"]
    page.locator("#calc-neighborhood").select_option(neighborhoods[0]["id"])
    expect(page.locator("#calc-preparation-values")).to_contain_text(neighborhoods[0]["name"])
    page.locator("#calc-neighborhood").select_option(neighborhoods[-1]["id"])
    expect(page.locator("#calc-preparation-values")).to_contain_text(neighborhoods[-1]["name"])
    page.locator('.learning-route a[href="#calc-model"]').click()
    expect(page.locator("#page-calculations")).to_be_visible()
    assert page.evaluate("location.hash") == "#calculations"
    optimization = data["optimization"]
    if optimization:
        expect(page.locator("#calc-solution")).to_be_visible()
        for i, scenario in enumerate(optimization["scenarios"]):
            summary = scenario["summary"]
            page.locator("#calc-scenario").select_option(str(i))
            expected_cost = summary["cost_per_h"] if summary["full_demand_feasible"] else summary["diagnostic_cost_per_h"]
            assert math.isclose(float(page.locator("#calc-audit").get_attribute("data-cost")), expected_cost, abs_tol=1e-6)
            assert abs(float(page.locator("#calc-audit").get_attribute("data-balance"))) < 1e-6
            assert math.isclose(float(page.locator("#calc-audit").get_attribute("data-shortage")), summary["total_shortage_m3_h"], abs_tol=1e-6)
            expect(page.locator("#calc-result-status")).to_contain_text("integral viável" if summary["full_demand_feasible"] else "apenas o diagnóstico")
            node = max(scenario["nodes"], key=lambda n: n["shortage_m3_h"])
            page.locator("#calc-node").select_option(node["id"])
            assert abs(float(page.locator("#calc-node-audit").get_attribute("data-residual"))) < 1e-6
            inactive = next((e for e in scenario["edges"] if not e["active"]), None)
            if inactive:
                page.locator("#calc-edge").select_option(inactive["id"])
                expect(page.locator("#calc-edge-values")).to_contain_text("não dividimos por zero")
                expect(page.locator("#calc-flow")).to_be_disabled()
        page.locator("#calc-scenario").select_option("0")
        edge = next((e for e in optimization["scenarios"][0]["edges"] if e["effective_capacity_m3_h"] > 0), None)
        if edge:
            page.locator("#calc-edge").select_option(edge["id"])
            page.locator("#calc-solution details summary").click()
            page.locator("#calc-flow").evaluate("e => {e.value = '0'; e.dispatchEvent(new Event('input', {bubbles:true}));}")
            expect(page.locator("#calc-experiment")).to_contain_text("0,0000 m³/h")
            expect(page.locator("#calc-flow-percent")).to_have_text("0%")
            page.locator("#calc-flow").evaluate("e => {e.value = '100'; e.dispatchEvent(new Event('input', {bubbles:true}));}")
            expect(page.locator("#calc-flow-percent")).to_have_text("100%")
            # O exercício não deve alterar o resultado otimizado.
            reference = optimization["scenarios"][0]["summary"]
            reference_cost = reference["cost_per_h"] if reference["full_demand_feasible"] else reference["diagnostic_cost_per_h"]
            assert math.isclose(float(page.locator("#calc-audit").get_attribute("data-cost")), reference_cost, abs_tol=1e-6)
            page.locator("#calc-solution details summary").click()
        if optimization["scope"] == "ACADEMICO_COM_HIPOTESES":
            expect(page.locator("#calc-construction")).to_be_visible()
        else:
            expect(page.locator("#calc-construction")).to_be_hidden()
            expect(page.locator("#calc-preparation-values")).to_contain_text("demandas de seus próprios nós")
    else:
        expect(page.locator("#calc-no-model")).to_be_visible()
        expect(page.locator("#calc-solution")).to_be_hidden()
        expect(page.locator("#calc-construction")).to_be_hidden()
    page.locator("#calc-model").screenshot(path=str(screenshots / "calculations-model.png"))
    page.locator("#calc-results").screenshot(path=str(screenshots / "calculations-results.png"))
    page.evaluate("scrollTo(0,0)")
    page.screenshot(path=str(screenshots / "calculations.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Overflow da aba didática"
    assert page.locator(".calculation-card").evaluate_all("cards => cards.every(e => e.scrollWidth <= e.clientWidth + 1)"), "Cálculo cortado no celular"
    page.screenshot(path=str(screenshots / "mobile-calculations.png"))
    page.set_viewport_size({"width": 1440, "height": 1080})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", type=Path, default=Path("results/recife/index.html"))
    parser.add_argument("--browser", help="Executável Chromium já instalado, opcional")
    parser.add_argument("--screenshots", type=Path, default=Path("results/recife/qa"))
    parser.add_argument("--calculations-only", action="store_true", help="Verificar a aba didática em qualquer variante do painel")
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)
    errors, external_requests = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"executable_path": args.browser} if args.browser else {}))
        page = browser.new_page(viewport={"width": 1440, "height": 1080}, device_scale_factor=1, reduced_motion="reduce")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: external_requests.append(request.url) if request.url.startswith("http") else None)
        page.goto(args.path.resolve().as_uri())
        if args.calculations_only:
            check_calculations(page, args.screenshots)
            assert not errors, errors
            assert not external_requests, external_requests
            browser.close()
            print("Aba didática validada: contas, navegação, cenários disponíveis e celular; zero requisições externas.")
            return
        expect(page.locator(".neighborhood-shape")).to_have_count(94)
        expect(page.locator("#overview-kpis")).to_contain_text("1.488.920")
        page.screenshot(path=str(args.screenshots / "desktop.png"), full_page=True)
        page.locator("#neighborhood-search").fill("boa viagem")
        expect(page.locator("#map-insight")).to_contain_text("1 bairro")
        page.locator("#map-insight [data-neighborhood]").click()
        expect(page.locator(".detail-title")).to_have_text("Boa Viagem")
        page.locator("#map-metric").select_option("demand_m3_h")
        expect(page.locator("#legend-title")).to_have_text("m³/h")
        page.locator("#show-pipelines").check()
        expect(page.locator("#pipeline-shapes")).to_be_visible()
        before = page.locator("#map-transform").get_attribute("transform")
        page.locator("#zoom-in").click()
        assert page.locator("#map-transform").get_attribute("transform") != before
        page.locator("#zoom-reset").click()
        page.locator('[data-page="territory"]').click()
        page.locator("#territory-search").fill("várzea")
        expect(page.locator("#neighborhood-table tbody tr")).to_have_count(1)
        with page.expect_download() as download:
            page.locator("#export-neighborhoods").click()
        download.value.save_as(args.screenshots / "selection.csv")
        assert "Várzea" in (args.screenshots / "selection.csv").read_text(encoding="utf-8-sig")
        page.locator('[data-page="optimization"]').click()
        page.locator("#scenario-select").select_option("1")
        expect(page.locator("#scenario-status")).to_have_text("Atendimento integral inviável")
        expect(page.locator("#scenario-kpis")).to_contain_text("Diagnóstico")
        page.locator("#scenario-select").select_option("2")
        expect(page.locator("#scenario-status")).to_have_text("Demanda integral atendida")
        page.locator("#edge-search").fill("Boa Viagem")
        expect(page.locator("#edge-table tbody tr")).to_have_count(2)
        page.locator("#edge-search").fill("")
        page.wait_for_function("!document.querySelector('#toast').classList.contains('visible')")
        page.evaluate("scrollTo(0,0)")
        page.screenshot(path=str(args.screenshots / "optimization.png"), full_page=True)
        check_calculations(page, args.screenshots)
        page.locator('[data-page="energy"]').click()
        page.locator("#tariff-current").uncheck()
        page.locator("#tariff-group").select_option("A4")
        page.locator("#tariff-unit").select_option("kW")
        cells = page.locator("#tariff-table tbody tr td:nth-child(9)")
        assert cells.count() > 0
        assert set(cells.all_text_contents()) == {"—"}
        page.locator('[data-page="sources"]').click()
        page.locator("#indicator-search").fill("IAG2006")
        expect(page.locator("#indicator-table tbody tr")).to_have_count(1)
        expect(page.locator("#indicator-table")).to_contain_text("239,95")
        page.locator('[data-page="overview"]').click()
        page.locator("#clear-selection").click()
        page.locator("#map-metric").select_option("population")
        page.locator("#show-pipelines").uncheck()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Overflow horizontal no celular"
        assert page.locator("#map-insight").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "Conteúdo do mapa cortado no celular"
        page.screenshot(path=str(args.screenshots / "mobile.png"), full_page=True)
        page.locator('[data-page="optimization"]').click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Overflow de cenários no celular"
        page.screenshot(path=str(args.screenshots / "mobile-optimization.png"), full_page=True)
        assert not errors, errors
        assert not external_requests, external_requests
        browser.close()
    print("Interface validada: mapa, seleção, busca, filtros, cenários, cálculos, tarifas, exportação CSV e celular; zero requisições externas.")


if __name__ == "__main__":
    main()
