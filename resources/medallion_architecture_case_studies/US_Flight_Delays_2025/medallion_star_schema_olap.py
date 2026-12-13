import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import duckdb
    import plot_helpers as ph  # every chart's matplotlib code lives in plot_helpers.py

    return duckdb, mo, ph


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    # 🏛️ Data Warehousing & Medallion Architecture with DuckDB + Marimo

    **Audience:** Data Warehousing students
    **Dataset:** 2025 US Flight Delays (`flight_delays_2025.zip`, downloaded once into `data_cache/`: 12 monthly CSV files, 7,001,619 flight records, 40 raw columns)
    **Target Warehouse:** Persistent DuckDB Database (`flights_dw.duckdb`) organized into `bronze`, `silver`, `ref`, and `gold` schemas.

    > **Business rules come first.** A Medallion pipeline is only as trustworthy as the rules it enforces. Before we load a
    > single row we write down **7 business rules (BR-1 … BR-7)**. Every Bronze, Silver and Gold step below says which rule it
    > implements, and every rule ends with a **check query** that shows how many 2025 flights it caught.

    ---

    ### How This Notebook Is Structured
    1. **Setup & Database Connection:** Connect to persistent `flights_dw.duckdb`, download the ZIP once into `data_cache/` (first run only), and load DuckDB's `zipfs` extension so we read directly from the ZIP without unzipping to disk.
    2. **Business Rules Catalog (BR-1 … BR-7):** The rules, the layer that enforces each one, and what happens to a flight that breaks it.
    3. **Stage 0 — Raw Archive Inspection:** Inspect the contents and schema of the ZIP in place (read-only discovery).
    4. **Stage 1 — Bronze Layer (`bronze` schema):** As-received ingestion (`all_varchar=true`) plus lineage (`_source_file`, `_ingested_at`). Implements **BR-7** (Bronze part).
    5. **Stage 2 — Silver Layer (`silver` schema):** Technical standards (types, trimming), then **BR-1**, **BR-2**, **BR-4**, **BR-5**, and the Silver part of **BR-7**.
    6. **Stage 3 — Gold Layer (`ref` + `gold` schemas, Star Schema + ER Diagram):** Reference data and conformed dimensions (**BR-6**), the fact table with the business measures (**BR-3**, **BR-4**), and the final reconciliation (**BR-7**).
    7. **Stage 4 — OLAP Analytics (15 Pure SQL Queries):** 5 Basic, 5 Intermediate, and 5 Intermediate+ OLAP queries (`ROLLUP`, `CUBE`, `GROUPING SETS`, CTEs, and Window Functions), all using the BR-3 definitions.
    8. **Stage 5 — Live Classroom Demo Console:** Interactive slice-and-dice controls querying the Gold Star Schema live.
    9. **Stage 6 — Lab Exercises & Self-Check Queries:** 6 hands-on exercises across Bronze, Silver, Gold Star Schema, and OLAP.
    """)
    return


@app.cell
def _(duckdb):
    # Persistent Data Warehouse file on disk
    con = duckdb.connect("flights_dw.duckdb")
    return (con,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ### ⚙️ Environment Setup: Get the Data, Enable Direct ZIP Reading (`zipfs`)
    * **Medallion Stage:** Infrastructure / Ingestion Prep (the **landing zone**)
    * **Where the data comes from:** the 244 MB archive `flight_delays_2025.zip` (12 monthly CSV files) at
      `https://mapreduce4hackers.com/data/us_flight_delays_2025/flight_delays_2025.zip`. The first run downloads it **once** into
      `data_cache/` (git-ignored); every later run reuses that copy, so the notebook also works offline.
    * **Why read inside the ZIP:** raw vendor drops often arrive as compressed archives. Rather than unzipping 1.4 GB of CSVs
      onto local storage, DuckDB's `zipfs` community extension lets SQL read directly inside the archive via the `zip://` protocol.
    """)
    return


@app.cell
def _(duckdb):
    import zipfile
    from pathlib import Path

    ZIP_URL = "https://mapreduce4hackers.com/data/us_flight_delays_2025/flight_delays_2025.zip"
    zip_path = Path("data_cache") / "flight_delays_2025.zip"

    if not zip_path.exists():
        # download once; the .part name means a broken download is never mistaken for the real file
        zip_path.parent.mkdir(exist_ok=True)
        _part = zip_path.with_name(zip_path.name + ".part")
        # DuckDB downloads over HTTPS with its own certificates
        # (Python's urllib often fails on macOS with CERTIFICATE_VERIFY_FAILED)
        _dl = duckdb.connect()
        _blob = _dl.execute("SELECT content FROM read_blob(?)", [ZIP_URL]).fetchall()
        _dl.close()
        _part.write_bytes(_blob[0][0])
        _part.rename(zip_path)

    with zipfile.ZipFile(zip_path) as _zf:
        _csv_files = [_n for _n in _zf.namelist() if _n.endswith(".csv")]
    assert len(_csv_files) == 12, f"expected 12 CSV files in {zip_path}, found {len(_csv_files)}"
    data_ready = True
    print(f"{zip_path}: {zip_path.stat().st_size:,} bytes, {len(_csv_files)} CSV files")
    return (data_ready,)


