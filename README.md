# The-Skillest | POS Loss Prevention Intelligence

**Applebee's / Sun Holdings Databricks Challenge**

The-Skillest helps loss-prevention teams prioritize POS exceptions for review. It combines ticket and employee activity with approval relationships and same-day discount-code use. Auditors can use the resulting queue to decide which receipts, approvals and policies to verify. A prioritized profile is an investigation lead. Historical confirmed-fraud labels were unavailable.

| Start here | Data and requirements |
| --- | --- |
| [Synthetic public demo](public-demo/README.md) | A standalone browser application with fictional data. Start here when reviewing the project without private data. |
| [Real-data dashboard](dashboard/README.md) | Requires four authorized CSV exports and Python for local preparation and serving. The dashboard does not need SQLite or the full analytics environment. |
| [Pipeline reproduction](#reproduce-the-analytics-pipeline) | Requires authorized POS data, a compatible SQLite database or upstream ticket-table preparation, and the locked Python environment. |

## Architecture and deliverables

```text
POS JSON and dimensions
  -> SQLite raw records, payments, discounts and voids
  + upstream relational ticket and line-item tables
  -> JSON extraction and employee univariate screening
  -> joint ticket and employee features, approval pairs, discount-code reuse
  -> reliability checks and conformal ranking
  -> four private CSV exports -> local JSON -> executive dashboard and audit copilot

Independent synthetic JSON -> static public demo and rule-based audit copilot
```

The implemented stack uses Python, SQLite, Jupyter and browser JavaScript. The Databricks Challenge is the project context. This checkout does not include a Databricks deployment or require a Databricks workspace to open either dashboard.

| Path | Purpose |
| --- | --- |
| [dataload.ipynb](dataload.ipynb) | POS JSON ingestion and event-table extraction |
| [extraer_json_y_anomalias_applebees.py](extraer_json_y_anomalias_applebees.py) | Dimension and event flattening and univariate employee screening |
| [variables_conjuntas_y_grafo_pos.py](variables_conjuntas_y_grafo_pos.py) | Joint discount–tip features, employee scores, approval pairs and discount-code reuse |
| [revision_y_confiabilidad_conjunta_pos.ipynb](revision_y_confiabilidad_conjunta_pos.ipynb) | Reliability checks and ranked investigation export |
| [EDA/](EDA/) | Optional exploration, store audits and notebook visualizations |
| [dashboard/](dashboard/) | Real-data application, CSV converter and offline copilot |
| [public-demo/](public-demo/) | Independent static site with fictional data and GitHub Pages instructions |
| [doc/](doc/) | Methodology and historical exploration reports |
| [data/dimensions/](data/dimensions/) | Input catalogs. This directory needs a privacy review before repository distribution. |
| [pyproject.toml](pyproject.toml), [uv.lock](uv.lock), [.python-version](.python-version) | Analytics dependencies, lockfile and Python 3.12 selection |

## Review the synthetic demo

Open the GitHub Pages link after deployment, or preview the packaged site from the repository root:

```powershell
python -m http.server 8000 --bind 127.0.0.1 --directory public-demo
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Explore the four tabs, click a chart bar to filter the ranking, and open the floating Audit Copilot. The public demo includes its own synthetic JSON and browser assets. GitHub Pages visitors need only a browser and the published URL. See the [publication guide](public-demo/README.md).

## Run the real-data dashboard

Authorized users can place the following four private exports in `processed/` and skip the analytical rerun.

| Required CSV | Row grain | Verified rows in the available export |
| --- | --- | ---: |
| `employee_joint_conformal_ranked.csv` | Eligible employee and store | 2,900 |
| `employee_joint_behavior_summary.csv` | Employee and store | 3,221 |
| `graph_collusion_dyads.csv` | Store, employee and approver | 14,889 |
| `graph_voucher_reuse_alerts.csv` | Store, business date and discount ID | 143,473 |

From the repository root in PowerShell:

```powershell
python .\dashboard\build_data.py
if ($LASTEXITCODE -eq 0) {
    python -m http.server 8000 --bind 127.0.0.1 --directory dashboard
}
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). The standard-library converter validates keys, profile joins, eligibility, flag counts and selection, then writes the ignored file `dashboard/data/results.json`. Rebuild it after replacing the CSVs. The browser loads it over HTTP. Use Ctrl+C to stop the local server before launching the other demo on the same port. See the [dashboard guide](dashboard/README.md) for controls and source limitations.

### Offline Audit Copilot

The floating **Audit Copilot** is a deterministic, rule-based assistant. It runs in browser JavaScript with no network calls beyond the dashboard's own static assets. It explains the rank, score, flags, qualifying store comparisons, amounts, approval pairs and possible audit follow-up. **Evidence and sources** shows the supporting fields and provenance. Approval records are linked by employee alias and store within the same snapshot. Voucher aggregates have no individual employee key, and the assistant cannot retrieve receipts or verify intent. Out-of-scope questions receive a limitation message. The project ships with no generative model or CrewAI integration.

## Reproduce the analytics pipeline

### Environment and private inputs

Use Python **3.12** as specified by `.python-version`, and `uv` with the checked-in lockfile. The analytics environment declares pandas, NumPy, SciPy, scikit-learn, Matplotlib, PyArrow, IPython, ipykernel and display. Use a Jupyter-capable editor with the project's `.venv` kernel and the repository root as the working directory for the main pipeline.

```powershell
uv sync --locked
```

