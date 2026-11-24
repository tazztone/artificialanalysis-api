# Artificial Analysis Free-Tier Charts

Local Python 3.14 (stdlib-only) pipeline to sync [Artificial Analysis](https://artificialanalysis.ai/) v2 free-tier language model benchmarks on demand and build an interactive Plotly dashboard.

## Setup

Add your API key to `.env`:

```env
AA_API_KEY=aa_your_key_here
```

## Usage

1. Sync free-tier language model data (`~4` requests per sync out of `100/24h` quota):

```bash
python3 sync.py
```

2. Build interactive charts (offline from `data/language_models.json`):

```bash
python3 build_charts.py
```

3. Open `dist/charts.html` in a browser.

## Dashboard Controls

- **Quick Jump Nav & Collapsible Toolbar**: Sticky section jump bar (`Cost/Task`, `Wait Time`, `Blended Price`, `Capabilities`, `Timeline`, `Latency & Cache`, `Model Table`), grouped `Filter` / `Display` / `Presets` controls, live plotted/total model badge, and `Hide Filters` toggle.
- **Creator / Date / Min II / Search**: Filter models by creator, release date, minimum Intelligence Index (`All II`, `20+`, `35+`, `50+`), or live name/creator search highlight (including Timeline).
- **Active Filter Chips**: Removable `[× ...]` chips below the toolbar for active creator, date, Min II, search, preset, excluded providers, and individually hidden models.
- **X Scale / Include $0 / Pareto only**: Toggle log vs. linear X-axis, `$0` model inclusion on cost charts (`$0` log-floor tick shown when `$0` models are present), and `Pareto only` focus mode (dims non-frontier models). Speed colorscale is clamped to p5–p95 so outliers don't compress the majority.
- **Wait metric**: Switch between `TTFAT (s)` and `Est. 500-tok (s)` (`TTFAT + 500 / output_tps`).
- **Color mode**: Switch between `Speed (tok/s)` plasma scale (clamped p5–p95) and `Creator + Family Lines` (up to 9 creators + reasoning-effort family trajectories with high-contrast distinct lab hues and matching provider swatches). Timeline uses the same colors.
- **Model lines**: Checkbox that draws creator-colored reasoning-effort connector lines in `Speed` mode with a clickable creator legend, keeping plasma tok/s dot fills.
- **Pinned Inspector & Click Actions**: Hovering shows details in a fixed-height inline bar (no layout jump); clicking a point in `Cost`, `Wait`, `Blended`, or `Timeline` pins the inspector (and preserves family highlight on unhover) with inline `Hide model`, `Only <creator>`, `Search family`, and `Unpin` buttons (`Unpin`, `Esc`, or filter change clears).
- **Hover Family Highlighting**: Hovering any model dot in Charts 1–3 highlights its model family via a direct SVG overlay, labels effort levels (`L`, `M`, `H`, `Xh`, `Max`), dims unrelated families, background lines, and static labels, and connects its reasoning-effort levels in order.
- **URL Hash Persistence**: Active filters, display toggles, and provider/model exclusions sync to the URL hash (`#...`) so views survive page refresh and can be shared.
- **Presets & Exclusions**: Choose built-in presets (`Top Frontier Labs`, `Big 3 US Labs`, `Challenger Labs`, `Reasoning Frontier`, `Paid Frontier`) or open `Filter Providers / Models` for a searchable provider list with model counts and color swatches, preset-masked indicators, comma-separated model/creator exclusions, and custom presets saved in `localStorage`.
- **Sortable Comparison Table & CSV Export**: Scrollable filtered model table (paginated at 100 rows with `Show all` expansion) with sortable columns (nulls sorted last), click-to-search model names, per-row `Hide` buttons, and `Export CSV`.
- **Labels / Theme & Shortcuts**: Choose `Families (auto)` (family-first multi-anchor tethered leader-line labels with creator color borders), `All Pareto`, or `Off` labels, and `Dark` or `Light (AA)` theme (persisted in `localStorage`). Press `/` to focus Search and `Esc` to unpin inspectors.

## Tests

Offline test suite (uses synthetic fixtures, zero API quota):

```bash
python3 -m unittest test_pipeline.py -v
```

## Free-Tier API Notes

- Uses `GET /api/v2/language/models/free?page=N` (all pages fetched and deduplicated locally).
- `performance_v3.time_per_task_seconds` and `GET /api/v2/language/models` require a Pro plan; free-tier charts substitute `performance_v3.mean_output_tokens_per_second` and `performance_v3.mean_time_to_first_answer_token_seconds`.
- Zero-cost models (`$0`) are separated cleanly on log-scale cost charts rather than dropped.

## Attribution

Data sourced from [Artificial Analysis](https://artificialanalysis.ai/).
