"""Attendance updates for local, explicitly scoped multi-purpose notices."""
import hashlib
from notice_date_log import (accept_change, already_transitioned, has_archived_event,
                             latest_change, move_receipt, permits_move,
                             preserve_revision, repeated_change)
from notice_date_roles import role_from_target
from notice_reinstatement import get_hold, report_hold
from notice_mixed_source import parse_mixed


def lookup_active(db, issuer, title):
    cursor = db.cursor()
    
    # Using placeholders to prevent SQL injection
    query = "SELECT * FROM notices WHERE person=? AND title=?"
    cursor.execute(query, (issuer, title))
    
    results = cursor.fetchall()
    
    return results


def verify_position(raw_bytes, bundle, parser):
    # Decode UTF-8 with optional BOM
    decoded_text = raw_bytes.decode('utf-8-sig')
    
    # Reparse the entire original document using parser(text)
    parsed_document = parser(decoded_text)
    
    # Check if parsed publisher and title match the supplied bundle's issuer and title
    if not parsed_document or parsed_document['issuer'] != bundle['issuer'] or parsed_document['title'] != bundle['title']:
        return None
    
    # Check if attendance dict exactly matches the supplied bundle's attendance
    if parsed_document['attendance'] != bundle['attendance']:
        return None
    
    attendance = parsed_document['attendance']
    if not attendance or attendance.get('kind') not in ('open','move'):
        return None
    lines = decoded_text.splitlines()
    number = attendance.get('line')
    if type(number) is not int or not (1 <= number <= len(lines)):
        return None
    if lines[number - 1] != attendance.get('quote'):
        return None
    return attendance


def record_open(db, uid, issuer, title, day):
    cursor = db.cursor()

    # Define the SQL query for inserting data into the notices table
    sql_query = "INSERT OR IGNORE INTO notices (id, person, title, date) VALUES (?, ?, ?, ?)"

    # Execute the SQL query with the provided parameters
    cursor.execute(sql_query, (uid, issuer, title, day))


    # Check if a new row was inserted and return the result
    return cursor.rowcount > 0


def mixed_claim(raw, bundle=None):
    """Recheck the complete original document and its exact physical source line."""
    try:
        if len(raw) > 1048576:
            return None
        if bundle is None:
            bundle = parse_mixed(raw.decode('utf-8-sig'))
        if not bundle:
            return None
        return verify_position(raw, bundle, parse_mixed)
    except UnicodeError:
        return None


def verified_mixed_position(raw):
    facts = mixed_claim(raw)
    if not facts or facts['kind'] != 'move':
        return None
    change = (facts['issuer'], facts['title'], facts['old'], facts['new'])
    return facts['line'], change


def mixed_move_sentence(text, row):
    """Exact confirmed clause for the existing read-side projection."""
    facts = mixed_claim(text.encode('utf-8'))
    if facts and facts['kind']=='move':
        edge = (facts['issuer'], facts['title'], facts['old'], facts['new'])
        if edge == tuple(row[k] for k in ('issuer', 'title', 'old_date', 'new_date')):
            return facts.get('sentence')
    return None


def apply_mixed_attendance(db, uid, filename, raw_bytes, bundle, trace):
    """Return existing or newly accepted UID(s) to preserve through this scan."""
    issuer, title = bundle.get('issuer'), bundle.get('title')
    evidence = bundle.get('attendance') or {}
    rows = lookup_active(db, issuer, title) if issuer and title else []
    retained = {r['id'] for r in rows}
    linked = db.execute('SELECT * FROM notices WHERE id=?',(uid,)).fetchone()
    active = rows[0] if len(rows)==1 else linked
    day = active['date'] if active else None
    target = active['id'] if active else uid

    def report(status, current, reason):
        receipt = move_receipt(target, filename, status, current, reason)
        receipt.update(person=issuer, title=title, date_role='attendance',
                       source_line=evidence.get('line'), source_quote=evidence.get('quote'),
                       observed_date=evidence.get('new'))
        if evidence.get('evidence_lines'):
            receipt['review_lines'] = evidence['evidence_lines']
        trace.append(receipt)
        return retained

    if len(rows)>1:
        return report('review', None, 'More than one attendance reminder matches this publisher and title.')
    by_identity = db.execute('SELECT * FROM cancellation_holds WHERE issuer=? AND title=? LIMIT 1',
                             (issuer,title)).fetchone()
    hold = get_hold(db, uid) or by_identity
    if hold:
        report_hold(trace, hold, filename)
        trace[-1]['date_role']='attendance'
        return retained
    if not issuer or not title or evidence.get('kind')=='review':
        return report('review', day, evidence.get('reason') or 'The attendance date needs review.')
    facts = mixed_claim(raw_bytes, bundle)
    if not facts or role_from_target(title):
        return report('review', day, 'The original announcement does not establish this attendance date.')
    if linked and (linked['person'],linked['title']) != (issuer,title) and not rows:
        return report('review', day, 'The source names a different publisher or event.')
    if facts['kind']=='open':
        if active:
            if day==facts['new']:
                return report('duplicate', day, 'The current attendance date is already recorded.')
            old = db.execute('SELECT 1 FROM notice_date_revisions WHERE uid=? AND old_date=?',
                             (target,facts['new'])).fetchone()
            if old:
                return report('date_change_replay', day, 'Earlier attendance date retained in history.')
            return report('review', day, 'A different attendance date needs a verified correction.')
        if has_archived_event(db, target) or db.execute(
                'SELECT 1 FROM event_source_history WHERE person=? AND title=? LIMIT 1',
                (issuer,title)).fetchone():
            return report('review', None, 'An archived attendance source requires review.')
        if not record_open(db, target, issuer, title, facts['new']):
            return report('review', None, 'The original attendance identity could not be confirmed.')
        retained.add(target)
        return report('added', facts['new'], 'Attendance date recorded from the named publisher.')
    if not rows:
        return report('review', day, 'An attendance change needs a verified matching publisher and event.')
    change = (issuer, title, facts['old'], facts['new'])
    digest = hashlib.sha256(raw_bytes).hexdigest()
    if repeated_change(db, target, digest) or already_transitioned(db, target, facts['old'], facts['new']):
        return report('date_change_replay', day, 'Previously accepted attendance correction.')
    if not permits_move(active, latest_change(db, target), change):
        return report('review', day, 'The previous attendance date does not match the current reminder.')
    accept_change(db, target, change, filename, digest, facts['line'])
    preserve_revision(db, target, digest, raw_bytes)
    return report('rescheduled', facts['new'], 'Previous attendance date and original source are in the date log.')
