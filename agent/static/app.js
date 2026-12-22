"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const main = $("#workspace"),
  drawer = $("#drawer");
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const icon = (n) =>
  `<svg aria-hidden="true"><use href="/icons.svg#${n}"></use></svg>`;
const btn = (doIt, name, ic = "", cls = "btn", disabled = false) =>
  `<button class="${cls}" data-do="${esc(doIt)}" ${disabled ? "disabled" : ""}>${ic ? icon(ic) : ""}${esc(name)}</button>`;
const options = (pairs, chosen) =>
  pairs
    .map(
      ([k, v]) =>
        `<option value="${esc(k)}" ${k === chosen ? "selected" : ""}>${esc(v)}</option>`,
    )
    .join("");
const names = {
  assistant: "Assistant",
  catalog: "Product catalog",
  compare: "Compare",
  filter: "Find a match",
};
const examples = [
  ["scan-search", "What’s the peak AI performance of the Jetson Orin NX 16GB?"],
  ["columns-2", "Compare Jetson AGX Orin 64GB and AGX Orin Industrial"],
  ["list-filter", "Which systems have 8 GB or more, two PoE ports and CAN?"],
  ["train-front", "Find a fanless system for a four-camera rail installation"],
  ["video", "Can the Vecow EAC-2100 handle four 1080p streams at 30 FPS?"],
];
let meta,
  view = "assistant",
  current = null,
  seq = 0,
  selected = new Set(),
  criteria = [],
  timer,
  searchTimer,
  compareMode = false,
  historyKey;
let recent = [],
  lastSearch = "",
  category = "",
  previous = [],
  lastQuestion = "",
  lastMode = "";
