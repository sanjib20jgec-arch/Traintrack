# Phase 2 verification record

Date: 2026-12-26  
Branch: `arena/d43d4b35-traintrack`

## Representative data

The verification database was built from RailGrid snapshot `2026.12.15` using
`backend/scripts/import_railgrid.py`. The import produced 9,744 geocoded stations
in the database (9,742 imported feed rows plus two pre-existing seed stations),
19 zones, 68 divisions, and 17,551 feed train services. The verified
wire-incompatible count is **69** service IDs.

## API budget

Local FastAPI `TestClient` measurements used four requests per path; the table
reports the median of the last three after warm-up. The regression budget for
this representative snapshot is **under 100 ms median per request**, with station
pages capped at 500 rows. This is a local regression budget, not a production
latency guarantee.

| Request | Median ms | Bytes | Total / rows |
|---|---:|---:|---:|
| `/api/v1/stations/?page=1&pageSize=500` | 22.93 | 99,320 | 9,744 / 500 |
| `/api/v1/stations/?page=20&pageSize=500` | 42.26 | 48,338 | 9,744 / 244 |
| `/api/v1/stations/?page=1&pageSize=500&zone=NR` | 40.01 | 97,637 | 1,091 / 500 |
| `/api/v1/trains/?page=1&pageSize=200&zone=NR` | 10.84 | 6,308 | 14 / 14 |
| `/api/v1/overview` | 10.95 | 1,530 | 111 / — |
| `/api/v1/zones` | 9.98 | 10,955 | 19 / 19 |
| `/api/v1/analytics` | 13.12 | 8,406 | — / — |
| `/api/v1/alerts/?pageSize=100` | 6.47 | 1,231 | 4 / — |
| `/api/v1/stations/NDLS` | 12.10 | 42,940 | — / — |
| `/api/v1/trains/12951` | 8.64 | 5,054 | — / — |
| `/api/v1/network/feed-stats` | 16.18 | 518 | — / — |

## Bounded-storage soak

`tests/test_import_invariants.py::test_retention_soak_remains_bounded` runs three
retention cycles with 5,001 expired observations and 5,001 expired resolved
alerts per cycle. Each cycle prunes in 5,000-row batches. After every cycle the
database retains only one fresh observation and two alerts (one fresh resolved
alert and one persistent active alert), demonstrating that expired batches do
not accumulate. The test passed locally.

## Migration and correctness checks

- Fresh and legacy schema migrations are covered by automated tests.
- The pre-change real database migrated without row loss; its legacy feed reports
  17,482 wire-compatible and 69 wire-incompatible services.
- Geometry, route-distance, ETA, midnight/day-offset, numeric-ID, history, and
  replay invariants are covered by the backend suite.
- The complete backend suite passed Ruff and pytest; the only warning was the
  existing Starlette TestClient deprecation warning.
