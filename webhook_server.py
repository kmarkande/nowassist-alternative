# webhook_server.py - NemoClaw Agent Webhook Receiver
# Flow: ServiceNow BR -> Render -> NemoClaw (nemoclaws.py) -> Scripted REST -> Work Notes
# Functions: 1. Incident Summarization  2. Case Summarization  3. Chat Summarization
#            4. Resolution Notes Generation (DRAFT ONLY)  5. Classification / Assignment (Triage)
# Rule: No auto-resolve, no auto-close, no auto-apply. Human approves.
import os
import requests
from fastapi import FastAPI, Request
from nemoclaws import run_worker, guard_check, format_work_note, summarize_chat, generate_resolution_notes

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
    """Fetch Work Notes / Comments history for Chat Summarization. Never crashes main flow."""
    chat_messages = []
    try:
        journal_url = f"{INSTANCE}/api/now/table/sys_journal_field?sysparm_query=element_id={sys_id}^elementINwork_notes,comments^ORDERBYDESCsys_created_on&sysparm_limit=30"
        jr = requests.get(journal_url, headers=headers, timeout=20)
        if jr.status_code == 200:
            for entry in jr.json().get("result", []):
                val = entry.get("value", "") or ""
                # Skip our own AI notes so we don't summarize ourselves
                if "[AI " in val or "NemoClaw" in val or "[DRAFT Resolution" in val:
                    continue
                chat_messages.append({"user": entry.get("sys_created_by", "User"), "text": val})
        print(f"Chat fetch: found {len(chat_messages)} messages", flush=True)
    except Exception as e:
        print(f"Chat fetch failed: {e}", flush=True)
    return chat_messages

def fetch_va_messages(headers, sys_id):
    """Fetch Virtual Agent chat from live_message. Returns [] if no VA chat."""
    va_messages = []
    try:
        # live_message holds VA / Connect chats. context = Incident sys_id or Interaction sys_id
        va_url = f"{INSTANCE}/api/now/table/live_message?sysparm_query=context={sys_id}^ORDERBYsys_created_on&sysparm_limit=50&sysparm_fields=sys_created_by,field_value,sys_created_on"
        vr = requests.get(va_url, headers=headers, timeout=20)
        if vr.status_code == 200:
            for entry in vr.json().get("result", []):
                text = entry.get("field_value", "") or ""
                if not text.strip():
                    continue
                if "[AI " in text or "NemoClaw" in text:
                    continue
                va_messages.append({"user": entry.get("sys_created_by", "VA User"), "text": text})
        print(f"VA fetch: found {len(va_messages)} VA messages", flush=True)
    except Exception as e:
        print(f"VA fetch failed: {e}", flush=True)
    return va_messages

@app.get("/")
async def root():
    return {"status": "NemoClaw Agent running"}

@app.get("/test-oauth")
async def test_oauth():
    token = get_oauth_token()
    return {"oauth": "OK" if token else "FAILED"}

@app.get("/debug-env")
async def debug_env():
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

    # 2. NEMOCLAW - Incident Summarization + Classification / Assignment (Triage)
    result = run_worker(
        table="incident",
        short_desc=inc.get("short_description", ""),
        desc=inc.get("description", ""),
        work_notes=inc.get("work_notes", "") or "",
        state=str(inc.get("state", "")),
        priority=str(inc.get("priority", ""))
    )
    full_note = format_work_note("incident", result)

    # 3. Chat Summarization - fetch AFTER main summary
        # 3. Chat Summarization - fetch AFTER main summary
    chat_messages = []
    try:
        chat_messages = fetch_chat_messages(headers, sys_id)
        chat_result = summarize_chat("incident", chat_messages)
        full_note += f"\n\n[AI Chat Summary by NemoClaw]\n{chat_result.get('chat_summary','')}\nKey Issue: {chat_result.get('key_issue','')}\nPending: {chat_result.get('pending_question','')}\nSentiment: {chat_result.get('sentiment','')}"
    except Exception as e:
        print(f"Chat summary failed: {e}", flush=True)

    # --- PASTE HERE - VA Chat Summarization ---
    try:
        va_messages = fetch_va_messages(headers, sys_id)
        if len(va_messages) > 0:
            va_result = summarize_chat("incident_va", va_messages)
            full_note += f"\n\n[AI VA Chat Summary by NemoClaw]\n{va_result.get('chat_summary','')}\nKey Issue: {va_result.get('key_issue','')}\nPending: {va_result.get('pending_question','')}\nSentiment: {va_result.get('sentiment','')}"
    except Exception as e:
        print(f"VA summary failed: {e}", flush=True)
    # --- END PASTE ---

    # 4. Resolution Notes Generation - DRAFT ONLY, ONLY if human set state to Resolved (6)
    # state: 1=New, 2=In Progress, 3=On Hold, 6=Resolved, 7=Closed
    try:
        if str(inc.get("state", "")) == "6":
            res = generate_resolution_notes(
                "incident",
                inc.get("short_description", ""),
                inc.get("description", ""),
                chat_messages
            )
            full_note += f"\n\n[DRAFT Resolution Notes by NemoClaw - NEEDS HUMAN APPROVAL - DO NOT AUTO-APPLY]\nSummary: {res.get('resolution_summary','')}\nRoot Cause: {res.get('root_cause','')}\nFix Applied: {res.get('fix_applied','')}\nVerification: {res.get('verification','')}\n\nHuman: Copy to Resolution Notes field if correct, edit if needed."
    except Exception as e:
        print(f"Resolution notes failed: {e}", flush=True)

    # 5. Write back via Scripted REST - Work Notes ONLY, no state change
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

    # 2. NEMOCLAW - Case Summarization + Triage
    result = run_worker(
        table="sn_hr_core_case",
        short_desc=case.get("short_description", ""),
        desc=case.get("description", ""),
        work_notes=case.get("work_notes", "") or "",
        state=str(case.get("state", "")),
        priority=str(case.get("priority", ""))
    )
    full_note = format_work_note("sn_hr_core_case", result)

    # 3. Chat Summarization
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

@app.post("/servicenow/va-chat")
async def servicenow_va_chat(request: Request):
    data = await request.json()
    conv_sys_id = data.get("sys_id")  # Interaction / Conversation sys_id
    number = data.get("number", "")
    print(f"VA CHAT webhook: {number} {conv_sys_id}", flush=True)

    if not guard_check("summarize"):
        return {"status": "blocked_by_guard"}

    token = get_oauth_token()
    if not token:
        return {"status": "oauth_failed"}
    headers = get_headers(token)

    # 1. Fetch VA messages for this conversation
    va_messages = fetch_va_messages(headers, conv_sys_id)
    if len(va_messages) == 0:
        return {"status": "no_va_messages"}

    # 2. NemoClaw summarizes VA chat (same function)
    va_result = summarize_chat("va_standalone", va_messages)
    va_note = f"[AI VA Chat Summary by NemoClaw]\n{va_result.get('chat_summary','')}\nKey Issue: {va_result.get('key_issue','')}\nPending: {va_result.get('pending_question','')}\nSentiment: {va_result.get('sentiment','')}"

    # 3. Write back to Interaction Work Notes via Table API (no Scripted REST needed for Interaction)
    write_url = f"{INSTANCE}/api/now/table/interaction/{conv_sys_id}"
    payload = {"work_notes": va_note}
    try:
        wr = requests.patch(write_url, headers=headers, json=payload, timeout=30)
        print(f"VA Write-back: {wr.status_code} {wr.text[:200]}", flush=True)
    except Exception as e:
        print(f"VA Write-back failed: {e}", flush=True)

    return {"status": "ok"}
