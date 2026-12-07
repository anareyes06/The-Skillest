"use strict";

const $ = id => document.getElementById(id);
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const moneyFormat = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const unavailable = "Data unavailable";
const formatted = (value, format) => Number.isFinite(value) ? format(value) : unavailable;
const num = value => formatted(value, n => number.format(n));
const money = value => formatted(value, n => moneyFormat.format(n));
const pct = value => formatted(value, n => (n * 100).toFixed(1) + "%");
const points = value => formatted(value, n => (n * 100).toFixed(2) + " pp");
const pValue = value => formatted(value, n => n.toPrecision(5));
const status = row => row.Deleted === null ? "Unknown" : row.Deleted ? "Removed" : "Active";
const pageSize = 40;
let data;
let view = "overview";
let selected = null;
let filteredRows = [];
let page = 0;

const views = {
  employees: {
    title: "Priority Investigation Queue",
    hint: "Browse fictional cases ranked by a scripted score. The score has no statistical interpretation or fraud probability.",
    search: "Employee alias or store",
    sorts: [["bh_rank", "Demo rank · ascending"], ["joint_risk_score", "Risk score · highest"], ["joint_alert_flags", "Flags · most"], ["disc_amount_sum", "Discounts · highest"], ["void_amount_sum", "Voids · highest"]],
    columns: [
      ["Demo rank", r => num(r.bh_rank)], ["Store", r => r.loc], ["Selection", r => r.fdr_q10_selected ? "Selected" : "Outside selection"],
      ["Flags", r => num(r.joint_alert_flags)], ["Discounts", r => money(r.disc_amount_sum)],
      ["Voids", r => money(r.void_amount_sum)], ["Tip lift", r => points(r.disc_checks_avg_tip_lift)],
      ["Risk score", r => num(r.joint_risk_score)]
    ]
  },
  dyads: {
    title: "Approval Relationships",
    hint: "Review employee–manager pairs alongside shift coverage and approval responsibilities. Includes all exported pairs.",
    search: "Case, alias or store",
    sorts: [["total_events", "Events · most"], ["emp_manager_concentration", "Employee concentration · highest"], ["total_amount", "Approved amount · highest"]],
    columns: [
      ["Store", r => r.loc], ["Employee", r => r.employee], ["Manager", r => r.manager],
      ["Events", r => num(r.total_events)], ["Active days", r => num(r.distinct_days)],
      ["Employee concentration", r => pct(r.emp_manager_concentration)], ["Approved amount", r => money(r.total_amount)]
    ]
  },
  vouchers: {
    title: "Voucher Reuse",
    hint: "Review code use by store and day. The export includes routine activity. Compare unusual counts with local code policy.",
    search: "Code, date, case ID or store",
    sorts: [["daily_redemptions_mod_z", "Modified z-score · highest"], ["redemptions_in_day", "Redemptions · most"], ["total_discount_amount", "Discounts · highest"]],
    columns: [
      ["Code", r => r.discount_name || unavailable], ["Store", r => r.loc], ["Business date", r => r.date],
      ["Redemptions", r => num(r.redemptions_in_day)], ["Modified z-score", r => num(r.daily_redemptions_mod_z)],
      ["Discounts", r => money(r.total_discount_amount)]
    ]
  }
};

function element(tag, content) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  return node;
}

function renderChart(container, entries, filter) {
  const max = Math.max(1, ...entries.map(([, , value]) => value));
  for (const [key, label, value] of entries) {
    const button = element("button");
    button.className = "chart-row interactive";
    const heading = element("div");
    heading.append(element("span", label), element("strong", num(value)));
    const meter = element("meter");
    meter.max = max;
    meter.value = value;
    meter.setAttribute("aria-hidden", "true");
    button.append(heading, meter);
    button.setAttribute("aria-label", label + ": " + num(value) + ". Open filtered investigation queue.");
    button.addEventListener("click", () => {
      setView("employees");
      $(filter).value = key;
      applyFilters();
      $("view-title").focus();
    });
    $(container).append(button);
  }
}

