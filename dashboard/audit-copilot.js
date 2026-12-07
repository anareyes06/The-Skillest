/* The rule engine returns structured evidence; the chat renderer owns the DOM. */
const AuditCopilot = (() => {
  const questions = [
    ["priority", "Why was this employee prioritized?"],
    ["flags", "Which indicators were triggered?"],
    ["peers", "How does this employee compare with peers?"],
    ["amounts", "What financial amounts are associated with this case?"],
    ["approvals", "Are there unusual manager approval relationships?"],
    ["next", "What should an auditor investigate next?"]
  ];
  const overviewQuestions = [
    ["overview", "Summarize the executive overview."],
    ["overview", "How many profiles were prioritized?"],
    ["approvals", "What does the approval export cover?"]
  ];
  const routes = [
    ["overview", /\b(executive overview|dashboard summary|store coverage|priority queue size|how many (?:eligible |employee )?profiles (?:were |are )?(?:prioriti[sz]ed|selected|eligible)|prioriti[sz]ed share)\b/],
    ["transactions", /\b(receipts?|transaction ids?|ticket ids?|individual transactions?|line items?)\b/],
    ["vouchers", /\b(vouchers?|coupon|discount codes?|redemptions?)\b/],
    ["next", /\b(next steps?|follow[ -]?up|what should|what to (?:check|review|investigate)|recommend(?:ed|ations?)?|audit actions?)\b/],
    ["approvals", /\b(managers?|approv\w*|dyads?|relationships?|overrides?|supervisors?)\b/],
    ["peers", /\b(peers?|compar\w*|medians?|coworkers?|benchmarks?|store average)\b/],
    ["priority", /\b(prioriti[sz]\w*|select\w*|rank(?:ed|ing)?|risk score|p[ -]?values?|benjamini|conformal|why (?:is|was) (?:this (?:employee|profile)|(?:he|she|they)) on (?:the|this) list)\b/],
    ["flags", /\b(flags?|flagged|indicators?|signals?|trigger\w*)\b/],
    ["amounts", /\b(financial|amounts?|sales|discounts?|voids?|tips?|gratuity|tip lift|money|dollars?|cost|paid)\b/]
  ];
  const unavailable = "Data unavailable";
  const formatNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });
  const formatAmount = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const value = (n, format = n => formatNumber.format(n)) => Number.isFinite(n) ? format(n) : unavailable;
  const money = n => value(n, n => formatAmount.format(n));
  const pct = n => value(n, n => (n * 100).toFixed(2) + "%");
  const points = n => value(n, n => (n * 100).toFixed(2) + " pp");
  const scientific = n => value(n, n => n.toPrecision(6));
  const evidence = (field, displayedValue, source) => ({ field, displayedValue, source });

  function route(question) {
    const text = question.toLowerCase().trim();
    if (/\b(confirm(?:ed)? fraud|guilty|innocent|probability of fraud|predict|fire|terminate|intentions?)\b/.test(text)) return null;
    return routes.find(([, pattern]) => pattern.test(text))?.[0] ?? null;
  }

  function answer(intent, row, data) {
    const { ranked, profiles, dyads, vouchers } = data.sources;
    const rankedField = (field, displayedValue) => evidence(field, displayedValue, ranked.file);
    const profileField = (field, displayedValue) => evidence(field, displayedValue, profiles.file);
    const graphField = (field, displayedValue) => evidence(field, displayedValue, dyads.file);
    const flags = Object.entries(data.flags);
    const flagValue = flag => flag === true ? "Triggered" : flag === false ? "Clear" : unavailable;
    const matchingPairs = () => data.dyads.filter(pair => pair.employee === row.caseId && pair.loc === row.loc);
    const flagCount = rankedField("joint_alert_flags", value(row.joint_alert_flags));
    if (intent === "priority") {
      const selection = row.fdr_q10_selected === true ? "Selected for review"
        : row.fdr_q10_selected === false ? "Outside selection" : unavailable;
      return {
        text: selection + ". BH rank: " + value(row.bh_rank) + ". Joint risk score: " + value(row.joint_risk_score)
          + ". The exported selection uses ranked conformal tests derived from that continuous score. "
          + "The score is not a probability of fraud. The individual flag count is separate from selection. "
          + "The BH cutoff is determined across the ranked population.",
        evidence: [
          rankedField("fdr_q10_selected", selection), rankedField("bh_rank", value(row.bh_rank)),
          rankedField("joint_risk_score", value(row.joint_risk_score)),
          rankedField("conformal_p_interp", scientific(row.conformal_p_interp)),
          rankedField("bh_threshold (at this rank)", scientific(row.bh_threshold)), flagCount
        ]
      };
    }
    if (intent === "flags") {
      const triggered = flags.filter(([field]) => row[field] === true).map(([, label]) => label);
      const missing = flags.some(([field]) => typeof row[field] !== "boolean");
      let text = triggered.length ? "Recorded indicators: " + triggered.join("; ") + "."
        : missing ? "No available indicator is recorded as triggered." : "No individual flags are recorded for this profile.";
      if (missing) text += " Some indicator states are unavailable.";
      if (row.disc_checks_avg_tip_lift_flag === true || row.disc_checks_avg_tip_lift <= 0 && Number.isFinite(row.disc_checks_avg_tip_lift)) {
        text += " Signed tip lift: " + points(row.disc_checks_avg_tip_lift)
          + ". Zero or negative lift is not evidence of inflated tipping.";
      }
      return {
        text,
        evidence: [flagCount, ...flags.map(([field]) => rankedField(field, flagValue(row[field]))),
          rankedField("disc_checks_avg_tip_lift", points(row.disc_checks_avg_tip_lift))]
      };
    }
    if (intent === "peers") {
      const peer = data.peerMedians[row.loc];
      const available = peer?.count > 1 && Number.isFinite(peer.median) && Number.isFinite(row.voucher_check_rate);
      return {
        text: available
          ? "Discounted-ticket rate: " + pct(row.voucher_check_rate) + " for this profile versus "
            + pct(peer.median) + " for the median of " + value(peer.count)
            + " eligible profiles in this store, including this profile. Other peer benchmarks are unavailable."
          : "A supported peer comparison is unavailable for this profile.",
        evidence: [
          profileField("voucher_check_rate", pct(row.voucher_check_rate)),
          profileField("voucher_check_rate (eligible store median)", available ? pct(peer.median) : unavailable),
          profileField("Eligible profiles in the store median", value(peer?.count))
        ]
      };
    }
    if (intent === "amounts") {
      return {
        text: "The profile export contains aggregate discounts, voids, gross sales and recorded gratuity in the source units. "
          + "These amounts cannot be treated as losses. Individual transaction amounts and receipts are unavailable.",
        evidence: [
          profileField("gross_sales_sum", money(row.gross_sales_sum)), profileField("disc_amount_sum", money(row.disc_amount_sum)),
          profileField("void_amount_sum", money(row.void_amount_sum)), profileField("gratuity_sum", money(row.gratuity_sum)),
          profileField("disc_checks_avg_tip_lift", points(row.disc_checks_avg_tip_lift)),
          profileField("disc_checks_avg_tip_gross", pct(row.disc_checks_avg_tip_gross))
        ]
      };
    }
    if (intent === "approvals") {
      const pairs = matchingPairs();
      const top = [...pairs].sort((a, b) => (b.emp_manager_concentration ?? -1) - (a.emp_manager_concentration ?? -1)
        || (b.total_events ?? -1) - (a.total_events ?? -1)).slice(0, 3);
      return {
        text: pairs.length
          ? "The approval export contains " + value(pairs.length) + " matching pairs for this employee and store. "
            + "Up to three pairs with the highest reported employee approval share are shown. "
            + "A validated threshold for unusual approval behavior is unavailable. Check recurring approvals against shift schedules and approval permissions."
          : "No approval rows match this employee and store in the loaded export. Approval activity outside that export is unavailable.",
        evidence: [graphField("employee alias + location_id (matching pairs)", row.caseId + " · " + row.loc + " (" + value(pairs.length) + ")")],
        records: top.map(pair => ({
          caseId: pair.caseId,
          label: "Inspect approval case " + pair.caseId + " · " + pair.manager,
          evidence: [
            graphField("emp_manager_concentration", pct(pair.emp_manager_concentration)),
            graphField("total_events", value(pair.total_events)),
            graphField("total_amount", money(pair.total_amount)),
            graphField("self_approved_events", value(pair.self_approved_events))
          ]
        }))
      };
    }
    if (intent === "transactions") {
      return {
        text: "Individual transactions and receipts are unavailable. The linked employee profile reports aggregate counts and amounts. Request ticket-level evidence from the POS system.",
        evidence: [
          profileField("total_checks", value(row.total_checks)),
          profileField("checks_with_discount", value(row.checks_with_discount)),
          profileField("checks_with_void", value(row.checks_with_void))
        ]
      };
    }
    if (intent === "vouchers") {
      return {
        text: "Employee-specific voucher records are unavailable. Voucher rows are aggregated by store, business date and discount ID. They contain employee counts and cannot be linked to this employee.",
        evidence: [evidence("location_id + business_date + discount_id", "Employee identifier unavailable", vouchers.file)]
      };
    }
    if (intent === "next") {
      const actions = ["Sample the original discounted and voided tickets. Reconcile amounts and approvals with the POS receipts and store policy."];
      if (row.disc_checks_avg_tip_lift_flag === true) actions.push("Check the recorded gratuities and the baseline behind the signed tip-lift flag.");
      const pairs = matchingPairs();
      if (pairs.length) actions.push("Compare the linked approval activity with shift schedules and approval permissions.");
      return {
        text: actions.join(" ") + " Ticket-level evidence is unavailable here and must be requested from the POS system.",
        evidence: [
          profileField("checks_with_discount", value(row.checks_with_discount)), profileField("checks_with_void", value(row.checks_with_void)),
          profileField("disc_checks_avg_tip_lift_flag", flagValue(row.disc_checks_avg_tip_lift_flag)),
          graphField("employee alias + location_id (matching pairs)", value(pairs.length))
        ]
      };
    }
    return {
      text: "That question is outside the supported topics or requires evidence that is unavailable in these exports. "
        + "I can explain the ranking, individual flags, the store comparison, financial amounts, linked approvals and possible audit next steps.",
      evidence: []
    };
  }

  function answerOverview(intent, data) {
    if (!data) return { text: "The pipeline snapshot is unavailable. Open the dashboard with the local results loaded to ask about verified data.", evidence: [] };
    const { ranked, profiles, dyads, vouchers } = data.sources;
    const summary = data.summary;
    if (intent === "overview") {
      const share = summary.eligible ? pct(summary.selected / summary.eligible) : unavailable;
      return {
        text: value(summary.selected) + " of " + value(summary.eligible) + " eligible profiles (" + share
          + ") were selected for review. The ranking covers " + value(summary.stores)
          + " stores. Selection prioritizes an audit review and does not establish fraud.",
        evidence: [
          evidence("location_id (distinct ranked stores)", value(summary.stores), ranked.file),
          evidence("Eligible employee-store profiles", value(summary.eligible), profiles.file),
          evidence("fdr_q10_selected (true rows)", value(summary.selected), ranked.file),
          evidence("Selected / eligible profiles", share, ranked.file + " + " + profiles.file)
        ]
      };
    }
    if (intent === "approvals" || intent === "vouchers") {
      const source = intent === "approvals" ? dyads : vouchers;
      const explanation = intent === "approvals"
        ? "employee-manager pairs at store level. Select an employee in Investigation Queue to see matching pairs."
        : "store-day-code rows, including routine activity. The export has no employee identifier.";
      return { text: "The export contains " + value(source.rows) + " " + explanation,
        evidence: [evidence("Exported row count", value(source.rows), source.file)] };
    }
    return {
      text: "For employee-level indicators, financial amounts or audit next steps, select a profile in Investigation Queue. "
        + "At dashboard level, I can summarize the ranking, store coverage, approval pairs and voucher exports.",
      evidence: []
    };
  }

  const get = id => document.getElementById(id);
  const conversations = new Map();
  let current;
  let openRecord;
  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function evidenceList(items) {
    const list = node("ul", null, "copilot-evidence");
    for (const item of items) {
      const line = node("li", item.field + ": " + item.displayedValue);
      line.append(node("small", item.source));
      list.append(line);
    }
    return list;
  }

  function scrollThread() {
    const thread = get("copilot-thread");
    thread.scrollTop = thread.scrollHeight;
  }

  function ask(question, intent = route(question)) {
    if (!question.trim()) return;
    const { row, data, key } = current;
    const reply = row && intent !== "overview" ? answer(intent, row, data) : answerOverview(intent, data);
    const exchange = node("article", null, "copilot-exchange");
    exchange.append(node("p", question, "copilot-user"));
    const bubble = node("div", null, "copilot-bubble");
    bubble.append(node("p", reply.text));
    if (reply.evidence.length || reply.records?.length) {
      const details = node("details", null, "copilot-sources");
      details.append(node("summary", "Evidence and sources"), evidenceList(reply.evidence));
      for (const record of reply.records ?? []) {
        const button = node("button", record.label);
        button.addEventListener("click", () => {
          setOpen(false);
          openRecord(record.caseId);
        });
        details.append(button, evidenceList(record.evidence));
      }
      bubble.append(details);
    }
    exchange.append(bubble);
    if (!conversations.has(key)) conversations.set(key, []);
    conversations.get(key).push(exchange);
    get("copilot-history").append(exchange);
    get("copilot-prompts").closest("details").open = false;
    scrollThread();
  }

  function setOpen(open) {
    const panel = get("audit-copilot");
    panel.hidden = !open;
    panel.inert = !open;
    get("copilot-toggle").setAttribute("aria-expanded", String(open));
    get("copilot-toggle").setAttribute("aria-label", (open ? "Close" : "Open") + " Audit Copilot");
    const shell = get("dashboard-shell");
    const compact = window.matchMedia("(max-width: 1100px)").matches;
    const scrollPosition = open ? window.scrollY : shell.scrollTop;
    document.body.classList.toggle("copilot-open", open);
    if (compact) {
      if (open) shell.scrollTop = scrollPosition;
      else window.scrollTo(0, scrollPosition);
    }
    if (open) {
      get("copilot-close").focus({ preventScroll: true });
      if (get("copilot-history").children.length) scrollThread();
    } else {
      get("copilot-toggle").focus({ preventScroll: true });
    }
  }

  function mount(onOpenRecord) {
    openRecord = onOpenRecord;
    get("copilot-toggle").addEventListener("click", () => setOpen(get("audit-copilot").hidden));
    get("copilot-close").addEventListener("click", () => setOpen(false));
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !get("audit-copilot").hidden && event.target.closest(".copilot-widget")) {
        event.preventDefault();
        setOpen(false);
      }
    });
    get("copilot-form").addEventListener("submit", event => {
      event.preventDefault();
      const input = get("copilot-question");
      ask(input.value.trim());
      input.value = "";
    });
    setCase(null);
  }

  function setCase(row, data) {
    const key = row ? row.caseId + ":" + row.loc : "overview";
    if (current?.key === key && current.data === data) return;
    current = { key, row, data };
    get("copilot-context").textContent = row ? "Current case: " + row.caseId + " " + String.fromCharCode(183) + " Store " + row.loc
      : "Dashboard overview";
    get("copilot-welcome").textContent = row
      ? "Ask about this profile's ranking, recorded indicators or supporting evidence."
      : "Ask about the dashboard totals, or select an employee in Investigation Queue for a case review.";
    const prompts = get("copilot-prompts");
    prompts.replaceChildren(...(row ? questions : overviewQuestions).map(([intent, question]) => {
      const button = node("button", question);
      button.addEventListener("click", () => ask(question, intent));
      return button;
    }));
    const messages = conversations.get(key) ?? [];
    get("copilot-history").replaceChildren(...messages);
    prompts.closest("details").open = !messages.length;
    get("copilot-form").reset();
    if (messages.length) scrollThread();
    else get("copilot-thread").scrollTop = 0;
  }

  return { mount, setCase };
})();
