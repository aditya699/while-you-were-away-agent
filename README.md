# While you were away

You come back from two weeks of holiday. What happened to your numbers, and why?

This agent watches a store's data hour by hour while you are gone. When something moves, it drills
down by region, product and channel, looks for the cause, and leaves you one page to read.

```
hourly data  ->  monitor  ->  drill down  ->  investigator  ->  your brief
                 what moved   where: West x   why: reads the     what to do
                              Headphones      change log         first
```

![The brief: refunds on toys are up and still going on, with the cause and what to do](docs/screenshot.jpg)

The monitor is plain Python and needs no AI and no API key. The investigator uses
[Claude Code](https://claude.com/claude-code) and your own plan.

## Run it

You need [uv](https://docs.astral.sh/uv/), on Windows, macOS or Linux.

```bash
git clone https://github.com/aditya699/while-you-were-away-agent
cd while-you-were-away-agent
uv sync
uv run python -m app.cli demo
```

This makes a fake US online store, replays two weeks in December, and writes `data/brief.html`. Open
it in your browser. The demo guesses causes with simple rules. For real explanations:

```bash
uv run python -m app.cli explain
```

Or open this folder in Claude Code (run `claude`), approve the `away` server, and ask: *"What
happened while I was away?"*

## What it catches

Seven things go wrong (or right) in the fake store:

| What happened | Where | The trap |
|---|---|---|
| An app release breaks payments | App | Another team changed something 10 minutes later |
| Headphones run out | West x Headphones | Tiny in the total |
| Ads hit their budget | Paid social | Overlaps with the stockout |
| Kitchen goes viral | Kitchen x Organic | Nobody logged a reason. It must say "not known" |
| A wrong price file | Northeast x Laptops | Orders go **up** |
| Visit counting breaks | Midwest | Sales are fine. Only the counting is wrong |
| A bad batch of toys | Toys | Still going on when you return |

And one that must **not** raise an alert: Christmas. Visits fall by half, as they did last year.

## Does it work?

We ran the monitor on five fake stores with different random numbers:

| | Result |
|---|---|
| Incidents found, in the right slice | **35 / 35** |
| Extra alerts during the holiday | **0** |
| False alarms in 41 quiet days, per store | **0** |
| Time to notice | 3 hours in the middle case, 12 at worst |

One of the five gave four extra alerts on Christmas Eve at first. We widened the margin on holidays,
then ran three new stores to check it.

- **The holiday list matters most.** Without it, the same monitor raises 120 extra alerts.
- **Finding the cause is harder.** Blaming the nearest change in time gets 4 of 7 right. In one trial,
  Claude Haiku got 7 of 7 from the same evidence. That trial gave it the tool output as files, not
  through `explain`. Score it yourself with `uv run python -m app.cli eval --model haiku`.

The store is fake and we planted the incidents, so real data will be messier. See
[every score](evals/results.json).

## Learn it

- **[docs/guide.md](docs/guide.md)**: how each piece works, your own data, and hourly alerts
- **[docs/resume.md](docs/resume.md)**: CV bullets and interview questions

```
app/config.yaml       metrics, dimensions, holidays  <- start here
app/detect.py         finds what moved, and where    <- then here
app/cube.py           what "expected" means
app/investigate.py    finds out why
app/mcp_server.py     the three tools the agent gets
app/results.py        the numbers behind each incident
app/brief.py          writes the page (brief.html)
app/simulate.py       makes the fake store
evals/                the planted incidents, scores
```

Run the tests with `uv run pytest`.

## Know the limits

- **A cause is a good guess, not proof.** A change close in time that could reach that slice is a
  suspect. Check it before you blame a team.
- **It only knows what is written down.** No change log, no causes.
- **Two problems in one slice at the same time** look like one incident.
- **It needs history**: eight normal weeks, and last year for each holiday.
- **The `explain` command is new.** Its parts are tested, but the full run through Claude Code has not
  been checked yet. Cursor is not tested either.

MIT licence. Harbor Lane and all its data are fictional.
