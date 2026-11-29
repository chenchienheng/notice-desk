"""Read-only source projection of independently accepted mixed-notice date roles."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import sqlite3
import hashlib

from notice_date_log_view import read_revisions
from notice_mixed_source import numbered_clauses, parse_mixed
from notice_submission_state import submission_uid

def date_row(role, day, status, number, quote):
    return {
        'role': role,
        'day': day,
        'status': status,
        'locator': f'L{number}',
        'quote': quote
    }

def citation_text(text):
    return " ".join(text.strip().strip(".;").casefold().split())


def comparison_rows(entry, rows):
    """Resolve a reading quote to dated clauses at the same physical locator."""
    quote = citation_text(entry.get('quote', ''))
    if not quote:
        return []
    candidates = [row for row in rows if row['locator'] == entry.get('locator')]
    exact = [row for row in candidates if citation_text(row['sentence']) == quote]
    if exact:
        return exact
    # A reading sentence can contain several independent clauses, including
    # only part of a longer physical line. Resolve each full clause separately.
    parts = numbered_clauses(entry.get('quote', ''))
    if len(parts) < 2:
        return []
    matched = []
    for _, _, part in parts:
        rows_for_part = [r for r in candidates if citation_text(r['sentence']) == citation_text(part)]
        if not rows_for_part:
            return []
        matched.extend(rows_for_part)
    return matched



def attendance_status(fact, current, revisions):
    # Check if the fact has the required fields
    if 'old' in fact and 'new' in fact and 'kind' in fact:
        old_date = fact['old']
        new_date = fact['new']
        kind = fact['kind']

        if kind == 'open':
            if new_date == current and current is not None:
                return "current"
            if any(row['old_date'] == new_date for row in revisions):
                return "historical"
        if kind == 'move' and any(row['old_date'] == old_date and row['new_date'] == new_date for row in revisions):
            return "current" if new_date == current else "historical"
    return "review"



def read_events(output):
    path = Path(output)/'state.sqlite'
    events = defaultdict(list)
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notices'").fetchone():
                for uid,issuer,title,day in db.execute('SELECT id,person,title,date FROM notices'):
                    events[issuer,title].append((uid,day))
    return events


def source_bundle(inbox, name):
    from notice_reader_exports import bounded_bytes
    from notice_submission_source import publisher_snapshot
    if Path(name).name != name or not name.endswith(('.md','.txt')):
        return None
    try:
        raw = bounded_bytes(Path(inbox) / name)
        admitted = publisher_snapshot(name, raw)
        bundle = parse_mixed(admitted.decode('utf-8-sig')) if admitted is not None else None
        if bundle:
            bundle['source_hash'] = hashlib.sha256(raw).hexdigest()
        return bundle
    except (OSError, ValueError, UnicodeError):
        return None


def review_lines(card):
    out=[]
    shown=set()
    for row in card.get('date_reviews',[]):
        msg=f"{row['role']} awaiting review — {card['source']} {row['locator']}. {row['reason']}"
        if row.get('verified'):
            msg+=' Last verified: '+row['verified']+'.'
        citation = (msg, '  ' + row['quote'])
        if citation not in shown:
            shown.add(citation)
            out.extend(citation)
    return out


def apply_mixed_read(inbox,output,report):
    bundles={c['source']: b for c in report['cards'] if (b:=source_bundle(inbox,c['source']))}
    if not bundles:
        return
    events=read_events(output)
    revisions=defaultdict(list)
    for revision in read_revisions(output):
        revisions[revision['uid']].append(revision)
    calls={r['uid']:r for r in report.get('submission_reminders',())}
    known={(r['uid'],r['old_date'],r['new_date']):r for r in report.get('submission_history',())}
    registration_days=defaultdict(set)
    attendance_days=defaultdict(set)
    for b in bundles.values():
        identity = (b['issuer'], b['title'])
        registration_days[identity].update(r['day'] for r in b.get('registration',()) if r.get('day'))
        for row in b.get('reported_attendance', ()):
            if row.get('day') and row.get('status') != 'historical':
                attendance_days[row.get('issuer', identity[0]), row.get('title', identity[1])].add(row['day'])
    by_source={}
    for card in report['cards']:
        name=card['source']
        bundle=bundles.get(name)
        if not bundle:
            continue
        identity=(bundle['issuer'],bundle['title'])
        title_source = bundle.get('title_source')
        if title_source:
            number, line, _ = title_source
            card['evidence'].append(dict(role='call title', locator=f'L{number}', quote=line))
        residents=events.get(identity,())
        event_id,event_day=residents[0] if len(residents)==1 else (None,None)
        call_uid=submission_uid(*identity)
        call=calls.get(call_uid,{})
        if event_id is not None and bundle.get('attendance'):
            card['verified_attendance']={'uid':event_id,'day':event_day}
        rows=[]
        reviews=[]
        def put(purpose,fact,day,role,status):
            if not day or not fact.get('line') or not fact.get('quote'):
                return
            row=date_row(role,day,status,fact['line'],fact['quote'])
            row.update(purpose=purpose, issuer=fact.get('issuer',identity[0]), title=fact.get('title',identity[1]),
                       sentence=fact.get('sentence',fact['quote']))
            if row not in rows:
                rows.append(row)
        def hold(purpose,fact,reason):
            if not fact.get('line') or not fact.get('quote'):
                return
            item=dict(role=purpose,locator='L'+str(fact['line']),quote=fact['quote'],
                      sentence=fact.get('sentence',fact['quote']),reason=reason)
            if purpose=='attendance':
                item['verified']=event_day
            if 'submission' in purpose:
                item['verified']=call.get('new_date')
            if not any((r['role'],r['locator'],r['sentence'])==(purpose,item['locator'],item['sentence']) for r in reviews):
                reviews.append(item)
        for fact in bundle.get('reviews',()):
            role=fact.get('role','date')
            hold(role,fact,fact.get('reason','The source does not settle this date.'))
            # Only explicitly role-bound review dates can be attributed to this purpose.
            for day in fact.get('observed_dates',()) or ():
                put(role,fact,day,role+' (awaiting review)','review')
        event=bundle.get('attendance') or {}
        if event:
            status=attendance_status(event,event_day,revisions.get(event_id,()))
            if event.get('old') and status!='review':
                put('attendance',event,event['old'],'historical attendance','historical')
            if status=='review':
                hold('attendance',event,event.get('reason','The attendance date is unverified.'))
            put('attendance',event,event.get('new'),status+' attendance' if status!='review' else 'attendance (awaiting review)',status)
        for fact in bundle.get('submissions',()):
            qualified_day = fact.get('qualified_day')
            if qualified_day and any(
                    r['uid'] == call_uid and r.get('qualification_hash') == bundle['source_hash']
                    and r['seq'] != call.get('seq') for r in report.get('submission_history', ())
                ) and call:
                put('submission deadline',fact,qualified_day,'withdrawal of historical revision','historical')
                continue
            if fact.get('kind') not in ('open','move','restore'):
                hold('submission deadline',fact,fact.get('reason','The submission deadline is unverified.'))
                continue
            old = fact.get('new') if fact.get('kind') == 'restore' else fact.get('old')
            checked=known.get((call_uid,old,fact.get('new')))
            if checked:
                same_source = ((checked['source_name'], checked['source_hash'], checked['source_line'], checked['source_quote'])
                               == (name, bundle['source_hash'], fact['line'], fact['quote']))
                live = call.get('current_source') or {}
                if checked['seq'] == call.get('seq') and (live.get('name'), live.get('line'), live.get('quote')) == (name, fact['line'], fact['quote']):
                    same_source = True
                status = ('current' if checked['seq'] == call.get('seq') else 'historical') if same_source else 'reported'
                label = 'source-reported' if status == 'reported' else status
            else:
                status, label = 'review', 'unverified'
                hold('submission deadline',fact,'The submission deadline has no matching verified record.')
            if fact.get('old') and checked:
                put('submission deadline',fact,fact['old'],'historical submission deadline','historical')
            put('submission deadline',fact,fact.get('new'),label+' submission deadline',status)
        for fact in bundle.get('contextual_submissions', ()):
            status = fact['status']
            label = {'proposed': 'proposed submission deadline (approval pending)', 'historical': 'previous edition submission deadline',
                     'reported': 'source-reported submission deadline'}[status]
            put('submission deadline', fact, fact['day'], label, status)
        for key, purpose, days in (('registration', 'registration deadline', registration_days),
                                   ('reported_attendance', 'attendance', attendance_days)):
            for fact in bundle.get(key, ()):
                day = fact.get('day')
                if not day:
                    continue
                fact_identity = fact.get('issuer', identity[0]), fact.get('title', identity[1])
                contested = len(days[fact_identity]) > 1 or any(r['role'] == purpose for r in reviews)
                if contested:
                    hold(purpose, fact, 'Compare the reported ' + purpose + ' dates for this activity.')
                if fact.get('status') == 'historical':
                    put(purpose, fact, day, 'previous source-reported ' + purpose, 'historical')
                    continue
                label = purpose if purpose == 'registration deadline' else 'source-reported attendance'
                put(purpose, fact, day, label + ' (awaiting review)' if contested else label,
                    'review' if contested else 'reported')
        # Replace only anchors reconciled to the same actual source line, literal day, and date role.
        def shadowed(old):
            matches=[r for r in rows if (r['locator'],r['day'])==(old.get('locator'),old.get('day'))]
            return any(r['purpose'] in old.get('role','') for r in matches)
        card['date_anchors']=[r for r in card.get('date_anchors',[]) if not shadowed(r)]+rows
        if reviews:
            card['date_reviews']=reviews
        def cited_labels(entry):
            matches = comparison_rows(entry, rows)
            labels = [r['role'] for r in matches]
            # A qualification need not itself contain a date.
            for r in reviews:
                if (r['locator'] == entry.get('locator')
                        and citation_text(entry.get('quote', '')) == citation_text(r['sentence'])):
                    labels.append(r['role'] + ' (awaiting review)')
            return list(dict.fromkeys(labels))

        for e in card.get('evidence', []) + card.get('section_evidence', []):
            roles = cited_labels(e)
            if roles and e.get('role') not in ('finding', 'limitation', 'sample/context'):
                e['role'] = ' / '.join(roles)
        by_source[name] = identity, rows

    for group in report.get('differences', []):
        group_role = group.get('role', '').lower()
        if 'date' not in group_role and 'deadline' not in group_role:
            continue
        identities = set()
        compared = []
        complete = True
        for entry in group.get('statements', []):
            source = by_source.get(entry.get('source'))
            if not source:
                complete = False
                continue
            identity, rows = source
            identities.add(identity)
            matches = comparison_rows(entry, rows)
            if not matches:
                complete = False
                continue
            entry['status'] = ' / '.join(dict.fromkeys(r['role'] for r in matches))
            compared.extend(matches)
        if complete and len(identities) == 1 and compared:
            describe_comparison(group, compared)


def describe_comparison(group, compared):
    purposes = defaultdict(list)
    for row in compared:
        purposes[row['purpose'],row.get('issuer'),row.get('title')].append(row)
    summary = []
    pending = []
    multiple_titles = len({title for _, _, title in purposes}) > 1
    for (purpose, _, title), members in purposes.items():
        if multiple_titles and title:
            purpose += ' (' + title + ')'
        live_days = sorted({r['day'] for r in members if r['status'] not in ('historical', 'proposed')})
        if any(r['status'] == 'review' for r in members) or len(live_days) > 1:
            if len(live_days) > 1:
                pending.append('Competing ' + purpose + ' dates: ' + ', '.join(live_days))
            else:
                pending.append(purpose.capitalize() + ' awaiting review')
        else:
            for status, prefix in (('current', 'Current '), ('reported', 'Source-reported '),
                                   ('historical', 'Historical '), ('proposed', 'Proposed, pending approval: ')):
                days = sorted({r['day'] for r in members if r['status'] == status})
                if days:
                    summary.append(prefix + purpose + ': ' + ', '.join(days))
    if pending:
        group['role'] = 'source dates awaiting review'
        group['decision'] = '. '.join(summary + pending + ['Verify the cited statements']) + '.'
    elif len(purposes) > 1 and summary:
        group['role'] = 'mixed notice dates by purpose'
        group['decision'] = '. '.join(summary) + '.'
    elif any(r['status'] == 'current' for r in compared) and any(r['status'] == 'historical' for r in compared):
        group['role'] = 'verified date history'
        group['decision'] = '. '.join(summary) + '.'
