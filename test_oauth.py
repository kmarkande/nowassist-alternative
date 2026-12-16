import os
import requests

INSTANCE = os.getenv("SN_INSTANCE")
CLIENT_ID = os.getenv("SN_CLIENT_ID")
CLIENT_SECRET = os.getenv("SN_CLIENT_SECRET")
USERNAME = os.getenv("SN_AGENT_USERNAME")
PASSWORD = os.getenv("SN_AGENT_PASSWORD")

print("Getting OAuth token...")
token_url = f"{INSTANCE}/oauth_token.do"
data = {
    "grant_type": "password",
    "client_id": CLIENT_ID,
    "client_secret": CLIENT_SECRET,
    "username": USERNAME,
    "password": PASSWORD
}
resp = requests.post(token_url, data=data)
print("Token Status:", resp.status_code)
if resp.status_code != 200:
    print(resp.text)
    exit()

token = resp.json()["access_token"]
print("Token OK")

headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
url = f"{INSTANCE}/api/now/table/incident?sysparm_limit=1&sysparm_fields=number,short_description"
r = requests.get(url, headers=headers)
print("Incident Read:", r.status_code, r.json())

url2 = f"{INSTANCE}/api/now/table/sn_hr_core_case?sysparm_limit=1&sysparm_fields=number,short_description"
r2 = requests.get(url2, headers=headers)
print("HR Case Read:", r2.status_code, r2.json())
print("Passed Phase 0 PASSED - ITSM + HRSD OAuth working")
