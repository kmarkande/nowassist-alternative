from fastapi import FastAPI, Request, Header
import os
import requests

app = FastAPI()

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

    # Check if env vars are set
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

    # 1. Get OAuth token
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

    # 2. Test Incident read (ITSM)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        r = requests.get(
            f"{INSTANCE}/api/now/table/incident?sysparm_limit=1&sysparm_fields=number,short_description",
            headers=headers, timeout=20
        )
        incident_result = {"status": r.status_code, "data": r.json()}
    except Exception as e:
        incident_result = {"status": "ERROR", "error": str(e)}

    # 3. Test HR Case read (HRSD)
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
async def on_incident(request: Request, x_snow_signature: str = Header(None)):
    body = await request.json()
    print(f"INCIDENT webhook: {body}")
    return {"status": "received", "type": "incident", "number": body.get("number")}

@app.post("/servicenow/hrsd")
async def on_hrsd(request: Request, x_snow_signature: str = Header(None)):
    body = await request.json()
    print(f"HRSD webhook: {body}")
    return {"status": "received", "type": "hr_case", "number": body.get("number")}
