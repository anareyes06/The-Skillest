# Real-data dashboard

This local dashboard serves authorized pipeline results through a static browser interface with an offline, rule-based Audit Copilot. The four required CSV files and verified row counts are listed in the [root guide](../README.md#run-the-real-data-dashboard).

## Start on Windows

From the repository root, use PowerShell:

```powershell
python .\dashboard\build_data.py
if ($LASTEXITCODE -eq 0) {
    python -m http.server 8000 --bind 127.0.0.1 --directory dashboard
}
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in Chrome or Edge. No third-party Python package or SQLite database is needed to serve the dashboard. The converter reads the CSVs without modifying them and writes `data/results.json` within this directory. Keep the snapshot and CSV downloads private. A direct file open cannot load the snapshot through the browser fetch path.

## Review a case

- **Executive Overview** summarizes the ranked population. Click a chart bar to open the corresponding filtered investigation queue.
- **Investigation Queue** starts with prioritized profiles. Adjust selection, store, flags and other filters, then sort or paginate. Click a profile alias to inspect the score, indicators, financial context and recommended review steps.
- **Approval Relationships** shows aggregate employee–approver pairs. **Voucher Reuse** shows store-day-code rows, including routine activity. Of the voucher rows in the verified export, 57,313 lack a modified z-score.
- **Export filtered CSV** includes all matching rows, across pages. **Export selected case** contains the open case. Both retain source provenance.

Amounts are shown in source units. The exports do not identify currency, confirm unique transaction coverage, support a payment mix or contain validation outcomes. The store peer comparison uses the eligible store median for discounted-ticket rate, including the selected profile. A prioritized case may have zero individual flags.

## Offline Audit Copilot

Open the floating widget from any tab. With no case selected, ask about the dashboard totals or an export's scope. In **Investigation Queue**, select an alias and check **Current case**. Choose a suggested question or type an English variant. Expand **Evidence and sources** to see the fields and files that support the response.

The widget retains separate in-memory histories for the overview and each profile plus store until the page reloads. Approval links match the same employee alias and store within the snapshot. Voucher aggregates do not identify individual employees. Receipt-level questions are outside the available evidence. The widget uses deterministic rules in [audit-copilot.js](audit-copilot.js) and requires no external model, API key or paid service.

The source names and local aliases are not safe public anonymization. Use the [separate synthetic demo](../public-demo/README.md) for public sharing.
