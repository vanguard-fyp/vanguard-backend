"""Incident intelligence: canonical analysis pipeline, contract and overview.

Modules:
* contract       — typed assessment contract shared by writer and readers
* deterministic  — pure-code formulas (exposure, trajectory, access, staffing)
* reasoning      — LLM interpretation with output validation
* repository     — idempotent run bookkeeping for incident_assessments
* pipeline       — single authoritative orchestration
* overview       — ranked Disaster Intelligence overview
"""
