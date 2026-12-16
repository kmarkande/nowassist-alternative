from fastapi import FastAPI, Request, Header
import os
import requests
import hmac
import hashlib

app = FastAPI()
WEBHOOK_SECRET = os.getenv("SN_WEBHOOK_SECRET", "")

@app.get("/")
def health():
    return {"status": "NemoClaw NowAssist Alternative is running", "modules": ["ITSM", "HRSD"]}

@app.post("/servicenow/incident")
async def on_incident(request: Request, x_snow_signature: str = Header(None)):
    body = await request.json()
    # Guard: Check signature
    # For Phase 0, we just log. Full signature check in Phase 1.
    print(f"🔔 INCIDENT webhook: {body}")
    return {"status": "received", "type": "incident", "number": body.get("number")}

@app.post("/servicenow/hrsd")
async def on_hrsd(request: Request, x_snow_signature: str = Header(None)):
    body = await request.json()
    print(f"🔔 HRSD webhook: {body}")
    return {"status": "received", "type": "hr_case", "number": body.get("number")}
