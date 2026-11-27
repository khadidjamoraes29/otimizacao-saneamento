"use strict";
(() => {
  const D = JSON.parse(document.getElementById("dashboard-data").textContent);
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const num = (value, digits = 0) => value == null || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString("pt-BR", {minimumFractionDigits: digits, maximumFractionDigits: digits});
  const normalize = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const icon = name => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
  const stats = D.stats;
  const byId = new Map(D.neighborhoods.map(n => [n.id, n]));
  const state = {search:"", rpa:"all", metric:"population", selected:null, scenario:0, edgePage:0, tariffPage:0, k:1, tx:0, ty:0};
  const metrics = {
    population:{name:"População", unit:"Habitantes", note:"População observada · IBGE 2022", digits:0},
    demand_m3_h:{name:"Demanda estimada", unit:"m³/h", note:"Rateio do volume municipal · SINISA 2024", digits:1},
    density:{name:"Densidade demográfica", unit:"hab./km²", note:"População / área calculada do bairro", digits:0},
    sector_count:{name:"Setores censitários", unit:"Setores", note:"Códigos únicos de setor · IBGE 2022", digits:0}
  };
  const generated = new Date(D.generated_at);
  $("generated-date").textContent = generated.toLocaleDateString("pt-BR", {day:"2-digit",month:"short",year:"numeric"});
  $("footer-date").textContent = `Gerado em ${generated.toLocaleDateString("pt-BR")}`;
  const pageNames = {overview:"Visão geral",territory:"Bairros e território",optimization:"Otimização da rede",calculations:"Cálculos e método",energy:"Tarifas de energia",sources:"Dados e fontes"};
  function revealActiveNavigation() {
    const nav = document.querySelector("nav"), active = nav.querySelector(".active");
    if (active && nav.scrollWidth > nav.clientWidth) {
      const offset = active.getBoundingClientRect().left - nav.getBoundingClientRect().left;
      nav.scrollLeft += offset - (nav.clientWidth - active.clientWidth) / 2;
    }
  }
  function navigate(name, updateHash = true) {
    if (!pageNames[name]) name = "overview";
    document.querySelectorAll(".page").forEach(p => p.classList.toggle("active", p.id === `page-${name}`));
    document.querySelectorAll("nav [data-page]").forEach(link => {
      const active = link.dataset.page === name;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    });
    $("breadcrumb-current").textContent = pageNames[name];
    revealActiveNavigation();
    if (updateHash) {history.replaceState(null,"",`#${name}`);window.scrollTo(0,0);}
  }
  document.querySelectorAll("[data-page]").forEach(a => a.addEventListener("click", e => {e.preventDefault();navigate(a.dataset.page);}));
  document.querySelectorAll("[data-go]").forEach(a => a.addEventListener("click", () => {navigate(a.dataset.go);window.scrollTo({top:0,behavior:"smooth"});}));
  window.addEventListener("hashchange", () => navigate(location.hash.slice(1), false));
  window.addEventListener("resize", revealActiveNavigation);
  navigate(location.hash.slice(1), false);

  function kpi(label, value, unit, note, symbol="drop") {
    return `<article class="kpi"><div class="kpi-top"><span>${esc(label)}</span><span class="kpi-icon">${icon(symbol)}</span></div><div class="kpi-value">${esc(value)}<span class="kpi-unit">${esc(unit)}</span></div><div class="kpi-note">${note}</div></article>`;
  }
  $("overview-kpis").innerHTML = kpi("População residente",num(stats.population),"","Censo 2022 · IBGE","people") +
    kpi("Demanda de referência",num(stats.demand_m3_h,1),"m³/h","Consumo + autorizado não faturado") +
    kpi("Perdas na distribuição",num(stats.loss_pct,1),"%","Indicador IAG2013 · SINISA 2024","network") +
    kpi("População atendida",num(stats.coverage_pct,2),"%","Indicador IAG0001 · SINISA 2024","people");
  const rpaOptions = '<option value="all">Todas as regiões</option>' + [...new Set(D.neighborhoods.map(n=>n.rpa))].sort((a,b)=>a-b).map(r=>`<option value="${r}">RPA ${r}</option>`).join("");
  $("rpa-filter").innerHTML = rpaOptions;
  $("territory-rpa").innerHTML = rpaOptions;
  function filteredNeighborhoods(search = state.search, rpa = state.rpa) {
    return D.neighborhoods.filter(n => (rpa === "all" || n.rpa === Number(rpa)) && normalize(n.name).includes(normalize(search)));
  }
  const colors = ["#d6eae5","#b4ddcf","#86cbb5","#58b49c","#339a82","#1d7d68","#145b4e"];
  const coordinates = [];
  function collect(coords) {if(typeof coords[0] === "number") coordinates.push(coords); else coords.forEach(collect);}
  D.geography.features.forEach(f=>collect(f.geometry.coordinates));
  const cos = Math.cos(-8 * Math.PI/180);
  const allX = coordinates.map(c=>c[0]*cos), allY=coordinates.map(c=>-c[1]);
  const bounds = {minX:Math.min(...allX),maxX:Math.max(...allX),minY:Math.min(...allY),maxY:Math.max(...allY)};
  const scale = Math.min(580/(bounds.maxX-bounds.minX), 540/(bounds.maxY-bounds.minY));
  const mapWidth=(bounds.maxX-bounds.minX)*scale, mapHeight=(bounds.maxY-bounds.minY)*scale;
  const project = ([x,y]) => [(x*cos-bounds.minX)*scale+(760-mapWidth)/2-15,(-y-bounds.minY)*scale+(610-mapHeight)/2];
  function linePath(line, close=false) {return line.map((point,i)=>`${i ? "L":"M"}${project(point).map(x=>x.toFixed(2)).join(",")}`).join("")+(close?"Z":"");}
  function geometryPath(g) {
    if(g.type==="Polygon") return g.coordinates.map(c=>linePath(c,true)).join("");
    if(g.type==="MultiPolygon") return g.coordinates.map(p=>p.map(c=>linePath(c,true)).join("")).join("");
    if(g.type==="LineString") return linePath(g.coordinates);
    if(g.type==="MultiLineString") return g.coordinates.map(c=>linePath(c)).join("");
    if(g.type==="GeometryCollection") return g.geometries.map(geometryPath).join("");
    return "";
  }
  $("territory-map").innerHTML = `<defs><pattern id="map-grid" width="35" height="35" patternUnits="userSpaceOnUse"><path d="M35 0H0V35" fill="none" stroke="#e4eded" stroke-width=".6"/></pattern></defs><rect width="760" height="610" fill="url(#map-grid)"/><text x="665" y="350" transform="rotate(-90 665 350)" fill="#9db7b9" font-size="12" letter-spacing="3" stroke="none">OCEANO ATLÂNTICO</text><g id="map-transform"><g id="neighborhood-shapes">${D.geography.features.map(f=>`<path class="neighborhood-shape" data-id="${esc(f.properties.id)}" d="${geometryPath(f.geometry)}" fill-rule="evenodd" tabindex="0" role="button"><title></title></path>`).join("")}</g><g id="pipeline-shapes" style="display:none">${D.pipelines.features.map(f=>`<path class="pipeline-shape" d="${geometryPath(f.geometry)}"><title>${esc(f.properties.name)}</title></path>`).join("")}</g></g>`;
  function updateTransform() {$("map-transform").setAttribute("transform",`translate(${state.tx} ${state.ty}) scale(${state.k})`);}
  function zoom(factor) {
    const next = Math.max(.7, Math.min(5,state.k*factor)), ratio=next/state.k;
    state.tx=380-(380-state.tx)*ratio; state.ty=305-(305-state.ty)*ratio;state.k=next;updateTransform();
  }
  $("zoom-in").onclick=()=>zoom(1.25);$("zoom-out").onclick=()=>zoom(.8);
  $("zoom-reset").onclick=()=>{state.k=1;state.tx=state.ty=0;updateTransform();};
  $("show-pipelines").onchange=e=>{$("pipeline-shapes").style.display=e.target.checked?"":"none";};
  const map=$("territory-map");let dragging=null;
  map.addEventListener("pointerdown", e=>{dragging={x:e.clientX,y:e.clientY,tx:state.tx,ty:state.ty,moved:false,target:e.target};});
  map.addEventListener("pointermove", e=>{
    if(!dragging)return;
    const dx=e.clientX-dragging.x,dy=e.clientY-dragging.y;
    if(Math.abs(dx)+Math.abs(dy)>5)dragging.moved=true;
    if(dragging.moved){map.setPointerCapture(e.pointerId);const rect=map.getBoundingClientRect();const ratio=760/rect.width;state.tx=dragging.tx+dx*ratio;state.ty=dragging.ty+dy*ratio;updateTransform();}
  });
  map.addEventListener("pointerup",()=>{if(dragging&&!dragging.moved){const path=dragging.target.closest(".neighborhood-shape");if(path)selectNeighborhood(path.dataset.id);}dragging=null;});
  map.addEventListener("pointercancel",()=>{dragging=null;});
  map.addEventListener("keydown",e=>{if(["Enter"," "].includes(e.key)&&e.target.dataset.id){e.preventDefault();selectNeighborhood(e.target.dataset.id);}});
  function selectNeighborhood(id){state.selected=id;updateMap();}
  function rankRows(items, metric=state.metric, clickable=true) {
    const max = Math.max(1,...items.map(n=>n[metric]));
    return items.map((n,i)=>`<${clickable?"button":"div"} class="rank-row" ${clickable?`data-neighborhood="${esc(n.id)}"`:""}><div class="rank-info"><span class="rank-position">${i+1}</span><span class="rank-name">${esc(n.name)}</span><span class="rank-number">${num(n[metric],metric==="demand_m3_h"||metric==="shortage_m3_h"?1:0)}</span></div><div class="rank-track"><div class="rank-fill" style="width:${Math.max(0,n[metric]/max*100)}%"></div></div></${clickable?"button":"div"}>`).join("");
  }
  function updateMap() {
    const filtered=filteredNeighborhoods(), ids=new Set(filtered.map(n=>n.id)), metric=metrics[state.metric];
    if(state.selected&&!ids.has(state.selected))state.selected=null;
    const values=filtered.map(n=>n[state.metric]), max=Math.max(1,...values);
    document.querySelectorAll(".neighborhood-shape").forEach(path=>{
      const n=byId.get(path.dataset.id), visible=ids.has(n.id), value=n[state.metric];
      const color=colors[Math.min(colors.length-1,Math.floor(Math.sqrt(value/max)*(colors.length-1)))];
      path.setAttribute("fill",visible?color:"#e4ebeb");path.classList.toggle("selected",state.selected===n.id);
      path.querySelector("title").textContent=`${n.name} · ${metric.name}: ${num(value,metric.digits)} ${metric.unit}`;
      path.setAttribute("aria-label",`${n.name}, ${metric.name}: ${num(value,metric.digits)} ${metric.unit}`);
      path.setAttribute("aria-pressed",String(state.selected===n.id));
    });
    $("map-subtitle").textContent=metric.note;
    $("legend-title").textContent=metric.unit;
    $("legend-min").textContent=filtered.length?num(Math.min(...values)):"0";
    $("legend-max").textContent=filtered.length?num(Math.max(...values)):"0";
    const sorted=[...filtered].sort((a,b)=>b[state.metric]-a[state.metric]);
    const selected=byId.get(state.selected);
    if(!filtered.length){$("map-insight").innerHTML='<div class="empty">Nenhum bairro encontrado. Ajuste a busca ou a RPA.</div>';return;}
    let top;
    if(selected) {
      top=`<div class="mini-eyebrow">RPA ${selected.rpa} · BAIRRO SELECIONADO</div><h3 class="detail-title">${esc(selected.name)}</h3><button class="text-button" id="clear-selection">Limpar seleção</button><div class="detail-grid"><div><span>População · 2022</span><strong>${num(selected.population)}</strong></div><div><span>Área do bairro</span><strong>${num(selected.area_km2,2)} km²</strong></div><div><span>Demanda estimada</span><strong>${num(selected.demand_m3_h,1)} m³/h</strong></div><div><span>Setores únicos</span><strong>${num(selected.sector_count)}</strong></div></div><p class="insight-note">Demanda estimada pelo peso da população no volume municipal. Não é uma medição de consumo do bairro.</p>`;
    } else {
      const total=filtered.reduce((s,n)=>s+n[state.metric],0);
      const shown=state.metric==="density"?filtered.reduce((s,n)=>s+n.population,0)/filtered.reduce((s,n)=>s+n.area_km2,0):total;
      top=`<div class="mini-eyebrow">${state.rpa==="all"?"RECORTE SELECIONADO":`RPA ${state.rpa}`}</div><div class="insight-value">${num(shown,metric.digits)}</div><div class="insight-title">${metric.unit.toLowerCase()} ${state.metric==="demand_m3_h"?"de demanda estimada":"no recorte"}</div><p class="insight-note">${filtered.length} ${filtered.length===1?"bairro":"bairros"} ${state.metric==="population"?"com população observada no Censo 2022.":"no recorte. Clique no mapa para detalhar."}</p>`;
    }
    $("map-insight").innerHTML=top+`<hr class="insight-divider"><div class="ranking-title"><strong>${state.metric==="demand_m3_h"?"Maiores demandas":"Maiores valores"}</strong><span>${metric.unit}</span></div><div class="ranking-list">${rankRows(sorted.slice(0,selected?4:6))}</div>`;
    if($("clear-selection"))$("clear-selection").onclick=()=>{state.selected=null;updateMap();};
  }
  document.addEventListener("click",e=>{const target=e.target.closest("[data-neighborhood]");if(target){state.search="";state.rpa="all";$("neighborhood-search").value="";$("rpa-filter").value="all";selectNeighborhood(target.dataset.neighborhood);navigate("overview");}});
  $("neighborhood-search").addEventListener("input",e=>{state.search=e.target.value;updateMap();});
  $("rpa-filter").onchange=e=>{state.rpa=e.target.value;updateMap();};
  $("map-metric").onchange=e=>{state.metric=e.target.value;updateMap();};
  updateMap();

  const lossVolume=stats.production_m3_h-stats.demand_m3_h;
  const balanceItems=[{name:"Consumo nas economias (GTA1211)",value:stats.consumption_m3_h,color:"#227d69"},{name:"Autorizado não faturado (GTA1207)",value:stats.authorized_unbilled_m3_h,color:"#8bc6af"},{name:"Diferença entre produção e usos autorizados",value:lossVolume,color:"#dfbb79"}];
  $("water-balance").innerHTML=`<div class="balance-number">${num(stats.production_m3_h,1)} <small>m³/h de produção média</small></div><div class="balance-stack">${balanceItems.map(x=>`<span style="width:${x.value/stats.production_m3_h*100}%;background:${x.color}" title="${esc(x.name)}: ${num(x.value,1)} m³/h"></span>`).join("")}</div>${balanceItems.map(x=>`<div class="balance-row"><span class="swatch" style="background:${x.color}"></span><span>${esc(x.name)}</span><strong>${num(x.value,1)}</strong></div>`).join("")}<p class="balance-note">Conversão: volume em mil m³/ano × 1.000 ÷ ${num(stats.hours_in_year)} horas. O saldo do balanço é calculado pelos volumes e pode diferir do indicador publicado por arredondamento.</p>`;

  function makeTable(headers, rows) {
    return `<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.length?rows.map(cells=>`<tr>${cells.map(c=>typeof c==="object"?`<td class="${c.class||""}">${c.html??esc(c.value)}</td>`:`<td>${esc(c)}</td>`).join("")}</tr>`).join(""):`<tr><td colspan="${headers.length}" class="empty">Nenhum registro corresponde aos filtros.</td></tr>`}</tbody></table>`;
  }
  const numericCell=(value,digits=0)=>({class:"numeric",value:num(value,digits)});
  function territoryRows() {
    const list=filteredNeighborhoods($("territory-search").value,$("territory-rpa").value), sort=$("territory-sort").value;
    return list.sort((a,b)=>sort==="name"?a.name.localeCompare(b.name,"pt-BR"):b[sort]-a[sort]);
  }
  function renderTerritory(){const rows=territoryRows();$("territory-summary").textContent=`${rows.length} bairros · ${num(rows.reduce((s,n)=>s+n.population,0))} habitantes · ${num(rows.reduce((s,n)=>s+n.demand_m3_h,0),1)} m³/h de demanda estimada`;
    $("neighborhood-table").innerHTML=makeTable(["Bairro","RPA","População · 2022","Área (km²)","Densidade (hab./km²)","Setores únicos","Demanda estimada (m³/h)"],rows.map(n=>[{html:`<button class="table-link" data-neighborhood="${esc(n.id)}">${esc(n.name)}</button>`},`RPA ${n.rpa}`,numericCell(n.population),numericCell(n.area_km2,2),numericCell(n.density),numericCell(n.sector_count),numericCell(n.demand_m3_h,1)]));}
  ["territory-search","territory-rpa","territory-sort"].forEach(id=>$(id).addEventListener(id.endsWith("search")?"input":"change",renderTerritory));renderTerritory();

  function downloadCSV(rows,filename){
    if(!rows.length){toast("Nenhum registro para exportar.");return;}
    const keys=Object.keys(rows[0]);
    const quote=value=>'"'+String(value??"").replace(/"/g,'""')+'"';
    const lines=[keys.map(quote).join(";"),...rows.map(row=>keys.map(k=>quote(typeof row[k]==="number"?String(row[k]).replace(".",","):row[k])).join(";"))];
    const url=URL.createObjectURL(new Blob(["\uFEFF"+lines.join("\r\n")],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a");a.href=url;a.download=filename;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);toast(`${rows.length} registros exportados.`);
  }
  let toastTimer;
  function toast(message){$("toast").textContent=message;$("toast").classList.add("visible");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").classList.remove("visible"),3500);}
  $("export-neighborhoods").onclick=()=>downloadCSV(territoryRows(),"bairros_recife_selecao.csv");
  function paginate(element,total,page,onChange,pageSize=15){const pages=Math.max(1,Math.ceil(total/pageSize));element.innerHTML=`<span>${total?`${page*pageSize+1}–${Math.min((page+1)*pageSize,total)} de ${total}`:"0 registros"}</span><button ${page===0?"disabled":""} data-direction="prev">Anterior</button><button ${page>=pages-1?"disabled":""} data-direction="next">Próxima</button>`;element.querySelectorAll("button").forEach(b=>b.onclick=()=>onChange(page+(b.dataset.direction==="prev"?-1:1)));}
  const optimization=D.optimization;
  const academicModel=optimization?.scope==="ACADEMICO_COM_HIPOTESES";
  function selectedScenario(){return optimization.scenarios[state.scenario];}
  function edgeRows(){
    const scenario=selectedScenario(), names=new Map(scenario.nodes.map(n=>[n.id,n.name]));
    const query=normalize($("edge-search").value);
    return scenario.edges.filter(e=>(!$("only-saturated").checked||e.saturated)&&normalize([e.id,names.get(e.from_node),names.get(e.to_node)].join(" ")).includes(query));
  }
  function renderEdges(){
    const scenario=selectedScenario(), rows=edgeRows(), names=new Map(scenario.nodes.map(n=>[n.id,n.name]));
    state.edgePage=Math.min(state.edgePage,Math.max(0,Math.ceil(rows.length/15)-1));
    const costLabel=scenario.summary.cost_unit==="BRL/m3"?"Custo (R$/h)":"Custo (unid./h)";
    $("edge-table").innerHTML=makeTable(["Origem","Destino","Fluxo (m³/h)","Capacidade (m³/h)","Utilização",costLabel,"Condição"],rows.slice(state.edgePage*15,state.edgePage*15+15).map(e=>[names.get(e.from_node)||e.from_node,names.get(e.to_node)||e.to_node,numericCell(e.flow_m3_h,2),numericCell(e.effective_capacity_m3_h,2),`${num(e.utilization_pct,1)}%`,numericCell(e.transport_cost_per_h,2),{html:`<span class="pill ${e.saturated?"warning":"neutral"}">${!e.active?"Inativo":e.saturated?"Saturado":"Disponível"}</span>`}]));
    paginate($("edge-pagination"),rows.length,state.edgePage,p=>{state.edgePage=p;renderEdges();});
  }
  function renderOptimization(){
    const scenario=selectedScenario(), s=scenario.summary, infeasible=s.status==="infeasible";
    $("scenario-status").className=`pill ${infeasible?"warning":""}`;
    $("scenario-status").textContent=infeasible?"Atendimento integral inviável":"Demanda integral atendida";
    const costUnit=s.cost_unit==="BRL/m3"?"R$/h":"unid./h";
    $("scenario-kpis").innerHTML=kpi("Demanda do cenário",num(s.total_demand_m3_h,1),"m³/h","Condição de planejamento")+kpi("Volume atendido",num(s.total_served_m3_h,1),"m³/h",`${num(s.coverage_pct,2)}% da demanda`,"people")+kpi("Déficit mínimo",num(s.total_shortage_m3_h,1),"m³/h",infeasible?"Diagnóstico de atendimento parcial":"Todos os consumidores atendidos","network")+kpi("Custo operacional",infeasible?"Inviável":num(s.cost_per_h,2),infeasible?"":costUnit,infeasible?`Diagnóstico: ${num(s.diagnostic_cost_per_h,2)} ${costUnit}`:academicModel?"Custo da solução acadêmica":"Custo da rede informada","energy");
    $("scenario-chart").innerHTML=optimization.scenarios.map((entry,i)=>`<div class="scenario-bar-row ${i===state.scenario?"selected":""}"><div class="scenario-bar-label"><button data-scenario="${i}">${esc(entry.summary.scenario)}</button><strong>${num(entry.summary.coverage_pct,1)}%</strong></div><div class="scenario-track"><div class="scenario-fill" style="width:${Math.max(0,Math.min(100,entry.summary.coverage_pct))}%"></div></div></div>`).join("")+`<p class="balance-note">Cenários com diferentes volumes atendidos não têm custos diretamente comparáveis. Resultados inviáveis exibem somente o diagnóstico de menor déficit.</p>`;
    document.querySelectorAll("[data-scenario]").forEach(button=>button.onclick=()=>{state.scenario=Number(button.dataset.scenario);$("scenario-select").value=String(state.scenario);state.edgePage=0;renderOptimization();});
    const shortages=scenario.nodes.filter(n=>n.type==="demand"&&n.shortage_m3_h>1e-6).sort((a,b)=>b.shortage_m3_h-a.shortage_m3_h);
    $("shortage-caption").textContent=shortages.length?`${shortages.length} bairros com déficit · m³/h`:"Demanda não atendida no cenário selecionado";
    $("shortage-ranking").innerHTML=shortages.length?rankRows(shortages,"shortage_m3_h",false):'<div class="good-state"><strong>Todos os bairros são atendidos.</strong>A rede de planejamento consegue distribuir integralmente a demanda definida neste cenário.</div>';
    $("edge-table-caption").textContent=infeasible?"Fluxos de diagnóstico: não constituem atendimento integral viável.":`${optimization.edge_count} trechos · ${academicModel?"capacidades assumidas":"capacidades do cadastro informado"}`;
    renderEdges();
  }
  if(!optimization){$("optimization-empty").hidden=false;$("optimization-content").hidden=true;$("optimization-excel").hidden=true;}
  else {
    if(optimization.scope!=="ACADEMICO_COM_HIPOTESES"){$("model-scope").textContent="Rede informada pelo usuário";$("model-scope-description").textContent="Resultados calculados a partir do cadastro fornecido. Verifique a origem das capacidades, custos e demandas nos dados de entrada.";}
    $("scenario-select").innerHTML=optimization.scenarios.map((s,i)=>`<option value="${i}">${esc(s.summary.scenario)}</option>`).join("");
    $("scenario-select").onchange=e=>{state.scenario=Number(e.target.value);state.edgePage=0;renderOptimization();};
    $("edge-search").oninput=()=>{state.edgePage=0;renderEdges();};$("only-saturated").onchange=()=>{state.edgePage=0;renderEdges();};
    $("export-edges").onclick=()=>downloadCSV(edgeRows(),`fluxos_cenario_${state.scenario}.csv`);
    const parameterNames={hub_capacity_factor:"Fator de capacidade por RPA",local_capacity_factor:"Fator de capacidade local",alternative_capacity_factor:"Fator de rota alternativa",distribution_brl_m3_km:"Custo de distribuição (R$/m³/km)",improved_loss_fraction:"Perda no cenário de melhoria",demand_growth:"Multiplicador de demanda",energy_increase:"Multiplicador de energia"};
    $("model-assumptions").innerHTML=`<div class="parameter-grid">${Object.entries(optimization.parameters).map(([k,v])=>`<div><span>${esc(parameterNames[k]||k)}</span><strong>${num(v,3)}</strong></div>`).join("")}</div><ul>${optimization.assumptions.map(a=>`<li>${esc(a)}</li>`).join("")}</ul><p class="balance-note">Os cenários deste painel foram calculados previamente. A seleção altera a visualização, não os parâmetros do modelo.</p>`;
    renderOptimization();
  }
  function options(id, field) {$(id).innerHTML='<option value="all">Todos</option>'+[...new Set(D.tariffs.map(t=>t[field]).filter(v=>v!=null))].sort((a,b)=>a.localeCompare(b,"pt-BR")).map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join("");}
  options("tariff-group","DscSubGrupo");options("tariff-mode","DscModalidadeTarifaria");options("tariff-unit","DscUnidadeTerciaria");
  $("tariff-unit").value="MWh";$("tariff-date").value=D.generated_at.slice(0,10);
  function tariffRows(){const date=$("tariff-date").value;return D.tariffs.filter(t=>[["tariff-group","DscSubGrupo"],["tariff-mode","DscModalidadeTarifaria"],["tariff-unit","DscUnidadeTerciaria"]].every(([id,key])=>$(id).value==="all"||$(id).value===t[key])&&(!$("tariff-current").checked||(date&&t.DatInicioVigencia<=date&&t.DatFimVigencia>=date))).sort((a,b)=>b.DatInicioVigencia.localeCompare(a.DatInicioVigencia));}
  function renderTariffs(){const rows=tariffRows();state.tariffPage=Math.min(state.tariffPage,Math.max(0,Math.ceil(rows.length/15)-1));$("tariff-summary").textContent=`${num(rows.length)} registros de ${num(D.tariffs.length)} na planilha · TUSD e TE mantêm a unidade original · bases tarifárias distintas são exibidas separadamente`;
    $("tariff-table").innerHTML=makeTable(["Subgrupo","Modalidade","Posto","Classe / detalhe","Base","Unidade","TUSD","TE","Energia (R$/kWh)","Início","Fim","Linha XLSX"],rows.slice(state.tariffPage*15,state.tariffPage*15+15).map(t=>[t.DscSubGrupo,t.DscModalidadeTarifaria,t.NomPostoTarifario,`${t.DscClasse||"—"} / ${t.DscDetalhe||"—"}`,t.DscBaseTarifaria,t.DscUnidadeTerciaria,numericCell(t.VlrTUSD,2),numericCell(t.VlrTE,2),numericCell(t.energy_brl_kwh,4),t.DatInicioVigencia,t.DatFimVigencia,t.source_row]));paginate($("tariff-pagination"),rows.length,state.tariffPage,p=>{state.tariffPage=p;renderTariffs();});}
  ["tariff-group","tariff-mode","tariff-unit","tariff-date","tariff-current"].forEach(id=>$(id).onchange=()=>{state.tariffPage=0;renderTariffs();});
  $("export-tariffs").onclick=()=>downloadCSV(tariffRows(),"tarifas_aneel_selecao.csv");renderTariffs();

  const sourceMeta={ibge_setores_recife_2022:["IBGE · 2022","Setores censitários",`${num(stats.sector_count)} códigos únicos de setores do Recife. Recorte territorial da coleta.`],recife_bairros:["PREFEITURA DO RECIFE","Malha dos bairros",`${stats.neighborhood_count} bairros e ${stats.rpa_count} regiões político-administrativas. Geometria e identificação oficiais.`],apac_adutoras_perh_2022:["APAC · PERH-PE","Adutoras regionais",`${stats.pipeline_count_state} registros estaduais; ${stats.pipeline_count_region} intersectam o entorno de 15 km de Recife. Não representam o cadastro operacional.`],sinisa_2025_agua_raw:["SINISA · REFERÊNCIA 2024","Indicadores de saneamento","Recorte municipal de Recife, código 2611606. Cabeçalhos normalizados pelos códigos oficiais."],aneel_tarifas_pernambuco:["ANEEL · NEOENERGIA PE","Tarifas de energia",`${num(D.tariffs.length)} registros históricos, com unidade, enquadramento e vigência preservados.`],ibge_populacao_bairros_2022:["IBGE · CENSO 2022","População por bairro","Agregado básico oficial V0001 (total de pessoas), revisão de maio de 2026."]};
  $("source-cards").innerHTML=D.sources.map(s=>{const meta=sourceMeta[s.file.replace(/\.xlsx$/,"")];return `<article class="source-card"><span class="source-icon">${esc(meta[0])}</span><h3>${esc(meta[1])}</h3><p>${esc(meta[2])}</p><a class="button secondary" href="sources/${encodeURIComponent(s.file)}" download>${icon("download")}Planilha original · ${num(s.size_bytes/1e6,1)} MB</a><details><summary>Arquivo e verificação SHA-256</summary><code>${esc(s.file)}<br>${esc(s.sha256)}</code></details></article>`;}).join("");
  function renderIndicators(){const query=normalize($("indicator-search").value);const rows=D.indicators.filter(i=>normalize(`${i.code} ${i.name}`).includes(query));$("indicator-table").innerHTML=makeTable(["Código","Descrição","Valor","Unidade","Célula na planilha","Aba"],rows.map(i=>[i.code,{class:"long-cell",value:i.name},i.value==null?{class:"long-cell",value:i.raw}:numericCell(i.value,2),i.unit,i.cell,i.sheet]));}
  $("indicator-search").oninput=renderIndicators;renderIndicators();
  $("data-assumptions").innerHTML=D.assumptions.map(a=>`<li>${esc(a)}</li>`).join("");
  $("geometry-notes").innerHTML=D.geometry_recovery.filter(r=>r.recovered_geometries).map(r=>`<div class="recovery-note"><strong>${esc(r.file)}</strong>: ${r.recovered_geometries} geometrias inválidas ou truncadas no Excel recuperadas no GeoPackage original, com associação pelo identificador.</div>`).join("");
  initCalculations({data:D, format:num, escape:esc, table:makeTable});
})();