function renderOverview() {
  const summary = data.summary;
  const prioritizedShare = summary.eligible
    ? (100 * summary.selected / summary.eligible).toFixed(2) + "%"
    : unavailable;
  for (const [label, value, note] of [
    ["Store coverage", num(summary.stores), "Stores represented in the ranking"],
    ["Eligible employee profiles", num(summary.eligible), "Employee-store profiles in the ranking"],
    ["Selected for investigation", num(summary.selected), num(summary.selectedPeople) + " distinct employees"],
    ["Prioritized share", prioritizedShare, "Share of eligible profiles selected"],
    ["Approval relationships", num(data.sources.dyads.rows), num(summary.selfApprovalPairs) + " pairs with self-approval events"]
  ]) {
    const card = element("article");
    card.className = "card kpi";
    card.append(element("span", label), element("strong", value), element("small", note));
    $("kpis").append(card);
  }
  renderChart("flag-counts", Object.entries(summary.flagDistribution).map(([key, value]) => [
    key, key + (key === "1" ? " flag" : " flags"), value
  ]), "flags");
  renderChart("indicators", Object.entries(data.flags).map(([key, label]) => [
    key, label, summary.flags[key]
  ]), "indicator");
  const noFlags = summary.flagDistribution["0"] ?? 0;
  const lead = element("strong", num(summary.selected) + " of " + num(summary.eligible) + " eligible profiles");
  const share = summary.eligible ? " (" + prioritizedShare + ")" : "";
  $("insight").replaceChildren(lead, share + " were prioritized for review across the ranked population. "
    + "Use the queue to practice deciding which tickets, approvals and policy exceptions an auditor would request.");
  $("insight-method").textContent = "Demo selection follows the scripted score ranking. No statistical calibration was performed. "
    + "Individual flags describe specific indicators. " + num(noFlags) + " selected profiles had zero individual flags.";
  for (const source of Object.values(data.sources)) {
    $("sources").append(element("li", source.file + " · " + num(source.rows) + " rows"));
  }
  $("sources").append(element("li", num(summary.missingVoucherScore) + " store-day-code rows have no modified z-score."));
}

function options(id, entries) {
  $(id).replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
}

