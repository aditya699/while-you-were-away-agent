# How it works

## 1. What is "expected"?

`app/cube.py` asks what this hour normally looks like: the same hour of the week, averaged over the
last eight weeks. Tuesday at 3 pm is compared with earlier Tuesdays at 3 pm.

Holidays need two extra steps:

- They are left out of the average, so Black Friday does not make a normal Friday look bad.
- On a holiday, the average is scaled by how far **the same holiday** moved the numbers last year. As
  no two years are the same, a change must also be bigger (30%, not 12%) before it is reported.

## 2. What moved, and where?

`app/detect.py` looks at every metric in every slice: the whole store, West, Headphones, West x
Headphones, West x Headphones x App, and so on. Each slice gets a score for how surprising it is.

The highest score is the place to look, and this is the drill-down:

- Too wide (all of West): normal products water the problem down, so the score drops.
- Too narrow (West x Headphones x App): it leaves out part of the problem, so the score drops.
- Just right: the highest score.

This is a **scan statistic**, first used to find outbreaks of disease on a map.

Then the monitor covers the incident with expected numbers and searches again. That is how it finds a
small stockout behind a large ad problem, and how this week's incident stays out of next week's
"expected".

It must see a problem two hours in a row before it alerts, and it never looks ahead. A test checks
that.

## 3. Why?

`app/investigate.py` gives Claude three tools and no others:

| Tool | What it does |
|---|---|
| `incidents` | Every incident, with all the metrics in its slice |
| `drill` | Splits a metric by region, product or channel |
| `change_log` | What the teams wrote, in their own words |

All metrics matter, not only the one that moved. If visits fall 60% and orders do not, you did not lose
customers. You lost the counting.

Code checks the reply: every incident must be there, the change must exist, and it must come before
the incident.

# Use your own data

1. Make `data/store.duckdb` with one row per hour and slice, in a table called `facts`:

   ```sql
   create table facts as
   select date_trunc('hour', ordered_at) as hour, region, product, channel,
          ... as sessions, ... as attempts, ... as orders, ... as revenue, ... as refunds
   from read_parquet('my_data/*.parquet')
   group by all;
   ```

   `attempts` means payments started. If you do not track it, use `orders`.

2. Add a table `change_log (id text, time timestamp, team text, note text)`. Releases, campaigns, price
   changes and stock notes are a good start. It may be empty.

3. Edit `app/config.yaml`: your company, your dimension names, and your holidays, with last year's dates
   as well. Keep three dimensions and the five measures: the brief uses them. Keep each dimension
   under about 20 values, and group the rest as "Other".

4. Run it for your own dates:

   ```bash
   uv run python -m app.cli run --from "2026-12-12" --to "2026-12-26"
   uv run python -m app.cli explain
   ```

Too many alerts? Raise `min_score` or `min_effect`. Too slow to notice? Lower them.

# Get an alert every hour

Refresh `facts` every hour, then run this after it, from cron or Task Scheduler:

```bash
WEBHOOK_URL=https://hooks.slack.com/... uv run python -m app.cli run --from "2026-12-12" --to "2026-12-26" --alert
```

It reads the period again from the start, so there is no state to lose. It posts only what it found in
the newest hour of data. Make sure that hour is complete, or it will look like a crash in sales.

# Now make it yours

- Add a holiday or a sale of your own to the config, and to `EVENTS` in `app/simulate.py`.
- Plant a new incident in `evals/planted.yaml`, and see if it is found.
- Read the change log from GitHub releases or a Slack channel.
- Email the brief on the morning you are back.
