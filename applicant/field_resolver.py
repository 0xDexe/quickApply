import json
import anthropic
from core.config import get_config
from core.logger import get_logger
from applicant import field_templates, field_cache

log = get_logger("field_resolver")

SYSTEM_PROMPT = """You map HTML form fields to user profile keys. Given a form field's label, name attribute, type, and any dropdown options, determine what user data it expects.

Respond with ONLY a JSON object:
{"mapped_key": "<key>", "description": "<what this field wants>"}

Valid mapped_key values:
- first_name, last_name, full_name, email, phone, location
- linkedin, website, work_authorization, sponsorship
- salary, start_date, experience_years, education
- gender, race_ethnicity, veteran, disability
- resume, cover_letter
- custom:<brief_description> (for anything not in the list above)

If the field is a submit button, hidden field, or CSRF token, respond: {"mapped_key": "__skip__", "description": "not a user field"}"""

def resolve(label: str, name: str, field_type: str,
            options: list[str] = None) -> dict:
    template_key, config_key = field_templates.match_field_to_template(label, name, field_type)
    if template_key:
        user_cfg = get_config()["user"]
        value = field_templates.resolve_value(template_key, user_cfg)
        fp = field_cache.fingerprint(label, name, field_type, options)
        field_cache.store(fp, label, name, field_type, template_key, value or "", source="template")
        log.info(f"Template match: {label or name} -> {template_key}")
        return {"mapped_key": template_key, "value": value, "source": "template"}

    fp = field_cache.fingerprint(label, name, field_type, options)
    cached = field_cache.lookup(fp)
    if cached:
        user_cfg = get_config()["user"]
        value = field_templates.resolve_value(cached["mapped_key"], user_cfg)
        if value is None:
            value = cached.get("mapped_value", "")
        return {"mapped_key": cached["mapped_key"], "value": value, "source": "cache"}

    return _ask_claude(label, name, field_type, options, fp)

def _ask_claude(label: str, name: str, field_type: str,
                options: list[str], fp: str) -> dict:
    cfg = get_config()
    client = anthropic.Anthropic(api_key=cfg["claude"]["api_key"])

    user_msg = json.dumps({
        "label": label,
        "name": name,
        "type": field_type,
        "options": options or []
    })

    log.info(f"Calling Claude for unknown field: {label or name}")

    try:
        response = client.messages.create(
            model=cfg["claude"]["model"],
            max_tokens=200,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}]
        )

        text = response.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        result = json.loads(text)

        mapped_key = result.get("mapped_key", "custom:unknown")
        user_cfg = cfg["user"]
        value = field_templates.resolve_value(mapped_key, user_cfg)
        if value is None and not mapped_key.startswith("custom:"):
            value = field_templates.get_user_value(mapped_key, user_cfg)
        if value is None:
            value = ""

        field_cache.store(fp, label, name, field_type, mapped_key, value, source="claude")

        log.info(f"Claude resolved: {label or name} -> {mapped_key}")
        return {"mapped_key": mapped_key, "value": value, "source": "claude"}

    except Exception as e:
        log.error(f"Claude API failed for field '{label or name}': {e}")
        field_cache.store(fp, label, name, field_type, "__unknown__", "", source="error")
        return {"mapped_key": "__unknown__", "value": "", "source": "error"}