function setView(next) {
  clearTimeout(searchTimer);
  view = next;
  $("overview").hidden = view !== "overview";
  $("workbench").hidden = view === "overview";
  document.querySelectorAll("[data-view]").forEach(button => {
    if (button.dataset.view === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  if (view === "overview") {
    AuditCopilot.setCase(null, data);
    return;
  }
  const config = views[view];
  $("view-title").textContent = config.title;
  $("view-hint").textContent = config.hint;
  $("search").placeholder = config.search;
  for (const id of ["flags", "status", "selection", "indicator"]) {
    $(id + "-label").hidden = view !== "employees";
  }
  const stores = [...new Set(data[view].map(row => row.loc))].sort((a, b) => a - b);
  options("store", [["", "All stores"], ...stores.map(store => [store, store])]);
  options("sort", config.sorts);
  const header = element("tr");
  for (const label of [view === "employees" ? "Employee" : "Case", ...config.columns.map(([label]) => label)]) {
    const cell = element("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  $("table-head").replaceChildren(header);
  resetFilters();
}

function resetFilters() {
  for (const id of ["search", "store", "status", "flags", "indicator"]) $(id).value = "";
  $("selection").value = "selected";
  $("sort").selectedIndex = 0;
  selected = null;
  applyFilters();
}

function applyFilters() {
  clearTimeout(searchTimer);
  const query = $("search").value.trim().toLowerCase();
  const store = $("store").value;
  const rosterStatus = $("status").value;
  const flags = $("flags").value;
  const indicator = $("indicator").value;
  const selection = $("selection").value;
  const sortKey = $("sort").value;
  filteredRows = data[view].filter(row => {
    if (store && Number(store) !== row.loc) return false;
    if (view === "employees") {
      if (selection && row.fdr_q10_selected !== (selection === "selected")) return false;
      if (rosterStatus && status(row).toLowerCase() !== rosterStatus.replace("deleted", "removed")) return false;
      if (flags && Number(flags) !== row.joint_alert_flags) return false;
      if (indicator && row[indicator] !== true) return false;
    }
    return !query || [row.caseId, row.loc, row.employee, row.manager, row.discount_name, row.discountId, row.date]
      .join(" ").toLowerCase().includes(query);
  });
  filteredRows.sort((a, b) => {
    const first = a[sortKey];
    const second = b[sortKey];
    if (first === second) return 0;
    if (first === null) return 1;
    if (second === null) return -1;
    return sortKey === "bh_rank" ? first - second : second - first;
  });
  if (!filteredRows.includes(selected)) selected = null;
  page = 0;
  renderRows();
}

function renderRows() {
  const pages = Math.max(1, Math.ceil(filteredRows.length / pageSize));
  const rows = filteredRows.slice(page * pageSize, (page + 1) * pageSize);
  $("count").textContent = num(filteredRows.length) + " of " + num(data[view].length) + " source rows match";
  $("page").textContent = "Page " + num(page + 1) + " of " + num(pages);
  $("prev").disabled = page === 0;
  $("next").disabled = page + 1 >= pages;
  $("export").disabled = !filteredRows.length;
  $("table-body").replaceChildren(...rows.map(row => {
    const tr = element("tr");
    const first = element("td");
    const button = element("button", row.caseId);
    button.setAttribute("aria-label", "Inspect " + row.caseId);
    button.addEventListener("click", () => {
      selected = row;
      updateSelection(rows);
      $("case-title").closest(".case").scrollTop = 0;
      if (window.matchMedia("(max-width: 1050px)").matches) $("case-title").scrollIntoView({ block: "nearest" });
    });
    first.append(button);
    tr.append(first, ...views[view].columns.map(([, value]) => element("td", value(row))));
    return tr;
  }));
  updateSelection(rows);
}

function updateSelection(rows) {
  Array.from($("table-body").rows).forEach((tr, index) => {
    const isSelected = rows[index] === selected;
    tr.classList.toggle("selected", isSelected);
    tr.querySelector("button").setAttribute("aria-pressed", String(isSelected));
  });
  renderCase();
  AuditCopilot.setCase(view === "employees" ? selected : null, data);
}

function sourceFiles() {
  return view === "employees" ? [data.sources.ranked.file, data.sources.profiles.file] : [data.sources[view].file];
}

function renderCase() {
  const body = $("case-body");
  $("export-case").hidden = !selected;
  if (!selected) {
    body.replaceChildren(element("p", "Select a case to review its evidence and next audit action."));
    return;
  }
  const r = selected;
  let fields;
  let context;
  let action;
  if (view === "employees") {
    renderEmployeeCase(body, r);
    return;
  } else if (view === "dyads") {
    fields = [
      ["Employee / manager", r.employee + " / " + r.manager], ["Approval events", num(r.total_events)],
      ["Discount / void events", num(r.discount_events) + " / " + num(r.void_events)],
      ["Distinct tickets / days", num(r.distinct_checks) + " / " + num(r.distinct_days)],
      ["Approved amount", money(r.total_amount)], ["Employee share with this manager", pct(r.emp_manager_concentration)],
      ["Manager share with this employee", pct(r.manager_emp_concentration)],
      ["Self-approval events", num(r.self_approved_events)], ["Affinity score", num(r.bipartite_affinity_score)]
    ];
    context = "Shared shifts and assigned approval responsibilities can explain repeated pairings.";
    action = "Compare shift rosters and approval assignments, then sample supporting tickets and manager overrides.";
  } else {
    fields = [
      ["Code / date", (r.discount_name || unavailable) + " / " + r.date], ["Code ID", r.discountId],
      ["Same-day redemptions", num(r.redemptions_in_day)], ["Daily modified z-score", num(r.daily_redemptions_mod_z)],
      ["Distinct tickets", num(r.distinct_checks)], ["Employees / managers", num(r.distinct_employees) + " / " + num(r.distinct_managers)],
      ["Discount amount", money(r.total_discount_amount)], ["Average paid items", num(r.avg_paid_items)],
      ["Average tip-to-gross", pct(r.avg_tip_to_gross)]
    ];
    context = "Code purpose requires policy confirmation. Where reported, the z-score compares daily use with the store and discount ID baseline.";
    action = "Verify the code in the policy register and sample same-day tickets for eligibility and approval evidence.";
  }
  body.replaceChildren(element("p", r.caseId + " · Store " + r.loc), caseFields(fields),
    element("p", context), element("h4", "Next audit action"), element("p", action), caseSource());
}

function caseFields(fields) {
  const details = element("dl");
  for (const [label, value] of fields) {
    const pair = element("div");
    pair.append(element("dt", label), element("dd", value));
    details.append(pair);
  }
  return details;
}

function caseSource() {
  const source = element("p", "Sources: " + sourceFiles().join(" · "));
  source.className = "inline-source";
  return source;
}

function renderEmployeeCase(body, row) {
  const identity = element("div");
  identity.className = "case-identity";
  identity.append(element("strong", row.caseId), element("span", "Store " + row.loc + " · " + status(row)));

  const score = element("div");
  score.className = "case-score";
  const selection = row.fdr_q10_selected ? "Selected for review" : "Outside selection";
  score.append(element("span", "Joint risk score"), element("strong", num(row.joint_risk_score)),
    element("small", "Demo rank " + num(row.bh_rank) + " · " + selection));

  const triggered = Object.entries(data.flags).filter(([key]) => row[key] === true).map(([, label]) => label);
  const indicators = element("section");
  indicators.append(element("h4", "Triggered indicators"));
  if (triggered.length) {
    const list = element("ul");
    list.className = "case-flags";
    list.append(...triggered.map(label => element("li", label)));
    indicators.append(list);
  } else {
    indicators.append(element("p", "No individual flags recorded."));
  }

  const financial = caseFields([
    ["Discounts", money(row.disc_amount_sum)], ["Voids", money(row.void_amount_sum)],
    ["Recorded gratuity", money(row.gratuity_sum)]
  ]);
  financial.className = "case-financial";
  const tip = element("p", "Tip lift on discounted tickets: " + points(row.disc_checks_avg_tip_lift) + ".");
  if (row.disc_checks_avg_tip_lift < 0) tip.append(" Below the baseline used by the model.");
  if (row.disc_checks_avg_tip_lift === 0) tip.append(" The average lift is zero.");

  const peer = data.peerMedians[row.loc];
  const comparison = peer?.count > 1 && Number.isFinite(row.voucher_check_rate) && Number.isFinite(peer.median)
    ? pct(row.voucher_check_rate) + " for this profile vs. " + pct(peer.median)
      + " for the store median (" + num(peer.count) + " eligible profiles, including this profile)."
    : unavailable + ".";
  const action = row.disc_checks_avg_tip_lift_flag === true && Number.isFinite(row.disc_checks_avg_tip_lift)
    ? "Sample discounted tickets behind the tip-lift flag. Reconcile recorded gratuities, discounts and approvals against the original receipts."
    : "Sample discounted and voided tickets. Reconcile the amounts with approvals and check the exceptions against store policy.";
  const followUp = element("section");
  followUp.className = "case-action";
  followUp.append(element("h4", "Next audit action"), element("p", action));

  const details = element("details");
  details.className = "case-details";
  details.append(element("summary", "Ticket metrics and statistical details"), caseFields([
    ["Tickets / paid tickets", num(row.total_checks) + " / " + num(row.paid_checks)],
    ["Tickets with discounts / voids", num(row.checks_with_discount) + " / " + num(row.checks_with_void)],
    ["Gross sales", money(row.gross_sales_sum)], ["Discounted-ticket rate", pct(row.voucher_check_rate)],
    ["Combined comp and void ratio", pct(row.comp_void_gross_ratio)], ["Multi-employee ticket rate", pct(row.multi_emp_check_rate)],
    ["Tip-to-gross on discounted tickets", pct(row.disc_checks_avg_tip_gross)],
    ["Average quid-pro-quo index", num(row.avg_quid_pro_quo_index)],
    ["Conformal p-value", pValue(row.conformal_p_value)], ["Interpolated p-value", pValue(row.conformal_p_interp)],
    ["BH threshold at this rank", pValue(row.bh_threshold)]
  ]), caseSource());

  body.replaceChildren(identity, score, indicators, financial, tip,
    element("h4", "Discounted-ticket rate comparison"), element("p", comparison), followUp, details);
}

function buildCSV(rows) {
  const keys = Object.keys(rows[0]).filter(key => !["conformal_p_value", "conformal_p_interp", "bh_threshold"].includes(key));
  const labels = { bh_rank: "demo_rank", fdr_q10_selected: "demo_selected", joint_risk_score: "demo_risk_score" };
  const quote = value => {
    const text = String(value ?? "");
    const safe = typeof value === "string" && /^[\s]*[=+@-]|^[\t\r\n]/.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  return [["dataset", "source_files", ...keys.map(key => labels[key] ?? key)], ...rows.map(row => [
    "synthetic-public-demo", sourceFiles().join(" | "), ...keys.map(key => row[key])
  ])].map(line => line.map(quote).join(",")).join("\r\n") + "\r\n";
}

function exportCSV(rows, suffix = "") {
  if (!rows.length) return;
  const url = URL.createObjectURL(new Blob(["\ufeff", buildCSV(rows)], { type: "text/csv;charset=utf-8" }));
  const link = element("a");
  link.href = url;
  link.download = "the-skillest-synthetic-demo-" + view + suffix + ".csv";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function initialize() {
  try {
    const response = await fetch("./data/demo-results.json");
    if (!response.ok) throw new Error("Snapshot request failed: " + response.status);
    data = await response.json();
    if (data.mode !== "synthetic-public-demo") throw new Error("Expected a synthetic public demo dataset");
    for (const view of ["dyads", "vouchers"]) {
      const { columns, rows } = data[view];
      data[view] = rows.map(row => Object.fromEntries(columns.map((key, index) => [key, row[index]])));
    }
    renderOverview();
    options("flags", [["", "Any count"], ...[...new Set(data.employees.map(row => row.joint_alert_flags))]
      .sort((a, b) => a - b).map(flag => [flag, flag])]);
    options("indicator", [["", "Any indicator"], ...Object.entries(data.flags)]);
    document.querySelectorAll("[data-view]").forEach(button => {
      button.disabled = false;
      button.addEventListener("click", () => setView(button.dataset.view));
    });
    setView("overview");
    $("data-status").hidden = true;
    $("data-source").hidden = false;
  } catch (error) {
    $("data-status").textContent = "Demonstration data unavailable. Check that data/demo-results.json is present and open the published site over HTTP or HTTPS.";
    console.error(error);
  }
}

$("view-title").tabIndex = -1;
let searchTimer;
$("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { if (view !== "overview") applyFilters(); }, 140);
});
for (const id of ["store", "status", "flags", "indicator", "selection", "sort"]) $(id).addEventListener("change", applyFilters);
$("reset").addEventListener("click", resetFilters);
$("prev").addEventListener("click", () => { page -= 1; renderRows(); });
$("next").addEventListener("click", () => { page += 1; renderRows(); });
$("export").addEventListener("click", () => exportCSV(filteredRows));
$("export-case").addEventListener("click", () => { if (selected) exportCSV([selected], "-" + selected.caseId); });
AuditCopilot.mount(caseId => {
  const record = data.dyads.find(row => row.caseId === caseId);
  if (!record) return;
  setView("dyads");
  $("search").value = record.caseId;
  applyFilters();
  if (filteredRows.includes(record)) {
    selected = record;
    renderRows();
  }
  $("view-title").focus();
});
initialize();
