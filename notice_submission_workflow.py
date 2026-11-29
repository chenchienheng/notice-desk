"""Join the role-specific submission ledger to the existing scanner, reading brief and calendar."""
from contextlib import closing
import hashlib
import json
import re
from pathlib import Path
import sqlite3

from notice_submission_source import parse_call, publisher_snapshot
from notice_submission_state import accept_call, active_submission, history_submission, is_day, submission_uid



def competing(records):
    grouped = {}
    for rec in records:
        if rec['kind'] != 'review':
            key = (rec['kind'], rec.get('old', None))
            if key not in grouped:
                grouped[key] = set()
            grouped[key].add(rec['new'])
    
    result = {key for key, values in grouped.items() if len(values) > 1}
    return result

def history_lines(history):
    result = []
    for row in history:
        issuer, title = row['issuer'], row['title']
        source = row['source_name']
        dates = (row['old_date'] + ' → ' if row['old_date'] else 'Opened ') + row['new_date']
        if row['old_date'] == row['new_date']:
            dates = 'Reinstated ' + row['new_date']
        original_statement = f"{source} L{row['header_line']}: {row['header_quote']}"
        amendment_statement = f"{source} L{row['source_line']}: {row['source_quote']}"
        result.append(f"- **{title}** — {issuer}: {dates}")
        result.append(f"  Saved source snapshot {row['snapshot_hash'][:12]}. Publisher and call: {original_statement}")
        result.append(f"  Deadline evidence: {amendment_statement}")
        if row.get('qualification_quote'):
            result.append(f"  Historical only; the publisher qualified this date at "
                          f"{row.get('qualification_source') or source} L{row['qualification_line']}: {row['qualification_quote']}")
    return result

def pending_by_uid(reviews, history):
    # A scan can send a previously verified line to review alongside a new conflict.
    verified = {(r['uid'], r['source_name'], r['source_line'], r['source_quote'], r['new_date'])
                for r in history}
    pending = {}
    for row in reviews:
        if row.get('submission_status') != 'submission_review':
            continue
        # The public-facing trace can redact the hash. Use the ledger's identity function.
        uid = submission_uid(row.get('person'), row.get('title'))
        source_key = (uid, row.get('source'), row.get('source_line'),
                      row.get('source_quote'), row.get('observed_date'))
        if row.get('review_lines') or source_key not in verified:
            pending.setdefault(uid, []).append(row)
    return pending


def locate_current_sources(inbox, rows):
    """Resolve a current physical citation without changing a verified transition."""
    from notice_mixed_source import parse_mixed
    from notice_reader_exports import bounded_bytes

    for row in rows:
        name = row['source_name']
        if Path(name).name != name or not name.endswith(('.txt', '.md')):
            continue
        try:
            admitted = publisher_snapshot(name, bounded_bytes(Path(inbox) / name))
            if admitted is None:
                continue
            text = admitted.decode('utf-8-sig')
        except (OSError, ValueError, UnicodeError):
            continue
        bundle = parse_mixed(text)
        if bundle:
            claims = bundle['submissions']
        else:
            fact = parse_call(text)
            claims = [fact.get('original_facts'), fact] if fact else []
        for claim in claims:
            if not claim or claim['kind'] not in ('open', 'move', 'restore'):
                continue
            old = claim['new'] if claim['kind'] == 'restore' else claim['old']
            edge = claim['issuer'], claim['title'], old, claim['new']
            if edge == (row['issuer'], row['title'], row['old_date'], row['new_date']):
                row['current_source'] = dict(name=name, line=claim['line'], quote=claim['quote'])
                break


def citation(row):
    live = row.get('current_source')
    if live:
        return f"Source: {live['name']} L{live['line']}."
    return f"Saved source snapshot: {row['source_name']} L{row['source_line']}: {row['source_quote']}"