@app.cell
def _(con, data_ready, mo):
    assert data_ready
    _setup = mo.sql(
        """
        INSTALL zipfs FROM community;
        LOAD zipfs;
        """,
        engine=con,
    )
    zip_ready = True
    return (zip_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ## 📜 BUSINESS RULES CATALOG (BR-1 … BR-7)

    A **business rule** is a statement a business owner (here: the airline-operations analytics team) can read and sign.
    It says what a *valid flight* is and how the business *measures* flights. Each rule is enforced in exactly one place
    and ends in one of four fates for a row: **valid**, **flagged** (kept, with a flag column), **rejected** (moved to a
    reject table with a `reject_reason`), or **duplicate** (removed and counted).

    | BR | Business rule (plain English) | Layer | Enforced by | Fate of a violating row |
    |---|---|---|---|---|
    | **BR-1** | **One row = one scheduled flight leg**, identified by flight date + carrier + flight number + origin + destination + scheduled departure time. Every part of this key must be present. A second copy of the same leg is a duplicate. | 🥈 **Silver** | `silver.flights_unique` | key incomplete → **rejected**; second copy → **duplicate** (removed, counted) |
    | **BR-2** | **Every flight has exactly one outcome:** Completed, Diverted, or Cancelled. A cancelled flight carries a reason code A–D; a flight that was not cancelled carries none; a completed flight must have an arrival. | 🥈 **Silver** | `silver.flights_rejected` | **rejected** |
    | **BR-3** | **On-time performance (US DOT definition):** a flight is *late* when it arrives **15 minutes or more** after its scheduled arrival. The on-time rate counts **completed flights only**; cancellations and diversions are reported as their own rates. (Departures: late = departs 15+ minutes late, over flights that departed.) | 🥇 **Gold** | measures `completed_count`, `departed_count`, `arr_del15_count` in `gold.fact_flights` | (a definition: every KPI uses the same denominator) |
    | **BR-4** | **Delay causes explain the delay:** for a late flight, the five cause minutes (carrier, weather, NAS, security, late aircraft) add up to its arrival delay minutes. | 🥈 **Silver** (flag) → 🥇 **Gold** (measure) | `is_cause_unattributed`, `unattributed_delay_min` | **flagged**; the missing minutes are reported as "unattributed" so totals still add up |
    | **BR-5** | **Extreme delays are real but rare:** a flight that arrives **more than 24 hours (1,440 min)** late is kept and counted in every KPI, but flagged so analysts can see or exclude it on purpose. | 🥈 **Silver** | `is_extreme_delay` | **flagged** (KPIs unchanged) |
    | **BR-6** | **Every carrier and airport maps to reference data** (carrier name and segment; airport city, state, and US Census region; PR, VI, TT → "US Territories"). A code with no reference entry is **kept**, linked to the dimension's **Unknown** member (key `-1`), never silently dropped. | 🥇 **Gold** | `ref.*` tables, `LEFT JOIN` + `COALESCE(key, -1)` in `gold.fact_flights` | linked to key **-1** |
    | **BR-7** | **Every flight is accounted for:** each monthly file holds only its own month; Bronze rows = valid + flagged + rejected + duplicates; Gold fact rows = Silver rows; monthly flight and cancellation totals in Gold equal the source files. | 🥉 **Bronze** → 🥈 **Silver** → 🥇 **Gold** | 3 reconciliation checks | pipeline **stops** for investigation |

    **Not business rules — technical standards.** Casting text to types, trimming spaces, upper-casing codes, reading `2400`
    (BTS's way of writing midnight) as hour 0: an engineer decides these, no business owner signs them. They live in one
    Silver step (`silver.flights_typed`) before the rules run.

    **Rule order in Silver** (the course order): standardize → **BR-1** dedup → **BR-2** reject → **BR-4/BR-5** flag → enrich.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ## 📦 STAGE 0: RAW LAYER (`data_cache/flight_delays_2025.zip`)
    * **Medallion Stage:** **RAW** (Landing Zone — Immutable Source Archive)
    * **What is happening:** We query the archive directory via `glob('zip://data_cache/flight_delays_2025.zip/*.csv')` to verify all 12 monthly CSV files before ingesting a single row.
    * **Data Warehousing Principle:** Never modify raw landing files. Always audit file counts and completeness before loading into Bronze.
    """)
    return


@app.cell
def _(con, mo, zip_ready):
    assert zip_ready
    raw_archive_files = mo.sql(
        """
        SELECT
            ROW_NUMBER() OVER (ORDER BY file) AS file_index,
            file AS archive_member_path
        FROM glob('zip://data_cache/flight_delays_2025.zip/*.csv')
        ORDER BY file;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🔍 Raw Step 0.2: Inspect Raw CSV Header & Sample Rows Directly from ZIP
    * **Medallion Stage:** **RAW** (Schema-on-Read Discovery)
    * **What is happening:** We preview 10 rows of `flight_delays_2025_01.csv` with `all_varchar=true` to see the exact unparsed strings: `HHMM` times with leading zeros (`"0659"`), decimals for flags (`"1.00"`), and empty fields (`CancellationCode`, the five delay-cause columns), which DuckDB reads as `NULL`.
    * **Data Warehousing Principle:** Discovering formatting quirks before typing prevents silent type-casting failures later.
    """)
    return


@app.cell
def _(con, mo, zip_ready):
    assert zip_ready
    raw_sample = mo.sql(
        """
        SELECT *
        FROM read_csv(
            'zip://data_cache/flight_delays_2025.zip/flight_delays_2025_01.csv',
            all_varchar = true,
            header = true
        )
        LIMIT 10;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ## 🥉 STAGE 1: BRONZE LAYER (`bronze` Schema)
    ### Bronze Step 1.1: Ingest All 12 Zipped CSVs into `bronze.flights_raw`
    * **Medallion Stage:** **BRONZE** (as received + lineage)
    * **What is happening:** Using a wildcard glob and `all_varchar=true`, we load every row as raw text and append two lineage columns: `_source_file` (the CSV the row came from) and `_ingested_at` (load time).
    * **Data Warehousing Principle:** Bronze is **never fixed**. Every column stays `VARCHAR`, so no row is lost to an unexpected string in a numeric column. If a Silver rule has a bug, we re-run Silver from Bronze without re-reading the archive.
    * **Business rules here:** none change the data. Bronze only *records* what arrived, so that BR-7 can prove nothing was lost.
    """)
    return


@app.cell
def _(con, mo, zip_ready):
    assert zip_ready
    _bronze_load = mo.sql(
        """
        CREATE SCHEMA IF NOT EXISTS bronze;

        CREATE OR REPLACE TABLE bronze.flights_raw AS
        SELECT
            * EXCLUDE (filename),
            parse_filename(filename) AS _source_file,
            CURRENT_TIMESTAMP AS _ingested_at
        FROM read_csv(
            'zip://data_cache/flight_delays_2025.zip/*.csv',
            all_varchar = true,
            header = true,
            filename = true
        );
        """,
        engine=con,
    )
    bronze_ready = True
    return (bronze_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥉 BR-7 · Bronze layer · Check 1 of 3: every file complete, each file holds only its own month
    * **Rule (BR-7, Bronze part):** All 12 monthly files are loaded, and every row of `flight_delays_2025_MM.csv` has a `FlightDate` in month `MM`.
    * **Why the business cares:** A row in the wrong file means a re-sent or mis-cut extract; counting it twice would inflate that month's flights.
    * **Result (2025):** 12 files, 7,001,619 rows, **0** rows in the wrong file. Summer peak July (631,428 flights), trough February (504,884).
    """)
    return


@app.cell
def _(bronze_ready, con, mo):
    assert bronze_ready
    br7_bronze_check = mo.sql(
        """
        SELECT
            _source_file,
            COUNT(*) AS ingested_rows,
            MIN(FlightDate) AS first_date,
            MAX(FlightDate) AS last_date,
            COUNT(*) FILTER (
                WHERE substr(FlightDate, 6, 2) <> regexp_extract(_source_file, '_(\\d{2})\\.csv$', 1)
            ) AS rows_in_wrong_file
        FROM bronze.flights_raw
        GROUP BY _source_file
        ORDER BY _source_file;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ## 🥈 STAGE 2: SILVER LAYER (`silver` Schema)
    ### Silver Step 2.1: Technical Standards (`silver.flights_typed`), not business rules
    * **Medallion Stage:** **SILVER** (standardize)
    * **What is happening:** Cast every `VARCHAR` to its type (`DATE`, `INTEGER`, `DOUBLE`, `BOOLEAN`) with `TRY_CAST`, trim spaces, upper-case IATA codes, pad `HHMM` times to 4 digits, and write a missing `CancellationCode` as `'NONE'`.
    * **What is *not* happening:** no row is removed here. (The old version dropped rows with a bad `FlightDate` with a silent `WHERE`; now BR-1 decides what happens to them, with a reason.) The five delay-cause columns stay `NULL` when the source left them empty, so BR-4 can see the difference between "0 minutes" and "not reported".
    """)
    return


@app.cell
def _(bronze_ready, con, mo):
    assert bronze_ready
    _silver_typed = mo.sql(
        """
        CREATE SCHEMA IF NOT EXISTS silver;

        CREATE OR REPLACE TABLE silver.flights_typed AS
        SELECT
            TRY_CAST("Year" AS INTEGER) AS flight_year,
            TRY_CAST("Quarter" AS INTEGER) AS flight_quarter,
            TRY_CAST("Month" AS INTEGER) AS flight_month,
            TRY_CAST(DayofMonth AS INTEGER) AS day_of_month,
            TRY_CAST(DayOfWeek AS INTEGER) AS day_of_week,
            TRY_CAST(FlightDate AS DATE) AS flight_date,
            UPPER(TRIM(Reporting_Airline)) AS airline_code,
            TRY_CAST(Flight_Number_Reporting_Airline AS INTEGER) AS flight_number,
            UPPER(TRIM(Origin)) AS origin_airport,
            TRIM(OriginCityName) AS origin_city_state,
            UPPER(TRIM(OriginState)) AS origin_state,
            UPPER(TRIM(Dest)) AS dest_airport,
            TRIM(DestCityName) AS dest_city_state,
            UPPER(TRIM(DestState)) AS dest_state,
            LPAD(TRIM(CRSDepTime), 4, '0') AS crs_dep_time_hhmm,
            LPAD(TRIM(DepTime), 4, '0') AS dep_time_hhmm,
            TRY_CAST(DepDelay AS DOUBLE) AS dep_delay_min,
            TRY_CAST(DepDelayMinutes AS DOUBLE) AS dep_delay_pos_min,
            COALESCE(TRY_CAST(DepDel15 AS DOUBLE) = 1.0, false) AS is_dep_del15,
            TRY_CAST(TaxiOut AS DOUBLE) AS taxi_out_min,
            TRY_CAST(TaxiIn AS DOUBLE) AS taxi_in_min,
            LPAD(TRIM(CRSArrTime), 4, '0') AS crs_arr_time_hhmm,
            LPAD(TRIM(ArrTime), 4, '0') AS arr_time_hhmm,
            TRY_CAST(ArrDelay AS DOUBLE) AS arr_delay_min,
            TRY_CAST(ArrDelayMinutes AS DOUBLE) AS arr_delay_pos_min,
            COALESCE(TRY_CAST(ArrDel15 AS DOUBLE) = 1.0, false) AS is_arr_del15,
            COALESCE(TRY_CAST(Cancelled AS DOUBLE) = 1.0, false) AS is_cancelled,
            COALESCE(NULLIF(UPPER(TRIM(CancellationCode)), ''), 'NONE') AS cancellation_code,
            COALESCE(TRY_CAST(Diverted AS DOUBLE) = 1.0, false) AS is_diverted,
            TRY_CAST(CRSElapsedTime AS DOUBLE) AS crs_elapsed_min,
            TRY_CAST(ActualElapsedTime AS DOUBLE) AS actual_elapsed_min,
            TRY_CAST(AirTime AS DOUBLE) AS air_time_min,
            TRY_CAST("Distance" AS DOUBLE) AS distance_miles,
            TRY_CAST(CarrierDelay AS DOUBLE) AS carrier_delay_min,
            TRY_CAST(WeatherDelay AS DOUBLE) AS weather_delay_min,
            TRY_CAST(NASDelay AS DOUBLE) AS nas_delay_min,
            TRY_CAST(SecurityDelay AS DOUBLE) AS security_delay_min,
            TRY_CAST(LateAircraftDelay AS DOUBLE) AS late_aircraft_delay_min,
            _source_file
        FROM bronze.flights_raw;
        """,
        engine=con,
    )
    typed_ready = True
    return (typed_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥈 BR-1 · Silver layer · One row per scheduled flight leg
    * **Rule:** A flight leg is identified by `(flight_date, airline_code, flight_number, origin_airport, dest_airport, crs_dep_time_hhmm)`. Every part must be present; a second row with the same key is a duplicate.
    * **Why the business cares:** A flight counted twice inflates volume and delay totals; a flight with no date or carrier cannot be reported anywhere.
    * **Enforced by:** rows with an incomplete key go to `silver.flights_rejected` (`reject_reason = 'BR-1: …'`); the rest are de-duplicated with `QUALIFY ROW_NUMBER() … = 1` into `silver.flights_unique`.
    * **Fate:** incomplete key → **rejected**; extra copy → **duplicate** (removed and counted, never silently).
    """)
    return


@app.cell
def _(con, mo, typed_ready):
    assert typed_ready
    _br1 = mo.sql(
        """
        -- incomplete key: rejected (the reject table starts here; BR-2 adds to it)
        CREATE OR REPLACE TABLE silver.flights_rejected AS
        SELECT *, 'BR-1: flight key incomplete' AS reject_reason
        FROM silver.flights_typed
        WHERE flight_date IS NULL OR airline_code IS NULL OR flight_number IS NULL
           OR origin_airport IS NULL OR dest_airport IS NULL OR crs_dep_time_hhmm IS NULL;

        -- complete key: keep one row per flight leg
        CREATE OR REPLACE TABLE silver.flights_unique AS
        SELECT *
        FROM silver.flights_typed
        WHERE flight_date IS NOT NULL AND airline_code IS NOT NULL AND flight_number IS NOT NULL
          AND origin_airport IS NOT NULL AND dest_airport IS NOT NULL AND crs_dep_time_hhmm IS NOT NULL
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY flight_date, airline_code, flight_number, origin_airport, dest_airport, crs_dep_time_hhmm
            ORDER BY _source_file
        ) = 1;
        """,
        engine=con,
    )
    br1_ready = True
    return (br1_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    #### ✅ BR-1 check
    **Result (2025):** 7,001,619 typed rows, **0** with an incomplete key, **0** duplicates → 7,001,619 unique flight legs.
    The BTS data is already clean on this rule. The check still runs every time: a rule that catches 0 rows *today* is the
    proof that the data was checked, and it will catch the first re-sent file tomorrow.
    """)
    return


@app.cell
def _(br1_ready, con, mo):
    assert br1_ready
    br1_check = mo.sql(
        """
        SELECT
            (SELECT COUNT(*) FROM silver.flights_typed) AS typed_rows,
            (SELECT COUNT(*) FROM silver.flights_rejected WHERE reject_reason LIKE 'BR-1%') AS rejected_incomplete_key,
            (SELECT COUNT(*) FROM silver.flights_typed) - (SELECT COUNT(*) FROM silver.flights_rejected WHERE reject_reason LIKE 'BR-1%')
                - (SELECT COUNT(*) FROM silver.flights_unique) AS duplicates_removed,
            (SELECT COUNT(*) FROM silver.flights_unique) AS unique_flight_legs;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥈 BR-2 · Silver layer · Every flight has exactly one outcome
    * **Rule:** A flight is **Cancelled**, **Diverted**, or **Completed**, never two of them. A cancelled flight has a reason code `A`–`D`; a flight that was not cancelled has none (`'NONE'`); a completed flight has an arrival (`arr_delay_min` is present).
    * **Why the business cares:** The outcome decides which KPI a flight counts in (BR-3). A "completed" flight with no arrival would sit in the on-time denominator with no way to say whether it was late.
    * **Enforced by:** `silver.flights_checked` adds a `br2_reason` column (the first rule a row breaks, or `NULL`); rows with a reason are appended to `silver.flights_rejected`.
    * **Fate:** **rejected** (kept in the reject table with its reason, never deleted).
    """)
    return


