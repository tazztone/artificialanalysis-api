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
