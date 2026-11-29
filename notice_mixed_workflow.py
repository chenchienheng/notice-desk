"""Apply independently verified roles from a bounded local mixed notice."""
import hashlib
from pathlib import Path
from notice_mixed_source import parse_mixed
from notice_mixed_event import apply_mixed_attendance
from notice_submission_workflow import competing
from notice_reader_exports import bounded_bytes
from notice_submission_source import publisher_snapshot, parse_call

def verified_text(raw, expected):
    if not isinstance(raw,bytes) or len(raw)>1048576:
        return None
    try:
        # Decode raw bytes using strict UTF-8 with optional BOM
        decoded = raw.decode('utf-8-sig')
        
        # Remove optional BOM if present
        if decoded.startswith('\ufeff'):
            decoded = decoded[1:]
        
        # Normalize CRLF and CR to LF
        normalized = decoded.replace('\r\n', '\n').replace('\r', '\n')
        
        # Trim leading and trailing whitespace
        trimmed = normalized.strip()
        
        # Compare the trimmed text with the expected string
        if trimmed == expected.lstrip('\ufeff').replace('\r\n','\n').replace('\r','\n').strip():
            return decoded  # Return original decoded text without dropping any internal or leading lines
    except (UnicodeDecodeError, OverflowError):
        return None

def add_claims(candidates, filename, raw, assertions):
    for assertion in assertions:
        candidates.append((filename, raw, assertion))

def review_entry(source, issuer, title, claim):
    return {
        "source": source,
        "person": issuer,
        "title": title,
        "decision": "review",
        "date_role": claim.get("role"),
        "source_line": claim.get("line", None),
        "source_quote": claim.get("quote", None),
        "reason": claim.get("reason", "missing reason")
    }

def capture_mixed(inbox, filename, content, source_error):
    if source_error or not filename.endswith(('.txt','.md')) or Path(filename).name!=filename:
        return None
    withheld = ('withheld source', b'', {'reason': 'Source outside disclosure limits.'})
    path = Path(inbox) / filename
    try:
        raw = bounded_bytes(path)
        actual = verified_text(raw, content)
        if actual is None:
            return filename, b'', {'reason': 'The original bytes and line positions could not be confirmed.'}
        admitted = publisher_snapshot(filename, raw)
        if admitted is None:
            return withheld
        text = admitted.decode('utf-8-sig')
        bundle = parse_mixed(text)
        if bundle is None:
            # A redacted source must never fall back to scanning its restricted
            # text. Standalone publisher amendments still use their existing grammar.
            if admitted == raw:
                return None
            fact = parse_call(text)
            if not fact:
                return withheld
            bundle = dict(issuer=fact['issuer'], title=fact['title'], attendance=None,
                          submissions=[fact], reported_attendance=[], registration=[], reviews=[])
        if admitted != raw:
            for fact in bundle.get('submissions', []):
                fact['original_hash'] = hashlib.sha256(raw).hexdigest()
            if bundle.get('attendance') and bundle['attendance']['kind'] == 'move':
                event = bundle['attendance']
                bundle['attendance'] = dict(event, kind='review', reason='The complete original attendance amendment cannot be archived.')
        return filename, admitted, bundle
    except (OSError, UnicodeError, ValueError):
        return filename, b'', {'reason': 'The original bytes and line positions could not be confirmed.'}


def apply_mixed(db, sources, calls, seen, trace):
    groups={}
    for uid,name,raw,bundle in sources:
        if 'attendance' not in bundle:
            trace.append(dict(id=uid,source=name,decision='review',reason=bundle['reason']))
            continue
        key=bundle['issuer'],bundle['title']
        groups.setdefault(key,[]).append((uid,name,raw,bundle))
    for (issuer,title),group in groups.items():
        edges=competing(b['attendance'] for _,_,_,b in group if b['attendance'])
        blocked=any(b['attendance'] and b['attendance']['kind']=='review' for _,_,_,b in group)
        ordered=sorted(group,key=lambda row: (row[3]['attendance'] or {}).get('kind')!='open')
        for uid,name,raw,bundle in ordered:
            facts=bundle['attendance']
            if facts:
                edge=(facts['kind'],facts.get('old'))
                attendance_bundle=bundle
                if (edge in edges or blocked) and facts['kind']!='review':
                    attendance_bundle=dict(bundle,attendance=dict(facts,kind='review',reason='Competing or unresolved attendance statements for this event.'))
                seen.update(apply_mixed_attendance(db,uid,name,raw,attendance_bundle,trace))
            claims=bundle.get('submissions',[])
            add_claims(calls,name,raw,claims)
            for issue in bundle.get('reviews',[]):
                role=issue.get('role','')
                if role in ('submission','submission deadline','abstract submission deadline') and not any(f['kind']=='review' for f in claims):
                    calls.append((name,raw,dict(issue,kind='review',issuer=issuer,title=title,old=None,new=None)))
                elif role not in ('attendance','event date','submission','submission deadline','abstract submission deadline'):
                    report=review_entry(name,issuer,title,issue)
                    report['id']=uid
                    report['observed_dates']=issue.get('observed_dates',[])
                    trace.append(report)