const empty = () => "<p>No questions yet</p>";
function toast(s) {
  $("#toast").textContent = s;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").textContent = ""), 3500);
}
async function request(url, body) {
  const res = await fetch(
    url,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const data = await res.json();
  if (!res.ok || data.error) throw Error(data.error || "Request failed");
  return data;
}
function show(v) {
  seq++;
  view = v;
  document.body.classList.remove("opened");
  $("#crumb").textContent = names[v];
  $$("nav button").forEach((el) =>
    el.classList.toggle("active", el.dataset.do === v),
  );
  window.scrollTo(0, 0);
}
function recents() {
  $("#recent").innerHTML =
    recent
      .map(
        (r, i) =>
          `<button data-do="recent:${i}" title="${esc(r.question)}">${esc(r.question)}</button>`,
      )
      .join("") || empty();
  $(".section button").hidden = !recent.length;
  try {
    sessionStorage.setItem(historyKey, JSON.stringify(recent));
  } catch {}
}
function compose(follow = false) {
  return `<form id="compose" class="composer">
 <textarea id="q" aria-label="Ask a question" maxlength="2000" rows="${follow ? 1 : 2}" placeholder="${follow ? "Ask a follow-up question…" : meta.llm.available ? "Ask about specs, compare products, or describe your requirements…" : "Search by product, family or specification…"}"></textarea>
 <div class="foot"><button data-do="catalog" type="button">${icon("database")}${meta.products} products · ${meta.evidence} specs &amp; sources</button>
 <button class="send" type="submit" aria-label="Send question">${icon("arrow-up")}</button></div></form>`;
}
function suggestions() {
  return `<section class="suggestions"><h2>Try a question</h2>${meta.examples.map((q, i) => `<button class="suggestion" title="${esc(q.question)}" data-do="example:${i}"><span class="symbol">${icon(examples[Number(q.id.slice(1)) - 1][0])}</span>${esc(examples[Number(q.id.slice(1)) - 1][1])}${icon("arrow-up-right")}</button>`).join("")}</section>`;
}
function home() {
  show("assistant");
  current = null;
  previous = [];
  criteria = [];
  choices = [];
  const launchers =
    choice("Help me choose", explore(), "sparkles") +
    choice("Robotics", explore({ goal: "robotics" }), "cpu") +
    choice("Computer vision", explore({ goal: "vision" }), "video") +
    choice("Low power", explore({ goal: "power" }), "zap");
  main.innerHTML = `<div class="home"><div class="intro"><img class="board" src="/board.svg" alt=""><h1>Ask the product catalog</h1><p>Explore NVIDIA Jetson modules and partner systems with datasheet evidence.</p></div>${compose()}<div class="row launchers">${launchers}</div>${suggestions()}</div>`;
}
function guide() {
  panel(
    "Using Trace",
    `<h3>Ask in plain English</h3><p>${meta.llm.available ? "A " + esc(meta.llm.provider) + " provider is configured. When you send a question, it receives your text, recent query context and catalog index." : "Local search supports names, common filters and catalog terms. Use Help me choose for a guided selection."} History is stored in this tab. New question resets context.</p><h3>Choose without typing</h3><p>Start with Help me choose. Pick a form factor or filter, then select products to compare.</p><h3>Run a saved example</h3><p>The five suggestions replay model-selected queries against this workbook locally. Use “Ask live” to run the original question again with a model.</p><h3>Check a source</h3><p>Click a specification or decision cell to see the file, page and original evidence. Direct PDF access requires matching local files.</p><h3>Review a decision</h3><p>Verified means every selected requirement passes in one operating mode. Conditional or missing evidence needs confirmation. One failed requirement excludes the product.</p><h3>Scope</h3><p>Use a current quote for price and availability. Confirm application throughput on real hardware. Blank fields have no structured catalog value.</p><p>Workbook snapshot ${meta.snapshot.slice(0, 12)}</p>`,
  );
}
function panel(title, body) {
  drawer.innerHTML = `<div class="title"><h2>${esc(title)}</h2><button data-do="close" aria-label="Close panel">${icon("x")}</button></div>${body}`;
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
}
async function sources(ids, context = "") {
  panel("Evidence", context + "<p>Opening evidence…</p>");
  const ticket = ++sourceTicket;
  try {
    const data = ids
      ? await request("/api/evidence?ids=" + encodeURIComponent(ids))
      : { evidence: [] };
    if (!drawer.open || ticket !== sourceTicket) return;
    panel(
      "Evidence",
      context +
        (data.evidence
          .map((e) =>
            e.error
              ? "<p>Source unavailable</p>"
              : `
 <hr><h3>${esc(meta.items.find((p) => p.product_id === e.product_id)?.name)}</h3><p>${esc(e.attribute)} · ${esc(e.mode)}</p>
 <div class="summary">${esc(e.value)}</div><blockquote>${esc(e.excerpt)}</blockquote>
 <p>${esc(e.file)} · p. ${esc(e.page)}</p>
 ${e.available ? `<a class="btn" href="/source?id=${encodeURIComponent(e.evidence_id)}#page=${Number(e.page)}" target="_blank" rel="noopener">${icon("external-link")} Open PDF page ${esc(e.page)}</a>` : ""}
 <p>${esc(e.qualifiers.join(" · "))}</p><p>${esc(e.method.replaceAll("_", " "))} · ${esc(e.review_status.replaceAll("_", " "))}<br>${esc(e.evidence_id)}</p>
 ${e.support?.length ? btn("source:" + e.support.join(","), "Supporting evidence", "layers-3") : ""}`,
          )
          .join("") || "<p>No supporting evidence for this requirement.</p>"),
    );
  } catch (err) {
    panel("Evidence", `<p>${esc(err.message)}</p>`);
  }
}
let sourceTicket = 0;
function catalog(compare = false, query = "") {
  show(compare ? "compare" : "catalog");
  compareMode = compare;
  lastSearch = query;
  category = "";
  main.innerHTML = `<div class="page"><div class="title"><h1>${compare ? "Compare products" : "Product catalog"}</h1><div id="selection" class="row"></div></div><p>${compare ? "Choose two to four products to view their specifications side by side." : "Select a product to see its specifications and sources, or choose up to four to compare."}</p>
 <div class="filters"><input type="search" id="search" aria-label="Search catalog" placeholder="Search by name, family or part number" value="${esc(query)}">
 <select aria-label="Product category" id="category">${options([["", "All categories"], ...[...new Set(meta.items.map((p) => p.category))].map((x) => [x, x])])}</select></div>
 <div id="products"></div></div>`;
  $("#search").oninput = (e) => {
    lastSearch = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(list, 100);
  };
  $("#category").onchange = (e) => {
    category = e.target.value;
    list();
  };
  list();
  selection();
}
function selection() {
  $("#selection").innerHTML =
    (selected.size ? btn("deselect", "Clear", "", "link") : "") +
    btn(
      "runcompare",
      "Compare (" + selected.size + ")",
      "columns-2",
      "primary",
      selected.size < 2,
    );
}
async function list() {
  const q = lastSearch.trim(),
    v = seq;
  let items = meta.items;
  if (q) {
    let res = await request("/api/search?q=" + encodeURIComponent(q));
    if (q !== lastSearch.trim() || seq !== v) return;
    items = res.matches
      .filter((p) => p.exact_name_match || p.token_overlap >= 0.5)
      .map((m) => items.find((p) => p.product_id === m.product_id));
    if (!items.length)
      items = meta.items.filter((p) =>
        p.name.toLowerCase().includes(q.toLowerCase()),
      );
  }
  if (!$("#products")) return;
  items = items.filter((p) => !category || category === p.category);
  $("#products").innerHTML = items.length
    ? `<p>${items.length} products</p><div class="table-wrap"><table class="products"><thead><tr><th>Compare</th><th>Product</th><th>Category</th><th>Module family</th><th>Lifecycle</th></tr></thead><tbody>${items.map((p) => `<tr><td><input aria-label="Compare ${esc(p.name)}" type="checkbox" data-id="${esc(p.product_id)}" ${selected.has(p.product_id) ? "checked" : ""}></td><td>${btn("product:" + p.product_id, p.name, "", "link")}<small>${esc(p.manufacturer || p.platform)}</small></td><td>${esc(p.category)}</td><td>${esc(p.family || "—")}</td><td>${esc(p.lifecycle || "—")}</td></tr>`).join("")}</tbody></table></div>`
    : "<p>No matching products. Try the family name or remove a filter.</p>";
}
function sourceBtn(e) {
  const flag = e.qualifiers.some((q) =>
    /optional|condition:|configuration-dependent/i.test(q),
  )
    ? " · conditional"
    : e.method === "summary_regex"
      ? " · summary"
      : "";
  return `<button class="source" data-do="source:${esc(e.evidence_id)}" title="View evidence">${e.mode !== "Default" ? `<b>${esc(e.mode)}</b>` : ""}${esc(e.value)}${esc(flag)}${icon("file-text")}</button>`;
}
function specTable(d) {
  if (!d.rows.length) return "";
  const header = d.products.map((p) => `<th>${esc(p.name)}</th>`).join("");
  return `<div class="table-wrap"><table class="specs"><thead><tr><th>Specification</th>${header}</tr></thead><tbody>${d.rows.map((r) => `<tr><td>${esc(r.label)}</td>${r.cells.map((cell) => `<td>${cell.map(sourceBtn).join("") || "—"}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="note">Select a value for its source. A dash means no structured value is available.</p>`;
}
function chip(status, label) {
  return `<span class="chip ${status}">${icon({ PASS: "circle-check", FAIL: "circle-x", UNKNOWN: "circle-help" }[status])}${esc(label || status)}</span>`;
}
function criteriaUI() {
  return `<form id="criteria"><div class="criteria">${criteria
    .map((r, i) => {
      const edit = (k) =>
        `<input type="number" aria-label="${esc(r.label)} ${k}" step="any" required ${r.on ? "" : "disabled"} data-key="${k}" value="${esc(r[k])}">`;
      const title =
        r.kind === "category"
          ? "Category"
          : r.kind === "ambient_range"
            ? "Ambient °C"
            : r.kind === "dc_input"
              ? "DC input (V)"
              : r.kind === "power_max_w"
                ? "Power (W) " + (r.strict ? "<" : "≤")
                : typeof r.value === "number"
                  ? r.label.replace(String(r.value), "").trim()
                  : r.label;
      return `<div class="criterion" data-index="${i}"><input type="checkbox" aria-label="Use ${esc(r.label)}" ${r.on ? "checked" : ""}>${esc(title)}
 ${
   r.kind === "category"
     ? `<select aria-label="Category" data-category>${options(
         ["Integrated System", "Module", "Developer Kit", "Board Kit"].map(
           (k) => [k, k],
         ),
         Array.isArray(r.value) ? r.value[0] : r.value,
       )}</select>`
     : r.kind === "ambient_range"
       ? [
           ...("min_c" in r ? [edit("min_c")] : []),
           ...("max_c" in r ? [edit("max_c")] : []),
         ].join(" to ")
       : typeof r.value === "number"
         ? edit("value")
         : ""
 }</div>`;
    })
    .join(
      "",
    )}</div><div class="row"><button type="submit" class="primary">${icon("refresh-cw")}Re-evaluate</button>${btn("add", "Add requirement", "plus")}</div><p class="error" id="validation" role="alert"></p></form>`;
}
function matrix(dr, all = false) {
  const s = dr.summary;
  const candidates = dr.records.filter((p) => p.overall !== "Excluded");
  const excluded = dr.records.filter((p) => p.overall === "Excluded");
  const shown = all ? dr.records : [...candidates, ...excluded.slice(0, 3)];
  return `<div class="counts">${chip("PASS", s.verified + " verified")}${chip("UNKNOWN", s.confirm + " to confirm")}${chip("FAIL", s.excluded + " excluded")}${excluded.length > 3 ? btn(all ? "less" : "more", all ? "Show fewer" : "Show all " + s.evaluated + " products", "", "link") : ""}</div>
 <div class="table-wrap"><table class="matrix"><thead><tr><th>Requirement</th>${shown.map((p) => `<th>${esc(p.name)}${p.evaluated_mode === "Default" ? "" : " · " + esc(p.evaluated_mode)}</th>`).join("")}</tr></thead><tbody>
 <tr><td>Overall</td>${shown.map((p) => `<td>${p.fail_count ? chip("FAIL", "Excluded") : p.unknown_count ? chip("UNKNOWN", "Confirm") : chip("PASS", "Verified")}</td>`).join("")}</tr>
 ${dr.requirements
   .map(
     (r, i) =>
       `<tr><td>${esc(r)}</td>${shown
         .map((p) => {
           const x = p.results[i];
           return `<td><button class="cell" data-do="cell:${dr.records.indexOf(p)},${i}">${chip(x.result)}${esc(x.value ?? "Unconfirmed")}</button></td>`;
         })
         .join("")}</tr>`,
   )
   .join("")}
 </tbody></table></div><p class="note">Select any cell to inspect the decision and source.</p>
 ${candidates.map((p, i) => `<details ${i === 0 ? "open" : ""}><summary>${esc(p.name)} · Before ordering</summary><ul>${p.confirm_before_ordering.map((v) => `<li>${esc(v)}</li>`).join("") || "<li>Confirm the final configuration with the vendor.</li>"}</ul>${btn("source:" + p.context_refs.map((x) => x.evidence_id).join(","), "Check sources", "file-text", "link")}</details>`).join("")}`;
}
// Buttons hold local query plans, never model-generated HTML or free-form commands.
let choices = [];
const categoryNames = {
  Module: "Compute modules",
  "Developer Kit": "Developer kits",
  "Integrated System": "Integrated systems",
  "Board Kit": "Board kits",
};
const categoryHints = {
  Module: "Build your own board",
  "Developer Kit": "Start a prototype",
  "Integrated System": "Evaluate a complete unit",
  "Board Kit": "Explore a carrier platform",
};
function choice(label, plan, ic = "arrow-right", style = "btn") {
  const index = choices.push({ label, plan }) - 1;
  return btn("choice:" + index, label, ic, style);
}
function explore(plan = {}) {
  return { action: "explore", goal: "overview", ...plan };
}
function hardwareOptions(d) {
  const ids = new Set(d.products.map((p) => p.id)),
    cats = Object.keys(categoryNames)
      .map((cat) => {
        const count = meta.items.filter(
          (p) => ids.has(p.product_id) && p.category === cat,
        ).length;
        if (!count) return "";
        const label = categoryNames[cat];
        const i =
          choices.push({ label, plan: { ...d.plan, category: cat } }) - 1;
        return `<button data-do="choice:${i}" class="hardware-choice"><strong>${label} <small>${count}</small></strong><span>${categoryHints[cat]}</span></button>`;
      })
      .filter(Boolean);
  return cats.length > 1
    ? `<h2>What are you building with?</h2><div class="hardware-options" style="--count:${cats.length}">${cats.join("")}</div>`
    : "";
}
function browse(d) {
  const plan = d.plan;
  const headings = {
    robotics: "Robotics",
    vision: "Camera & vision projects",
    power: "Power budgets",
    prototype: "Prototyping",
    performance: "Compute performance",
    compare: "Compare products",
    industrial: "Industrial applications",
    rail: "Rail installations",
  };
  const category = plan.category,
    ids = d.products.map((p) => p.id);
  const tableHead = `<div class="title browse-head"><h2>${esc(categoryNames[category] || "Matching products")}</h2><div id="selection" class="row"></div></div>`;
  const refine = (label, r) =>
    choice(
      label,
      { action: "evaluate", products: ids, requirements: [r] },
      "plus",
    );
  const chips = [];
  if (category || plan.family)
    chips.push(choice("All products", explore(), "rotate-ccw"));
  if (ids.length) {
    if (
      plan.goal === "vision" ||
      plan.goal === "rail" ||
      category === "Integrated System"
    ) {
      chips.push(
        refine("4 GMSL inputs", {
          kind: "min",
          attribute: "gmsl_camera_inputs",
          value: 4,
        }),
        refine("2 PoE ports", {
          kind: "min",
          attribute: "poe_ports",
          value: 2,
        }),
        refine("Fanless", { kind: "fanless" }),
      );
    }
    if (plan.goal === "robotics")
      chips.push(refine("CAN bus", { kind: "present", attribute: "can_bus" }));
    chips.push(
      refine("At least 16 GB", {
        kind: "min",
        attribute: "memory_gb",
        value: 16,
      }),
      refine("Up to 25 W", { kind: "power_max_w", value: 25 }),
    );
    if (!category && !plan.family)
      chips.push(
        choice(
          "Orin family",
          explore({ goal: plan.goal, family: "Orin" }),
          "cpu",
        ),
      );
  }
  const cell = (i, k) =>
    d.rows
      .find((r) => r.field === k)
      ?.cells[i].map(sourceBtn)
      .join("") || "";
  const rows = d.products
    .map((p, i) => {
      const info = meta.items.find((v) => v.product_id === p.id);
      return `<tr><td><input aria-label="Compare ${esc(p.name)}" type="checkbox" data-id="${esc(p.id)}" ${selected.has(p.id) ? "checked" : ""}></td><td>${btn("product:" + p.id, p.name, "", "link")}<small>${esc(info.category)}${info.lifecycle === "EOL" ? " · End of life" : ""}</small></td><td>${cell(i, "memory_gb") || "—"}</td><td>${cell(i, "module_power_max_w") || cell(i, "system_max_power_w") || "—"}</td></tr>`;
    })
    .join("");
  return `${headings[plan.goal] && headings[plan.goal] !== lastQuestion ? `<div class="topic">${headings[plan.goal]}</div>` : ""}<h1 class="summary">${esc(d.answer)}</h1>
 ${d.notes.map((n) => `<p>${esc(n)}</p>`).join("")}
 ${hardwareOptions(d)}
 <div class="row actions">${chips.join("")}</div>
 ${rows ? tableHead + `<div class="table-wrap"><table class="products"><thead><tr><th>Compare</th><th>Product</th><th>Memory</th><th>${category === "Integrated System" ? "System" : category ? "Module" : "Module or system"} power ceiling</th></tr></thead><tbody>${rows}</tbody></table></div><p class="note">Select a product for details or a value for evidence. Power for kits refers to the module. A dash means a value is unavailable.</p>` : ""}`;
}
function nextSteps(d) {
  const ids = d.products.map((p) => p.id),
    dr = d.decision_record;
  let items = [],
    title = "Explore further";
  if (dr) {
    const candidates = dr.records.filter((p) => p.overall !== "Excluded");
    if (candidates.length > 1 && candidates.length <= 4)
      items.push(
        choice(
          "Compare candidates",
          { action: "compare", products: candidates.map((p) => p.product_id) },
          "columns-2",
        ),
      );
    for (const p of candidates.slice(0, 2))
      items.push(
        choice(
          p.name + " specs",
          { action: "lookup", products: [p.product_id] },
          "cpu",
        ),
      );
    if (!candidates.length)
      items.push(
        btn("filter", "Start with new requirements", "sliders-horizontal"),
      );
    const add = (label, r) => {
      if (
        !dr.criteria.some(
          (rule) => rule.kind === r.kind && rule.attribute === r.attribute,
        )
      )
        items.push(
          choice(
            label,
            { ...d.plan, requirements: [...d.plan.requirements, r] },
            "plus",
          ),
        );
    };
    if (dr.criteria.length < 5) {
      add("At least 16 GB", { kind: "min", attribute: "memory_gb", value: 16 });
      add("Up to 25 W", { kind: "power_max_w", value: 25 });
      add("Exclude end of life", { kind: "not_eol" });
    }
  } else if (ids.length && ids.length <= 4) {
    const specs = (label, attributes, ic) =>
      choice(
        label,
        {
          action: ids.length === 1 ? "lookup" : "compare",
          products: ids,
          attributes,
        },
        ic,
      );
    if (ids.length === 1)
      items.push(btn("compareWith", "Compare with…", "columns-2"));
    if (!d.rows.some((r) => r.field === "memory_gb") || d.rows.length > 6)
      items.push(
        specs(
          "Memory & compute",
          ["memory_gb", "memory_type", "ai_tops", "fp4_tflops", "cpu_cores"],
          "cpu",
        ),
      );
    items.push(
      specs(
        "Power & cooling",
        [
          "module_power_min_w",
          "module_power_max_w",
          "system_max_power_w",
          "operating_temp_min_c",
          "operating_temp_max_c",
          "module_ttp_max_c",
          "cooling",
        ],
        "zap",
      ),
    );
    if (d.rows.some((r) => r.field === "ai_tops"))
      items.push(
        choice(
          "What is TOPS?",
          { action: "explain", attribute: "ai_tops" },
          "lightbulb",
        ),
      );
    if (ids.length === 1 && d.plan.attributes?.length)
      items.push(
        choice(
          "All specifications",
          { action: "lookup", products: ids },
          "list-checks",
        ),
      );
  } else {
    if (d.plan.action === "explain") {
      const field = d.plan.attribute;
      const listed = d.related || [];
      if (listed.length)
        items.push(
          choice(
            "See examples",
            {
              action: listed.length === 1 ? "lookup" : "compare",
              attributes: [field],
              products: listed,
            },
            "list-checks",
          ),
        );
    }
    items.push(
      choice("Explore products", explore(), "layers-3"),
      btn("compare", "Compare products", "columns-2"),
      btn("filter", "Find a match", "sliders-horizontal"),
    );
  }
  return `<div class="next"><h3>${title}</h3><div class="row">${items.join("")}</div></div>`;
}
function bars(d) {
  if (d.products.length > 4 || d.decision_record) return "";
  const eligible = d.rows.filter((r) =>
    [
      "memory_gb",
      "module_power_max_w",
      "system_max_power_w",
      "memory_bandwidth_gbps",
      "gpu_cuda_cores",
      "cpu_cores",
      "gmsl_camera_inputs",
      "poe_ports",
    ].includes(r.field),
  );
  const rows = eligible
    .filter(
      (r) =>
        r.cells.flat().length > 1 &&
        new Set(r.cells.flat().map((x) => x.value)).size > 1,
    )
    .slice(0, 2);
  if (!rows.length) return "";
  return `<div class="barplots">${rows
    .map((r) => {
      const entries = r.cells.flatMap((cell, i) =>
        cell.map((e) => ({
          ...e,
          product: d.products[i].name,
          valueNum: parseFloat(e.value.replaceAll(",", "")),
        })),
      );
      const max = Math.max(...entries.map((e) => e.valueNum));
      if (!Number.isFinite(max) || max <= 0) return "";
      return `<div><h3>${esc(r.label)}</h3>${entries.map((e) => `<button class="bar" data-do="source:${esc(e.evidence_id)}"><span>${esc(d.products.length > 1 ? e.product : "")}${e.mode !== "Default" ? " " + esc(e.mode) : ""}</span><span class="track"><i style="width:${(e.valueNum / max) * 100}%"></i></span><b>${esc(e.value)}</b></button>`).join("")}</div>`;
    })
    .join("")}</div>`;
}
function render() {
  const d = current,
    dr = d.decision_record,
    isExplore = d.plan.action === "explore";
  choices = [];
  show(lastMode === "Catalog filters" ? "filter" : "assistant");
  const stats = d.grounding_check.citations;
  const top = `<div class="title"><span class="status"><span class="dot"></span>${esc(lastMode)}${stats ? " · " + stats + " source references" : ""}</span><div class="row">${lastMode === "Saved query" && meta.llm.available ? btn("live", "Ask live", "sparkles") : ""}${btn("export", "Export", "file-down")}${btn("home", "New", "plus")}</div></div>
 <div class="question">${esc(lastQuestion)}</div>${d.notice ? `<p class="notice">${esc(d.notice)}</p>` : ""}`;
  const answer = `<div class="response"><div>${d.plan.action === "explain" ? `<div class="topic">Catalog guide · ${esc(meta.fields[d.plan.attribute])}</div>` : ""}
 <h1 class="summary">${esc(d.answer).replace(/\[(EV-[A-F0-9]+)\]/g, (m, id) => btn("source:" + id, "Source", "file-text", "link"))}</h1>
 ${d.notes.map((n) => `<p class="note">${esc(n)}</p>`).join("")}</div></div>`;
  if (isExplore)
    selected = new Set(
      [...selected].filter((id) => d.products.some((p) => p.id === id)),
    );
  main.innerHTML = `<section class="results">${top}${isExplore ? browse(d) : answer + bars(d) + nextSteps(d) + (dr ? criteriaUI() + '<div id="matrix">' + matrix(dr) + "</div>" : specTable(d))}${compose(true)}</section>`;
  if ($("#selection")) selection();
}
function showPending() {
  document.body.classList.remove("opened");
  window.scrollTo(0, 0);
}
async function run(question, plan, mode = "Catalog tools", edited = false) {
  const token = ++seq;
  const old = previous;
  if (!edited) {
    showPending();
    main.innerHTML = `<div class="page"><p class="question">${esc(question)}</p><div class="row"><div class="spinner"></div>Checking the catalog… ${btn("home", "Cancel")}</div>${!plan ? suggestions() : ""}</div>`;
  } else $("#criteria button[type=submit]").disabled = true;
  try {
    const data = await request(
      plan ? "/api/run" : "/api/guide",
      plan ? { plan } : { question, history: old },
    );
    if (token !== seq) return;
    current = data;
    lastQuestion = question;
    lastMode = plan
      ? mode
      : data.provider === "local"
        ? "Local search"
        : "Live · " + data.provider + " · " + data.seconds + "s";
    previous = [
      { role: "user", content: question },
      { role: "assistant", content: JSON.stringify(data.plan) },
    ];
    if (!edited)
      criteria = (data.decision_record?.criteria || []).map((r) => ({
        ...r,
        on: true,
      }));
    else {
      let i = 0;
      criteria = criteria.map((r) =>
        r.on ? { ...data.decision_record.criteria[i++], on: true } : r,
      );
    }
    recent = [
      { question, plan: data.plan },
      ...recent.filter((q) => q.question !== question),
    ].slice(0, 15);
    recents();
    render();
  } catch (err) {
    if (token !== seq) return;
    if (edited) {
      $("#validation").textContent = err.message;
      if (!criteria.at(-1)?.label) criteria.pop();
      $("#criteria button[type=submit]").disabled = false;
    } else {
      main.innerHTML = `<p class="error">${esc(err.message)}</p><div class="row">${btn("home", "New question")}${btn("catalog", "Browse catalog")}</div>${suggestions()}`;
    }
  }
}
function addRequirement() {
  const choices = [
    ["min:memory_gb", "Minimum memory (GB)"],
    ["ambient_range", "Ambient range (°C)"],
    ["min:poe_ports", "Minimum PoE ports"],
    ["min:gmsl_camera_inputs", "Minimum GMSL inputs"],
    ["min:ethernet_ports", "Minimum Ethernet ports"],
    ["present:can_bus", "CAN bus"],
    ["fanless", "Fanless"],
    ["power_max_w", "Power ceiling (W)"],
    ["dc_input", "DC input (V)"],
    ["ai_tops_min", "Minimum TOPS"],
    ["contains:certifications", "Certification"],
    ["not_eol", "Exclude EOL"],
    ["sealed", "Sealed cabinet"],
    ["cable_reach", "Long-reach GMSL"],
  ];
  panel(
    "Add requirement",
    `<form id="add"><label for="kind">Requirement</label><select id="kind">${options(choices)}</select><div id="values"></div><button class="primary">Apply requirement</button><p class="error" id="addError"></p></form>`,
  );
  const fields = () => {
    const k = $("#kind").value.split(":")[0];
    $("#values").innerHTML =
      k === "ambient_range"
        ? '<label>Minimum °C<input name="min" type="number" step="any" required></label><label>Maximum °C<input name="max" type="number" step="any" required></label>'
        : ["present", "not_eol", "sealed", "cable_reach", "fanless"].includes(k)
          ? ""
          : `<label>Value<input name="val" required ${k === "contains" ? 'type="text"' : 'type="number" min="0" step="any"'}></label>`;
  };
  $("#kind").onchange = fields;
  fields();
  $("#add").onsubmit = (e) => {
    e.preventDefault();
    const [kind, attribute] = $("#kind").value.split(":"),
      r = { kind, on: true },
      v = new FormData(e.target);
    if (attribute) r.attribute = attribute;
    if (v.has("val"))
      r.value = kind === "contains" ? v.get("val") : Number(v.get("val"));
    if (kind === "ambient_range") {
      r.min_c = Number(v.get("min"));
      r.max_c = Number(v.get("max"));
      if (r.min_c > r.max_c) {
        $("#addError").textContent = "Minimum exceeds maximum.";
        return;
      }
    }
    drawer.close();
    criteria.push(r);
    update();
  };
}
function update() {
  const requirements = criteria
    .filter((r) => r.on)
    .map(({ on, label, ...r }) => r);
  if (!requirements.length) {
    $("#validation").textContent = "Choose at least one requirement.";
    return;
  }
  run(
    "Updated requirements",
    { ...current.plan, action: "evaluate", requirements },
    "Re-evaluated locally",
    true,
  );
}
document.addEventListener("input", (e) => {
  const el = e.target;
  if (el.id === "q") {
    el.style.height = "auto";
    el.style.height = el.scrollHeight + "px";
  }
  const block = el.closest(".criterion");
  if (block) {
    seq++;
    $("#criteria button[type=submit]").disabled = false;
    $$(".response .note,.next,.barplots").forEach(
      (n) => (n.hidden = true),
    );
    const live = $("[data-do=live]");
    if (live) live.hidden = true;
    const r = criteria[block.dataset.index];
    if (el.dataset.category !== undefined) r.value = [el.value];
    else if (el.type === "checkbox") {
      r.on = el.checked;
      block
        .querySelectorAll("input[type=number],select")
        .forEach((n) => (n.disabled = !r.on));
    } else r[el.dataset.key] = el.value === "" ? null : Number(el.value);
    $("#validation").textContent =
      "Changes pending. Re-evaluate to update the result.";
    $("[data-do=export]").disabled = true;
    $("#matrix").hidden = true;
    $(".summary").textContent = "Review your updated requirements.";
  }
  if (el.dataset.id) {
    if (el.checked && selected.size >= 4) {
      el.checked = false;
      toast("Choose up to four products.");
      return;
    }
    if (el.checked) selected.add(el.dataset.id);
    else selected.delete(el.dataset.id);
    selection();
  }
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id === "criteria") return update();
  if (e.target.id !== "compose") return;
  const q = $("#q").value.trim();
  if (!q) return $("#q").focus();
  if (!meta.llm.available) {
    const match = meta.examples.find(
      (x) => x.question.toLowerCase() === q.toLowerCase(),
    );
    if (match) return run(q, match.plan, "Saved query");
  }
  run(q);
});
document.addEventListener("keydown", (e) => {
  if (
    e.target.id === "q" &&
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing
  ) {
    e.preventDefault();
    $("#compose").requestSubmit();
  }
  if (e.key === "Escape") document.body.classList.remove("opened");
});
function save() {
  const blob = new Blob(["# " + lastQuestion + "\n\n" + current.export], {
    type: "text/markdown",
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "Trace-decision.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
document.addEventListener("click", (e) => {
  if (e.target.id === "scrim") document.body.classList.remove("opened");
  if (e.target === drawer && e.clientX < drawer.getBoundingClientRect().left)
    drawer.close();
  const b = e.target.closest("[data-do]");
  if (!b || !meta) return;
  e.preventDefault();
  const [a, id] = b.dataset.do.split(":");
  switch (a) {
    case "toggle":
      document.body.classList.toggle(
        matchMedia("(max-width:900px)").matches ? "opened" : "collapsed",
      );
      break;
    case "close":
      drawer.close();
      break;
    case "guide":
      guide();
      break;
    case "clear":
      recent = [];
      recents();
      break;
    case "assistant":
      if (current) run(lastQuestion, current.plan, lastMode);
      else home();
      break;
    case "home":
      home();
      $("#q").focus();
      break;
    case "catalog":
      catalog();
      break;
    case "compare":
      catalog(true);
      break;
    case "deselect":
      selected.clear();
      selection();
      if (current?.plan.action === "explore" && !$("#products")) render();
      else list();
      break;
    case "filter":
      show("filter");
      run(
        "Find a match",
        {
          action: "evaluate",
          requirements: [{ kind: "category", value: ["Integrated System"] }],
        },
        "Catalog filters",
      );
      break;
    case "runcompare":
      run("Compare selected products", {
        action: "compare",
        products: [...selected],
      });
      break;
    case "product":
      run(meta.items.find((p) => p.product_id === id).name, {
        action: "lookup",
        products: [id],
      });
      break;
    case "choice": {
      const picked = choices[id];
      if (picked) run(picked.label, picked.plan, "Guided selection");
      break;
    }
    case "compareWith":
      selected = new Set(current.products.map((p) => p.id));
      catalog(true);
      break;
    case "example": {
      const q = meta.examples[id];
      run(q.question, q.plan, "Saved query");
      break;
    }
    case "recent": {
      const q = recent[id];
      show("assistant");
      run(q.question, q.plan, "History");
      break;
    }
    case "live":
      previous = [];
      run(lastQuestion);
      break;
    case "source":
      sources(id);
      break;
    case "add":
      addRequirement();
      break;
    case "more":
    case "less":
      $("#matrix").innerHTML = matrix(current.decision_record, a === "more");
      break;
    case "cell": {
      const [j, i] = id.split(","),
        p = current.decision_record.records[j],
        x = p.results[i];
      sources(
        x.evidence.map((e) => e.evidence_id).join(","),
        `<h3>${esc(p.name)} · ${esc(x.label)}</h3>${chip(x.result)}<p>${esc(x.note || x.value)} ${esc(x.caveats.join(" · "))}</p>`,
      );
      break;
    }
    case "export":
      save();
      break;
  }
});
$$("[data-icon]").forEach((el) =>
  el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon)),
);
request("/api/meta")
  .then((data) => {
    meta = data;
    historyKey = "trace-history-" + meta.snapshot;
    try {
      recent = JSON.parse(sessionStorage.getItem(historyKey) || "[]");
    } catch {}
    $("#count").textContent = meta.products;
    recents();
    home();
  })
  .catch(() => {
    main.innerHTML =
      "<p>Could not open the workbook. Check the local server and reload.</p>";
  });
