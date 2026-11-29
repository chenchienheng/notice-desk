"""Append-only submission deadline evidence; transactions belong to the calling scan."""
from datetime import date
import hashlib
import json


LEDGER_SQL = """
CREATE TABLE IF NOT EXISTS call_ledger (
    seq INTEGER PRIMARY KEY,
    uid TEXT NOT NULL,
    issuer TEXT NOT NULL,
    title TEXT NOT NULL,
    old_date TEXT,
    new_date TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    snapshot_hash TEXT,
    source_line INTEGER NOT NULL,
    source_quote TEXT NOT NULL,
    header_line INTEGER NOT NULL,
    header_quote TEXT NOT NULL,
    source_bytes BLOB NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y%m%dT%H%M%SZ','now')),
    UNIQUE(uid,source_hash,source_line)
)
"""

def init_calls(db):
    db.execute(LEDGER_SQL)
    if 'snapshot_hash' not in {row[1] for row in db.execute('PRAGMA table_info(call_ledger)')}:
        db.execute('ALTER TABLE call_ledger ADD COLUMN snapshot_hash TEXT')


def submission_uid(issuer, title):
    data = json.dumps(['submission', issuer, title], ensure_ascii=False, separators=(',', ':'))
    return f'submission/{hashlib.sha256(data.encode()).hexdigest()}'


PERMITTED = """(
(:old IS NULL AND NOT EXISTS (
        SELECT 1 
        FROM call_ledger 
        WHERE uid = :uid
    )) OR (
        :old IS NOT NULL AND :new != :old AND :old = (
            SELECT new_date 
            FROM call_ledger 
            WHERE uid = :uid 
            ORDER BY seq DESC 
            LIMIT 1
        )
    )
)"""


UNSEEN = """NOT EXISTS (
SELECT 1 FROM call_ledger WHERE uid = :uid AND (
    (source_hash = :digest AND source_line = :line) OR 
    (old_date IS :old AND new_date = :new)
)
)"""


def store_change(db, uid, issuer, title, old, new, source, digest, line, quote, header_line, header_quote, raw):
    parameters = {
        'uid': uid, 'issuer': issuer, 'title': title, 'old': old, 'new': new,
        'source': source, 'digest': digest, 'line': line, 'quote': quote,
        'header_line': header_line, 'header_quote': header_quote, 'raw': raw,
        'snapshot_hash': hashlib.sha256(raw).hexdigest(),
    }
    sql = """INSERT INTO call_ledger(uid, issuer, title, old_date, new_date, source_name, source_hash, snapshot_hash, source_line, source_quote, header_line, header_quote, source_bytes)
        SELECT :uid, :issuer, :title, :old, :new, :source, :digest, :snapshot_hash, :line, :quote, :header_line, :header_quote, :raw
        WHERE """ + PERMITTED + " AND " + UNSEEN
    return db.execute(sql,parameters).rowcount == 1


def matches_line(lines, number, quote):
    return bool(quote) and type(number) is int and 1 <= number <= len(lines) and lines[number - 1] == quote


def is_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def accept_call(db, source_name, raw_bytes, facts):
    uid = submission_uid(facts['issuer'], facts['title'])
    old, new = facts.get('old'), facts.get('new')
    kind = facts.get('kind')
    try:
        lines = raw_bytes.decode('utf-8-sig').splitlines()
    except UnicodeError:
        lines = []
    proof = (matches_line(lines, facts.get('line'), facts.get('quote'))
             and matches_line(lines, facts.get('header_line'), facts.get('header_quote')))
    valid = ((kind == 'open' and old is None) or
             (kind == 'move' and is_day(old) and old != new)) and is_day(new)
    decision, reason = 'submission_review', 'The source or date transition needs review.'
    if proof and valid:
        digest = facts.get('original_hash') or hashlib.sha256(raw_bytes).hexdigest()
        result = store_change(db, uid, facts["issuer"], facts["title"], old, new, source_name, digest, facts["line"], facts["quote"], facts["header_line"], facts["header_quote"], raw_bytes)
        if result:
            if kind == 'open':
                decision, reason = 'submission_added', 'Initial submission deadline recorded.'
            else:
                decision, reason = 'submission_rescheduled', 'Verified correction recorded once.'
        elif db.execute('SELECT 1 FROM call_ledger WHERE uid=? AND old_date IS ? AND new_date=?',
                        (uid,old,new)).fetchone():
            decision, reason = 'submission_replay', 'This date transition was already recorded.'
        else:
            reason = 'The original announcement or matching current submission deadline could not be confirmed.'
    current = db.execute('SELECT new_date FROM call_ledger WHERE uid=? ORDER BY seq DESC LIMIT 1', (uid,)).fetchone()
    return {"uid": uid, "decision": decision, "date": current[0] if current else None, "observed_date": new, "reason": reason}


def ledger_rows(db, current_only):
    query = "SELECT seq,uid,issuer,title,old_date,new_date,source_name,source_hash,source_line,source_quote,header_line,header_quote,recorded_at FROM call_ledger"
    
    # Reports can open an older database in read-only mode before the first
    # post-upgrade scan. Those rows always stored the whole original document.
    if 'snapshot_hash' in {row[1] for row in db.execute('PRAGMA table_info(call_ledger)')}:
        query = query.replace(' FROM call_ledger', ',COALESCE(snapshot_hash,source_hash) AS snapshot_hash FROM call_ledger')
    else:
        query = query.replace(' FROM call_ledger', ',source_hash AS snapshot_hash FROM call_ledger')
    if current_only:
        query += " WHERE seq IN (SELECT MAX(seq) FROM call_ledger GROUP BY uid)"
    
    cursor = db.execute(query + " ORDER BY uid,seq")
    names = [column[0] for column in cursor.description]
    rows = [dict(zip(names, row)) for row in cursor.fetchall()]
    return rows


def active_submission(db):
    return ledger_rows(db, True)


def history_submission(db):
    return ledger_rows(db, False)