@app.cell
def _(br1_ready, con, mo):
    assert br1_ready
    _br2 = mo.sql(
        """
        CREATE OR REPLACE TABLE silver.flights_checked AS
        SELECT
            *,
            CASE
                WHEN is_cancelled AND is_diverted
                    THEN 'BR-2: both cancelled and diverted'
                WHEN is_cancelled AND cancellation_code NOT IN ('A', 'B', 'C', 'D')
                    THEN 'BR-2: cancelled without a reason code A-D'
                WHEN NOT is_cancelled AND cancellation_code <> 'NONE'
                    THEN 'BR-2: reason code on a flight that was not cancelled'
                WHEN NOT is_cancelled AND NOT is_diverted AND arr_delay_min IS NULL
                    THEN 'BR-2: completed flight without an arrival'
            END AS br2_reason
        FROM silver.flights_unique;

        -- re-runnable: replace this rule's rejects, keep BR-1's
        DELETE FROM silver.flights_rejected WHERE reject_reason LIKE 'BR-2%';
        INSERT INTO silver.flights_rejected
        SELECT * EXCLUDE (br2_reason), br2_reason
        FROM silver.flights_checked
        WHERE br2_reason IS NOT NULL;
        """,
        engine=con,
    )
    br2_ready = True
    return (br2_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    #### ✅ BR-2 check
    **Result (2025):** **1** flight rejected: Republic Airways (`YX`) flight 5859, JFK → MVY on 2025-09-06. It departed at
    12:09, was neither cancelled nor diverted, yet has no arrival time and no arrival delay. Every other flight passes:
    0 flights are both cancelled and diverted, and all 102,876 cancellations carry a code A–D.
    """)
    return


@app.cell
def _(br2_ready, con, mo):
    assert br2_ready
    br2_check = mo.sql(
        """
        SELECT
            reject_reason,
            COUNT(*) AS rejected_rows,
            ANY_VALUE(airline_code || ' ' || flight_number || ' ' || origin_airport || '->' || dest_airport
                      || ' on ' || flight_date || ', departed ' || dep_time_hhmm) AS example
        FROM silver.flights_rejected
        GROUP BY reject_reason
        ORDER BY reject_reason;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥈 BR-4 + BR-5 · Silver layer · Flags, then enrichment (`silver.flights_cleaned`)
    * **Medallion Stage:** **SILVER** (flag → enrich). Input: the flights that passed BR-2.
    * **BR-4 (flag):** `is_cause_unattributed` is `TRUE` for a late flight (`is_arr_del15`) whose five cause minutes do not add up to its arrival delay minutes (missing causes count as 0).
    * **BR-5 (flag):** `is_extreme_delay` is `TRUE` when the flight arrived more than 1,440 minutes (24 hours) late. Flag only: the flight stays in every KPI.
    * **Enrichment (derived attributes):** `flight_status` (from BR-2's outcome), scheduled departure hour (`2400` → hour 0), `origin_city` / `dest_city` split from `"New York, NY"`, `distance_band`, and `net_air_recovery_min`.
    """)
    return


@app.cell
def _(br2_ready, con, mo):
    assert br2_ready
    _silver_cleaned = mo.sql(
        """
        CREATE OR REPLACE TABLE silver.flights_cleaned AS
        SELECT
            flight_year,
            flight_quarter,
            flight_month,
            day_of_month,
            day_of_week,
            flight_date,
            airline_code,
            flight_number,
            origin_airport,
            TRIM(SPLIT_PART(origin_city_state, ',', 1)) AS origin_city,
            origin_state,
            dest_airport,
            TRIM(SPLIT_PART(dest_city_state, ',', 1)) AS dest_city,
            dest_state,
            crs_dep_time_hhmm,
            CAST(FLOOR(TRY_CAST(crs_dep_time_hhmm AS INTEGER) / 100) AS INTEGER) % 24 AS sched_dep_hour,
            dep_delay_min,
            dep_delay_pos_min,
            is_dep_del15,
            taxi_out_min,
            taxi_in_min,
            arr_delay_min,
            arr_delay_pos_min,
            is_arr_del15,
            is_cancelled,
            cancellation_code,
            is_diverted,
            CASE
                WHEN is_cancelled THEN 'Cancelled'
                WHEN is_diverted THEN 'Diverted'
                ELSE 'Completed'
            END AS flight_status,
            crs_elapsed_min,
            actual_elapsed_min,
            air_time_min,
            distance_miles,
            CASE
                WHEN distance_miles < 500 THEN 'Short-Haul (<500 mi)'
                WHEN distance_miles < 1500 THEN 'Medium-Haul (500-1499 mi)'
                ELSE 'Long-Haul (1500+ mi)'
            END AS distance_band,
            ROUND(arr_delay_min - dep_delay_min, 2) AS net_air_recovery_min,
            carrier_delay_min,
            weather_delay_min,
            nas_delay_min,
            security_delay_min,
            late_aircraft_delay_min,
            -- BR-4: a late flight's causes must add up to its arrival delay
            is_arr_del15 AND (
                COALESCE(carrier_delay_min, 0) + COALESCE(weather_delay_min, 0) + COALESCE(nas_delay_min, 0)
                + COALESCE(security_delay_min, 0) + COALESCE(late_aircraft_delay_min, 0)
            ) <> arr_delay_pos_min AS is_cause_unattributed,
            -- BR-5: more than 24 hours late (flag only)
            COALESCE(arr_delay_min > 1440, false) AS is_extreme_delay,
            _source_file
        FROM silver.flights_checked
        WHERE br2_reason IS NULL;
        """,
        engine=con,
    )
    silver_ready = True
    return (silver_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    #### ✅ BR-4 check (Silver part)
    **Result (2025):** 1,534,638 late flights; **14** are flagged. All 14 are Southwest (`WN`) flights between September and
    November that arrived 75 to 820 minutes late with all five causes reported as 0. The second column confirms the other
    half of the rule's meaning: **0** on-time flights carry any cause minutes.
    """)
    return


@app.cell
def _(con, mo, silver_ready):
    assert silver_ready
    br4_check = mo.sql(
        """
        SELECT
            COUNT(*) FILTER (WHERE is_arr_del15) AS late_flights,
            COUNT(*) FILTER (
                WHERE NOT is_arr_del15
                  AND COALESCE(carrier_delay_min, 0) + COALESCE(weather_delay_min, 0) + COALESCE(nas_delay_min, 0)
                    + COALESCE(security_delay_min, 0) + COALESCE(late_aircraft_delay_min, 0) > 0
            ) AS not_late_with_cause_minutes,
            COUNT(*) FILTER (WHERE is_cause_unattributed) AS flagged_cause_unattributed,
            list(DISTINCT airline_code) FILTER (WHERE is_cause_unattributed) AS flagged_carriers,
            MIN(flight_date) FILTER (WHERE is_cause_unattributed) AS first_flagged,
            MAX(flight_date) FILTER (WHERE is_cause_unattributed) AS last_flagged,
            MIN(arr_delay_pos_min) FILTER (WHERE is_cause_unattributed) AS min_delay_flagged,
            MAX(arr_delay_pos_min) FILTER (WHERE is_cause_unattributed) AS max_delay_flagged
        FROM silver.flights_cleaned;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    #### ✅ BR-5 check
    **Result (2025):** **643** flights arrived more than 24 hours late (the longest: 4,336 minutes, about 3 days). Because the
    rule says *flag only*, they stay in every KPI. Their effect on the average arrival delay (early arrivals counted as 0) is
    small: 17.27 minutes with them, 17.10 without. An analyst who wants the second number now has to ask for it explicitly.
    """)
    return


@app.cell
def _(con, mo, silver_ready):
    assert silver_ready
    br5_check = mo.sql(
        """
        SELECT
            COUNT(*) FILTER (WHERE is_extreme_delay) AS flagged_extreme_delay,
            MAX(arr_delay_min) AS longest_arr_delay_min,
            ROUND(AVG(arr_delay_pos_min), 2) AS avg_arr_delay_all_flights,
            ROUND(AVG(arr_delay_pos_min) FILTER (WHERE NOT is_extreme_delay), 2) AS avg_arr_delay_without_flagged
        FROM silver.flights_cleaned;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥈 BR-7 · Silver layer · Check 2 of 3: Bronze = valid + flagged + rejected + duplicates
    * **Rule (BR-7, Silver part):** Every Bronze row has exactly one fate. *Valid* = in Silver with no flag; *flagged* = in Silver with a BR-4 or BR-5 flag; *rejected* = in `silver.flights_rejected`; *duplicate* = removed by BR-1.
    * **Result (2025):** 7,001,619 = 7,000,961 valid + 657 flagged + 1 rejected + 0 duplicates. Difference **0**.
    """)
    return


@app.cell
def _(con, mo, silver_ready):
    assert silver_ready
    br7_silver_check = mo.sql(
        """
        WITH counts AS (
            SELECT
                (SELECT COUNT(*) FROM bronze.flights_raw) AS bronze_rows,
                (SELECT COUNT(*) FROM silver.flights_cleaned WHERE NOT is_cause_unattributed AND NOT is_extreme_delay) AS valid_rows,
                (SELECT COUNT(*) FROM silver.flights_cleaned WHERE is_cause_unattributed OR is_extreme_delay) AS flagged_rows,
                (SELECT COUNT(*) FROM silver.flights_rejected) AS rejected_rows,
                (SELECT COUNT(*) FROM silver.flights_typed) - (SELECT COUNT(*) FROM silver.flights_rejected WHERE reject_reason LIKE 'BR-1%')
                    - (SELECT COUNT(*) FROM silver.flights_unique) AS duplicate_rows
        )
        SELECT
            *,
            bronze_rows - (valid_rows + flagged_rows + rejected_rows + duplicate_rows) AS difference
        FROM counts;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### Silver Step 2.6: Operational Summary
    * **What is happening:** The distribution of `flight_status` after the rules ran.
    * **Business Insight:** The operational baseline of 2025 US commercial aviation before building our Star Schema.
    """)
    return


@app.cell
def _(con, mo, silver_ready):
    assert silver_ready
    silver_quality_check = mo.sql(
        """
        SELECT
            flight_status,
            COUNT(*) AS flight_count,
            ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_of_total,
            ROUND(AVG(arr_delay_min), 2) AS mean_arr_delay_min,
            ROUND(AVG(distance_miles), 1) AS mean_distance_miles
        FROM silver.flights_cleaned
        GROUP BY flight_status
        ORDER BY flight_count DESC;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ## 🥇 STAGE 3: GOLD LAYER (`ref` + `gold` Schemas — Star Schema)
    * **Medallion Stage:** **GOLD** (shaped for the business)
    * **What is happening:** Reference data (`ref`) first, then four conformed dimensions (`dim_date`, `dim_airline`, `dim_airport`, `dim_cancellation`) and one central fact table (`fact_flights`).
    * **Data Warehousing Principle:**
      1. **Query Performance & Simplicity:** BI tools join small, integer-keyed dimension tables to a narrow numeric fact table instead of scanning wide text columns.
      2. **Surrogate Keys:** Integer keys decouple warehouse joins from source-system codes, and give every dimension an **Unknown** member (key `-1`) for BR-6.
      3. **Business definitions live in the fact table:** BR-3's denominators (`completed_count`, `departed_count`) and BR-4's `unattributed_delay_min` are columns, so every query uses the same definition.
    """)
    return


@app.cell
def _(con, mo):
    _gold_schema = mo.sql(
        """
        CREATE SCHEMA IF NOT EXISTS gold;
        """,
        engine=con,
    )
    gold_schema_ready = True
    return (gold_schema_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### 🗺️ Gold Layer Entity-Relationship (ER) Diagram — Kimball Star Schema
    * **What is shown:** The central `gold.fact_flights` table (one row per flight leg) connected via integer surrogate keys to four conformed dimensions, including `gold.dim_airport` as a **Role-Playing Dimension** (`origin_airport_key` and `dest_airport_key`). Every dimension also has an **Unknown** row with key `-1` (BR-6).
    """)
    return


@app.cell
def _(mo):
    mo.mermaid(
        """
        erDiagram
            DIM_DATE ||--o{ FACT_FLIGHTS : "date_key (1:N)"
            DIM_AIRLINE ||--o{ FACT_FLIGHTS : "airline_key (1:N)"
            DIM_AIRPORT ||--o{ FACT_FLIGHTS : "origin_airport_key (Role 1)"
            DIM_AIRPORT ||--o{ FACT_FLIGHTS : "dest_airport_key (Role 2)"
            DIM_CANCELLATION ||--o{ FACT_FLIGHTS : "cancellation_key (1:N)"

            DIM_DATE {
                INTEGER date_key PK "YYYYMMDD Smart Key, -1 Unknown"
                DATE full_date
                INTEGER calendar_year
                INTEGER calendar_quarter
                VARCHAR quarter_label
                INTEGER month_num
                VARCHAR month_name
                INTEGER day_of_week
                VARCHAR day_name
                BOOLEAN is_weekend
            }

            DIM_AIRLINE {
                INTEGER airline_key PK "Surrogate Key, -1 Unknown"
                VARCHAR airline_code UK "Natural IATA Code"
                VARCHAR airline_name
                VARCHAR carrier_segment "Legacy / Low-Cost / Regional"
            }

            DIM_AIRPORT {
                INTEGER airport_key PK "Surrogate Key, -1 Unknown"
                VARCHAR airport_code UK "Natural IATA Code"
                VARCHAR city_name
                VARCHAR state_code
                VARCHAR us_region "Northeast / Midwest / South / West / US Territories"
            }

            DIM_CANCELLATION {
                INTEGER cancellation_key PK "Surrogate Key, -1 Unknown"
                VARCHAR cancellation_code UK "NONE, A, B, C, D"
                VARCHAR cancellation_reason
                BOOLEAN is_carrier_controllable
            }

            FACT_FLIGHTS {
                INTEGER date_key FK
                INTEGER airline_key FK
                INTEGER origin_airport_key FK
                INTEGER dest_airport_key FK
                INTEGER cancellation_key FK
                INTEGER flight_number "Degenerate Dimension"
                INTEGER sched_dep_hour "Degenerate Dimension"
                VARCHAR distance_band "Degenerate Dimension"
                VARCHAR flight_status "Completed / Cancelled / Diverted"
                INTEGER flight_count "Additive Measure (=1)"
                INTEGER completed_count "BR-3 on-time denominator"
                INTEGER departed_count "BR-3 departure denominator"
                INTEGER dep_del15_count "Additive Flag"
                INTEGER arr_del15_count "BR-3 late arrival"
                INTEGER cancelled_count "Additive Flag"
                INTEGER diverted_count "Additive Flag"
                INTEGER cause_unattributed_count "BR-4 flag"
                INTEGER extreme_delay_count "BR-5 flag"
                DOUBLE dep_delay_min "Measure"
                DOUBLE arr_delay_min "Measure"
                DOUBLE taxi_out_min "Measure"
                DOUBLE taxi_in_min "Measure"
                DOUBLE air_time_min "Measure"
                DOUBLE distance_miles "Measure"
                DOUBLE carrier_delay_min "Root-Cause Measure"
                DOUBLE weather_delay_min "Root-Cause Measure"
                DOUBLE nas_delay_min "Root-Cause Measure"
                DOUBLE security_delay_min "Root-Cause Measure"
                DOUBLE late_aircraft_delay_min "Root-Cause Measure"
                DOUBLE unattributed_delay_min "BR-4 Root-Cause Measure"
            }
        """
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ---
    ### 🥇 BR-6 · Gold layer · Step 1: Reference data (`ref` schema)
    * **Rule:** Every carrier and airport maps to reference data: carrier name and segment; airport city, state, and US Census region. PR (Puerto Rico), VI (Virgin Islands) and TT (US Pacific trust territories) map to **US Territories**.
    * **Why the business cares:** A carrier with no segment silently disappears from every "by segment" report; a hard-coded `ELSE code || ' Airlines'` hides that a new carrier arrived.
    * **Enforced by:** two reference tables, owned by the business, not derived from the flights: `ref.carriers` (17 carriers, more than the 14 that flew in 2025, as real reference lists are) and `ref.state_regions` (50 states + DC + 3 territories).
    """)
    return


@app.cell
def _(con, mo):
    _ref = mo.sql(
        """
        CREATE SCHEMA IF NOT EXISTS ref;

        CREATE OR REPLACE TABLE ref.carriers AS
        SELECT * FROM (VALUES
            ('AA', 'American Airlines',          'Legacy / Full-Service'),
            ('AS', 'Alaska Airlines',            'Legacy / Full-Service'),
            ('DL', 'Delta Air Lines',            'Legacy / Full-Service'),
            ('HA', 'Hawaiian Airlines',          'Legacy / Full-Service'),
            ('UA', 'United Airlines',            'Legacy / Full-Service'),
            ('B6', 'JetBlue Airways',            'Low-Cost / ULCC'),
            ('F9', 'Frontier Airlines',          'Low-Cost / ULCC'),
            ('G4', 'Allegiant Air',              'Low-Cost / ULCC'),
            ('NK', 'Spirit Airlines',            'Low-Cost / ULCC'),
            ('WN', 'Southwest Airlines',         'Low-Cost / ULCC'),
            ('9E', 'Endeavor Air',               'Regional Partner'),
            ('MQ', 'Envoy Air (American Eagle)', 'Regional Partner'),
            ('OH', 'PSA Airlines',               'Regional Partner'),
            ('OO', 'SkyWest Airlines',           'Regional Partner'),
            ('QX', 'Horizon Air',                'Regional Partner'),
            ('YV', 'Mesa Airlines',              'Regional Partner'),
            ('YX', 'Republic Airways',           'Regional Partner')
        ) AS t(airline_code, airline_name, carrier_segment);

        CREATE OR REPLACE TABLE ref.state_regions AS
        SELECT unnest(['CT','ME','MA','NH','RI','VT','NJ','NY','PA']) AS state_code, 'Northeast' AS us_region
        UNION ALL
        SELECT unnest(['IL','IN','MI','OH','WI','IA','KS','MN','MO','NE','ND','SD']), 'Midwest'
        UNION ALL
        SELECT unnest(['DE','FL','GA','MD','NC','SC','VA','DC','WV','AL','KY','MS','TN','AR','LA','OK','TX']), 'South'
        UNION ALL
        SELECT unnest(['AZ','CO','ID','MT','NV','NM','UT','WY','AK','CA','HI','OR','WA']), 'West'
        UNION ALL
        SELECT unnest(['PR','VI','TT']), 'US Territories';
        """,
        engine=con,
    )
    ref_ready = True
    return (ref_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    #### ✅ BR-6 check (before building Gold)
    **Result (2025):** all **14** carriers and all **352** airports found in Silver map to reference data: 0 unknown carriers,
    0 unknown states, and 0 airports with more than one city or state name (so taking one name per airport is safe).
    """)
    return


@app.cell
def _(con, mo, ref_ready, silver_ready):
    assert ref_ready and silver_ready
    br6_check = mo.sql(
        """
        WITH airports AS (
            SELECT origin_airport AS airport_code, origin_city AS city_name, origin_state AS state_code FROM silver.flights_cleaned
            UNION ALL
            SELECT dest_airport, dest_city, dest_state FROM silver.flights_cleaned
        )
        SELECT
            (SELECT COUNT(DISTINCT airline_code) FROM silver.flights_cleaned) AS carriers_in_silver,
            (SELECT COUNT(DISTINCT s.airline_code) FROM silver.flights_cleaned s
              ANTI JOIN ref.carriers r USING (airline_code)) AS carriers_without_reference,
            (SELECT COUNT(DISTINCT airport_code) FROM airports) AS airports_in_silver,
            (SELECT COUNT(DISTINCT a.state_code) FROM airports a
              ANTI JOIN ref.state_regions r USING (state_code)) AS states_without_reference,
            (SELECT COUNT(*) FROM (SELECT airport_code FROM airports GROUP BY airport_code
                                   HAVING COUNT(DISTINCT city_name) > 1 OR COUNT(DISTINCT state_code) > 1)) AS airports_with_conflicting_names;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### Gold Step 3.2: Build Dimension 1 — `gold.dim_date`
    * **What is happening:** Generate `gold.dim_date` with an integer `date_key` (`YYYYMMDD`, e.g., `20250101`, the standard Kimball smart key) plus calendar attributes, and an **Unknown** row (`date_key = -1`).
    * **Data Warehousing Principle:** A dedicated `dim_date` eliminates repetitive date-part functions in BI queries and standardizes weekend/quarter definitions across the organization.
    """)
    return


@app.cell
def _(con, gold_schema_ready, mo, silver_ready):
    assert gold_schema_ready and silver_ready
    _dim_date = mo.sql(
        """
        CREATE OR REPLACE TABLE gold.dim_date AS
        WITH distinct_dates AS (
            SELECT DISTINCT
                flight_date,
                flight_year,
                flight_quarter,
                flight_month,
                day_of_month,
                day_of_week
            FROM silver.flights_cleaned
        )
        SELECT
            -1 AS date_key, NULL::DATE AS full_date, NULL::INTEGER AS calendar_year, NULL::INTEGER AS calendar_quarter,
            'Unknown' AS quarter_label, NULL::INTEGER AS month_num, 'Unknown' AS month_name, 'Unk' AS month_short,
            NULL::INTEGER AS day_of_month, NULL::INTEGER AS day_of_week, 'Unknown' AS day_name, NULL::BOOLEAN AS is_weekend
        UNION ALL
        SELECT
            CAST(strftime(flight_date, '%Y%m%d') AS INTEGER),
            flight_date,
            flight_year,
            flight_quarter,
            'Q' || CAST(flight_quarter AS VARCHAR),
            flight_month,
            strftime(flight_date, '%B'),
            strftime(flight_date, '%b'),
            day_of_month,
            day_of_week,
            strftime(flight_date, '%A'),
            day_of_week IN (6, 7)
        FROM distinct_dates
        ORDER BY date_key;
        """,
        engine=con,
    )
    dim_date_ready = True
    return (dim_date_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### 🥇 BR-6 · Gold Step 3.3: Build Dimension 2 — `gold.dim_airline`
    * **What is happening:** Built from `ref.carriers` (the business's list), not from the flights: integer `airline_key` via `ROW_NUMBER()`, carrier name and segment, plus the **Unknown** member (`-1`, code `'UNK'`).
    * **Data Warehousing Principle:** The dimension adds business context (name, segment) that does not exist in the raw CSV files; a flight whose carrier is missing from the list still loads and points to `-1`.
    """)
    return


@app.cell
def _(con, gold_schema_ready, mo, ref_ready, silver_ready):
    assert gold_schema_ready and ref_ready and silver_ready
    _dim_airline = mo.sql(
        """
        CREATE OR REPLACE TABLE gold.dim_airline AS
        SELECT -1 AS airline_key, 'UNK' AS airline_code, 'Unknown carrier' AS airline_name, 'Unknown' AS carrier_segment
        UNION ALL
        SELECT
            CAST(ROW_NUMBER() OVER (ORDER BY airline_code) AS INTEGER),
            airline_code,
            airline_name,
            carrier_segment
        FROM ref.carriers
        ORDER BY airline_key;
        """,
        engine=con,
    )
    dim_airline_ready = True
    return (dim_airline_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### 🥇 BR-6 · Gold Step 3.4: Build Dimension 3 — `gold.dim_airport` (Role-Playing Dimension)
    * **What is happening:** Union all origin and destination airports from Silver so every airport appears once with an integer `airport_key`, city name, state code, and the US Census region from `ref.state_regions` (no match → `'Unknown'`), plus the **Unknown** member (`-1`).
    * **Data Warehousing Principle:** **Role-Playing Dimension.** `gold.dim_airport` is joined twice to `fact_flights` (as `origin_airport_key` and `dest_airport_key`), supporting origin, destination, and route-level slicing from one table.
    """)
    return


@app.cell
def _(con, gold_schema_ready, mo, ref_ready, silver_ready):
    assert gold_schema_ready and ref_ready and silver_ready
    _dim_airport = mo.sql(
        """
        CREATE OR REPLACE TABLE gold.dim_airport AS
        WITH all_airports AS (
            SELECT origin_airport AS airport_code, origin_city AS city_name, origin_state AS state_code
            FROM silver.flights_cleaned
            UNION
            SELECT dest_airport AS airport_code, dest_city AS city_name, dest_state AS state_code
            FROM silver.flights_cleaned
        ),
        one_per_airport AS (
            -- safe: the BR-6 check found 0 airports with conflicting names
            SELECT airport_code, MIN(city_name) AS city_name, MIN(state_code) AS state_code
            FROM all_airports
            GROUP BY airport_code
        )
        SELECT -1 AS airport_key, 'UNK' AS airport_code, 'Unknown' AS city_name, NULL AS state_code, 'Unknown' AS us_region
        UNION ALL
        SELECT
            CAST(ROW_NUMBER() OVER (ORDER BY a.airport_code) AS INTEGER),
            a.airport_code,
            a.city_name,
            a.state_code,
            COALESCE(r.us_region, 'Unknown')
        FROM one_per_airport a
        LEFT JOIN ref.state_regions r USING (state_code)
        ORDER BY airport_key;
        """,
        engine=con,
    )
    dim_airport_ready = True
    return (dim_airport_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### Gold Step 3.5: Build Dimension 4 — `gold.dim_cancellation`
    * **What is happening:** A fixed lookup (the four BTS codes plus `NONE`, matching BR-2) with integer `cancellation_key`, a readable reason, and whether the airline controls the cause, plus the **Unknown** member (`-1`).
    * **Data Warehousing Principle:** Replaces cryptic single-letter codes (`'A'`, `'B'`, `'C'`, `'D'`) with self-describing attributes for executive dashboards.
    """)
    return


@app.cell
def _(con, gold_schema_ready, mo):
    assert gold_schema_ready
    _dim_cancellation = mo.sql(
        """
        CREATE OR REPLACE TABLE gold.dim_cancellation AS
        SELECT * FROM (VALUES
            (-1, 'UNK',  'Unknown',                               false),
            ( 1, 'A',    'Carrier Delay / Mechanical / Crew',     true),
            ( 2, 'B',    'Extreme Weather',                       false),
            ( 3, 'C',    'National Aviation System (ATC / NAS)',  false),
            ( 4, 'D',    'Security Incident',                     false),
            ( 5, 'NONE', 'Not Cancelled',                         false)
        ) AS t(cancellation_key, cancellation_code, cancellation_reason, is_carrier_controllable);
        """,
        engine=con,
    )
    dim_cancellation_ready = True
    return (dim_cancellation_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### 🥇 BR-3 + BR-4 + BR-6 · Gold Step 3.6: Build the Fact Table — `gold.fact_flights`
    * **Grain (BR-1):** one row per flight leg that passed Silver.
    * **BR-6:** every dimension is joined with `LEFT JOIN` and `COALESCE(key, -1)`: a code missing from a dimension can no longer make a flight disappear (an `INNER JOIN` would drop it without a word).
    * **BR-3:** `completed_count` (on-time denominator), `departed_count` (completed + diverted: the departure denominator), and `arr_del15_count` / `dep_del15_count`.
    * **BR-4:** cause minutes are `0` when not reported, and `unattributed_delay_min` holds the part of a late flight's delay that no cause explains.
    * **BR-5:** `extreme_delay_count` carries the flag into Gold.
    """)
    return


@app.cell
def _(
    con,
    dim_airline_ready,
    dim_airport_ready,
    dim_cancellation_ready,
    dim_date_ready,
    mo,
):
    assert dim_date_ready and dim_airline_ready and dim_airport_ready and dim_cancellation_ready
    _fact_flights = mo.sql(
        """
        CREATE OR REPLACE TABLE gold.fact_flights AS
        SELECT
            COALESCE(d.date_key, -1) AS date_key,
            COALESCE(al.airline_key, -1) AS airline_key,
            COALESCE(orig.airport_key, -1) AS origin_airport_key,
            COALESCE(dest.airport_key, -1) AS dest_airport_key,
            COALESCE(c.cancellation_key, -1) AS cancellation_key,
            s.flight_number,
            s.sched_dep_hour,
            s.distance_band,
            s.flight_status,
            1 AS flight_count,
            CAST(s.flight_status = 'Completed' AS INTEGER) AS completed_count,
            CAST(s.flight_status <> 'Cancelled' AS INTEGER) AS departed_count,
            CAST(s.is_dep_del15 AS INTEGER) AS dep_del15_count,
            CAST(s.is_arr_del15 AS INTEGER) AS arr_del15_count,
            CAST(s.is_cancelled AS INTEGER) AS cancelled_count,
            CAST(s.is_diverted AS INTEGER) AS diverted_count,
            CAST(s.is_cause_unattributed AS INTEGER) AS cause_unattributed_count,
            CAST(s.is_extreme_delay AS INTEGER) AS extreme_delay_count,
            s.dep_delay_min,
            s.arr_delay_min,
            s.arr_delay_pos_min,
            s.net_air_recovery_min,
            s.taxi_out_min,
            s.taxi_in_min,
            s.crs_elapsed_min,
            s.actual_elapsed_min,
            s.air_time_min,
            s.distance_miles,
            COALESCE(s.carrier_delay_min, 0) AS carrier_delay_min,
            COALESCE(s.weather_delay_min, 0) AS weather_delay_min,
            COALESCE(s.nas_delay_min, 0) AS nas_delay_min,
            COALESCE(s.security_delay_min, 0) AS security_delay_min,
            COALESCE(s.late_aircraft_delay_min, 0) AS late_aircraft_delay_min,
            CASE WHEN s.is_arr_del15 THEN
                s.arr_delay_pos_min - (COALESCE(s.carrier_delay_min, 0) + COALESCE(s.weather_delay_min, 0)
                    + COALESCE(s.nas_delay_min, 0) + COALESCE(s.security_delay_min, 0) + COALESCE(s.late_aircraft_delay_min, 0))
            ELSE 0 END AS unattributed_delay_min
        FROM silver.flights_cleaned s
        LEFT JOIN gold.dim_date d
            ON s.flight_date = d.full_date
        LEFT JOIN gold.dim_airline al
            ON s.airline_code = al.airline_code
        LEFT JOIN gold.dim_airport orig
            ON s.origin_airport = orig.airport_code
        LEFT JOIN gold.dim_airport dest
            ON s.dest_airport = dest.airport_code
        LEFT JOIN gold.dim_cancellation c
            ON s.cancellation_code = c.cancellation_code;
        """,
        engine=con,
    )
    gold_ready = True
    return (gold_ready,)


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### ✅ BR-6 check (after building Gold): no fact row points to an Unknown member
    **Result (2025):** **0** fact rows use key `-1` in any of the five foreign keys.
    """)
    return


@app.cell
def _(con, gold_ready, mo):
    assert gold_ready
    br6_gold_check = mo.sql(
        """
        SELECT
            COUNT(*) AS fact_rows,
            COUNT(*) FILTER (WHERE date_key = -1) AS unknown_date,
            COUNT(*) FILTER (WHERE airline_key = -1) AS unknown_airline,
            COUNT(*) FILTER (WHERE origin_airport_key = -1 OR dest_airport_key = -1) AS unknown_airport,
            COUNT(*) FILTER (WHERE cancellation_key = -1) AS unknown_cancellation,
            (SELECT COUNT(*) FROM gold.dim_airport WHERE us_region = 'Unknown' AND airport_key <> -1) AS airports_without_region
        FROM gold.fact_flights;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ### 🥇 BR-3 · Gold layer · On-time performance
    * **Rule:** late = arrives 15+ minutes after the scheduled arrival; on-time rate = on-time completed flights ÷ **completed** flights. Cancelled and diverted flights get their own rates.
    * **Why the business cares:** a cancelled flight never arrives late, so leaving it in the denominator makes the airline look *more* punctual than it was.
    * **Result (2025):** 6,879,484 completed flights, 1,534,638 late → on-time rate **77.69%**. Dividing by all 7,001,618 flights instead would report 78.08% (cancellations would count as "on time"). The source flag `ArrDel15` agrees with `arr_delay_min >= 15` on every completed flight (**0** mismatches), so Gold can use it.
    """)
    return


@app.cell
def _(con, gold_ready, mo):
    assert gold_ready
    br3_check = mo.sql(
        """
        SELECT
            SUM(completed_count) AS completed_flights,
            SUM(arr_del15_count) AS late_arrivals,
            ROUND(100.0 * (SUM(completed_count) - SUM(arr_del15_count)) / SUM(completed_count), 2) AS on_time_pct_br3,
            SUM(flight_count) AS all_flights,
            ROUND(100.0 * (SUM(flight_count) - SUM(arr_del15_count)) / SUM(flight_count), 2) AS on_time_pct_wrong_denominator,
            ROUND(100.0 * SUM(cancelled_count) / SUM(flight_count), 2) AS cancel_pct,
            ROUND(100.0 * SUM(diverted_count) / SUM(flight_count), 2) AS divert_pct,
            (SELECT COUNT(*) FROM silver.flights_cleaned
              WHERE flight_status = 'Completed' AND is_arr_del15 <> (arr_delay_min >= 15)) AS source_flag_mismatches
        FROM gold.fact_flights;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### 🥇 BR-4 · Gold layer · Delay minutes add up
    * **Rule (Gold part):** for late flights, the five cause measures plus `unattributed_delay_min` equal the total arrival delay minutes, so every "delay by cause" report reconciles to the delay total.
    * **Result (2025):** **0** minutes difference; the 14 flagged Southwest flights contribute all of the unattributed minutes.
    """)
    return


@app.cell
def _(con, gold_ready, mo):
    assert gold_ready
    br4_gold_check = mo.sql(
        """
        SELECT
            SUM(arr_delay_pos_min) AS late_delay_minutes,
            SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min) AS cause_minutes,
            SUM(unattributed_delay_min) AS unattributed_minutes,
            SUM(unattributed_delay_min) FILTER (WHERE cause_unattributed_count = 1) AS unattributed_from_flagged_flights,
            SUM(arr_delay_pos_min)
              - SUM(carrier_delay_min + weather_delay_min + nas_delay_min + security_delay_min + late_aircraft_delay_min)
              - SUM(unattributed_delay_min) AS difference
        FROM gold.fact_flights
        WHERE arr_del15_count = 1;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ### 🥉🥈🥇 BR-7 · Bronze → Gold · Check 3 of 3: Gold equals the source
    * **Rule (BR-7, Gold part):** fact rows = Silver rows, and for every month the flights and cancellations in Gold equal the Bronze file, minus the rows Silver rejected for a stated reason.
    * **Result (2025):** fact rows = Silver rows (7,001,618); every month's difference is **0** (September's Gold count is 1 lower than its file: the BR-2 reject).
    """)
    return


@app.cell
def _(con, gold_ready, mo):
    assert gold_ready
    br7_gold_check = mo.sql(
        """
        WITH bronze_m AS (
            SELECT CAST(substr(FlightDate, 6, 2) AS INTEGER) AS month_num,
                   COUNT(*) AS bronze_flights,
                   COUNT(*) FILTER (WHERE TRY_CAST(Cancelled AS DOUBLE) = 1) AS bronze_cancelled
            FROM bronze.flights_raw GROUP BY ALL
        ),
        rejected_m AS (
            SELECT CAST(month(flight_date) AS INTEGER) AS month_num, COUNT(*) AS rejected_flights,
                   COUNT(*) FILTER (WHERE is_cancelled) AS rejected_cancelled
            FROM silver.flights_rejected GROUP BY ALL
        ),
        gold_m AS (
            SELECT d.month_num, SUM(f.flight_count) AS gold_flights, SUM(f.cancelled_count) AS gold_cancelled
            FROM gold.fact_flights f JOIN gold.dim_date d ON f.date_key = d.date_key
            GROUP BY ALL
        )
        SELECT
            b.month_num,
            b.bronze_flights,
            COALESCE(r.rejected_flights, 0) AS rejected_flights,
            g.gold_flights,
            b.bronze_flights - COALESCE(r.rejected_flights, 0) - g.gold_flights AS flights_difference,
            b.bronze_cancelled - COALESCE(r.rejected_cancelled, 0) - g.gold_cancelled AS cancelled_difference,
            (SELECT COUNT(*) FROM gold.fact_flights) = (SELECT COUNT(*) FROM silver.flights_cleaned) AS fact_rows_equal_silver_rows
        FROM bronze_m b
        LEFT JOIN rejected_m r USING (month_num)
        LEFT JOIN gold_m g USING (month_num)
        ORDER BY b.month_num;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ### Gold Step 3.7: Star Schema Row Counts
    * **What is happening:** Row counts across all 4 dimensions (each including its Unknown member) and `gold.fact_flights`.
    """)
    return


@app.cell
def _(con, gold_ready, mo):
    assert gold_ready
    gold_star_audit = mo.sql(
        """
        SELECT 'gold.dim_date' AS table_name, COUNT(*) AS row_count FROM gold.dim_date
        UNION ALL
        SELECT 'gold.dim_airline', COUNT(*) FROM gold.dim_airline
        UNION ALL
        SELECT 'gold.dim_airport', COUNT(*) FROM gold.dim_airport
        UNION ALL
        SELECT 'gold.dim_cancellation', COUNT(*) FROM gold.dim_cancellation
        UNION ALL
        SELECT 'gold.fact_flights', COUNT(*) FROM gold.fact_flights;
        """,
        engine=con,
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ## 📊 STAGE 4: OLAP ANALYTICS ON THE GOLD STAR SCHEMA (15 Pure SQL Queries)
    All 15 queries below query **only** the `gold` Star Schema (`fact_flights` + `dim_*` tables), progressing from **Basic (1–5)** to **Intermediate (6–10)** to **Intermediate+ (11–15)**.
    Every arrival delay rate uses the **BR-3** denominator `SUM(f.completed_count)`; every departure delay rate uses `SUM(f.departed_count)`.

    ---
    ### 🟢 BASIC OLAP QUERIES (Queries 1–5)
    #### Basic OLAP 1: Executive Airline Scorecard (Star Join: `fact_flights` ⋈ `dim_airline`)
    * **OLAP Operation:** Single-dimension Slice & Aggregate across Carrier Name and Segment.
    * **Business Insight:** Compares total flight volume, arrival delay rate (BR-3), cancellation rate, and average arrival delay across all carriers.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_basic_1 = mo.sql(
        """
        SELECT
            al.airline_code,
            al.airline_name,
            al.carrier_segment,
            SUM(f.flight_count) AS total_flights,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct,
            ROUND(AVG(f.arr_delay_min) FILTER (WHERE f.flight_status = 'Completed'), 2) AS avg_arr_delay_min
        FROM gold.fact_flights f
        JOIN gold.dim_airline al ON f.airline_key = al.airline_key
        GROUP BY al.airline_code, al.airline_name, al.carrier_segment
        ORDER BY total_flights DESC;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_basic_1, selection=None),
            ph.bubble(olap_basic_1, "arr_del15_pct", "cancel_pct", "total_flights", "airline_code",
                      title="Late Arrivals vs Cancellations by Airline (bubble area = flights)",
                      xlabel="Arrived 15+ min late (% of completed flights)", ylabel="Cancelled (% of flights)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Basic OLAP 2: Monthly Seasonality Trend (`fact_flights` ⋈ `dim_date`)
    * **OLAP Operation:** Time-dimension drill-down by Calendar Quarter and Month.
    * **Business Insight:** Compares monthly flight volume with the arrival delay and cancellation rates.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_basic_2 = mo.sql(
        """
        SELECT
            d.quarter_label,
            d.month_num,
            d.month_name,
            SUM(f.flight_count) AS total_flights,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct
        FROM gold.fact_flights f
        JOIN gold.dim_date d ON f.date_key = d.date_key
        GROUP BY d.quarter_label, d.month_num, d.month_name
        ORDER BY d.month_num;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_basic_2, selection=None),
            ph.line(olap_basic_2, "month_name", "arr_del15_pct", rotation=45,
                    title="Late-Arrival Rate by Month (2025)", xlabel="", ylabel="Arrived 15+ min late (%)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Basic OLAP 3: US Geographic Region Performance (`fact_flights` ⋈ `dim_airport` as Origin)
    * **OLAP Operation:** Geographic hierarchy roll-up from Origin Airport to US Census Region.
    * **Business Insight:** Contrasts departure congestion (`avg_taxi_out_min`) and departure delay rates (BR-3, over departed flights) across regions.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_basic_3 = mo.sql(
        """
        SELECT
            orig.us_region,
            COUNT(DISTINCT orig.airport_code) AS active_airports,
            SUM(f.flight_count) AS departures,
            ROUND(AVG(f.taxi_out_min) FILTER (WHERE NOT f.flight_status = 'Cancelled'), 2) AS avg_taxi_out_min,
            ROUND(100.0 * SUM(f.dep_del15_count) / NULLIF(SUM(f.departed_count), 0), 2) AS dep_del15_pct
        FROM gold.fact_flights f
        JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
        GROUP BY orig.us_region
        ORDER BY departures DESC;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_basic_3, selection=None),
            ph.hbar(olap_basic_3, "us_region", "dep_del15_pct",
                    title="Late-Departure Rate by Origin Region",
                    xlabel="Departed 15+ min late (% of flights that departed)", ylabel=""),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Basic OLAP 4: Cancellation Root-Cause Breakdown (`fact_flights` ⋈ `dim_cancellation`)
    * **OLAP Operation:** Lookup dimension join filtering on `cancelled_count = 1`.
    * **Business Insight:** Separates uncontrollable weather cancellations (`Code B`) from carrier-controllable operational cancellations (`Code A`).
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_basic_4 = mo.sql(
        """
        SELECT
            c.cancellation_code,
            c.cancellation_reason,
            c.is_carrier_controllable,
            SUM(f.cancelled_count) AS cancelled_flights,
            ROUND(100.0 * SUM(f.cancelled_count) / SUM(SUM(f.cancelled_count)) OVER (), 2) AS share_of_cancellations_pct
        FROM gold.fact_flights f
        JOIN gold.dim_cancellation c ON f.cancellation_key = c.cancellation_key
        WHERE f.cancelled_count = 1
        GROUP BY c.cancellation_code, c.cancellation_reason, c.is_carrier_controllable
        ORDER BY cancelled_flights DESC;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_basic_4, selection=None),
            ph.hbar(olap_basic_4, "cancellation_reason", "cancelled_flights",
                    title="Cancelled Flights by Reason", xlabel="Cancelled flights", ylabel=""),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Basic OLAP 5: Weekday vs. Weekend Operational Profile (`fact_flights` ⋈ `dim_date`)
    * **OLAP Operation:** Behavioral calendar slicing (`is_weekend` + `day_name`).
    * **Business Insight:** Compares flight volume, arrival delay rate, and average distance for each day of the week.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_basic_5 = mo.sql(
        """
        SELECT
            d.day_of_week,
            d.day_name,
            d.is_weekend,
            SUM(f.flight_count) AS total_flights,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(AVG(f.distance_miles), 0) AS avg_distance_miles
        FROM gold.fact_flights f
        JOIN gold.dim_date d ON f.date_key = d.date_key
        GROUP BY d.day_of_week, d.day_name, d.is_weekend
        ORDER BY d.day_of_week;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_basic_5, selection=None),
            ph.bar(olap_basic_5, "day_name", "arr_del15_pct",
                   title="Late-Arrival Rate by Day of Week", xlabel="", ylabel="Arrived 15+ min late (%)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ### 🟡 INTERMEDIATE OLAP QUERIES (Queries 6–10)
    #### Intermediate OLAP 6: Multi-Dimensional `ROLLUP` (Carrier Segment → Airline → Grand Total)
    * **OLAP Operation:** `GROUP BY ROLLUP(al.carrier_segment, al.airline_name)` computes hierarchical subtotals and a grand total in a single pass.
    * **Business Insight:** Compares Legacy vs. Low-Cost vs. Regional segment totals directly alongside individual airline performance.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_inter_6 = mo.sql(
        """
        SELECT
            CASE WHEN GROUPING(al.carrier_segment) = 1 THEN 'ALL SEGMENTS (GRAND TOTAL)' ELSE al.carrier_segment END AS carrier_segment,
            CASE WHEN GROUPING(al.carrier_segment) = 1 THEN '(all airlines)'
                 WHEN GROUPING(al.airline_name) = 1 THEN '>> Segment Subtotal'
                 ELSE al.airline_name END AS airline_name,
            SUM(f.flight_count) AS total_flights,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(AVG(f.arr_delay_min) FILTER (WHERE f.flight_status = 'Completed'), 2) AS avg_arr_delay_min
        FROM gold.fact_flights f
        JOIN gold.dim_airline al ON f.airline_key = al.airline_key
        GROUP BY ROLLUP (al.carrier_segment, al.airline_name)
        ORDER BY al.carrier_segment NULLS LAST, total_flights DESC;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_inter_6, selection=None),
            ph.rollup_hbar(olap_inter_6, "carrier_segment", "airline_name", "arr_del15_pct",
                           subtotal_label=">> Segment Subtotal", total_group="ALL SEGMENTS (GRAND TOTAL)",
                           title="Late-Arrival Rate: Airline -> Segment -> All (ROLLUP)",
                           xlabel="Arrived 15+ min late (%)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate OLAP 7: Multi-Dimensional `CUBE` (US Origin Region × Calendar Quarter)
    * **OLAP Operation:** `GROUP BY CUBE(orig.us_region, d.quarter_label)` generating all 4 combinations: `(Region, Quarter)`, `(Region, ALL)`, `(ALL, Quarter)`, and `(ALL, ALL)`.
    * **Business Insight:** Shows how each region's delay and cancellation rates move across the quarters.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_inter_7 = mo.sql(
        """
        SELECT
            COALESCE(orig.us_region, 'ALL REGIONS') AS us_region,
            COALESCE(d.quarter_label, 'FULL YEAR 2025') AS quarter_label,
            SUM(f.flight_count) AS departures,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct
        FROM gold.fact_flights f
        JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
        JOIN gold.dim_date d ON f.date_key = d.date_key
        GROUP BY CUBE (orig.us_region, d.quarter_label)
        ORDER BY orig.us_region NULLS LAST, d.quarter_label NULLS LAST;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_inter_7, selection=None),
            ph.cube_heatmap(olap_inter_7, "us_region", "quarter_label", "arr_del15_pct",
                           all_row="ALL REGIONS", all_col="FULL YEAR 2025",
                           title="Late-Arrival Rate by Origin Region and Quarter (CUBE cells)",
                           xlabel="", ylabel="", cbar_label="Arrived 15+ min late (%)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate OLAP 8: Role-Playing Dimension Route Analysis (Origin Airport ⋈ Fact ⋈ Dest Airport)
    * **OLAP Operation:** Joining `gold.dim_airport` twice (`orig` and `dest`) to analyze the 15 highest-volume routes and their schedule recovery.
    * **Business Insight:** Compares the delay rates of the busiest routes and how many minutes they recover in the air.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_inter_8 = mo.sql(
        """
        SELECT
            orig.airport_code || ' -> ' || dest.airport_code AS route_code,
            orig.city_name || ' to ' || dest.city_name AS city_pair,
            SUM(f.flight_count) AS total_flights,
            ROUND(AVG(f.distance_miles), 0) AS distance_miles,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(AVG(f.net_air_recovery_min) FILTER (WHERE f.flight_status = 'Completed'), 2) AS avg_air_recovery_min
        FROM gold.fact_flights f
        JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
        JOIN gold.dim_airport dest ON f.dest_airport_key = dest.airport_key
        GROUP BY orig.airport_code, dest.airport_code, orig.city_name, dest.city_name
        HAVING SUM(f.flight_count) >= 8000
        ORDER BY total_flights DESC
        LIMIT 15;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_inter_8, selection=None),
            ph.hbar(olap_inter_8, "route_code", "arr_del15_pct",
                    title="15 Busiest Routes: Late-Arrival Rate (busiest on top)",
                    xlabel="Arrived 15+ min late (%)", ylabel=""),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate OLAP 9: Root-Cause Delay Attribution by Carrier Segment (with BR-4's unattributed minutes)
    * **OLAP Operation:** Aggregating additive delay-cause measures across `dim_airline`, plus `unattributed_delay_min` so the causes add up to the total (BR-4).
    * **Business Insight:** Shows which causes account for the delay hours of each segment's late flights.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_inter_9 = mo.sql(
        """
        WITH segment_causes AS (
            SELECT
                al.carrier_segment,
                ROUND(SUM(f.carrier_delay_min) / 60.0, 0) AS carrier_hrs,
                ROUND(SUM(f.late_aircraft_delay_min) / 60.0, 0) AS late_aircraft_hrs,
                ROUND(SUM(f.nas_delay_min) / 60.0, 0) AS nas_hrs,
                ROUND(SUM(f.weather_delay_min) / 60.0, 0) AS weather_hrs,
                ROUND(SUM(f.security_delay_min) / 60.0, 0) AS security_hrs,
                ROUND(SUM(f.unattributed_delay_min) / 60.0, 0) AS unattributed_hrs
            FROM gold.fact_flights f
            JOIN gold.dim_airline al ON f.airline_key = al.airline_key
            WHERE f.arr_del15_count = 1
            GROUP BY al.carrier_segment
        )
        SELECT
            carrier_segment,
            carrier_hrs,
            late_aircraft_hrs,
            nas_hrs,
            weather_hrs,
            security_hrs,
            unattributed_hrs,
            (carrier_hrs + late_aircraft_hrs + nas_hrs + weather_hrs + security_hrs + unattributed_hrs) AS total_delay_hrs
        FROM segment_causes
        ORDER BY total_delay_hrs DESC;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_inter_9, selection=None),
            ph.stacked_bar_wide(olap_inter_9, "carrier_segment",
                             ["late_aircraft_hrs", "carrier_hrs", "nas_hrs", "weather_hrs", "security_hrs", "unattributed_hrs"],
                             labels=["Late aircraft", "Carrier", "NAS", "Weather", "Security", "Unattributed (BR-4)"],
                             title="Delay Hours of Late Flights by Cause", xlabel="", ylabel="Delay hours"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate OLAP 10: `GROUPING SETS` Multi-Slice Comparison (By Distance Band vs. By Departure Hour Block)
    * **OLAP Operation:** `GROUPING SETS` computes two distinct summary perspectives in a single scan without `UNION ALL` boilerplate.
    * **Business Insight:** Contrasts how flight stage length (`distance_band`) versus time-of-day wave (`Morning`, `Afternoon`, `Evening`, `Red-Eye`) relates to arrival delays.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_inter_10 = mo.sql(
        """
        SELECT
            CASE WHEN GROUPING(f.distance_band) = 0 THEN 'By Distance Band' ELSE 'By Time-of-Day Wave' END AS slice_dimension,
            COALESCE(
                f.distance_band,
                CASE
                    WHEN f.sched_dep_hour BETWEEN 5 AND 11 THEN '1. Morning Bank (05:00-11:59)'
                    WHEN f.sched_dep_hour BETWEEN 12 AND 16 THEN '2. Afternoon Bank (12:00-16:59)'
                    WHEN f.sched_dep_hour BETWEEN 17 AND 21 THEN '3. Evening Bank (17:00-21:59)'
                    ELSE '4. Night / Red-Eye (22:00-04:59)'
                END
            ) AS slice_bucket,
            SUM(f.flight_count) AS total_flights,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(AVG(f.net_air_recovery_min) FILTER (WHERE f.flight_status = 'Completed'), 2) AS avg_air_recovery_min
        FROM gold.fact_flights f
        GROUP BY GROUPING SETS (
            (f.distance_band),
            (
                CASE
                    WHEN f.sched_dep_hour BETWEEN 5 AND 11 THEN '1. Morning Bank (05:00-11:59)'
                    WHEN f.sched_dep_hour BETWEEN 12 AND 16 THEN '2. Afternoon Bank (12:00-16:59)'
                    WHEN f.sched_dep_hour BETWEEN 17 AND 21 THEN '3. Evening Bank (17:00-21:59)'
                    ELSE '4. Night / Red-Eye (22:00-04:59)'
                END
            )
        )
        ORDER BY slice_dimension, slice_bucket;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_inter_10, selection=None),
            ph.hbar_by_group(olap_inter_10, "slice_bucket", "arr_del15_pct", "slice_dimension",
                            title="Late-Arrival Rate by Two Slices (GROUPING SETS)",
                            xlabel="Arrived 15+ min late (%)", ylabel=""),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ---
    ### 🔴 INTERMEDIATE+ OLAP QUERIES (Queries 11–15: Multi-CTE + Analytical Window Functions)
    #### Intermediate+ OLAP 11: Top 2 Busiest Hub Airports per US Region (`CTE` + `ROW_NUMBER()` + `QUALIFY`)
    * **OLAP Operation:** Partitioned window ranking over `dim_airport` joined to `fact_flights`, filtered via DuckDB's `QUALIFY` clause.
    * **Business Insight:** Identifies the two busiest airports in each US region along with their regional departure share.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_adv_11 = mo.sql(
        """
        WITH regional_hubs AS (
            SELECT
                orig.us_region,
                orig.airport_code,
                orig.city_name,
                SUM(f.flight_count) AS departures,
                ROUND(100.0 * SUM(f.dep_del15_count) / NULLIF(SUM(f.departed_count), 0), 2) AS dep_del15_pct
            FROM gold.fact_flights f
            JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
            GROUP BY orig.us_region, orig.airport_code, orig.city_name
        )
        SELECT
            us_region,
            ROW_NUMBER() OVER (PARTITION BY us_region ORDER BY departures DESC) AS region_rank,
            airport_code,
            city_name,
            departures,
            ROUND(100.0 * departures / SUM(departures) OVER (PARTITION BY us_region), 2) AS regional_share_pct,
            dep_del15_pct
        FROM regional_hubs
        QUALIFY region_rank <= 2
        ORDER BY us_region, region_rank;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_adv_11, selection=None),
            ph.hbar_by_group(olap_adv_11, "airport_code", "departures", "us_region",
                            title="Two Busiest Airports per Region", xlabel="Departures", ylabel=""),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate+ OLAP 12: Month-over-Month Delay Rate Momentum (`CTE` + `LAG()` Window Function)
    * **OLAP Operation:** Time-series window comparison (`LAG`) across `dim_date` months.
    * **Business Insight:** Pinpoints the months where the arrival delay rate jumps or recovers, in percentage points (`mom_delta_pts`).
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_adv_12 = mo.sql(
        """
        WITH monthly_kpis AS (
            SELECT
                d.month_num,
                d.month_name,
                SUM(f.flight_count) AS flights,
                ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct
            FROM gold.fact_flights f
            JOIN gold.dim_date d ON f.date_key = d.date_key
            GROUP BY d.month_num, d.month_name
        )
        SELECT
            month_num,
            month_name,
            flights,
            arr_del15_pct,
            LAG(arr_del15_pct) OVER (ORDER BY month_num) AS prior_month_pct,
            ROUND(arr_del15_pct - LAG(arr_del15_pct) OVER (ORDER BY month_num), 2) AS mom_delta_pts
        FROM monthly_kpis
        ORDER BY month_num;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_adv_12, selection=None),
            ph.bar_vs_zero(olap_adv_12, "month_name", "mom_delta_pts", rotation=45,
                          title="Month-over-Month Change in Late-Arrival Rate (orange = worse)",
                          xlabel="", ylabel="Change (percentage points)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate+ OLAP 13: Pareto 80/20 Concentration of Total Delay Minutes (`CTE` + Running `SUM() OVER`)
    * **OLAP Operation:** Cumulative window sum (`ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`) ranked by carrier delay volume.
    * **Business Insight:** Shows how many airlines it takes to reach 80% of all late-arrival delay minutes.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_adv_13 = mo.sql(
        """
        WITH carrier_delays AS (
            SELECT
                al.airline_code,
                al.airline_name,
                ROUND(SUM(f.arr_delay_pos_min) / 1e6, 2) AS total_delay_millions_min
            FROM gold.fact_flights f
            JOIN gold.dim_airline al ON f.airline_key = al.airline_key
            WHERE f.arr_del15_count = 1
            GROUP BY al.airline_code, al.airline_name
        )
        SELECT
            ROW_NUMBER() OVER (ORDER BY total_delay_millions_min DESC) AS pareto_rank,
            airline_code,
            airline_name,
            total_delay_millions_min,
            ROUND(100.0 * total_delay_millions_min / SUM(total_delay_millions_min) OVER (), 2) AS share_pct,
            ROUND(100.0 * SUM(total_delay_millions_min) OVER (
                ORDER BY total_delay_millions_min DESC
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) / SUM(total_delay_millions_min) OVER (), 2) AS cumulative_pareto_pct
        FROM carrier_delays
        ORDER BY pareto_rank;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_adv_13, selection=None),
            ph.cumulative_share(olap_adv_13, "airline_code", "cumulative_pareto_pct",
                             title="Pareto: Cumulative Share of Late-Arrival Delay Minutes",
                             xlabel="Airlines, most delay minutes first", ylabel="Cumulative share (%)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate+ OLAP 14: Airport Taxi-Out Quartile vs. Departure Delay Impact (`Multiple CTEs` + `NTILE(4)` & `PERCENT_RANK()`)
    * **OLAP Operation:** Multi-stage CTE bucketing high-volume airports (`>=10,000` departures) into `NTILE(4)` ground-congestion quartiles and computing `PERCENT_RANK()`.
    * **Business Insight:** Compares the departure delay rate of the most ground-congested airports (`Quartile 4`) with the least congested (`Quartile 1`).
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_adv_14 = mo.sql(
        """
        WITH airport_ops AS (
            SELECT
                orig.airport_code,
                orig.city_name,
                SUM(f.flight_count) AS departures,
                ROUND(AVG(f.taxi_out_min) FILTER (WHERE f.flight_status <> 'Cancelled'), 2) AS avg_taxi_out_min,
                ROUND(100.0 * SUM(f.dep_del15_count) / NULLIF(SUM(f.departed_count), 0), 2) AS dep_del15_pct
            FROM gold.fact_flights f
            JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
            GROUP BY orig.airport_code, orig.city_name
            HAVING SUM(f.flight_count) >= 10000
        ),
        ranked_airports AS (
            SELECT
                *,
                NTILE(4) OVER (ORDER BY avg_taxi_out_min) AS taxi_congestion_quartile,
                ROUND(100.0 * PERCENT_RANK() OVER (ORDER BY dep_del15_pct), 1) AS delay_percentile
            FROM airport_ops
        )
        SELECT
            taxi_congestion_quartile,
            COUNT(*) AS airports_in_quartile,
            ROUND(AVG(avg_taxi_out_min), 2) AS mean_taxi_out_min,
            ROUND(AVG(dep_del15_pct), 2) AS mean_dep_del15_pct,
            ROUND(AVG(delay_percentile), 1) AS mean_delay_percentile
        FROM ranked_airports
        GROUP BY taxi_congestion_quartile
        ORDER BY taxi_congestion_quartile;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_adv_14, selection=None),
            ph.bar(olap_adv_14, "taxi_congestion_quartile", "mean_dep_del15_pct",
                   title="Late-Departure Rate by Taxi-Out Quartile",
                   xlabel="Taxi-out quartile (1 = shortest taxi-out, 4 = longest)",
                   ylabel="Departed 15+ min late (%, airport mean)"),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    #### Intermediate+ OLAP 15: Carrier Reliability vs. Industry Benchmark (`Multiple CTEs` + Scalar Cross-Join + `DENSE_RANK()`)
    * **OLAP Operation:** Compares each carrier's arrival delay rate and cancellation rate against the 2025 industry baseline, ranking carriers by a composite disruption index.
    * **Business Insight:** One scorecard showing which airlines outperform (`negative variance`) or underperform (`positive variance`) the national average.
    """)
    return


@app.cell
def _(con, gold_ready, mo, ph):
    assert gold_ready
    olap_adv_15 = mo.sql(
        """
        WITH national_baseline AS (
            SELECT
                ROUND(100.0 * SUM(arr_del15_count) / NULLIF(SUM(completed_count), 0), 2) AS nat_del15_pct,
                ROUND(100.0 * SUM(cancelled_count) / SUM(flight_count), 2) AS nat_cancel_pct
            FROM gold.fact_flights
        ),
        carrier_summary AS (
            SELECT
                al.airline_code,
                al.airline_name,
                al.carrier_segment,
                SUM(f.flight_count) AS flights,
                ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS del15_pct,
                ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct
            FROM gold.fact_flights f
            JOIN gold.dim_airline al ON f.airline_key = al.airline_key
            GROUP BY al.airline_code, al.airline_name, al.carrier_segment
        )
        SELECT
            DENSE_RANK() OVER (ORDER BY (c.del15_pct + 3.0 * c.cancel_pct) ASC) AS reliability_rank,
            c.airline_code,
            c.airline_name,
            c.carrier_segment,
            c.flights,
            c.del15_pct,
            n.nat_del15_pct AS industry_del15_pct,
            ROUND(c.del15_pct - n.nat_del15_pct, 2) AS del15_vs_industry_pts,
            c.cancel_pct,
            ROUND(c.cancel_pct - n.nat_cancel_pct, 2) AS cancel_vs_industry_pts
        FROM carrier_summary c
        CROSS JOIN national_baseline n
        ORDER BY reliability_rank;
        """,
        engine=con,
        output=False,
    )
    mo.vstack(
        [
            mo.ui.table(olap_adv_15, selection=None),
            ph.hbar_vs_zero(olap_adv_15, "airline_code", "del15_vs_industry_pts",
                           title="Late-Arrival Rate vs Industry (blue = better), in Reliability-Rank Order",
                           xlabel="Difference from the industry rate (percentage points)", ylabel=""),
        ]
    )
    return


@app.cell
def _(mo):
    mo.md(
        """
        ---
        ## 🎛️ STAGE 5: LIVE CLASSROOM DEMO CONSOLE (Interactive Star Schema Slicer)
        * **Medallion Stage:** **GOLD** (Interactive OLAP Slice & Dice for Live Lecture Demos)
        * **How to use in class:** Change the **Origin US Region**, **Carrier Segment**, **Calendar Quarter**, or **Minimum Airport Departures** controls below. Marimo re-runs the Star Schema query against `gold.fact_flights` in real time.
        """
    )
    demo_region = mo.ui.dropdown(
        options=["ALL", "Northeast", "Midwest", "South", "West", "US Territories"],
        value="ALL",
        label="Origin Region (dim_airport)",
    )
    demo_segment = mo.ui.dropdown(
        options=["ALL", "Legacy / Full-Service", "Low-Cost / ULCC", "Regional Partner"],
        value="ALL",
        label="Carrier Segment (dim_airline)",
    )
    demo_quarter = mo.ui.dropdown(
        options=["ALL", "Q1", "Q2", "Q3", "Q4"],
        value="ALL",
        label="Calendar Quarter (dim_date)",
    )
    demo_min_flights = mo.ui.slider(
        start=500,
        stop=25000,
        step=500,
        value=5000,
        label="Min Departures per Airport",
    )
    mo.hstack([demo_region, demo_segment, demo_quarter, demo_min_flights], gap=2)
    return demo_min_flights, demo_quarter, demo_region, demo_segment


@app.cell
def _(
    con,
    demo_min_flights,
    demo_quarter,
    demo_region,
    demo_segment,
    gold_ready,
    mo,
):
    assert gold_ready
    _reg = demo_region.value
    _seg = demo_segment.value
    _qtr = demo_quarter.value
    _min_f = int(demo_min_flights.value)

    live_demo_results = mo.sql(
        f"""
        SELECT
            orig.us_region,
            orig.airport_code,
            orig.city_name,
            al.airline_code,
            al.airline_name,
            al.carrier_segment,
            SUM(f.flight_count) AS departures,
            ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct,
            ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct,
            ROUND(AVG(f.taxi_out_min) FILTER (WHERE f.flight_status <> 'Cancelled'), 2) AS avg_taxi_out_min,
            ROUND(AVG(f.arr_delay_min) FILTER (WHERE f.flight_status = 'Completed'), 2) AS avg_arr_delay_min
        FROM gold.fact_flights f
        JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
        JOIN gold.dim_airline al ON f.airline_key = al.airline_key
        JOIN gold.dim_date d ON f.date_key = d.date_key
        WHERE ('{_reg}' = 'ALL' OR orig.us_region = '{_reg}')
          AND ('{_seg}' = 'ALL' OR al.carrier_segment = '{_seg}')
          AND ('{_qtr}' = 'ALL' OR d.quarter_label = '{_qtr}')
        GROUP BY orig.us_region, orig.airport_code, orig.city_name, al.airline_code, al.airline_name, al.carrier_segment
        HAVING SUM(f.flight_count) >= {_min_f}
        ORDER BY arr_del15_pct DESC
        LIMIT 25;
        """,
        engine=con,
    )
    return


@app.cell
def _(mo):
    mo.md("""
    ---
    ## 🎓 STAGE 6: LAB EXERCISES & SELF-CHECK SOLUTIONS
    Assign these 6 hands-on exercises to students using `flights_dw.duckdb` in Marimo or the DuckDB CLI. Each exercise targets a specific layer of the Medallion + Kimball Star Schema pipeline.

    ### Exercise 1 — Bronze Layer Lineage Audit (`bronze.flights_raw`)
    **Task:** Write a pure SQL query against `bronze.flights_raw` to count how many rows have a missing (`NULL`) vs. a populated `CancellationCode`, grouped by `_source_file` for Q1 (`01`, `02`, `03`).
    **Why it matters:** Bronze stores the source as received: an empty CSV field arrives as `NULL`, not as `''`.

    ### Exercise 2 — Silver Layer Data Quality Anomaly Hunt (`silver.flights_cleaned`)
    **Task:** Find the top 10 flights in `silver.flights_cleaned` with the greatest **airborne schedule recovery** (most negative `net_air_recovery_min`, i.e., `arr_delay_min - dep_delay_min` where `flight_status = 'Completed'`). Display `flight_date`, `airline_code`, `origin_airport`, `dest_airport`, `dep_delay_min`, `arr_delay_min`, and `net_air_recovery_min`. Then compare the top flight with its `crs_elapsed_min`: is its recovery physically possible?

    ### Exercise 3 — Gold Degenerate Slicing
    **Task:** Using `gold.fact_flights` and `gold.dim_date`, compare **Weekend vs. Weekday** arrival delay rates (`arr_del15_pct`, BR-3) specifically for **Evening Bank (`sched_dep_hour BETWEEN 17 AND 21`)** flights across each calendar quarter (`quarter_label`).

    ### Exercise 4 — Role-Playing Dimension Intra-Regional vs. Cross-Regional Flights
    **Task:** Join `gold.fact_flights` to `gold.dim_airport` **twice** (`orig` and `dest`) to classify every flight as `'Intra-Regional'` (`orig.us_region = dest.us_region`) or `'Cross-Regional'` (`orig.us_region <> dest.us_region`). Compare total flights, average distance, and arrival delay percentage between the two categories.

    ### Exercise 5 — Intermediate OLAP (`ROLLUP` by Region & State)
    **Task:** Write a `GROUP BY ROLLUP (orig.us_region, orig.state_code)` query on `gold.fact_flights` ⋈ `gold.dim_airport` showing total departures and cancellation rate (`cancel_pct`) for the `'West'` region, including state-level rows, the `'West'` regional subtotal, and the grand total. Label the subtotal and total rows with `GROUPING()` and list them last. (With the `WHERE`, the grand total equals the West subtotal: why?)

    ### Exercise 6 — Intermediate+ OLAP (Window Function: Worst Origin Airport per Airline)
    **Task:** Using a CTE and `ROW_NUMBER() OVER (PARTITION BY al.airline_code ORDER BY ... DESC)` with `QUALIFY`, find each airline's **single worst origin airport** (highest `arr_del15_pct`) among airports where that airline operated at least `2,000` flights in 2025.
    """)
    return


@app.cell
def _(mo):
    mo.accordion(
        {
            "🔑 Instructor Answer Key — Reference SQL Solutions (Click to Expand)": mo.md(
                """
                #### Solution 1 (Bronze Lineage Audit)
                ```sql
                SELECT
                    _source_file,
                    COUNT(*) FILTER (WHERE CancellationCode IS NULL) AS missing_code_rows,
                    COUNT(*) FILTER (WHERE CancellationCode IS NOT NULL) AS populated_code_rows
                FROM bronze.flights_raw
                WHERE _source_file IN ('flight_delays_2025_01.csv', 'flight_delays_2025_02.csv', 'flight_delays_2025_03.csv')
                GROUP BY _source_file
                ORDER BY _source_file;
                ```

                #### Solution 2 (Silver Airborne Recovery)
                ```sql
                SELECT
                    flight_date,
                    airline_code,
                    origin_airport,
                    dest_airport,
                    dep_delay_min,
                    arr_delay_min,
                    net_air_recovery_min
                FROM silver.flights_cleaned
                WHERE flight_status = 'Completed'
                  AND net_air_recovery_min IS NOT NULL
                ORDER BY net_air_recovery_min ASC
                LIMIT 10;
                ```

                #### Solution 3 (Gold Evening Bank: Weekend vs. Weekday by Quarter)
                ```sql
                SELECT
                    d.quarter_label,
                    d.is_weekend,
                    SUM(f.flight_count) AS evening_flights,
                    ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct
                FROM gold.fact_flights f
                JOIN gold.dim_date d ON f.date_key = d.date_key
                WHERE f.sched_dep_hour BETWEEN 17 AND 21
                GROUP BY d.quarter_label, d.is_weekend
                ORDER BY d.quarter_label, d.is_weekend;
                ```

                #### Solution 4 (Role-Playing Dimension: Intra-Regional vs. Cross-Regional)
                ```sql
                SELECT
                    CASE WHEN orig.us_region = dest.us_region THEN 'Intra-Regional' ELSE 'Cross-Regional' END AS corridor_type,
                    SUM(f.flight_count) AS total_flights,
                    ROUND(AVG(f.distance_miles), 0) AS avg_distance_miles,
                    ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct
                FROM gold.fact_flights f
                JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
                JOIN gold.dim_airport dest ON f.dest_airport_key = dest.airport_key
                GROUP BY corridor_type
                ORDER BY total_flights DESC;
                ```

                #### Solution 5 (ROLLUP by Region & State)
                ```sql
                SELECT
                    CASE WHEN GROUPING(orig.us_region) = 1 THEN 'GRAND TOTAL' ELSE orig.us_region END AS us_region,
                    CASE WHEN GROUPING(orig.us_region) = 1 THEN '(all states)' WHEN GROUPING(orig.state_code) = 1 THEN '>> Region Subtotal' ELSE orig.state_code END AS state_code,
                    SUM(f.flight_count) AS departures,
                    ROUND(100.0 * SUM(f.cancelled_count) / SUM(f.flight_count), 2) AS cancel_pct
                FROM gold.fact_flights f
                JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
                WHERE orig.us_region = 'West'
                GROUP BY ROLLUP (orig.us_region, orig.state_code)
                ORDER BY GROUPING(orig.us_region), GROUPING(orig.state_code), departures DESC;
                ```

                #### Solution 6 (Window Function + QUALIFY: Worst Hub per Carrier)
                ```sql
                WITH carrier_hubs AS (
                    SELECT
                        al.airline_code,
                        al.airline_name,
                        orig.airport_code,
                        orig.city_name,
                        SUM(f.flight_count) AS departures,
                        ROUND(100.0 * SUM(f.arr_del15_count) / NULLIF(SUM(f.completed_count), 0), 2) AS arr_del15_pct
                    FROM gold.fact_flights f
                    JOIN gold.dim_airline al ON f.airline_key = al.airline_key
                    JOIN gold.dim_airport orig ON f.origin_airport_key = orig.airport_key
                    GROUP BY al.airline_code, al.airline_name, orig.airport_code, orig.city_name
                    HAVING SUM(f.flight_count) >= 2000
                )
                SELECT
                    airline_code,
                    airline_name,
                    airport_code AS worst_origin_airport,
                    city_name,
                    departures,
                    arr_del15_pct
                FROM carrier_hubs
                QUALIFY ROW_NUMBER() OVER (PARTITION BY airline_code ORDER BY arr_del15_pct DESC) = 1
                ORDER BY arr_del15_pct DESC;
                ```
                """
            )
        }
    )
    return


if __name__ == "__main__":
    app.run()
