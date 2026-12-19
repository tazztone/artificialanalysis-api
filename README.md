# Artificial Analysis Free-Tier Charts

Modular TypeScript + Vite frontend paired with a Python stdlib sync pipeline to fetch [Artificial Analysis](https://artificialanalysis.ai/) v2 free-tier language model benchmarks on demand and build a single self-contained Plotly dashboard.

## Setup

Add your API key to `.env`:

```env
AA_API_KEY=aa_your_key_here
```

Install frontend dependencies once:

```bash
npm install
```

## Usage

1. Build the single-file HTML template (`dist/index.html`):

```bash
npm run build
```

2. Sync free-tier language model data (`~4` requests per sync out of `100/24h` quota):

```bash
python3 sync.py
```

3. Inject synced data into `dist/charts.html` (offline from `data/language_models.json`):

```bash
python3 build_charts.py
```

4. Open `dist/charts.html` in a browser.

## Dashboard Controls

- **Quick Jump Nav & Collapsible Toolbar**: Sticky section jump bar (`Cost/Task`, `II × Cost × Time`, `Wait Time`, `Blended Price`, `Capabilities`, `Timeline`, `Latency & Cache`, `Model Table`; single-row scrollable on narrow viewports), grouped `Filter` / `Display` / `Presets` controls (collapsed by default on viewports `≤ 768px`), live filtered/total/plotted model badge, and `Hide Filters` toggle.
- **Creator / Date / Min II / Search**: Filter models by creator, release date, minimum Intelligence Index (`All II`, `20+`, `35+`, `50+`, `55+`, `60+`), or live name/creator search highlight (including Timeline).
- **Active Filter Chips**: Removable `[× ...]` chips below the toolbar for active creator, date, Min II, search, preset, excluded providers, and individually hidden models.
- **X Scale / Include $0 / Pareto only**: Toggle log vs. linear X-axis, `$0` model inclusion on cost charts (default off; `$0` log-floor tick shown when enabled and `$0` models are present), and `Pareto only` focus mode (dims non-frontier models; uses 3D `II × Cost × Time` Pareto on `II × Cost × Time`). Speed and Time colorscales are clamped to p5–p95 so outliers don't compress the majority.
- **II × Cost × Time Chart**: Dedicated `Intelligence Index vs. Cost per Task` view colored by the selected `Time` metric (reversed log plasma, or `Creator`), highlighting the 2D `II × Cost` frontier, 3D `II × Cost × Time` Pareto models, and the top-left `Sweet Spot`.
- **Time metric**: Switch between `E2E Response (s)` (`median_end_to_end_response_time_seconds`, default when present; auto-falls back to `Est. Task Gen* (s)` when API omits E2E values), `Est. Task Gen* (s)` (`(cost_per_task / price_1m_output) ÷ output_tps` output-equivalent upper-bound proxy), `TTFAT (s)`, and `Est. 500-tok (s)` (`TTFAT + 500 / output_tps`).
- **Color mode**: Switch between `Speed (tok/s)` plasma scale (clamped p5–p95), `Time (selected)` reversed log plasma scale (colored by selected Time metric on cost charts, or `Cost/Task` on Wait Time), and `Creator + Family Lines` (up to 9 creators + reasoning-effort family trajectories with high-contrast distinct lab hues and matching provider swatches). Timeline uses the same colors.
- **Model lines**: Checkbox (default on) that draws creator-colored reasoning-effort connector lines in `Speed` mode with a clickable creator legend, keeping plasma tok/s dot fills.
- **Pinned Inspector & Click Actions**: Hovering shows details in a fixed-height inline bar (no layout jump); clicking a point in `Cost`, `Wait`, `Blended`, or `Timeline` pins the inspector (and preserves family highlight on unhover) with inline `Hide model`, `Only <creator>`, `Search family`, and `Unpin` buttons (`Unpin`, `Esc`, or filter change clears).
- **Hover Family Highlighting**: Hovering any model dot in Charts 1–3 highlights its model family via a direct SVG overlay, labels effort levels (`L`, `M`, `H`, `Xh`, `Max`), dims unrelated families, background lines, and static labels, and connects its reasoning-effort levels in order.
- **URL Hash Persistence**: Active filters, display toggles, theme (`#theme=light`), and provider/model exclusions sync bidirectionally with the URL hash (`#...`, including Back/Forward via `hashchange`) so views survive page refresh and can be shared.
- **Presets & Exclusions**: Choose built-in presets (`Top Frontier Labs`, `Big 3 US Labs`, `Challenger Labs`, `Reasoning Frontier`, `Paid Frontier`) or open `Filter Providers / Models` for a searchable provider list with model counts and color swatches, preset-masked indicators, comma-separated model/creator exclusions, and custom presets saved in `localStorage`.
- **Sortable Comparison Table & CSV Export**: Scrollable filtered model table (paginated at 100 rows with `Show all` expansion, sticky `Model` column) with mouse/keyboard-sortable columns (`Enter`/`Space`, `aria-sort`, `scope="col"`) including `E2E` (auto-hidden when API omits E2E values), `Out-Equiv Tok`, and `Est. Gen*` (nulls sorted last), click-to-search model names (scrolls to `Cost/Task`), per-row `Hide` buttons with model-specific `aria-label`, and `Export CSV`.
- **Labels / Theme & Shortcuts**: Choose `Families (auto)` (family-first multi-anchor tethered leader-line labels with creator color borders), `All Pareto`, or `Off` labels, and `Dark` or `Light (AA)` theme (persisted in `localStorage`). Press `/` to focus Search and `Esc` to unpin inspectors.

## Hosting (GitHub Pages)

[`.github/workflows/pages.yml`](.github/workflows/pages.yml) runs TypeScript typechecking, Vitest tests, Vite single-file build, offline Python tests, syncs fresh data, injects it into `dist/charts.html`, copies it to `dist/index.html` (`chmod 644`), and deploys `dist/` to GitHub Pages without committing `data/` or `dist/`.

1. Add repository secret `AA_API_KEY` under **Settings → Secrets and variables → Actions**.
2. Set **Settings → Pages → Source** to **GitHub Actions**.
3. Both `/` and `/charts.html` are served at `https://<owner>.github.io/<repo>/`.

- **Triggers**: weekly schedule (Mondays `06:00 UTC`, `0 6 * * 1`), `push` to `master`, and manual `workflow_dispatch`.
- **Guards**: runs frontend and Python tests before spending API quota, asserts synced `count > 0` before replacing the live site, and sets `timeout-minutes: 5` on each job.
- **Note**: GitHub pauses scheduled workflows after 60 days without repository commits; re-enable in the Actions tab if paused.
- **ToS note**: Artificial Analysis Free API terms restrict Free tier data to internal use only; keep that in mind before publishing a public repo/site.

## Tests

Frontend tests (Vitest + jsdom) and typecheck:

```bash
npm run typecheck
npm test
```

Offline Python pipeline tests (uses synthetic fixtures, zero API quota):

```bash
python3 -m unittest test_pipeline.py -v
```


## Free-Tier API Notes

- Uses `GET /api/v2/language/models/free?page=N` (all pages fetched and deduplicated locally).
- `performance_v3.time_per_task_seconds` and `GET /api/v2/language/models` require a Pro plan; free-tier charts substitute `performance.median_end_to_end_response_time_seconds`, `Est. Task Gen* (s)` (`(cost_per_task / price_1m_output) ÷ output_tps` output-equivalent upper-bound proxy), `performance_v3.mean_output_tokens_per_second`, and `performance_v3.mean_time_to_first_answer_token_seconds`.
- Zero-cost models (`$0`) are separated cleanly on log-scale cost charts rather than dropped.

## Attribution

Data sourced from [Artificial Analysis](https://artificialanalysis.ai/).
