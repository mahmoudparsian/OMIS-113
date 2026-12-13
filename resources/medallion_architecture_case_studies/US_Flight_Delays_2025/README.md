# US Flight Delays 2025: Medallion Architecture Driven by Business Rules

Every US domestic flight reported by the airlines in 2025: **7,001,619 flights**, 40 columns, 12 monthly CSV files.
One Marimo notebook builds a complete warehouse from them, **Bronze → Silver → Gold (star schema) → OLAP**, and every
step is driven by **7 business rules** written down *before* any data is loaded.

> **Why business rules first?** A Medallion pipeline without business rules is just "cleaning" that nobody can audit.
> Each rule below says what a valid flight is or how the business measures flights; the notebook enforces each one in
> exactly one layer and proves it with a check query.

## The 7 business rules

| BR | Business rule | Layer | 2025 result |
|---|---|---|---|
| **BR-1** | One row = one scheduled flight leg (date + carrier + flight number + origin + destination + scheduled departure); a second copy is a duplicate | 🥈 Silver | 0 incomplete keys, 0 duplicates |
| **BR-2** | Every flight has exactly one outcome (Completed, Diverted, Cancelled); a cancelled flight has a reason code A–D; a completed flight has an arrival | 🥈 Silver | 1 flight rejected (YX 5859, JFK → MVY, 2025-09-06) |
| **BR-3** | A flight is late when it arrives 15+ minutes late; the on-time rate counts completed flights only (US DOT definition) | 🥇 Gold | on-time rate 77.69% |
| **BR-4** | A late flight's five delay causes add up to its arrival delay | 🥈 Silver flag → 🥇 Gold | 14 flights flagged, totals still reconcile |
| **BR-5** | Delays over 24 hours are kept but flagged | 🥈 Silver | 643 flights flagged |
| **BR-6** | Every carrier and airport maps to reference data; an unknown code goes to the dimension's Unknown member (key `-1`), never dropped | 🥇 Gold | 14 carriers, 352 airports, 0 unknown |
| **BR-7** | Every flight is accounted for: Bronze = valid + flagged + rejected + duplicates, and Gold matches the source month by month | 🥉 Bronze → 🥇 Gold | difference 0 |

Each flight that breaks a rule gets one of four fates: **valid**, **flagged** (kept, with a flag column),
**rejected** (moved to `silver.flights_rejected` with a `reject_reason`), or **duplicate** (removed and counted).

## Get the data: automatic

The data is **not** in this repository (1.4 GB of CSV files). On its first run the notebook downloads
`flight_delays_2025.zip` (244 MB, 12 monthly CSV files; details: [`data_source/README.md`](data_source/README.md)) from

```text
https://mapreduce4hackers.com/data/us_flight_delays_2025/flight_delays_2025.zip
```

into `data_cache/` next to the notebook. Every later run reuses that copy (no internet needed). The CSV files are never
unzipped: DuckDB's `zipfs` community extension reads them straight out of the ZIP. To download again, delete `data_cache/`.

## Run the notebook

From this folder:

```bash
marimo edit medallion_star_schema_olap-v3.py
```

| Stage | Schema | What happens |
|---|---|---|
| Business Rules Catalog | | BR-1 … BR-7, each with its layer and the fate of a violating row |
| 0. Raw | (the ZIP) | list the 12 files, look at raw rows |
| 1. Bronze | `bronze` | load every row as text + lineage (`_source_file`, `_ingested_at`); **BR-7** check 1 |
| 2. Silver | `silver` | technical standards (types, trimming), then **BR-1**, **BR-2**, **BR-4**, **BR-5**; **BR-7** check 2 |
| 3. Gold | `ref`, `gold` | reference data, 4 dimensions + `fact_flights` (**BR-3**, **BR-4**, **BR-6**); **BR-7** check 3 |
| 4. OLAP | `gold` | 15 queries: star joins, `ROLLUP`, `CUBE`, `GROUPING SETS`, window functions; each shows its result table and a chart |
| 5. Demo console | `gold` | dropdowns and a slider to slice the star schema live |
| 6. Exercises | all | 6 exercises across the layers |

The notebook writes a DuckDB database, `flights_dw.duckdb`, into this folder (about **3.3 GB**: Silver keeps each
step as its own table so you can inspect it). Running the whole notebook again rebuilds everything with the same
results. Delete the file when you are done.

Every chart comes from [`plot_helpers.py`](plot_helpers.py) (matplotlib), so each OLAP cell shows only its SQL, the result
table and one chart call; keep `plot_helpers.py` in the same folder as the notebook.

**Packages:** the course install (`"duckdb>=2.0" pandas marimo matplotlib`).

## Data traps worth knowing

- Cancelled and diverted flights have `NULL` arrival columns (`ArrDelay`, `ArrDel15`, …); one more flight
  (YX 5859 JFK → MVY, 2025-09-06) is neither cancelled nor diverted and has no arrival either: BR-2 rejects it.
- 4,285 cancelled flights have a departure-delay flag and 693 a taxi-out time: use flights that departed for departure measures.
- The five delay-cause columns are filled exactly when `ArrDel15 = 1`, except 14 Southwest flights with all causes 0 (BR-4).
- Empty CSV fields arrive in Bronze as `NULL`, not as `''`.
- `CRSDepTime` is text `'hhmm'`; `'2400'` means midnight.
- Route EWR → OGG is reported with two distances (4,903 and 4,904 miles).

---
*OMIS-113 — Data Warehousing — Spring 2027*
