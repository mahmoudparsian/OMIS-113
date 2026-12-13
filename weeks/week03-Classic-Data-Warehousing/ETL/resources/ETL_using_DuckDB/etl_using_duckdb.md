# ETL Example using DuckDB

**Extract** a year of raw CSV files, **transform** them with SQL, and **load** the result as a compressed, partitioned
Parquet dataset: the whole pipeline in one DuckDB session, no other tools.

> Output from **DuckDB 2.0.0** (run 2026-12-09). Every query that lists rows has an `ORDER BY` with tie-breakers, so you get the same rows.

## Input source

Data: **US Flight Delays 2025**: every US domestic flight in 2025, **7,001,619 rows** in 12 monthly CSV files
(1.4 GB). Download the ZIP (256 MB):

`https://mapreduce4hackers.com/data/us_flight_delays_2025/flight_delays_2025.zip`

Unzip it into a folder named `flight_delays_2025`, then start DuckDB in the folder that **contains** it:

~~~
% unzip flight_delays_2025.zip -d flight_delays_2025
~~~

The folder now holds `flight_delays_2025_01.csv` … `flight_delays_2025_12.csv`.

## The three steps

| Step | What happens | Statements below |
|---|---|---|
| **Extract** | read all 12 CSV files (one glob pattern) into one table | `CREATE TABLE flights AS SELECT * FROM read_csv(...)` |
| (profile) | check what arrived: row count, sample rows, column types | `COUNT(*)`, `ORDER BY … LIMIT 5`, `DESCRIBE` |
| **Transform** | aggregate, and keep one row per group with `ROW_NUMBER()` | delay hours per airline; the last flight on every route |
| **Load** | write Parquet, one folder per month, and read it back to check | `COPY … (FORMAT parquet, PARTITION_BY (Month))` |

## DuckDB session

~~~sql
% duckdb
DuckDB v2.0.0 (Cyanoptera)
Enter ".help" for usage hints.
memory D CREATE TABLE flights AS SELECT * FROM read_csv('flight_delays_2025/flight_delays_2025_*.csv');
memory D SELECT COUNT(*) FROM flights;
┌──────────────┐
│ count_star() │
│    int64     │
├──────────────┤
│      7001619 │
└──────────────┘
memory D SELECT FlightDate, Reporting_Airline, Origin, Dest, DepDelay, ArrDelay
         FROM flights
         ORDER BY FlightDate, Reporting_Airline, Flight_Number_Reporting_Airline, Origin
         LIMIT 5;
┌────────────┬───────────────────┬─────────┬─────────┬──────────┬──────────┐
│ FlightDate │ Reporting_Airline │ Origin  │  Dest   │ DepDelay │ ArrDelay │
│    date    │      varchar      │ varchar │ varchar │  double  │  double  │
├────────────┼───────────────────┼─────────┼─────────┼──────────┼──────────┤
│ 2025-01-01 │ AA                │ JFK     │ LAX     │     -3.0 │     -7.0 │
│ 2025-01-01 │ AA                │ LAX     │ JFK     │     -4.0 │    -47.0 │
│ 2025-01-01 │ AA                │ JFK     │ LAX     │     -9.0 │    -33.0 │
│ 2025-01-01 │ AA                │ LAX     │ JFK     │     41.0 │     -5.0 │
│ 2025-01-01 │ AA                │ MSY     │ ORD     │    149.0 │    164.0 │
└────────────┴───────────────────┴─────────┴─────────┴──────────┴──────────┘
memory D DESCRIBE flights;
┌────────────────────────────────────────────────────────────────────────────────────┐
│                                      flights                                       │
│                                                                                    │
│ Year                            bigint     Quarter                         bigint  │
│ Month                           bigint     DayofMonth                      bigint  │
│ DayOfWeek                       bigint     FlightDate                      date    │
│ Reporting_Airline               varchar    Flight_Number_Reporting_Airline bigint  │
│ Origin                          varchar    OriginCityName                  varchar │
│ OriginState                     varchar    Dest                            varchar │
│ DestCityName                    varchar    DestState                       varchar │
│ CRSDepTime                      varchar    DepTime                         varchar │
│ DepDelay                        double     DepDelayMinutes                 double  │
│ DepDel15                        double     TaxiOut                         double  │
│ WheelsOff                       varchar    WheelsOn                        varchar │
│ TaxiIn                          double     CRSArrTime                      varchar │
│ ArrTime                         varchar    ArrDelay                        double  │
│ ArrDelayMinutes                 double     ArrDel15                        double  │
│ Cancelled                       double     CancellationCode                varchar │
│ Diverted                        double     CRSElapsedTime                  double  │
│ ActualElapsedTime               double     AirTime                         double  │
│ Distance                        double     CarrierDelay                    double  │
│ WeatherDelay                    double     NASDelay                        double  │
│ SecurityDelay                   double     LateAircraftDelay               double  │
└────────────────────────────────────────────────────────────────────────────────────┘
memory D SELECT Reporting_Airline,
                COUNT(*) AS flights,
                ROUND(SUM(ArrDelayMinutes) / 60) AS delay_hours
         FROM flights
         GROUP BY Reporting_Airline
         ORDER BY delay_hours DESC, Reporting_Airline;