def review_detail(call, reviews, literal=str):
    verified = citation(call)
    parts = [f"Last verified: {call['new_date']} ({literal(verified)})."]
    for row in reviews:
        source = row['source']
        day = row.get('observed_date')
        label = f"Candidate date: {day}." if is_day(day) and day != call['new_date'] else "Source under review."
        proof = row.get('review_lines') or [{'line': row.get('source_line'), 'quote': row.get('source_quote')}]
        citations = []
        for item in proof:
            locator = f"{source} L{item['line']}" if item.get('line') else source
            quote = item.get('quote')
            citations.append(literal(f"{locator}: {quote}" if quote else locator))
        parts.append(label + ' ' + ' / '.join(citations))
    parts.append("Check the cited source with the publisher before changing the deadline.")
    return ' '.join(parts)


def markdown_literal(text):
    # A variable-length code span keeps filenames and source quotations literal.
    delimiter = '`' * (1 + max((len(run) for run in re.findall(r'`+', text)), default=0))
    return delimiter + ' ' + ' '.join(text.splitlines()) + ' ' + delimiter


def current_lines(rows, pending):
    result = []
    for row in rows:
        reviews = pending.get(row['uid'])
        if reviews:
            result.append(f"- Submission deadline: {row['title']} ({row['issuer']}) — update under review. "
                          + review_detail(row, reviews, markdown_literal))
        else:
            result.append(f"- Submission deadline: {row['new_date']} — {row['title']} ({row['issuer']}); {citation(row)}")
    return result

def read_submission_history(directory, get_active, get_history):
    directory_path = Path(directory)
    
    path = directory_path / 'state.sqlite'
    if not path.is_file():
        return [], []
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        # Check if there is no submission_revisions table
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='call_ledger'")
        if not cursor.fetchone():
            return [], []
        
        # Call get_active and get_history with the SQLite connection
        active_submissions = get_active(conn)
        history = get_history(conn)
        
        # Close the connection
    
        
        return active_submissions, history




def capture_call(inbox, filename, content, source_error):
    if source_error or not filename.endswith(('.txt', '.md')) or Path(filename).name != filename:
        return None
    facts = parse_call(content)
    if facts is None:
        return None
    from notice_study import excluded_passage
    if excluded_passage(filename, content):
        return 'withheld source', b'', {'kind': 'review', 'issuer': '', 'title': '', 'reason': 'Source outside disclosure limits.'}
    try:
        with (Path(inbox) / filename).open('rb') as file:
            raw = file.read(1048577)
        if len(raw) > 1048576:
            raise ValueError('Source exceeds reading limit.')
        text = raw.decode('utf-8-sig')
        if text.replace('\r\n', '\n').replace('\r', '\n').strip() != content.lstrip('\ufeff').strip():
            raise ValueError('Source changed during the scan.')
        located = parse_call(text)
        if located is None:
            raise ValueError('The source could not be verified.')
        return filename, raw, located
    except (OSError, UnicodeError, ValueError):
        return filename, b'', dict(facts, kind='review', reason='The original source bytes could not be verified.')


