# nemoclaws.py - NemoClaw Worker + Guard agent
# Worker finalises summary via LLM. No static templates.
import os
import re
import json
import requests

NEMOCLAW_API_KEY = os.getenv("NEMOCLAW_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
NEMOCLAW_MODEL = os.getenv("NEMOCLAW_MODEL", "gpt-4o-mini")
# If you use 【entity-NVIDIA¦canonical_name=NVIDIA】 / OpenAI-compatible endpoint, set NEMOCLAW_BASE_URL
# Default is OpenAI. For 【entity-NVIDIA¦canonical_name=NVIDIA】 Build-A-Claw, set it to 【entity-NVIDIA¦canonical_name=NVIDIA】's OpenAI-compatible URL.
NEMOCLAW_BASE_URL = os.getenv("NEMOCLAW_BASE_URL", "https://api.openai.com/v1")

def mask_pii(text: str) -> str:
    """Guard: mask PII before sending to LLM."""
    if not text:
        return ""
    # Strip ServiceNow inline link tags like {{IE_30000}}Zoom{{/IE_30000}} -> Zoom
    text = re.sub(r'\{\{IE_\d+\}\}(.*?)\{\{/IE_\d+\}\}', r'\1', text)
    text = re.sub(r'\{\{[^}]+\}\}', '', text)
    text = re.sub(r'[\w\.-]+@[\w\.-]+\.\w+', '[EMAIL]', text)
    text = re.sub(r'\b\d{10}\b', '[PHONE]', text)
    text = re.sub(r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b', '[CARD]', text)
    return text

def guard_check(action: str) -> bool:
    """Guard: block any auto-mutation. Only summarize / suggest allowed."""
    blocked = ["auto-resolve", "auto-close", "update_state", "update_priority", "update_assignment", "update_close_notes"]
    return action not in blocked

def _call_llm(system_prompt: str, user_prompt: str) -> dict:
    """Explicit NemoClaw LLM call. Returns parsed JSON."""
    if not NEMOCLAW_API_KEY:
        raise RuntimeError("NEMOCLAW_API_KEY / OPENAI_API_KEY not set in Render Env Vars")

    url = f"{NEMOCLAW_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {NEMOCLAW_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": NEMOCLAW_MODEL,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]
    }
    r = requests.post(url, headers=headers, json=payload, timeout=30)
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"]
    return json.loads(content)

def run_worker(table: str, short_desc: str, desc: str, work_notes: str, state: str = "", priority: str = "") -> dict:
    """
    NemoClaw Worker - finalises summary + triage via LLM.
    Input: raw fields from ServiceNow. Output: structured summary.
    """
    # Guard: mask before LLM
    clean_short = mask_pii(short_desc)
    clean_desc = mask_pii(desc)
    clean_notes = mask_pii(work_notes)

    system_prompt = """You are NemoClaw, a ServiceNow ITSM/HRSD agent.
You ONLY summarize and suggest. You NEVER auto-resolve, auto-close, or change state/priority/assignment.
Return ONLY valid JSON with these keys:
{
  "what_happened": "2-3 sentences, what user reported, in plain English",
  "what_was_tried": "1-2 sentences from work notes, or 'No work notes yet.' if empty",
  "current_status": "1 sentence using State and Priority given",
  "next_step": "1 concrete next step for human agent",
  "suggested_category": "e.g. Hardware, Software, Network, HR Service, Access",
  "suggested_priority": "e.g. 1 - Critical, 2 - High, 3 - Moderate, 4 - Low",
  "suggested_assignment_group": "e.g. Hardware Support, Software Support, Network Support, HR Support, Service Desk",
  "confidence": 0-100 integer,
  "reason": "1 sentence, why you chose this category/group"
}
Do not invent facts not in the input. Do not include PII. Keep it concise."""

    user_prompt = f"""Table: {table}
Short Description: {clean_short}
Description: {clean_desc}
Work Notes so far: {clean_notes}
Current State: {state}
Current Priority: {priority}

Finalise the summary and triage suggestion as JSON."""

    try:
        result = _call_llm(system_prompt, user_prompt)
    except Exception as e:
        # Fallback if LLM fails: dynamic extractive summary, NOT static template
        # Still built from actual input, not hardcoded categories
        result = {
            "what_happened": f"{clean_short}. {clean_desc[:300]}".strip(),
            "what_was_tried": clean_notes[:300] if clean_notes else "No work notes yet.",
            "current_status": f"State: {state} | Priority: {priority}",
            "next_step": "Review summary and assign to correct group. See Triage Suggestion below.",
            "suggested_category": "General",
            "suggested_priority": "3 - Moderate",
            "suggested_assignment_group": "Service Desk",
            "confidence": 60,
            "reason": f"LLM unavailable ({str(e)[:500]}), used extractive fallback from actual description."
        }
    return result