┌───────────────────┬─────────┬─────────────┐
│ Reporting_Airline │ flights │ delay_hours │
│      varchar      │  int64  │   double    │
├───────────────────┼─────────┼─────────────┤
│ AA                │  973653 │    355900.0 │
│ WN                │ 1391885 │    305458.0 │
│ DL                │ 1026332 │    259823.0 │
│ OO                │  839821 │    251357.0 │
│ UA                │  795271 │    217111.0 │
│ OH                │  248735 │    102518.0 │
│ YX                │  346036 │     90924.0 │
│ F9                │  198065 │     79143.0 │
│ B6                │  231413 │     78669.0 │
│ MQ                │  299322 │     69788.0 │
│ NK                │  194515 │     53403.0 │
│ AS                │  245588 │     53005.0 │
│ G4                │  130899 │     48189.0 │
│ HA                │   80084 │     14412.0 │
└───────────────────┴─────────┴─────────────┘
  14 rows                         3 columns
memory D CREATE OR REPLACE TABLE last_flight_per_route AS
         SELECT Origin, Dest, FlightDate, CRSDepTime, Reporting_Airline,
                Flight_Number_Reporting_Airline AS flight_number, ArrDelay
         FROM (
             SELECT *,
                    ROW_NUMBER() OVER (PARTITION BY Origin, Dest
                                       ORDER BY FlightDate DESC, CRSDepTime DESC,
                                                Reporting_Airline, Flight_Number_Reporting_Airline) AS row_num
             FROM flights
         ) ranked
         WHERE row_num = 1;
memory D SELECT COUNT(*) FROM last_flight_per_route;
┌──────────────┐
│ count_star() │
│    int64     │
├──────────────┤
│         6938 │
└──────────────┘
memory D SELECT * FROM last_flight_per_route ORDER BY Origin, Dest LIMIT 5;
┌─────────┬─────────┬────────────┬────────────┬───────────────────┬───────────────┬──────────┐
│ Origin  │  Dest   │ FlightDate │ CRSDepTime │ Reporting_Airline │ flight_number │ ArrDelay │
│ varchar │ varchar │    date    │  varchar   │      varchar      │     int64     │  double  │
├─────────┼─────────┼────────────┼────────────┼───────────────────┼───────────────┼──────────┤
│ ABE     │ BNA     │ 2025-12-30 │ 1605       │ G4                │           329 │    233.0 │
│ ABE     │ CLT     │ 2025-12-31 │ 1715       │ OH                │          5502 │    -20.0 │
│ ABE     │ DEN     │ 2025-10-26 │ 0730       │ G4                │           174 │    -14.0 │
│ ABE     │ FLL     │ 2025-12-31 │ 0700       │ G4                │          1796 │    -25.0 │
│ ABE     │ MCO     │ 2025-12-30 │ 1437       │ G4                │          1799 │     41.0 │
└─────────┴─────────┴────────────┴────────────┴───────────────────┴───────────────┴──────────┘
memory D COPY flights TO 'output'
              (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (Month), OVERWRITE true);
memory D SELECT COUNT(*) FROM read_parquet('output/*/*.parquet');
┌──────────────┐
│ count_star() │
│    int64     │
├──────────────┤
│      7001619 │
└──────────────┘
memory D .exit
~~~

`ArrDelayMinutes` counts only late minutes (early arrivals count as 0), so `delay_hours` is the total time passengers
arrived late. `ROW_NUMBER() OVER (PARTITION BY Origin, Dest ORDER BY FlightDate DESC, …)` numbers the flights of each
route from newest to oldest; `WHERE row_num = 1` keeps the newest one: **6,938** routes, one row each.

## Examine the saved files

~~~
% ls -1 output
Month=1
Month=10
Month=11
Month=12
Month=2
Month=3
Month=4
Month=5
Month=6
Month=7
Month=8
Month=9
% ls output/Month=1
data_0.parquet
~~~

- **1.4 GB of CSV → about 150 MB of Parquet** (about 9 times smaller; the exact size varies a little from run to run): Parquet stores each column together and compresses it (`zstd`).
- **One folder per month** (`Month=1`, …): a query that filters on `Month` reads only the folders it needs, and
  `read_parquet('output/*/*.parquet')` still sees one table: the read-back count, **7,001,619**, equals the original.

Background reading: [Basics of DuckDB: building an ETL](Basics_of_DuckDB_building_an_ETL.pdf) (article, PDF copy).