def apply_calls(db, candidates, trace):
    groups = {}
    for name, raw, facts in candidates:
        member = (name, raw, facts)
        key = (facts.get('issuer') or '', facts.get('title') or '')
        group = groups.setdefault(key, [])
        original = facts.get('original_facts')
        if original and facts['kind'] == 'move':
            group.append((name, raw, original))
        group.append(member)

    def record(item, blocked=None):
        name, raw, facts = item
        if blocked and facts['kind'] == 'restore':
            copy = dict(facts, restore_blocked=True)
        else:
            copy = dict(facts, kind='review', qualified_day=None) if blocked else facts
        result = accept_call(db, name, raw, copy)
        status = result['decision']
        reason = blocked or (facts.get('reason') if status == 'submission_review' else None) or result['reason']
        row = dict(id=result['uid'], source=name, date_role='submission deadline',
                   person=facts['issuer'], title=facts['title'], submission_status=status,
                   decision='review' if status == 'submission_review' else status,
                   date=result['date'], observed_date=facts.get('new'), reason=reason)
        if facts.get('line'):
            row['source_line'] = facts['line']
            row['source_quote'] = facts.get('quote', '')
        if status == 'submission_review' and facts.get('evidence_lines'):
            row['review_lines'] = facts['evidence_lines']
        trace.append(row)
        return result

    for (issuer,title), items in groups.items():
        uid = submission_uid(issuer,title)
        withdrawals = [i for i in items if i[2].get('qualified_day')]
        restorations = [i for i in items if i[2]['kind'] == 'restore']
        ordinary = [i for i in items if not i[2].get('qualified_day') and i[2]['kind'] != 'restore']
        # A fresh withdrawal and a fresh restoration in one inventory have no
        # proven order. A saved older withdrawal may coexist with a new decision.
        fresh_withdrawn_days = {f['qualified_day'] for _,raw,f in withdrawals if not
            db.execute('SELECT 1 FROM call_withdraw_receipts WHERE uid=? AND snapshot_hash=?',
                       (uid,hashlib.sha256(raw).hexdigest())).fetchone()}
        clashes = competing(facts for _,_,facts in ordinary)
        opens, moves = [], []
        unclear = any(f['kind']=='review' for _,_,f in ordinary)
        trace_start = len(trace)
        for item in ordinary:
            facts = item[2]
            key = (facts['kind'], facts.get('old'))
            if facts['kind'] == 'review':
                record(item)
            elif key in clashes:
                record(item, 'Competing submission deadlines from this publisher. Compare the cited sources before changing the reminder.')
            elif unclear:
                # Let previously checked information stand while an overlapping claim is unclear.
                record(item, 'Unresolved source for this submission deadline. Compare the current sources.')
            elif facts['kind'] == 'open':
                opens.append(item)
            else:
                moves.append(item)
        for item in opens:
            record(item)
        while moves:
            active = db.execute('SELECT new_date FROM call_ledger WHERE uid=? ORDER BY seq DESC LIMIT 1',(uid,)).fetchone()
            day = active[0] if active else None
            ready = [item for item in moves if item[2]['old']==day]
            if not ready:
                for item in moves:
                    record(item)
                break
            for item in ready:
                record(item)
                moves.remove(item)
        for item in withdrawals:
            record(item)
        for item in restorations:
            day = item[2]['new']
            blocked = unclear or bool(clashes) or day in fresh_withdrawn_days
            record(item, 'The order or scope of the publisher decisions needs verification.' if blocked else None)
        latest = db.execute("""SELECT old_date,new_date FROM call_ledger WHERE uid=?
            AND seq=(SELECT MAX(seq) FROM call_ledger WHERE uid=?)
            AND seq NOT IN (SELECT ledger_seq FROM call_qualifications)""",(uid,uid)).fetchone()
        if latest and latest[0] == latest[1]:
            # An exact replay of a prior opening is only historical after a confirmed restoration.
            replay_keys = set()
            for name, raw, facts in opens:
                digest = facts.get('original_hash') or hashlib.sha256(raw).hexdigest()
                if facts['new'] == latest[1] and db.execute("""SELECT 1 FROM call_ledger WHERE
                        uid=? AND old_date IS NULL AND new_date=? AND source_hash=? AND source_line=?""",
                        (uid,latest[1],digest,facts['line'])).fetchone():
                    replay_keys.add((name,facts['line']))
            for row in trace[trace_start:]:
                if (row.get('source'),row.get('source_line')) in replay_keys:
                    row.update(decision='submission_replay',submission_status='submission_replay',
                               reason='This opening predates the verified restoration.')


