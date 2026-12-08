"use strict";
const $ = id => document.getElementById(id);
const modeNames = {pipeline: "Linear pipeline", feedback: "Stepped feedback", autonomous: "Autonomous feedback"};
let examples = [], current, selected = 0, view = "registers", local = false, custom;

function elem(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function regionName(i) {
  return current.mode === "pipeline" ? "Region " + (i + 1) : ["Prepare", "Commit"][i];
}
function library() {
  const designs = custom ? [...examples, custom] : examples;
  const restoreFocus = $("library").contains(document.activeElement);
  $("library").replaceChildren(...designs.map(design => {
    const button = elem("button", undefined, "design");
    button.type = "button";
    button.setAttribute("aria-current", String(design === current));
    const label = elem("span");
    label.append(elem("strong", design.title), elem("small", design.top));
    button.append(elem("i", undefined, "chip"), label);
    button.onclick = () => openDesign(design);
    return button;
  }));
  if (restoreFocus) $("library").querySelector("[aria-current=true]").focus({preventScroll:true});
}
function drawMap() {
  const feedback = current.mode !== "pipeline";
  const chain = elem("div", undefined, feedback ? "chain feedback" : "chain");
  current.stages.forEach((registers, i) => {
    if (i) {
      const link = elem("div", undefined, "link");
      const length = current.delays[i - 1];
      link.append(elem("small", length + (length === 1 ? " buffer" : " buffers")));
      chain.append(link);
    }
    const stage = elem("button", undefined, "stage");
    stage.type = "button";
    stage.setAttribute("aria-pressed", String(i === selected));
    const names = registers.map(r => r.name);
    const signals = names.length <= 2 ? names.join(", ") : names[0] + " +" + (names.length - 1);
    stage.append(elem("i", undefined, "pin left"), elem("strong", regionName(i)),
                 elem("small", signals, "signals"),
                 elem("i", undefined, "pin right"));
    stage.title = names.join(", ");
    stage.onclick = () => {
      selected = i;
      for (const node of chain.querySelectorAll(".stage")) node.setAttribute("aria-pressed", String(node === stage));
      showView("registers");
    };
    chain.append(stage);
  });
  $("diagram").replaceChildren(chain);
  if (feedback) {
    const back = elem("div", undefined, "return-path");
    const length = current.delays.at(-1);
    back.append(elem("span", "Return · " + length + (length === 1 ? " buffer" : " buffers")));
    $("diagram").append(back);
  }
  $("return-key").hidden = !feedback;
  $("map-summary").textContent = current.stages.length + (current.stages.length === 1 ? " region" : " regions") +
    " / " + current.delays.length + (current.delays.length === 1 ? " delay line" : " delay lines");
}
function table(headers, rows) {
  const node = elem("table");
  const head = node.createTHead().insertRow();
  headers.forEach(key => {
    const cell = elem("th", key);
    cell.scope = "col";
    head.append(cell);
  });
  const body = node.createTBody();
  rows.forEach(row => {
    const tr = body.insertRow();
    row.forEach(value => tr.append(elem("td", value)));
  });
  return node;
}
function download(name, content) {
  const url = URL.createObjectURL(new Blob([content], {type:"text/plain;charset=utf-8"}));
  const a = elem("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function showView(next) {
  view = next;
  const panel = $("panel");
  panel.replaceChildren();
  for (const tab of document.querySelectorAll("[role=tab]")) {
    const active = tab.dataset.view === view;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    if (active) panel.setAttribute("aria-labelledby", tab.id);
  }
  const head = elem("div", undefined, "panel-head");
  panel.append(head);
  if (view === "registers") {
    const stage = current.stages[selected];
    head.append(elem("h3", regionName(selected) + " registers"),
                elem("small", stage.reduce((sum, r) => sum + r.bits, 0) + " bits of storage"));
    panel.append(table(["Register", "Width", "Receives data from"], stage.map(r =>
      [r.name, r.bits + (r.bits === 1 ? " bit" : " bits"), r.inputs.join(", ") || "Constant"])));
    const hint = current.mode !== "pipeline" && selected === 0
      ? "Prepare lists the next-state dependencies from the original RTL. Select Commit to see where each prepared value is stored."
      : "Select a region in the map to inspect its registers. Input ports are prefixed with in:.";
    panel.append(elem("p", hint, "note"));
  } else if (view === "trace") {
    const trace = current.trace;
    head.append(elem("h3", "Output transaction comparison"), elem("small", "Icarus Verilog · RTL"));
    panel.append(elem("p", trace.count.toLocaleString("en-US") + " output values matched in order. First " +
      trace.sync.length + " values shown in hexadecimal, using timing seed 7.", "note"));
    panel.append(table(["Output index", "Synchronous RTL", "Generated RTL"],
      trace.sync.map((value, index) => [index, value, trace.generated[index]])));
  } else {
    const name = current.top + (view === "source" ? ".v" : "_async.v");
    head.append(elem("h3", name));
    const button = elem("button", "Download .v", "action");
    button.type = "button";
    button.onclick = () => download(name, current[view]);
    head.appendChild(button);
    panel.append(elem("pre", current[view], "code"));
  }
}
function openDesign(design) {
  current = design;
  selected = 0;
  if (examples.includes(design)) history.replaceState(null, "", "#" + design.top);
  else history.replaceState(null, "", location.pathname + location.search);
  $("title").textContent = design.title;
  $("mode").textContent = modeNames[design.mode];
  $("description").textContent = design.description;
  document.title = design.title + " · async-eda";
  $("trace-tab").hidden = !design.trace;
  library();
  drawMap();
  showView(!design.trace && view === "trace" ? "registers" : view);
}
for (const tab of document.querySelectorAll("[role=tab]")) {
  tab.onclick = () => showView(tab.dataset.view);
  tab.onkeydown = event => {
    const tabs = [...document.querySelectorAll("[role=tab]:not([hidden])")];
    const i = tabs.indexOf(tab);
    const positions = {ArrowLeft:(i + tabs.length - 1) % tabs.length, ArrowRight:(i + 1) % tabs.length, Home:0, End:tabs.length - 1};
    if (!(event.key in positions)) return;
    event.preventDefault();
    const target = tabs[positions[event.key]];
    target.focus();
    showView(target.dataset.view);
  };
}
$("close").onclick = () => $("converter").close();
$("convert").disabled = true;
$("convert").onclick = () => {
  $("hosted-help").hidden = local;
  $("conversion").hidden = !local;
  $("converter").showModal();
};
$("file").onchange = () => {
  const file = $("file").files[0];
  if (file) $("top").value = file.name.replace(/\.(v|sv)$/i, "");
};
$("convert-mode").onchange = () => {
  const auto = $("convert-mode").value === "autonomous";
  $("enable-field").hidden = !auto;
  $("enable").required = auto;
  $("delays").placeholder = $("convert-mode").value === "pipeline" ? "One per link, e.g. 12 4" : "Forward and return, e.g. 1 10";
};
$("conversion").onsubmit = async event => {
  event.preventDefault();
  const run = $("run"), error = $("form-error");
  error.hidden = true;
  run.disabled = true;
  run.textContent = "Generating…";
  try {
    const file = $("file").files[0];
    if (file.size > 256 * 1024) throw new Error("Choose a self-contained RTL file under 256 KiB.");
    const raw = $("delays").value.trim();
    const lengths = raw ? raw.split(/[\s,]+/) : null;
    if (lengths && lengths.some(s => !/^\d+$/.test(s))) throw new Error("Enter whole buffer counts separated by spaces or commas.");
    const response = await fetch("api/convert", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({top:$("top").value.trim(), mode:$("convert-mode").value, enable:$("enable").value.trim(),
                           delays:lengths && lengths.map(Number), source:await file.text()})});
    if (!response.headers.get("Content-Type")?.includes("application/json"))
      throw new Error("Local conversion failed (HTTP " + response.status + "). Check the local server and file size.");
    const report = await response.json();
    if (!response.ok) throw new Error(report.error);
    custom = report;
    view = "registers";
    openDesign(report);
    $("converter").close();
    $("main").scrollIntoView({block:"start"});
  } catch (exc) {
    error.textContent = exc.message;
    error.hidden = false;
  } finally {
    run.disabled = false;
    run.textContent = "Generate Verilog";
  }
};
async function initialize() {
  try {
    const response = await fetch("gallery.json");
    if (!response.ok) throw new Error();
    const data = await response.json();
    examples = data.examples;
    local = data.local;
    const fromHash = () => examples.find(d => "#" + d.top === location.hash) || examples[0];
    openDesign(fromHash());
    window.addEventListener("hashchange", () => openDesign(fromHash()));
    $("loading").hidden = true;
    $("inspector").hidden = false;
    $("convert").disabled = false;
  } catch {
    $("loading").textContent = "Could not load the design library. Refresh the page or open the workbench through its HTTP address.";
  } finally {
    $("main").setAttribute("aria-busy","false");
  }
}
initialize();
