# NemoClaw — NowAssist Alternative for ServiceNow

Built for NVIDIA Build-A-Claw Bangalore — 13 Jan 2027

## Demo in 60 seconds
1. Create Incident in ServiceNow PDI -> NemoClaw writes AI Summary + Triage to Work Notes
2. Add 2 Comments -> Update -> NemoClaw writes AI Chat Summary
3. Set State = Resolved -> NemoClaw writes DRAFT Resolution Notes (human approves)
4. Create HR Case -> Same flow for HRSD

## Why this vs NowAssist
- 100% 【entity-NVIDIA Nemotron¦canonical_name=NVIDIA】, not generic LLM
- Explicit NemoClaw Worker + Guard pattern
- Cloud-to-cloud, no laptop, no ngrok
- Real PDI data, real write-back via Scripted REST
- Human-in-the-loop by design

## Setup
- ServiceNow PDI: OAuth App `NemoClaw Agent`, Business Rule Webhook, Scripted REST `/api/169136/nemoclaw/summary`
- Render: Web Service, Free tier, `webhook_server.py`
- Env Vars in Render only: SN_INSTANCE, SN_CLIENT_ID, SN_CLIENT_SECRET, SN_USERNAME, SN_PASSWORD, NEMOCLAW_API_KEY, NEMOCLAW_BASE_URL, NEMOCLAW_MODEL
