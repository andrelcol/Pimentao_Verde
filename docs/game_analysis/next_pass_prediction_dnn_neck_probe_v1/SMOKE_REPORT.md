# SMOKE_REPORT

## A (flag false)
- lifecycle: VALID
- port: 49080
- probe_events: 0 (must be 0)

## C (flag true, logger only)
- lifecycle: VALID
- port: 49090
- probe_events: 409 (must be >0)

## Result
`SMOKE_OK`
