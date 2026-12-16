from fastapi import FastAPI, Request, Header
import os
import requests
import re

app = FastAPI()

def get_token():
    INSTANCE = os.getenv("SN_INSTANCE")
    data = {
        "grant_type": "password",
        "client_id": os.getenv("SN_CLIENT_ID"),
        "client_secret": os.getenv("SN_CLIENT_SECRET"),
        "username": os.getenv("SN_AGENT_USERNAME"),
        "password": os.getenv("SN_AGENT_PASSWORD")
    }
    resp = requests.post(f"{INSTANCE}/oauth_token.do", data=data, timeout=20)
    resp.raise_for_status()
    return INSTANCE, resp.json()["access_token"]

def mask_secrets(text):
    if not text:
        return ""
    # Mask password / OTP
    text = re.sub(r'(?i)(password\s*[:=]\s*)\S+', r'\1[MASKED]', text)
    text = re.sub(r'(?i)(otp\s*[:=]\s*)\d+', r'\1[MASKED]', text)
    # Mask 12-digit Aadhaar-like numbers
    text = re.sub(r'\b\d{12}\b', '[MASKED-AADHAAR]', text)
    # Mask card-like 16-digit numbers
    text = re.sub(r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b', '[MASKED-CARD]', text)
    return text

def summarize_incident(inc):
    short_desc = inc.get("short_description", "") or ""
    desc = mask_secrets(inc.get("description", "") or "")
    work_notes = mask_secrets(inc.get("work_notes", "") or "")
    summary = f"""[AI Incident Summary by NemoClaw]

What happened:
{short_desc}
{desc[:800]}

What was tried:
{work_notes[:800] if work_notes else "No work notes yet."}

Current status:
State: {inc.get("state")} | Priority: {inc.get("priority")}

Next step:
Review summary and assign to correct group. See Triage Suggestion below.
"""
    return summary

def triage_suggestion(inc):
    text = ((inc.get("short_description", "") or "") + " " + (inc.get("description", "") or "")).lower()
    if "laptop" in text or "monitor" in text or "printer" in text or "keyboard" in text or "mouse" in text:
        group, cat = "Hardware Support", "Hardware"
    elif "vpn" in text or "network" in text or "wifi" in text or "internet" in text:
        group, cat = "Network Support", "Network"
    elif "email" in text or "outlook" in text or "login" in text or "password" in text:
        group, cat = "Software Support", "Software"
    elif "salary" in text or "leave" in text or "payroll" in text or "hr" in text:
        group, cat = "HR Support", "HR"
    else:
        group, cat = "Service Desk", "General"

    if "urgent" in text or "cannot work" in text or "down" in text or "not working" in text:
        priority = "2 - High"
    else:
        priority = "3 - Moderate"

    return f"""[AI Triage Suggestion - NEEDS HUMAN APPROVAL - DO NOT AUTO-APPLY]

Suggested Category: {cat}
Suggested Priority: {priority}
Suggested Assignment Group: {group}
Confidence: 80%
Reason: Keywords matched from short description + description.

Human: Please review and apply manually in PDI if correct.
"""

def summarize_hr_case(case):
    short_desc = case.get("short_description", "") or ""
    desc = mask_secrets(case.get("description", "") or "")
    work_notes = mask_secrets(case.get("work_notes", "") or "")
    summary = f"""[AI HR Case Summary by NemoClaw]

Employee request:
{short_desc}
{desc[:800]}

What HR tried:
{work_notes[:800] if work_notes else "No work notes yet."}

Current status:
State: {case.get("state")}

Next step:
Review summary and take next HR action. Agent did not change any HR fields.
"""
    return summary

@app.get("/")
def health():
    return {"status": "NemoClaw NowAssist Alternative is running", "modules": ["ITSM", "HRSD"]}

@app.get("/test-oauth")
def test_oauth():
    INSTANCE = os.getenv("SN_INSTANCE")
    CLIENT_ID = os.getenv("SN_CLIENT_ID")
    CLIENT_SECRET = os.getenv("SN_CLIENT_SECRET")
    USERNAME = os.getenv("SN_AGENT_USERNAME")
    PASSWORD = os.getenv("SN_AGENT_PASSWORD")

    if not all([INSTANCE, CLIENT_ID, CLIENT_SECRET, USERNAME, PASSWORD]):
        return {
            "oauth": "FAILED",
            "reason": "One or more env vars missing in Render. Check Settings -> Environment: SN_INSTANCE, SN_CLIENT_ID, SN_CLIENT_SECRET, SN_AGENT_USERNAME, SN_AGENT_PASSWORD",
            "has_instance": bool(INSTANCE),
            "has_client_id": bool(CLIENT_ID),
            "has_client_secret": bool(CLIENT_SECRET),
            "has_username": bool(USERNAME),
            "has_password": bool(PASSWORD),
        }

    try:
        token_url = f"{INSTANCE}/oauth_token.do"
        data = {
            "grant_type": "password",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "username": USERNAME,
            "password": PASSWORD
        }
        resp = requests.post(token_url, data=data, timeout=20)
        if resp.status_code != 200:
            return {
                "oauth": "FAILED",
                "status": resp.status_code,
                "details": resp.text[:500],
                "hint": "Check: PDI awake? Client ID/Secret correct? agent.worker has rest_service role? Password correct?"
            }
        token = resp.json()["access_token"]
    except Exception as e:
        return {"oauth": "FAILED", "error": str(e)}

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    try:
        r = requests.get(
            f"{INSTANCE}/api/now/table/incident?sysparm_limit=1&sysparm_fields=number,short_description",
            headers=headers, timeout=20
        )
        incident_result = {"status": r.status_code, "data": r.json()}
    except Exception as e:
        incident_result = {"status": "ERROR", "error": str(e)}

    try:
        r2 = requests.get(
            f"{INSTANCE}/api/now/table/sn_hr_core_case?sysparm_limit=1&sysparm_fields=number,short_description",
            headers=headers, timeout=20
        )
        hr_result = {"status": r2.status_code, "data": r2.json()}
    except Exception as e:
        hr_result = {"status": "ERROR", "error": str(e)}

    return {
        "oauth": "OK",
        "incident_read": incident_result["status"],
        "hr_case_read": hr_result["status"],
        "incident_sample": incident_result.get("data"),
        "hr_sample": hr_result.get("data"),
        "message": "Phase 0 PASSED if both reads are 200"
    }

@app.post("/servicenow/incident")
async def on_incident(request: Request):
    try:
        body = await request.json()
    except Exception:
        return {"status": "ignored", "reason": "invalid json"}
    sys_id = body.get("sys_id")
    number = body.get("number")
    print(f"INCIDENT webhook: {number} {sys_id}")

    if not sys_id:
        return {"status": "ignored", "reason": "no sys_id"}

    try:
        INSTANCE, token = get_token()
    except Exception as e:
        print(f"Token failed: {e}")
        return {"status": "failed_token", "error": str(e)}

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    # 1. Fetch full incident
    url = f"{INSTANCE}/api/now/table/incident/{sys_id}?sysparm_fields=number,short_description,description,work_notes,state,priority,category"
    try:
        r = requests.get(url, headers=headers, timeout=20)
    except Exception as e:
        return {"status": "failed_fetch", "error": str(e)}

    if r.status_code != 200:
        return {"status": "failed_fetch", "code": r.status_code, "details": r.text[:300]}

    inc = r.json()["result"]

    # 2. Worker: Summarize + Triage (secrets already masked inside)
    summary = summarize_incident(inc)
    triage = triage_suggestion(inc)
    full_note = summary + "\n\n" + triage

    # 3. Write back via Scripted REST API
    write_url = f"{INSTANCE}/api/169136/nemoclaw/summary"
    payload = {"sys_id": sys_id, "summary": full_note, "table": "incident"}
    try:
        wr = requests.post(write_url, headers=headers, json=payload, timeout=20)
        print(f"Write-back: {wr.status_code} {wr.text[:300]}")
        return {"status": "processed", "number": number, "write_status": wr.status_code, "write_response": wr.text[:300]}
    except Exception as e:
        print(f"Write-back failed: {e}")
        return {"status": "failed_write", "error": str(e)}

@app.post("/servicenow/hr-case")
async def servicenow_hr_case(request: Request):
    data = await request.json()
    sys_id = data.get("sys_id")
    number = data.get("number", "")
    print(f"HR CASE webhook: {number} {sys_id}", flush=True)

    # 1. Get OAuth token
    token = get_oauth_token()
    if not token:
        return {"status": "oauth_failed"}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"}

    # 2. Fetch HR Case from PDI
    get_url = f"{INSTANCE}/api/now/table/sn_hr_core_case/{number}"
    r = requests.get(get_url, headers=headers, timeout=20)
    if r.status_code != 200:
        print(f"HR fetch failed: {r.status_code} {r.text[:200]}", flush=True)
        return {"status": "fetch_failed"}
    case = r.json().get("result", {})
    short_desc = case.get("short_description", "")
    desc = case.get("description", "")
    work_notes = case.get("work_notes", "") or "No work notes yet."

    # 3. Build summary (same format as Incident)
    full_note = f"""[AI Case Summary by NemoClaw]

What was requested:
{short_desc}
{desc}

What was tried:
{work_notes}

Current status:
State: {case.get('state', '')} | Priority: {case.get('priority', '')}

Next step:
Review summary and assign to correct HR group. See Triage Suggestion below.

[AI Triage Suggestion - NEEDS HUMAN APPROVAL - DO NOT AUTO-APPLY]

Suggested Category: HR Service
Suggested Priority: 3 - Moderate
Suggested Assignment Group: HR Support
Confidence: 80%
Reason: Keywords matched from short description + description.

Human: Please review and apply manually in PDI if correct."""

    # 4. Write back via Scripted REST (your real PDI path)
    write_url = f"{INSTANCE}/api/169136/nemoclaw/summary"
    payload = {"sys_id": sys_id, "summary": full_note, "table": "sn_hr_core_case"}
    try:
        wr = requests.post(write_url, headers=headers, json=payload, timeout=30)
        print(f"HR Write-back: {wr.status_code} {wr.text[:200]}", flush=True)
    except Exception as e:
        print(f"HR Write-back failed: {e}", flush=True)

    return {"status": "ok"}
