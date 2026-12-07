# Local data and Git exclusions

The root [ignore rules](.gitignore) and [dashboard rules](dashboard/.gitignore) keep generated and private analysis assets out of new Git additions. Ignore rules do not remove files already in Git or its history.

| Location | Role |
| --- | --- |
| `data/facts/` and `data/fact/` | Private transaction JSON. The current notebook searches `data/facts/` for `checks.json`. |
| `restaurant_analytics.db` and SQLite sidecars | Large local working database. The current ingestion notebook populates raw records and three event tables. Obtain an authorized database or upstream preparation for `fact_checks` and `fact_check_items`. |
| `processed/` | Private derived tables, the ranked CSV and validation figures. See the [pipeline execution order](README.md#execution-order-and-outputs) for producers. |
| `dashboard/data/results.json` | Private browser snapshot generated from four CSVs by [build_data.py](dashboard/build_data.py). It still contains potentially identifying operational combinations. |
| `dashboard/dashboard_auditoria_pos_v2.html` and `dashboard/preview-data.js` | Excluded local legacy assets. They are unnecessary for the final dashboard. |
| `public-demo/data/demo-results.json` | Synthetic fixture intended for the reviewed [public demo](public-demo/README.md). |

The [employee catalog](data/dimensions/employees/employees.json) is already in Git and contains personal fields. Notebook outputs also require review. Do not share the full repository publicly until the team reviews the source files, retained outputs and Git history. Keep downloaded real-data CSVs private. GitHub Pages should receive only the reviewed synthetic site files.
