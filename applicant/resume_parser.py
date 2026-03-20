import base64
import json
from pathlib import Path
import anthropic
from core.config import get_config, update_user_fields
from core.logger import get_logger

log = get_logger("resume_parser")

SYSTEM_PROMPT = """Extract structured applicant information from this resume. Respond with ONLY a JSON object containing these fields. Use null for anything not found.

{
    "name": "full name",
    "email": "email address",
    "phone": "phone number",
    "location": "city, state or city, country",
    "linkedin_url": "linkedin profile url",
    "website": "portfolio or personal website url",
    "education": "highest degree and institution",
    "years_experience": "estimated total years of professional experience as a string number",
    "skills": ["list", "of", "key", "technical", "skills"],
    "summary": "2-3 sentence professional summary"
}"""


def parse_resume(resume_path: str = None) -> dict | None:
    cfg = get_config()
    if resume_path is None:
        resume_path = cfg["user"].get("resume_path", "")

    path = Path(resume_path).resolve()
    if not path.exists():
        log.error(f"Resume not found: {path}")
        return None

    log.info(f"Parsing resume: {path.name}")

    with open(path, "rb") as f:
        pdf_bytes = f.read()
    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode("utf-8")

    client = anthropic.Anthropic(api_key=cfg["claude"]["api_key"])

    try:
        response = client.messages.create(
            model=cfg["claude"]["model"],
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": pdf_b64
                        }
                    },
                    {
                        "type": "text",
                        "text": "Extract applicant information from this resume."
                    }
                ]
            }]
        )

        text = response.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()

        parsed = json.loads(text)
        log.info(f"Parsed resume for: {parsed.get('name', 'unknown')}")
        return parsed

    except Exception as e:
        log.error(f"Resume parse failed: {e}")
        return None


def apply_to_config(parsed: dict, overwrite: bool = False):
    cfg = get_config()
    user = cfg["user"]
    updates = {}

    field_map = {
        "name": "name",
        "email": "email",
        "phone": "phone",
        "location": "location",
        "linkedin_url": "linkedin_url",
        "website": "website",
        "education": "education",
        "years_experience": "years_experience",
    }

    for parsed_key, config_key in field_map.items():
        value = parsed.get(parsed_key)
        if value is None:
            continue
        existing = user.get(config_key, "")
        is_placeholder = not existing or existing in (
            "Your Name", "you@example.com", "+1-555-000-0000",
            "City, State", "", "https://linkedin.com/in/yourprofile"
        )
        if overwrite or is_placeholder:
            updates[config_key] = str(value)
            log.info(f"  {config_key}: {str(value)[:50]}")

    if updates:
        update_user_fields(updates)
        log.info(f"Updated {len(updates)} fields in config.yaml")
    else:
        log.info("No fields needed updating")

    return updates


def run(resume_path: str = None, overwrite: bool = False) -> dict | None:
    parsed = parse_resume(resume_path)
    if parsed is None:
        return None
    apply_to_config(parsed, overwrite=overwrite)
    return parsed
