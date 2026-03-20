import hashlib
import json
from core import database as db
from core.logger import get_logger

log = get_logger("field_cache")

def fingerprint(label: str, name: str, field_type: str, options: list[str] = None) -> str:
    raw = json.dumps({
        "label": label.lower().strip(),
        "name": name.lower().strip(),
        "type": field_type.lower().strip(),
        "options": sorted([o.lower().strip() for o in (options or [])])
    }, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]

def lookup(fp: str) -> dict | None:
    row = db.fetch_one(
        "SELECT mapped_key, mapped_value FROM field_cache WHERE fingerprint = ?",
        (fp,)
    )
    if row:
        db.execute(
            "UPDATE field_cache SET hit_count = hit_count + 1, last_used = CURRENT_TIMESTAMP WHERE fingerprint = ?",
            (fp,)
        )
        log.info(f"Cache HIT for {fp[:8]}... -> {row['mapped_key']}")
        return {"mapped_key": row["mapped_key"], "mapped_value": row["mapped_value"]}
    return None

def store(fp: str, label: str, name: str, field_type: str,
          mapped_key: str, mapped_value: str, source: str = "claude"):
    db.execute(
        """INSERT OR REPLACE INTO field_cache
           (fingerprint, label, field_name, field_type, mapped_key, mapped_value, source)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (fp, label, name, field_type, mapped_key, mapped_value, source)
    )
    log.info(f"Cache STORE {fp[:8]}... -> {mapped_key}={mapped_value[:50]} (source={source})")

def store_alias(new_fp: str, new_label: str, existing_fp: str):
    existing = db.fetch_one(
        "SELECT label, field_name, field_type, mapped_key, mapped_value FROM field_cache WHERE fingerprint = ?",
        (existing_fp,)
    )
    if existing:
        store(new_fp, new_label, existing["field_name"], existing["field_type"],
              existing["mapped_key"], existing["mapped_value"], source="semantic_match")
        log.info(f"Alias {new_fp[:8]}... -> {existing_fp[:8]}... ('{new_label}' ~ '{existing['label']}')")

def get_all_labels() -> list[dict]:
    rows = db.fetch_all(
        "SELECT fingerprint, label, mapped_key, mapped_value FROM field_cache WHERE mapped_key != '__skip__' AND mapped_key != '__unknown__'"
    )
    return [{"fingerprint": r["fingerprint"], "label": r["label"],
             "mapped_key": r["mapped_key"], "mapped_value": r["mapped_value"]} for r in rows]

def stats() -> dict:
    row = db.fetch_one("SELECT COUNT(*) as total, SUM(hit_count) as hits FROM field_cache")
    return {"total_entries": row["total"], "total_hits": row["hits"] or 0}