def summarize_chat(table: str, messages: list) -> dict:
    """NemoClaw Chat Summarization - via Nemotron LLM."""
    if not messages:
        return {"chat_summary": "No chat messages yet."}

    # Guard: mask PII
    clean = []
    for m in messages[:30]:  # last 30 messages only, to save tokens
        clean.append(f"{m.get('user','User')}: {mask_pii(m.get('text',''))}")

    chat_text = "\n".join(clean)

    system_prompt = """You are NemoClaw, a ServiceNow agent.
Summarize this support chat into 5 lines max.
Return ONLY JSON: {"chat_summary": "...", "key_issue": "...", "user_tried": "...", "pending_question": "...", "sentiment": "Frustrated / Neutral / Satisfied"}
Do not invent facts. Do not include PII."""

    user_prompt = f"Chat thread:\n{chat_text}\n\nSummarize as JSON."

    try:
        result = _call_llm(system_prompt, user_prompt)
    except Exception as e:
        result = {"chat_summary": f"Chat has {len(messages)} messages. LLM unavailable: {str(e)[:100]}",
                  "key_issue": "", "user_tried": "", "pending_question": "", "sentiment": "Unknown"}
    return result

def generate_resolution_notes(table: str, short_desc: str, desc: str, chat_messages: list) -> dict:
    """NemoClaw Resolution Notes Generation - DRAFT ONLY, human approves."""
    chat_text = "\n".join([f"{m.get('user','User')}: {mask_pii(m.get('text',''))}" for m in chat_messages[:30]])

    system_prompt = """You are NemoClaw, a ServiceNow agent.
Write professional Resolution Notes from the incident + chat.
Return ONLY JSON: {"resolution_summary": "...", "root_cause": "...", "fix_applied": "...", "verification": "..."}
Do not invent a fix that is not in the chat. If fix is unclear, say 'Fix not clearly documented - please confirm'. Do not include PII."""

    user_prompt = f"Short: {short_desc}\nDescription: {desc}\nChat / Work Notes:\n{chat_text}\n\nGenerate Resolution Notes as JSON."

    try:
        result = _call_llm(system_prompt, user_prompt)
    except Exception as e:
        result = {"resolution_summary": f"LLM unavailable: {str(e)[:100]}", "root_cause": "", "fix_applied": "", "verification": ""}
    return result

def format_work_note(table: str, result: dict) -> str:
    """Format NemoClaw result as Work Note. Agent suggests, human applies."""
    title = "AI Incident Summary by NemoClaw" if table == "incident" else "AI Case Summary by NemoClaw"
    return f"""[{title}]

What happened:
{result.get('what_happened','')}

What was tried:
{result.get('what_was_tried','')}

Current status:
{result.get('current_status','')}

Next step:
{result.get('next_step','')}

[AI Triage Suggestion - NEEDS HUMAN APPROVAL - DO NOT AUTO-APPLY]

Suggested Category: {result.get('suggested_category','')}
Suggested Priority: {result.get('suggested_priority','')}
Suggested Assignment Group: {result.get('suggested_assignment_group','')}
Confidence: {result.get('confidence','')}%
Reason: {result.get('reason','')}

Human: Please review and apply manually in PDI if correct."""


