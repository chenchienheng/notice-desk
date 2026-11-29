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
    # Link the later publisher qualification to the exact accepted revision.
    # Keep the original evidence and each disqualifying source for review.
    db.execute("""CREATE TABLE IF NOT EXISTS call_qualifications (
        ledger_seq INTEGER PRIMARY KEY REFERENCES call_ledger(seq),
        uid TEXT NOT NULL, source_name TEXT NOT NULL, snapshot_hash TEXT NOT NULL,
        source_line INTEGER NOT NULL, source_quote TEXT NOT NULL, source_bytes BLOB NOT NULL,
        UNIQUE(uid,snapshot_hash)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS call_withdraw_receipts (
        uid TEXT NOT NULL, snapshot_hash TEXT NOT NULL, ledger_seq INTEGER NOT NULL,
        PRIMARY KEY(uid,snapshot_hash)
    )""")
    db.execute("""INSERT OR IGNORE INTO call_withdraw_receipts
        SELECT uid,snapshot_hash,ledger_seq FROM call_qualifications""")
    # Receipt of a restoration before a withdrawal is not a later authorization.
    db.execute("""CREATE TABLE IF NOT EXISTS call_restore_receipts (
        uid TEXT NOT NULL, snapshot_hash TEXT NOT NULL, applied INTEGER NOT NULL,
        PRIMARY KEY(uid, snapshot_hash)
    )""")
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


def qualify_day(db, uid, day, source, raw, line, quote):
    """Tie a withdrawal to the last accepted revision of that publisher, call and day."""
    digest = hashlib.sha256(raw).hexdigest()
    latest = db.execute("SELECT seq,new_date FROM call_ledger WHERE uid=? ORDER BY seq DESC LIMIT 1",
                        (uid,)).fetchone()
    earlier = db.execute("SELECT ledger_seq FROM call_withdraw_receipts WHERE uid=? AND snapshot_hash=?",
                         (uid,digest)).fetchone()
    if earlier:
        if latest and latest[0] != earlier[0]:
            return 'submission_replay', 'This withdrawal concerns an earlier revision.'
    elif latest and latest[1] == day:
        db.execute("INSERT INTO call_withdraw_receipts VALUES(?,?,?)",(uid,digest,latest[0]))
        db.execute("""INSERT OR IGNORE INTO call_qualifications
            (ledger_seq,uid,source_name,snapshot_hash,source_line,source_quote,source_bytes)
            VALUES(?,?,?,?,?,?,?)""", (latest[0],uid,source,digest,line,quote,raw))
    return 'submission_review', 'The publisher withdrew the binding date. Check for a later explicit decision.'


