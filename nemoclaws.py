# nemoclaws.py - NemoClaw Worker + Guard agent
import re

def mask_pii(text: str) -> str:
    # Guard: mask emails, phones before processing
    text = re.sub(r'[\w\.-]+@[\w\.-]+\.\w+', '[EMAIL]', text or "")
    text = re.sub(r'\b\d{10}\b', '[PHONE]', text or "")
    return text

def guard_check(action: str) -> bool:
    # Guard: block any auto-resolve / auto-apply
    blocked = ["auto-resolve", "auto-close", "update_state", "update_priority", "update_assignment"]
    if action in blocked:
        return False  # BLOCKED
    return True  # ALLOWED

def run_worker(short_desc: str, desc: str, work_notes: str) -> dict:
    # Worker: NemoClaw Worker - summarization + triage
    clean_desc = mask_pii(desc)
    clean_notes = mask_pii(work_notes)
    clean_short = mask_pii(short_desc)

    # Simple keyword triage (same logic you have now)
    text = (clean_short + " " + clean_desc).lower()
    if "laptop" in text or "hardware" in text or "slow" in text:
        category, group = "Hardware", "Hardware Support"
    elif "email" in text or "vpn" in text or "password" in text:
        category, group = "Software", "Software Support"
    elif "laptop request" in text or "onboarding" in text or "leave" in text:
        category, group = "HR Service", "HR Support"
    else:
        category, group = "General", "Service Desk"

    return {
        "summary": f"What happened:\n{clean_short}\n{clean_desc}\n\nWhat was tried:\n{clean_notes}",
        "category": category,
        "group": group,
        "priority": "2 - High",
        "confidence": "80%"
    }
