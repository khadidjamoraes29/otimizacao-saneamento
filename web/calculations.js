"use strict";

// Reproduz as contas a partir dos dados e dos resultados exportados pelo solver.
// Não altera os parâmetros nem resolve uma nova rede no navegador.
function initCalculations({data: D, format: num, escape: esc, table: makeTable}) {
  const $ = id => document.getElementById(id);
  const s = D.stats, optimization = D.optimization;
  const academic = optimization?.scope === "ACADEMICO_COM_HIPOTESES";
  const indicators = new Map(D.indicators.map(i => [i.code, i]));
  const equation = text => `<div class="equation worked-equation">${esc(text)}</div>`;
  const card = (title, formula, substitution, note) => `<div class="calculation-card"><h3>${esc(title)}</h3><div class="formula-label">${esc(formula)}</div>${equation(substitution)}<p>${esc(note)}</p></div>`;
  const option = (id, name) => `<option value="${esc(id)}">${esc(name)}</option>`;
  const name = n => n.name || n.id;
  const sum = (rows, field) => rows.reduce((total, row) => total + row[field], 0);
  const q = value => `${num(value, 4)} m³/h`;
  document.querySelectorAll(".learning-route a").forEach(link => link.addEventListener("click", event => {
    event.preventDefault();
    const target = $(link.getAttribute("href").slice(1));
    target.scrollIntoView({block:"start"});
    target.setAttribute("tabindex", "-1");
    target.focus({preventScroll:true});
  }));

  $("calc-neighborhood").innerHTML = [...D.neighborhoods].sort((a,b) => a.name.localeCompare(b.name,"pt-BR")).map(n => option(n.id,n.name)).join("");
  const initial = D.neighborhoods.find(n => n.name.toLocaleLowerCase("pt-BR") === "boa viagem");
  if (initial) $("calc-neighborhood").value = initial.id;
  function renderPreparation() {
    const n = D.neighborhoods.find(n => n.id === $("calc-neighborhood").value);
    const consumption = indicators.get("GTA1211").value;
    const authorized = indicators.get("GTA1207").value;
    const production = indicators.get("GTA1001").value;
    $("calc-preparation-values").innerHTML = `<div class="lesson-grid">` +
      card("Volume anual para média horária", "Q = volume anual em mil m³ × 1.000 ÷ horas do ano",
        `${num(production,2)} × 1.000 ÷ ${num(s.hours_in_year)} = ${q(s.production_m3_h)}`,
        `GTA1001: produção. ${s.sinisa_year} tem ${num(s.hours_in_year / 24)} dias × 24 horas. A média não informa a capacidade máxima nem os picos de consumo.`) +
      card("Demanda municipal de referência", "D = (GTA1211 + GTA1207) × 1.000 ÷ horas do ano",
        `(${num(consumption,2)} + ${num(authorized,2)}) × 1.000 ÷ ${num(s.hours_in_year)} = ${q(s.demand_m3_h)}`,
        "GTA1211 é o consumo nas economias; GTA1207 é o volume autorizado não faturado. Ambos estão em mil m³ por ano.") +
      `</div><div class="worked-example"><div><span class="pill warning">Demanda estimada</span><h3>${esc(n.name)}</h3><p>Participação populacional = ${num(n.population)} ÷ ${num(s.population)} = <strong>${num(n.population / s.population * 100,4)}%</strong></p><div class="formula-label">Demanda do bairro = demanda municipal × participação populacional</div>${equation(`${num(s.demand_m3_h,4)} × (${num(n.population)} ÷ ${num(s.population)}) = ${q(n.demand_m3_h)}`)}</div></div>
      <p class="lesson-note">O Censo ${s.population_year} fornece o peso de cada bairro; o SINISA ${s.sinisa_year} fornece o volume municipal. Isso é um rateio, não uma medição de consumo do bairro. O indicador per capita IAG2006 não entra nesta conta.${optimization && !academic ? " Este rateio descreve os dados territoriais do painel; a rede cadastrada usa as demandas de seus próprios nós." : ""}</p>`;
    if (academic) renderConstruction(n);
  }
  $("calc-source-table").innerHTML = makeTable(["Código","Descrição","Valor","Unidade","Célula","Aba"],
    ["GTA1001","GTA1211","GTA1207","IAG2023","IFA2007"].map(code => {
      const i = indicators.get(code);
      return [code,{class:"long-cell",value:i.name},num(i.value,4),i.unit,i.cell,i.sheet];
    }));

  function renderConstruction(n) {
    const p = optimization.parameters;
    const group = D.neighborhoods.filter(row => row.rpa === n.rpa);
    const share = sum(group,"population") / s.population;
    const reference = optimization.scenarios[0];
    const local = reference.edges.find(e => e.to_node === n.id && e.id.startsWith("LOCAL_"));
    const loss = 1 - s.demand_m3_h / s.production_m3_h;
    $("calc-construction-values").innerHTML = `<p>Uma entrada agregada alimenta centros abstratos de RPA. Cada bairro tem uma ligação local e outra ao centro de uma RPA diferente mais próximo, usando distância em linha reta. Os centros são médias das coordenadas dos bairros ponderadas pela população.</p><div class="lesson-grid">` +
      card("Perda aplicada nas entradas", "ℓ = 1 − demanda municipal ÷ produção média",
        `1 − ${num(s.demand_m3_h,4)} ÷ ${num(s.production_m3_h,4)} = ${num(loss * 100,4)}%`,
        `Calibração agregada, aplicada antes da distribuição. O indicador publicado IAG2013 (${num(s.loss_pct,2)}%) permanece separado; não é uma perda medida em cada tubulação.`) +
      card("Custo energético de entrada", "c = consumo de energia por m³ × custo por kWh",
        `${num(s.energy_kwh_m3,4)} kWh/m³ × ${num(s.energy_brl_kwh,4)} R$/kWh = ${num(s.energy_kwh_m3 * s.energy_brl_kwh,4)} R$/m³`,
        "Produto das médias municipais IAG2023 e IFA2007. Esse custo é aplicado ao volume enviado pelos trechos de entrada.") +
      card(`Capacidade de entrada da RPA ${n.rpa}`, "u = produção média × participação da RPA × fator de capacidade",
        `${num(s.production_m3_h,4)} × ${num(share,6)} × ${num(p.hub_capacity_factor,3)} = ${q(s.production_m3_h * share * p.hub_capacity_factor)}`,
        "O fator de capacidade é assumido. A oferta total continua limitada à produção média municipal, mesmo se a soma das capacidades dos trechos for maior.") +
      card(`Capacidades para ${n.name}`, "u local = demanda × fator local; u alternativa = demanda × fator alternativo",
        `Local: ${num(n.demand_m3_h,4)} × ${num(p.local_capacity_factor,3)} = ${q(n.demand_m3_h * p.local_capacity_factor)}; alternativa: ${num(n.demand_m3_h,4)} × ${num(p.alternative_capacity_factor,3)} = ${q(n.demand_m3_h * p.alternative_capacity_factor)}`,
        "São limites assumidos, não capacidades medidas. Nos cenários, somente os parâmetros declarados como alteração são modificados.") +
      `</div>` + (local ? card("Custo da ligação local", "c = distância em linha reta × coeficiente de distribuição",
        `${num(local.distance_km,4)} km × ${num(p.distribution_brl_m3_km,4)} R$/m³/km = ${num(local.cost_per_m3,6)} R$/m³`,
        "Coeficiente hipotético. A distância não representa o traçado de uma tubulação real. Estes exemplos usam a rede de referência; os resultados de cada cenário aparecem na conferência abaixo.") : "");
  }
  $("calc-construction").hidden = !academic;
  $("calc-neighborhood").addEventListener("change",renderPreparation);
  renderPreparation();
  $("calc-no-model").hidden = Boolean(optimization);
  $("calc-solution").hidden = !optimization;
  $("calc-scenario-control").hidden = !optimization;
  if (!optimization) return;

  let current;
  const moneyUnit = () => current.summary.cost_unit === "BRL/m3" ? "R$" : "unid. de custo";
  const money = value => `${num(value,4)} ${moneyUnit()}/h`;
  const chosenEdge = () => current.edges.find(e => e.id === $("calc-edge").value);
  function renderScenario() {
    current = optimization.scenarios[Number($("calc-scenario").value)];
    const summary = current.summary;
    const diagnostic = summary.flow_interpretation === "diagnostic_only";
    $("calc-result-status").className = `notice ${diagnostic ? "" : "calculation-success"}`;
    $("calc-result-status").textContent = `${academic ? "Rede acadêmica com hipóteses. " : "Rede fornecida pelo usuário. "}${diagnostic ? "Atendimento integral inviável. Os fluxos e custos abaixo são apenas o diagnóstico de menor déficit, seguido de menor custo." : "Atendimento integral viável. Os fluxos abaixo minimizam o custo para os dados e limites deste cenário."}`;
    const cost = current.edges.reduce((total,e) => total + e.flow_m3_h * e.cost_per_m3,0);
    const produced = sum(current.nodes,"produced_m3_h");
    const lost = current.edges.reduce((total,e) => total + e.flow_m3_h * e.loss_fraction,0);
    const served = sum(current.nodes,"served_m3_h");
    const shortage = sum(current.nodes,"shortage_m3_h");
    const demand = sum(current.nodes,"demand_m3_h");
    const total = diagnostic ? summary.diagnostic_cost_per_h : summary.cost_per_h;
    const costError = Math.abs(cost - total);
    const balance = produced - lost - served;
    $("calc-total-values").innerHTML = `<div class="lesson-grid">` +
      card(diagnostic ? "Custo do diagnóstico parcial" : "Custo mínimo do cenário", "C = soma de (fluxo × custo unitário) de todos os trechos",
        `Σ (c × x), em ${num(current.edges.length)} trechos = ${money(cost)}`,
        `Valor exportado pelo solver: ${money(total)}. Diferença ao refazer a soma: ${num(costError,8)} ${moneyUnit()}/h. ${diagnostic ? "Não existe custo de atendimento integral viável neste cenário." : "Este ótimo vale para a rede e as hipóteses informadas."}`) +
      card("Conservação na rede inteira", "Produção − perdas − atendimento = 0",
        `${num(produced,4)} − ${num(lost,4)} − ${num(served,4)} = ${q(balance)}`,
        `Demanda = atendimento + déficit: ${num(demand,4)} = ${num(served,4)} + ${num(shortage,4)} m³/h. Atendimento: ${num(summary.coverage_pct,4)}%. O custo de um cenário com déficit não é diretamente comparável ao de um cenário com atendimento integral.`) +
      `</div><p class="lesson-note" id="calc-audit" data-cost="${cost}" data-shortage="${shortage}" data-balance="${balance}">Maior resíduo de balanço por nó: ${esc(summary.max_balance_residual_m3_h.toExponential(2))} m³/h. ${Math.abs(balance) <= 1e-6 && costError <= 1e-6 ? "Somas de custo e conservação global conferidas." : "As somas precisam ser revisadas; há divergência acima de 0,000001."}</p>`;
    const previousEdge = $("calc-edge").value, previousNode = $("calc-node").value;
    const nodeNames = new Map(current.nodes.map(n => [n.id,name(n)]));
    $("calc-edge").innerHTML = current.edges.map(e => option(e.id,`${nodeNames.get(e.from_node)} → ${nodeNames.get(e.to_node)} · ${e.id}`)).join("");
    $("calc-node").innerHTML = current.nodes.map(n => option(n.id,name(n))).join("");
    if (current.edges.some(e => e.id === previousEdge)) $("calc-edge").value = previousEdge;
    if (current.nodes.some(n => n.id === previousNode)) $("calc-node").value = previousNode;
    renderEdge();
    renderNode();
  }
  function renderEdge() {
    const e = chosenEdge();
    if (!e) {
      $("calc-edge-values").textContent = "Esta rede não contém trechos.";
      renderExperiment();
      return;
    }
    const utilization = e.effective_capacity_m3_h > 0 ? `${num(e.flow_m3_h,4)} ÷ ${num(e.effective_capacity_m3_h,4)} × 100 = ${num(e.utilization_pct,4)}%` : "Não se aplica: a capacidade efetiva é zero; não dividimos por zero.";
    $("calc-edge-values").innerHTML = `<h3>O que sai, o que chega e quanto custa</h3><p>${esc(e.source || "Parâmetros do cadastro fornecido.")}</p><dl class="calculation-lines"><dt>Vazão enviada pelo solver</dt><dd>${q(e.flow_m3_h)}</dd><dt>Vazão recebida = enviada × (1 − perda)</dt><dd>${num(e.flow_m3_h,4)} × (1 − ${num(e.loss_fraction,6)}) = ${q(e.delivered_m3_h)}</dd><dt>Volume perdido = enviada × perda</dt><dd>${num(e.flow_m3_h,4)} × ${num(e.loss_fraction,6)} = ${q(e.lost_m3_h)}</dd><dt>Custo por hora = enviada × custo por m³</dt><dd>${num(e.flow_m3_h,4)} × ${num(e.cost_per_m3,6)} = ${money(e.transport_cost_per_h)}</dd><dt>Utilização = vazão ÷ capacidade efetiva × 100</dt><dd>${esc(utilization)}</dd></dl><p class="lesson-note">${!e.active ? "Trecho inativo: a capacidade efetiva é zero, mesmo que o cadastro tenha uma capacidade nominal positiva." : "O custo incide sobre a água enviada, incluindo o volume que se perde no caminho."}</p>`;
    renderExperiment();
  }
  function renderNode() {
    const n = current.nodes.find(row => row.id === $("calc-node").value);
    if (!n) return;
    const incoming = current.edges.filter(e => e.to_node === n.id);
    const outgoing = current.edges.filter(e => e.from_node === n.id);
    const inflow = sum(incoming,"delivered_m3_h"), outflow = sum(outgoing,"flow_m3_h");
    const residual = inflow + n.produced_m3_h + n.shortage_m3_h - n.demand_m3_h - outflow;
    $("calc-node-values").innerHTML = `<h3>${esc(name(n))}</h3><p>${esc(n.source || "Valores do cadastro fornecido.")}</p><dl class="calculation-lines"><dt>Entradas após perdas (${incoming.length} trechos)</dt><dd>${q(inflow)}</dd><dt>Produção local / limite de oferta</dt><dd>${q(n.produced_m3_h)} / ${q(n.supply_m3_h)}</dd><dt>Demanda / déficit</dt><dd>${q(n.demand_m3_h)} / ${q(n.shortage_m3_h)}</dd><dt>Saídas (${outgoing.length} trechos)</dt><dd>${q(outflow)}</dd></dl><div class="formula-label">Entradas + produção + déficit − demanda − saídas</div>${equation(`${num(inflow,4)} + ${num(n.produced_m3_h,4)} + ${num(n.shortage_m3_h,4)} − ${num(n.demand_m3_h,4)} − ${num(outflow,4)} = ${q(residual)}`)}<p class="lesson-note" id="calc-node-audit" data-residual="${residual}">Resíduo em notação científica: ${esc(residual.toExponential(2))} m³/h. O déficit é demanda não atendida; não é uma fonte física de água.</p>`;
  }
  function renderExperiment() {
    const e = chosenEdge(), percent = Number($("calc-flow").value);
    $("calc-flow-percent").textContent = `${percent}%`;
    $("calc-flow").disabled = !e || e.effective_capacity_m3_h === 0;
    if (!e) {$("calc-experiment").textContent = "Nenhum trecho disponível para o exercício."; return;}
    const flow = e.effective_capacity_m3_h * percent / 100;
    const delivered = flow * (1 - e.loss_fraction), lost = flow * e.loss_fraction;
    $("calc-experiment").innerHTML = `<div class="exercise-values"><div><span>Enviado</span><strong>${q(flow)}</strong></div><div><span>Recebido</span><strong>${q(delivered)}</strong></div><div><span>Perdido</span><strong>${q(lost)}</strong></div><div><span>Custo</span><strong>${money(flow * e.cost_per_m3)}</strong></div></div><div class="flow-split" aria-hidden="true"><span style="width:${(1-e.loss_fraction)*100}%"></span><span style="width:${e.loss_fraction*100}%"></span></div><p class="lesson-note">Verde: recebido (${num((1-e.loss_fraction)*100,2)}%). Âmbar: perdido (${num(e.loss_fraction*100,2)}%). Frações do volume enviado.${e.effective_capacity_m3_h === 0 ? " Capacidade zero: nenhum volume pode ser enviado." : ""}</p>`;
  }
  $("calc-scenario").innerHTML = optimization.scenarios.map((entry,i) => option(i,entry.summary.scenario)).join("");
  $("calc-scenario").addEventListener("change",renderScenario);
  $("calc-edge").addEventListener("change",renderEdge);
  $("calc-node").addEventListener("change",renderNode);
  $("calc-flow").addEventListener("input",renderExperiment);
  renderScenario();
}