def restore_day(db, uid, source, raw, facts, blocked):
    digest = hashlib.sha256(raw).hexdigest()
    prior = db.execute("SELECT applied FROM call_restore_receipts WHERE uid=? AND snapshot_hash=?",
                       (uid,digest)).fetchone()
    if prior:
        if prior[0]:
            return 'submission_replay', 'This restoration was already processed.'
        return 'submission_review', 'This notice did not follow a verified matching withdrawal.'
    # Copy the same day as both ends of a new ledger edge to preserve the qualification,
    # UID, restoration evidence and a distinct calendar revision.
    latest = db.execute("""SELECT q.ledger_seq FROM call_ledger l
        JOIN call_qualifications q ON q.ledger_seq=l.seq
        WHERE l.seq=(SELECT MAX(seq) FROM call_ledger WHERE uid=?) AND l.new_date=?""",
        (uid,facts['new'])).fetchone()
    # Generic restoration text cannot identify which withdrawal it answers after
    # multiple cycles on the same day. An unseen variation could be a delayed copy.
    cycles = db.execute("""SELECT count(*) FROM call_qualifications q JOIN call_ledger l
        ON l.seq=q.ledger_seq WHERE l.uid=? AND l.new_date=?""", (uid,facts['new'])).fetchone()[0]
    applied = bool(latest and cycles == 1 and not blocked)
    db.execute("INSERT INTO call_restore_receipts VALUES(?,?,?)", (uid,digest,int(applied)))
    if not applied:
        return 'submission_review', 'The notice needs an unambiguous prior withdrawal. Verify the specific revision with the publisher.'
    db.execute("""INSERT INTO call_ledger
        (uid,issuer,title,old_date,new_date,source_name,source_hash,snapshot_hash,source_line,
         source_quote,header_line,header_quote,source_bytes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (uid,facts['issuer'],facts['title'],facts['new'],facts['new'],source,
         facts.get('original_hash') or digest,digest,facts['line'],facts['quote'],
         facts['header_line'],facts['header_quote'],raw))
    return 'submission_reinstated', 'The publisher explicitly reinstated this previously withdrawn submission date.'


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
    qualified_day = facts.get('qualified_day')
    if proof and kind == 'review' and is_day(qualified_day):
        cited_date = any(qualified_day in evidence.get('quote', '')
                         and matches_line(lines, evidence.get('line'), evidence.get('quote'))
                         for evidence in facts.get('evidence_lines', ()))
        if cited_date:
            decision, reason = qualify_day(db, uid, qualified_day, source_name, raw_bytes, facts['line'], facts['quote'])
    if proof and kind == 'restore' and is_day(new):
        cited = any(new in r.get('quote','') and matches_line(lines,r.get('line'),r.get('quote'))
                    for r in facts.get('evidence_lines', ()))
        if cited:
            decision, reason = restore_day(db,uid,source_name,raw_bytes,facts,facts.get('restore_blocked'))
    if proof and valid:
        digest = facts.get('original_hash') or hashlib.sha256(raw_bytes).hexdigest()
        result = store_change(db, uid, facts["issuer"], facts["title"], old, new, source_name, digest, facts["line"], facts["quote"], facts["header_line"], facts["header_quote"], raw_bytes)
        if result:
            if kind == 'open':
                decision, reason = 'submission_added', 'Initial submission deadline recorded.'
            else:
                decision, reason = 'submission_rescheduled', 'Verified correction recorded once.'
        elif db.execute("""SELECT 1 FROM call_qualifications q JOIN call_ledger l
                           ON l.seq=q.ledger_seq
                           WHERE l.uid=? AND l.old_date IS ? AND l.new_date=?""",
                         (uid, old, new)).fetchone():
            reason = 'This historical date was qualified by its publisher. It needs a new confirmed amendment.'
        elif db.execute('SELECT 1 FROM call_ledger WHERE uid=? AND old_date IS ? AND new_date=?',
                        (uid,old,new)).fetchone():
            decision, reason = 'submission_replay', 'This date transition was already recorded.'
        else:
            reason = 'The original announcement or matching current submission deadline could not be confirmed.'
    current = db.execute("""SELECT new_date FROM call_ledger
        WHERE seq=(SELECT MAX(seq) FROM call_ledger WHERE uid=?)
        AND seq NOT IN (SELECT ledger_seq FROM call_qualifications)""", (uid,)).fetchone()
    return {"uid": uid, "decision": decision, "date": current[0] if current else None, "observed_date": new, "reason": reason}


def ledger_rows(db, current_only):
    # A report may open an older database read-only before the next ordinary scan.
    columns = {row[1] for row in db.execute('PRAGMA table_info(call_ledger)')}
    snapshot_hash = 'COALESCE(l.snapshot_hash,l.source_hash)' if 'snapshot_hash' in columns else 'l.source_hash'
    has_qualifications = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='call_qualifications'").fetchone()
    fields = """l.seq,l.uid,l.issuer,l.title,l.old_date,l.new_date,l.source_name,l.source_hash,
                l.source_line,l.source_quote,l.header_line,l.header_quote,l.recorded_at"""
    fields += ', ' + snapshot_hash + ' AS snapshot_hash'
    tables = 'call_ledger l'
    if has_qualifications:
        fields += ', q.source_line AS qualification_line, q.source_quote AS qualification_quote, q.source_name AS qualification_source, q.snapshot_hash AS qualification_hash'
        tables += ' LEFT JOIN call_qualifications q ON l.seq=q.ledger_seq'
    query = f'SELECT {fields} FROM {tables}'
    if current_only:
        query += ' WHERE l.seq IN (SELECT MAX(seq) FROM call_ledger GROUP BY uid)'
        if has_qualifications:
            query += ' AND q.ledger_seq IS NULL'
    cursor = db.execute(query + ' ORDER BY l.uid,l.seq')
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def active_submission(db):
    return ledger_rows(db, True)


def history_submission(db):
    return ledger_rows(db, False)