def add_call_report(inbox, output, report):
    active, history = read_submission_history(output, active_submission, history_submission)
    locate_current_sources(inbox, active)
    trace = Path(output)/'trace.json'
    reviews = []
    if trace.is_file():
        try:
            data = json.loads(trace.read_text(encoding='utf-8'))
            reviews = [r for r in data if isinstance(r,dict) and r.get('submission_status')=='submission_review']
        except (ValueError, OSError, TypeError):
            pass
    report['submission_reminders'] = active
    report['submission_history'] = history
    report['submission_reviews'] = reviews
    pending = pending_by_uid(reviews, history)
    for row in active:
        if row['uid'] in pending:
            row['review_status'] = 'update under review'
    live = {row['uid']:row for row in active}
    known = {(row['uid'],row['old_date'],row['new_date']):row for row in history}
    unresolved = {submission_uid(row.get('person'),row.get('title')) for row in reviews}
    prior = report.get('prior_decisions',{}).get('accepted',[])
    for row in active:
        prior.append([row['uid'], row['issuer'], 'Submission deadline: '+row['title'], row['new_date']])
    labeled = {}
    for card in report.get('cards',[]):
        name=card['source']
        if Path(name).name != name or not name.endswith(('.md', '.txt')):
            continue
        from notice_reader_exports import bounded_bytes
        try:
            raw = bounded_bytes(Path(inbox) / name)
            admitted = publisher_snapshot(name, raw)
            if admitted is None:
                continue
            text = admitted.decode('utf-8-sig')
        except (OSError, ValueError, UnicodeError):
            continue
        from notice_mixed_source import parse_mixed
        if parse_mixed(text):
            # The role-aware projection reconciles the entire current source,
            # including exact ownership, line positions and all review claims.
            continue
        facts = parse_call(text)
        if not facts:
            continue
        claims = (facts.get('original_facts'), facts)
        uid=submission_uid(facts.get('issuer'),facts.get('title'))
        rows=card.get('date_anchors',[])
        for row in rows:
            if row['role']=='submission deadline':
                row['role']='source-reported submission deadline (awaiting review)'
                row['status']='review'
        for claim in claims:
            if not claim or claim.get('kind') not in ('open','move'):
                continue
            accepted=known.get((uid,claim['old'],claim['new']))
            if not accepted or (accepted['source_name'], accepted['source_line'], accepted['source_quote']) != (name, claim['line'], claim['quote']):
                continue
            locator='L'+str(claim['line'])
            quote=claim['quote']
            rows=[r for r in rows if not (r['locator']==locator and r.get('status')=='review' and r['day'] in (claim['old'],claim['new']))]
            current=accepted['seq']==live.get(uid, {}).get('seq')
            status='current' if current else 'historical'
            if claim['old']:
                rows.append(dict(role='historical submission deadline',day=claim['old'],locator=locator,quote=quote,status='historical'))
            rows.append(dict(role=status+' submission deadline',day=claim['new'],locator=locator,quote=quote,status=status))
            label=status+' submission deadline'+(' correction' if claim['old'] else '')
            for obj in card.get('evidence',[]) + card.get('section_evidence',[]):
                snippet=obj.get('quote','').strip().rstrip('.')
                if (obj.get('locator')==locator and snippet and snippet in quote and
                        (claim['new'] in snippet and (not claim['old'] or claim['old'] in snippet))):
                    obj['role']=label
                    labeled[(name,locator,snippet)]=(uid,label)
            if claim['old']:
                for i,line in enumerate(text.splitlines(),1):
                    if line.strip().lower() in ('the previous deadline no longer applies.','the original deadline no longer applies.','the old deadline no longer applies.'):
                        labeled[(name,'L'+str(i),line.strip().rstrip('.'))]=(uid,'superseded submission deadline')
        if rows:
            card['date_anchors']=rows
    for group in report.get('differences',[]):
        ids=[]
        for evidence in group.get('statements',[]):
            item=labeled.get((evidence.get('source'),evidence.get('locator'),evidence.get('quote','').strip().rstrip('.')))
            ids.append(item[0] if item else None)
            if item:
                evidence['status']=item[1]
        if ids and all(ids) and len(set(ids))==1 and ids[0] in live and ids[0] not in unresolved:
            group['role']='verified submission deadline history'
            group['decision']='Current submission deadline: '+live[ids[0]]['new_date']+'. See the verified source history.'


def call_lines(report):
    active=report.get('submission_reminders',[])
    history=report.get('submission_history',[])
    reviews=report.get('submission_reviews',[])
    if not (active or history or reviews):
        return []
    lines=['', '## Current submission reminders', *current_lines(active, pending_by_uid(reviews, history))]
    if history:
        lines.extend(['', '### Verified submission history', *history_lines(history)])
    if reviews:
        lines.extend(['', '### Submission deadlines awaiting review'])
        for row in reviews:
            source=row['source']
            lines.append(f"- {row.get('title') or source} — {source}. {row['reason']}")
            if row.get('date'):
                lines.append('  Last verified submission deadline: '+row['date'])
            proof=row.get('review_lines') or [{'line':row.get('source_line'),'quote':row.get('source_quote')}]
            for evidence in proof:
                if evidence.get('quote'):
                    lines.append(f"  {source} L{evidence['line']}: {evidence['quote']}")
    return lines+['']

