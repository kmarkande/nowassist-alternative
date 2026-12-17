# NemoClaw - NowAssist Alternative for ServiceNow

## What it does
Replaces ServiceNow NowAssist for ITSM + HRSD with 【entity-NVIDIA¦canonical_name=NVIDIA】 Nemotron.
5 functions only: Incident Summarization, Case Summarization, Chat Summarization, Resolution Notes Generation, Incident Classification / Assignment.

## Architecture
ServiceNow PDI (Cloud) -> Business Rule Webhook -> Render (Cloud) -> NemoClaw Agent -> Scripted REST Write-back

## Safety - Non-negotiable
- No auto-resolve, auto-close, auto-apply of state/priority/assignment/close notes
- Agent only suggests, drafts, summarizes. Human approves.
- Guard (Worker + Guard pattern): Guard checks every action before Worker runs. Blocks prompt injection, PII leak, state change.
- Secrets only in Render Environment Variables, never in GitHub.

## NemoClaw Pattern
- Worker: `run_worker()` in nemoclaws.py calls 【entity-NVIDIA¦canonical_name=NVIDIA】 Nemotron `【entity-nvidia¦canonical_name=NVIDIA】/nemotron-3.5-bolt-e4b` via `https://integrate.api.nvidia.com/v1`
- Guard: `guard_check()` blocks disallowed actions
- Writer: `format_work_note()` writes Work Notes only

## Endpoints
- POST /servicenow/incident
- POST /servicenow/hr-case
- GET /test-oauth
- GET /debug-env
