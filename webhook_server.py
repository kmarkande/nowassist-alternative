# webhook_server.py - NemoClaw Agent Webhook Receiver
# Flow: ServiceNow BR -> Render -> NemoClaw (nemoclaws.py) -> Scripted REST -> Work Notes
import os
import requests
from fastapi import FastAPI, Request
from nemoclaws import run_worker, guard_check, format_work_note, summarize_chat

app = FastAPI()

INSTANCE = os.getenv("SN_INSTANCE", "")  # e.g. https://dev310023.service-now.com
SN_CLIENT_ID = os.getenv("SN_CLIENT_ID", "")
SN_CLIENT_SECRET = os.getenv("SN_CLIENT_SECRET", "")
SN_USERNAME = os.getenv("SN_AGENT_USERNAME", "")  # agent.worker
SN_PASSWORD = os.getenv("SN_AGENT_PASSWORD", "")

def get_oauth_token():
    url = f"{INSTANCE}/oauth_token.do"
    data = {
        "grant_type": "password",
        "client_id": SN_CLIENT_ID,
        "client_secret": SN_CLIENT_SECRET,
        "username": SN_USERNAME,
        "password": SN_PASSWORD,
    }
    r = requests.post(url, data=data, timeout=20)
    if r.status_code != 200:
        print(f"OAuth failed: {r.status_code} {r.text[:300]}", flush=True)
        return None
    return r.json().get("access_token")

def get_headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"}

def fetch_chat_messages(headers, sys_id):
    """Fetch Work Notes / Journal history for Chat Summarization. Never crashes main flow."""
    chat_messages = []
    try:
        journal_url = f"{INSTANCE}/api/now/table/sys_journal_field?sysparm_query=element_id={sys_id}^ORDERBYDESCsys_created_on&sysparm_limit=20"
        jr = requests.get(journal_url, headers=headers, timeout=20)
        if jr.status_code == 200:
            for entry in jr.json().get("result", []):
                chat_messages.append({"user": entry.get("sys_created_by", "User"), "text": entry.get("value", "")})
    except Exception as e:
        print(f"Chat fetch failed: {e}", flush=True)
    return chat_messages

@app.get("/")
async def root():
    return {"status": "NemoClaw Agent running"}

@app.get("/test-oauth")
async def test_oauth():
    token = get_oauth_token()
    return {"oauth": "OK" if token else "FAILED"}

@app.get("/debug-env")
async def debug_env():
    # Shows ONLY if vars exist + length, NEVER the secret value
    def info(v):
        if not v:
            return "MISSING"
        return f"SET len={len(v)} starts={v[:3]}..."
    return {
        "SN_INSTANCE": info(INSTANCE),
        "SN_CLIENT_ID": info(SN_CLIENT_ID),
        "SN_CLIENT_SECRET": info(SN_CLIENT_SECRET),
        "SN_USERNAME": info(SN_USERNAME),
        "SN_PASSWORD": info(SN_PASSWORD),
        "NEMOCLAW_API_KEY": info(os.getenv("NEMOCLAW_API_KEY", "")),
        "NEMOCLAW_BASE_URL": os.getenv("NEMOCLAW_BASE_URL", "MISSING"),
        "NEMOCLAW_MODEL": os.getenv("NEMOCLAW_MODEL", "MISSING"),
    }