The ingestion notebook expects the four JSON catalogs under `data/dimensions/` in the `employees`, `items`, `locations` and `revenue_centers` subdirectories, plus authorized POS extracts under `data/facts/`. Keep the original hierarchy and provide the `checks.json` files the notebook searches for recursively. Plan for a large SQLite database and intermediate outputs. Prior project documentation estimates about 20 GB for SQLite.

**Reproduction prerequisite.** The checked-in ingestion notebook creates `raw_json_records`, `fact_payments`, `fact_discounts` and `fact_voids`. It does not build `fact_checks` or `fact_check_items`. Supply the authorized, compatible SQLite database or obtain the upstream preparation that creates those tables. The historical `pipeline_preprocesamiento_applebees.ipynb` referenced in earlier reports is absent from this checkout.

### Execution order and outputs

1. Prepare the working copy of `restaurant_analytics.db` with `fact_checks` and `fact_check_items`. Run [dataload.ipynb](dataload.ipynb) if the raw and event tables still need to be built. It rebuilds payments, discounts and voids in the target database.
2. Run the univariate stage. It writes `dim_locations`, `dim_revenue_centers`, `dim_employees`, `dim_employee_jobs`, `fact_discounts_flat`, `fact_voids_flat` and `anomaly_employee_summary` under `processed/` as CSV and attempts Parquet exports.

   ```powershell
   uv run --locked python extraer_json_y_anomalias_applebees.py
   ```

3. Run the joint analysis. It writes `check_joint_discount_tip_features`, `employee_joint_behavior_summary`, `graph_collusion_dyads` and `graph_voucher_reuse_alerts` as CSV and attempts Parquet exports.

   ```powershell
   uv run --locked python variables_conjuntas_y_grafo_pos.py
   ```

4. Run [revision_y_confiabilidad_conjunta_pos.ipynb](revision_y_confiabilidad_conjunta_pos.ipynb). It reads the four joint outputs, preferring Parquet when present, and writes `processed/employee_joint_conformal_ranked.csv` and `processed/figures/03_confiabilidad_conjunta_fdr.png`. Keep the CSV and Parquet copies from the same run.
5. Generate the real dashboard snapshot as described above.

The optional exploratory notebooks use their own relative paths. `EDA/exploracion_inicial.ipynb` and `EDA/Applebees_EDA.ipynb` import `ijson`, which is absent from the core environment declaration. The notebook diagnostic queries legacy cleaned SQLite tables directly when a database is present. It is separate from the browser dashboard.

## Detection and interpretation

- **Univariate screening.** Employee-store profiles are screened on POS exceptions using within-store modified z-scores and extreme Tukey fences.
- **Joint discount–tip scoring.** Ticket joins use store, business date and check ID. Tip lift measures the signed difference from the non-discount tip baseline, with a store fallback. Zero or negative tip lift is not evidence of inflated tipping. The joint profile compares five metrics across eligible employees in the same store. Eligibility starts at 30 checks and 500 in estimated gross sales, in source units. The continuous risk score combines positive robust deviations with the amount of discounts and voids. It is not a fraud probability. Individual flags are separate from ranking and selection.
- **Approval and voucher analysis.** Employee–approver pairs expose event frequency, approval concentration and self-approvals. Discount-code reuse is grouped by store, business date and code, and scoring compares daily frequency within store and code. Routine activity can explain a high count.
- **Reliability and ranking.** The notebook runs arithmetic integrity and coverage checks, split-half temporal stability and synthetic injection. Its trimmed conformal step ranks profiles using the interpolated p-value and joint score, then compares the raw conformal p-value against the Benjamini–Hochberg thresholds at the exported ranks. The converter checks selection against interpolated p-values. Both checks returned the same 159-profile cutoff for the supplied export. Record any divergence when rebuilding with a different dataset.

### Verified results and limitations

- The four available CSVs were checked in memory. They contain **2,900 eligible profiles across 127 stores** and **159 prioritized profiles (5.48%)**. Among those prioritized, **49 had zero individual flags, 88 had one and 22 had two**. These are audit leads, not confirmed fraud.
- The validation notebook reports **AUC-ROC 0.9943 for synthetic injection**. This evaluation measures performance against constructed anomalies. It does not establish performance on real-world confirmed fraud.
- **FDR q = 0.10** is a methodological target. No empirical false discovery rate was measured. The available exports do not establish the assumptions needed for a guarantee.
- The four dashboard CSVs cannot verify unique transaction coverage, payment mix, currency, validation outcomes or individual receipts. An unusual score or financial amount should be checked against source records and store policy.

## Privacy and submission scope

`data/facts/`, `restaurant_analytics.db`, `processed/` and the generated real-dashboard JSON are excluded from Git. Masked aliases in the real dashboard are pseudonyms. A combination of store, rank, date, relationships and amounts can still identify or expose sensitive activity. Keep the real dashboard and its exports in an authorized environment.

**Repository sharing requires a privacy review.** The current Git index includes an employee catalog with personal fields. Existing notebooks also have saved output cells containing record-level or identity-related fields. Review those files, other operational material and existing Git history before sharing the full repository outside the authorized audience. Publish only the reviewed `public-demo/` files to the separate GitHub Pages repository.

See [data exclusions](GITIGNORE.md), the [historical exploration report](doc/reporte_de_hallazgos_y_arquitectura_pos.md), and the [methodology PDF](doc/Metodolog%C3%ADa%20de%20Detecci%C3%B3n%20de%20Anomal%C3%ADas%20y%20Arquitectura%20POS.pdf). The source code and verified CSVs take precedence over historical paths and results in those reports.

## Team

Ana Lidia Hernandez Diaz, Ana Laura Reyes Alvarez, and Sara Sofia Hernandez Diaz.
