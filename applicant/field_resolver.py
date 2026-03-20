import json
import anthropic
from core.config import get_config
from core.logger import get_logger
from applicant import field_templates, field_cache

log = get_logger("field_resolver")

SYSTEM_PROMPT = """You do two things:

1. Map an HTML form field to a user profile key.
2. Check if this field is semantically the same as any previously seen field.

You will receive:
- "field": the new form field (label, name, type, options)
- "existing_cache": list of previously resolved fields with their labels and mapped answers

Respond with ONLY a JSON object:
{
    "mapped_key": "<key>",
    "answer": "<the value to fill in, or empty string if unknown>",
    "semantic_match_fingerprint": "<fingerprint of matching cached field, or null>",
    "reasoning": "<brief one-line explanation>"
}

For mapped_key, use one of:
- first_name, last_name, full_name, email, phone, location
- linkedin, website, work_authorization, sponsorship
- salary, start_date, experience_years, education
- gender, race_ethnicity, veteran, disability
- resume, cover_letter
- custom:<brief_description> (for anything not listed)
- __skip__ (for submit buttons, hidden fields, CSRF tokens)

For "answer": use the user profile data provided to give the actual answer.
For custom fields that need a written answer: write a concise professional answer.

For "semantic_match_fingerprint": if the new field asks the SAME question as any
field in existing_cache (just worded differently), return that field's fingerprint.
Examples of semantic matches:
- "Are you eligible to work in the US?" matches "Do you have work authorization?"
- "Desired compensation" matches "Salary expectation"
- "How did you hear about us?" matches "Where did you find this job?"
- "Will you now or in the future require sponsorship?" matches "Do you need visa sponsorship?"
Return null if no match exists."""

MANDATORY_SELECTORS = [
    '[required]',
    '[aria-required="true"]',
    '.required',
    'label:has(.required-indicator)',
    'label:has(abbr[title="required"])',
    'label:has-text("*")',
]


def resolve(label: str, name: str, field_type: str,
            options: list[str] = None, is_mandatory: bool = False) -> dict:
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

    if not is_mandatory and field_type not in ("text", "textarea"):
        log.info(f"Non-mandatory non-text field, skipping Claude: {label or name}")
        return {"mapped_key": "__skip__", "value": "", "source": "skip"}

    return _ask_claude(label, name, field_type, options, fp)


def _ask_claude(label: str, name: str, field_type: str,
                options: list[str], fp: str) -> dict:
    cfg = get_config()
    client = anthropic.Anthropic(api_key=cfg["claude"]["api_key"])

    existing = field_cache.get_all_labels()
    existing_for_prompt = [
        {"fingerprint": e["fingerprint"], "label": e["label"],
         "mapped_key": e["mapped_key"], "answer_preview": e["mapped_value"][:80]}
        for e in existing
    ]

    user_profile = {
        "name": cfg["user"].get("name", ""),
        "email": cfg["user"].get("email", ""),
        "phone": cfg["user"].get("phone", ""),
        "location": cfg["user"].get("location", ""),
        "linkedin_url": cfg["user"].get("linkedin_url", ""),
        "website": cfg["user"].get("website", ""),
        "education": cfg["user"].get("education", ""),
        "years_experience": cfg["user"].get("years_experience", ""),
        "work_authorized": cfg["user"].get("work_authorized", True),
        "sponsorship_needed": cfg["user"].get("sponsorship_needed", False),
        "salary_expectation": cfg["user"].get("salary_expectation", ""),
        "start_date": cfg["user"].get("start_date", ""),
    }

    user_msg = json.dumps({
        "field": {
            "label": label,
            "name": name,
            "type": field_type,
            "options": options or []
        },
        "user_profile": user_profile,
        "existing_cache": existing_for_prompt
    })

    log.info(f"Calling Claude for field: {label or name} (cache has {len(existing)} entries)")

    try:
        response = client.messages.create(
            model=cfg["claude"]["model"],
            max_tokens=500,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}]
        )

        text = response.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()
        result = json.loads(text)

        mapped_key = result.get("mapped_key", "custom:unknown")
        answer = result.get("answer", "")
        match_fp = result.get("semantic_match_fingerprint")

        if not answer:
            user_cfg = cfg["user"]
            answer = field_templates.resolve_value(mapped_key, user_cfg) or ""

        field_cache.store(fp, label, name, field_type, mapped_key, answer, source="claude")

        if match_fp:
            field_cache.store_alias(fp, label, match_fp)
            log.info(f"Claude found semantic match: '{label}' ~ cached {match_fp[:8]}...")

        log.info(f"Claude resolved: {label or name} -> {mapped_key} = {answer[:50]}")
        return {"mapped_key": mapped_key, "value": answer, "source": "claude"}

    except Exception as e:
        log.error(f"Claude API failed for field '{label or name}': {e}")
        field_cache.store(fp, label, name, field_type, "__unknown__", "", source="error")
        return {"mapped_key": "__unknown__", "value": "", "source": "error"}
