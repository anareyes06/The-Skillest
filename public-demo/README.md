# The-Skillest | Public demonstration

This standalone GitHub Pages site shows the dashboard, its charts and filters, CSV exports, and the offline rule-based Audit Copilot with **synthetic data only**. The browser loads a bundled JSON file through a relative path. Visitors need only the published URL and a browser.

## Included files

| Path | Purpose |
| --- | --- |
| [index.html](index.html) | Dashboard and public demonstration notice |
| [dashboard.css](dashboard.css) | Responsive styling and animations |
| [dashboard.js](dashboard.js) | Charts, filters, navigation and synthetic CSV export |
| [audit-copilot.js](audit-copilot.js) | Browser-only deterministic rules and synthetic evidence citations |
| [data/demo-results.json](data/demo-results.json) | 48 fictional profiles in 6 fictional stores, 12 example priorities, 60 approval pairs and 72 store-day-code rows |
| [.nojekyll](.nojekyll) | Serves the static files unchanged under GitHub Pages |
| `README.md` | Preview and publication instructions |

The fixture was constructed independently of the real outputs. Employee aliases, stores, codes, dates, scores and amounts are fictional. The scripted ranking illustrates the review workflow. No conformal calibration, real findings or validation statistics are published. CSV downloads carry a synthetic dataset marker. The copilot cites the synthetic fixture.

## Preview locally

Run this from the main repository root:

```powershell
python -m http.server 8000 --bind 127.0.0.1 --directory public-demo
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Try a chart filter, inspect a case, export a CSV, then open the floating copilot and ask for an executive overview. This local preview uses Python only to serve the files. The published application has no Python, database, package or API requirement for visitors.

## Publish after approval

1. Confirm that the team approves public use of the presentation name and design.
2. Create a separate GitHub repository. Copy **only the contents of this directory** to its root, including `.nojekyll` and `data/`.
3. After approval, push those files to `main`. In **Settings > Pages**, choose **Deploy from a branch**, select **main** and **/ (root)**, then save.
4. Open the URL displayed in **Settings > Pages**. Test the four tabs, a CSV export and the copilot before sharing the link.

The real dashboard, input catalogs, transaction records, private outputs, Git history and database stay outside the demo repository.
