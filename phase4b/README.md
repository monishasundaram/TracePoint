# TRACEPOINT - Phase 4, Part B (timeline: database, API, tests)

Adds: migration `0004_events` (events + annotations), event/annotation models, the extraction job
(CSV / JSON / text), listing with filters and search, manual events, annotations, source comparison,
rule-based anomaly detection, CSV/JSON export with custody logging, and text-file timestamp mapping.

Needs: Phase 4 Part A (`backend\app\timeline_engine\*`, 136 unit tests passing) and migration
`0003_job_queue_clock`. The script refuses to run without them.

## Apply (PowerShell)

    cd C:\dev\tracepoint\backend
    .venv\Scripts\Activate.ps1
    cd ..
    python phase4b\apply_phase4b.py --check      # verifies everything, changes nothing
    python phase4b\apply_phase4b.py              # applies; backs up edited files to backend\.phase4b_backup\
    cd backend
    alembic upgrade head                         # ends at 0004_events
    alembic current
    pytest tests/unit -q                         # expect 136 passed
    pytest -q                                    # expect 233 passed

If `--check` reports a problem it has changed nothing: send me its output.
To undo: copy the files from `backend\.phase4b_backup\` back, delete the new files listed by the script,
and run `alembic downgrade 0003_job_queue_clock`.

## What changes in existing files
- `models/evidence.py`   JobKind gains `extract_events`
- `schemas/analysis.py`  EventMapping gains `assume_year`
- `services/analysis_service.py`  text evidence can be mapped (field = detected pattern); year-less
  timestamps now require `assume_year`; time-zone note reworded
- `api/v1/router.py`     includes the timeline router
- `tests/integration/test_analysis.py`  one test now expects the new text-mapping behaviour

## New endpoints (all under /api/v1/investigations/{id}/)
    POST   evidence/{eid}/events/extract
    GET    events                         ?from&to&evidence_id&origin&timestamp_status&category&q&group_key&include_undated
    POST   events                         (manual event; time zone required)
    GET    events/{event_id}
    PATCH  events/{event_id}              (manual events; author or lead)
    DELETE events/{event_id}              (manual events; author or lead)
    POST   events/{event_id}/annotations
    GET    timeline/compare               ?evidence_id=&evidence_id=   (2-6 sources)
    GET    timeline/anomalies             ?evidence_id=
    GET    timeline/export                ?format=csv|json + the same filters as /events
