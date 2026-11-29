import re
import hashlib
import json

def old_match(db, source_id, content, old_epoch):
    db.execute('\n            CREATE TABLE IF NOT EXISTS ai_read_cache (\n                source_id TEXT PRIMARY KEY,\n                fingerprint TEXT,\n                facts TEXT\n            )\n        ')
    digest = hashlib.sha256(content.encode('utf-8') + old_epoch.encode('ascii')).hexdigest()
    result = db.execute('SELECT facts FROM ai_read_cache WHERE source_id = ? AND fingerprint = ?', (source_id, digest)).fetchone()
    if not result:
        return None
    facts = result[0]
    active = db.execute('SELECT person, title, date FROM notices WHERE id = ?', (source_id,)).fetchone()
    if active is not None and list(active) == json.loads(facts):
        return (digest, facts)
    return None

def move_to_review(db, source_id, fingerprint, raw_facts):
    db.execute('CREATE TABLE IF NOT EXISTS review_history(source_id TEXT, fingerprint TEXT, facts TEXT, reason TEXT, PRIMARY KEY(source_id,fingerprint))')
    decoded_facts = json.loads(raw_facts)
    removed = db.execute('DELETE FROM notices WHERE id=? AND person=? AND title=? AND date=? AND EXISTS (SELECT 1 FROM ai_read_cache WHERE source_id=? AND fingerprint=?)', (source_id, *decoded_facts, source_id, fingerprint))
    if removed.rowcount != 1:
        return False
    db.execute('INSERT OR IGNORE INTO review_history(source_id, fingerprint, facts, reason) VALUES(?,?,?,?)', (source_id, fingerprint, raw_facts, 'English-month source date requires review'))
    db.execute('DELETE FROM ai_read_cache WHERE source_id=? AND fingerprint=?', (source_id, fingerprint))
    return True

MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

def has_month_day(text):
    month_first = rf'\b{MONTH}\.?\s+\d{{1,2}}\b'
    day_first = rf'\b\d{{1,2}}\s+{MONTH}\b'
    return bool(re.search(month_first, text, re.I) or re.search(day_first, text, re.I))

def hold_legacy(db, source_id, content, old_epoch):
    if not has_month_day(content):
        return False
    old = old_match(db, source_id, content, old_epoch)
    if old:
        move_to_review(db, source_id, old[0], old[1])
    return True