@app.post("/servicenow/incident")
async def servicenow_incident(request: Request):
    data = await request.json()
    sys_id = data.get("sys_id")
    number = data.get("number", "")
    print(f"INCIDENT webhook: {number} {sys_id}", flush=True)

    if not guard_check("summarize"):
        return {"status": "blocked_by_guard"}

    token = get_oauth_token()
    if not token:
        return {"status": "oauth_failed"}
    headers = get_headers(token)

    # 1. Fetch Incident via Table API
    get_url = f"{INSTANCE}/api/now/table/incident/{sys_id}"
    r = requests.get(get_url, headers=headers, timeout=20)
    if r.status_code != 200:
        print(f"Incident fetch failed: {r.status_code} {r.text[:200]}", flush=True)
        return {"status": "fetch_failed"}
    inc = r.json().get("result", {})

    # 2. EXPLICIT NEMOCLAW CALL - NemoClaw finalises summary via Nemotron LLM
    result = run_worker(
        table="incident",
        short_desc=inc.get("short_description", ""),
        desc=inc.get("description", ""),
        work_notes=inc.get("work_notes", "") or "",
        state=str(inc.get("state", "")),
        priority=str(inc.get("priority", ""))
    )
    # FIX: full_note MUST be created BEFORE we append Chat to it
    full_note = format_work_note("incident", result)

    # 3. Chat Summarization - AFTER full_note exists
    try:
        chat_messages = fetch_chat_messages(headers, sys_id)
        chat_result = summarize_chat("incident", chat_messages)
        full_note += f"\n\n[AI Chat Summary by NemoClaw]\n{chat_result.get('chat_summary','')}\nKey Issue: {chat_result.get('key_issue','')}\nPending: {chat_result.get('pending_question','')}\nSentiment: {chat_result.get('sentiment','')}"
    except Exception as e:
        print(f"Chat summary failed: {e}", flush=True)

    # 4. Write back via Scripted REST - Work Notes ONLY, no state change
    write_url = f"{INSTANCE}/api/169136/nemoclaw/summary"
    payload = {"sys_id": sys_id, "summary": full_note, "table": "incident"}
    try:
        wr = requests.post(write_url, headers=headers, json=payload, timeout=30)
        print(f"Write-back: {wr.status_code} {wr.text[:200]}", flush=True)
    except Exception as e:
        print(f"Write-back failed: {e}", flush=True)

    return {"status": "ok"}

@app.post("/servicenow/hr-case")
async def servicenow_hr_case(request: Request):
    data = await request.json()
    sys_id = data.get("sys_id")
    number = data.get("number", "")
    print(f"HR CASE webhook: {number} {sys_id}", flush=True)

    if not guard_check("summarize"):
        return {"status": "blocked_by_guard"}

    token = get_oauth_token()
    if not token:
        return {"status": "oauth_failed"}
    headers = get_headers(token)

    # 1. Fetch HR Case via Table API
    get_url = f"{INSTANCE}/api/now/table/sn_hr_core_case/{sys_id}"
    r = requests.get(get_url, headers=headers, timeout=20)
    if r.status_code != 200:
        print(f"HR fetch failed: {r.status_code} {r.text[:200]}", flush=True)
        return {"status": "fetch_failed"}
    case = r.json().get("result", {})

    # 2. EXPLICIT NEMOCLAW CALL
    result = run_worker(
        table="sn_hr_core_case",
        short_desc=case.get("short_description", ""),
        desc=case.get("description", ""),
        work_notes=case.get("work_notes", "") or "",
        state=str(case.get("state", "")),
        priority=str(case.get("priority", ""))
    )
    # FIX: full_note MUST be created BEFORE we append Chat to it
    full_note = format_work_note("sn_hr_core_case", result)

    # 3. Chat Summarization - AFTER full_note exists
    try:
        chat_messages = fetch_chat_messages(headers, sys_id)
        chat_result = summarize_chat("sn_hr_core_case", chat_messages)
        full_note += f"\n\n[AI Chat Summary by NemoClaw]\n{chat_result.get('chat_summary','')}\nKey Issue: {chat_result.get('key_issue','')}\nPending: {chat_result.get('pending_question','')}\nSentiment: {chat_result.get('sentiment','')}"
    except Exception as e:
        print(f"Chat summary failed: {e}", flush=True)

    # 4. Write back via Scripted REST
    write_url = f"{INSTANCE}/api/169136/nemoclaw/summary"
    payload = {"sys_id": sys_id, "summary": full_note, "table": "sn_hr_core_case"}
    try:
        wr = requests.post(write_url, headers=headers, json=payload, timeout=30)
        print(f"HR Write-back: {wr.status_code} {wr.text[:200]}", flush=True)
    except Exception as e:
        print(f"HR Write-back failed: {e}", flush=True)

    return {"status": "ok"}
