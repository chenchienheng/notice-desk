"""Parse explicit date claims in one identified local event bulletin."""
import re
from notice_date_log import iso_day, proper_name, uncertain_name
from notice_date_roles import deadline_line, role_from_target
from notice_submission_source import NAME_PATTERN, extension_terms, invite_heading, read_cutoff, read_heading, structured_call, invitation_attendance

def numbered_clauses(text):
    clauses = []
    # A second independently named action may share a physical source line. Keep
    # the original line verbatim for the ledger even when parsing a shorter clause.
    boundary = (r'(?<=[.!?])\s+|;\s*|(?<=\d)(?:,?\s+(?:and|while|but)\s+|,\s*)'
                r'(?=(?:the\s+)?(?:abstract|paper|submission|registration|register|attendance|event|workshop|conference)\b)')
    for number, raw in enumerate(text.splitlines(), 1):
        for part in re.split(boundary, raw.strip(), flags=re.I):
            if part.strip():
                clauses.append((number, raw, part.strip()))
    return clauses


def unique_claims(records):
    seen = set()
    result = []
    
    for record in records:
        kind, old, new = record['kind'], record['old'], record['new']
        
        if (kind, old, new) not in seen:
            seen.add((kind, old, new))
            result.append(record)
    
    return result

def located_fact(kind, publisher, title, old, new, heading, clause):
    return {
        'kind': kind,
        'issuer': publisher,
        'title': title,
        'old': old,
        'new': new,
        'line': clause[0],
        'quote': clause[1],
        'header_line': heading[0],
        'header_quote': heading[1]
    }

ISO = r'[0-9]{4}-[0-9]{2}-[0-9]{2}'
EVENT = 'attendance'
SUBMIT = 'submission deadline'
REGISTER = 'registration deadline'
UNASSIGNED = 'unassigned date'


def _name(text, limit):
    return (proper_name(text, limit) and not uncertain_name(text) and
            not re.search(r'\b(?:not|never|would|should|unless|denies|pending|conditional|unconfirmed|withdrawn)\b',text,re.I))


def _event(sentence):
    match = re.fullmatch(rf'({NAME_PATTERN}?) announces (.+?) on ({ISO})\.',sentence)
    if match:
        issuer,title,new=match.groups()
        if _name(issuer,70) and _name(title,100) and not role_from_target(title) and iso_day(new):
            return 'open',issuer,title,None,new
        return None
    match = re.fullmatch(rf'({NAME_PATTERN}?) (has moved|might move|may move|could move|would move|proposes moving) (?:the )?(.+?) from ({ISO}) to ({ISO})\.',sentence)
    if not match:
        return None
    issuer,verb,title,old,new=match.groups()
    if not _name(issuer,70) or not _name(title,100) or role_from_target(title):
        return None
    kind = 'move' if verb=='has moved' and iso_day(old) and iso_day(new) and old!=new else 'review'
    return kind,issuer,title,old,new


def _call_heading(sentence):
    heading = read_heading(sentence)
    if heading:
        kind, issuer, title = heading
    else:
        invited = invite_heading(sentence)
        if not invited:
            return None
        issuer, title = invited
        kind = 'open'
    if not _name(issuer, 70) or not _name(title, 100) or _nonpublisher_context(issuer) or _qualification(issuer):
        kind = 'review'
    return kind, issuer, title


def _reported_attendance(sentence, title):
    if _qualification(sentence) or _nonpublisher_context(sentence):
        return None
    event = r'(?:(?:public|open) (?:[a-z][a-z-]* ){0,2})?(?:event|workshop|meeting|conference|symposium|forum|session|exhibition|showcase|screening|demonstration)'
    subject = rf'(?:{re.escape(title)}|(?:the )?{event})'
    match = re.fullmatch(rf'(?i)(?:({subject}) (?:takes place|will take place|is held|will be held|is scheduled|opens|begins|starts|is) on'
                         rf'|(?:the )?(attendance|{event})(?: date)?(?: is(?: on)?|:))\s+({ISO})\.', sentence)
    if match and iso_day(match[3]):
        return match[1] or match[2], match[3]
    return None


def event_subject(label, title):
    name = re.sub(r'^(?:our|its|the|a|an) ', '', label, flags=re.I)
    return title if name.casefold() in ('attendance', 'event', title.casefold()) else name.casefold()


def _reported_event_move(sentence):
    match = re.fullmatch(rf'(?:The |the )?({NAME_PATTERN}) (?:(?:was|has been|is) )?(?:moved|rescheduled) '
                         rf'from ({ISO}) to ({ISO})\.', sentence, re.I)
    if not match:
        return None
    target, old, new = match.groups()
    if (not re.search(r'\b(?:exhibition|exhibit|showcase|event|session|workshop|screening|demonstration)\b', target, re.I)
            or not _name(target, 100) or _role_cue(target) or _qualification(target) or _nonpublisher_context(target)
            or not iso_day(old) or not iso_day(new) or old == new):
        return None
    return target, old, new


def _qualification(sentence):
    return re.search(r"\b(?:tentative(?:ly)?|provisional(?:ly)?|draft|hypothetical|example|propos(?:e[ds]?|al)|"
                     r"rumou?red|reportedly|unconfirmed|pending|unless|only if|if|conditional(?:ly)?|"
                     r"withdrawn|rescinded|revoked|cancelled|canceled|superseded|retracted|denied|"
                     r"subject to|estimat(?:e[ds]?|ion)|awaiting (?:approval|confirmation)|not (?:yet )?(?:been )?(?:final|approved|confirmed)|no longer (?:valid|applies)|"
                     r"according to|heard|hearsay|unofficial|unverified|claims?|speculat\w*)\b", sentence, re.I)


def _nonpublisher_context(sentence):
    return re.search(r'\b(?:example|hypothetical|draft|notes? from|notes? by|personal notes?|staff notes?|'
                     r'meeting notes?|second[ -]hand|quoted?|quoting|reported by|reportedly|'
                     r'press clipping|transcript|proposed announcement|reports? that|suggests? that|according to)\b', sentence, re.I)


def _scope_references(sentence, title):
    # A named closing clause binds only to the event named in this bulletin.
    match=re.fullmatch(r'(?i)(?:the )?(?:(?:abstract|paper|proposal|manuscript) )?(?:submissions?|registration) for (.+?) (?:close[sd]?|are due|is due|ends?) (?:on|by) .+', sentence)
    aliases = {title.casefold(), re.sub(r'^open call(?: for)?[ :–—-]+|[ :–—-]+open call$', '', title.casefold())}
    if match and match.group(1).casefold() not in aliases:
        return False
    match=re.fullmatch(r'(?i)(?:please )?(?:register|sign up) for (.+?) by .+',sentence)
    return not match or match.group(1).casefold() in aliases


def _role_cue(sentence):
    if re.search(r'\b(?:submi(?:t|ts|tted|ssions?)|abstracts?|papers?|proposals?|manuscripts?|filing)\b',sentence,re.I):
        return SUBMIT
    if re.search(r'\b(?:registrations?|register(?:ed|ing)?|sign[ -]?up)\b', sentence,re.I):
        return REGISTER
    return None


def _date_issue(role, source, reason):
    line,quote,sentence=source
    return dict(role=role,line=line,quote=quote,sentence=sentence,reason=reason,
                observed_dates=list(dict.fromkeys(re.findall(ISO,sentence))))


def _neutral_registration(sentence):
    actor = r'(?:delegates|participants|applicants|attendees|visitors|students|members|guests|presenters|authors|speakers|researchers)'
    object_ = r'(?:(?:an?|their|the|your) )?(?:abstracts?|papers?)'
    submit = rf'(?:submitt?ing {object_}|(?:being (?:able|permitted|allowed) to )?submit {object_})'
    passive = rf'{object_} (?:can|may) be submitted'
    after = (rf'(?: (?:before (?:attending|attendance|entry|admission|the event|the workshop|{submit}|{passive})'
             rf'|(?:in order )?to (?:attend|participate|enter|submit {object_})))?')
    return bool(re.fullmatch(
        rf'(?i)(?:(?:(?:all|the) )?(?:{actor}(?:(?: and | or |/){actor})?|you|everyone) '
        rf'(?:must|need to|have to|should|are required to) (?:first |also )?(?:pre-register|register|sign up)'
        rf'(?: first| in advance| beforehand| online)?{after}'
        rf'|(?:advance |prior |early )?registration is (?:still )?required'
        rf'(?: (?:in advance|before (?:attending|attendance|entry|admission|the event|the workshop|{submit}|{passive})'
        rf'|to (?:attend|participate|enter|submit {object_})|for (?:attendance|admission)))?'
        rf'|(?:please )?(?:register|sign up) (?:first|in advance|before (?:attending|{submit})))\.',sentence))


def date_qualification(sentence):
    """Recognize a qualification of a date, not the status of a room or a document."""
    subject = (r'(?P<subject>(?:(?:the|this|that|our|its) )?'
               r'(?:(?:above|listed|previously listed|published|stated|proposed|binding|final|'
               r'abstract|paper|submission|registration|payment|event|workshop|conference|attendance) )*'
               r'(?:date|deadline|cutoff)(?: (?:above|listed above|given above|noted above|shown above))?|it)')
    match = re.fullmatch(subject + r' (?:is|was|remains|may be|might be|could be) (.+?)[.!]?', sentence, re.I)
    if match:
        predicate = match[2].casefold().rstrip('.!')
        explicit = r'(?:(?:just|merely|only) )?(?:(?:a|an) )?(?:placeholder|place-holder|dummy date|example date|illustrative date)'
        denial = r'not (?:a |an |the )?(?:binding|valid|actual|official|final)(?: (?:date|deadline|cutoff))?|no longer (?:binding|valid|in effect)'
        tentative = r'(?:(?:only|still) )?(?:an? )?(?:estimate|tentative|provisional|unconfirmed|subject to confirmation|not yet confirmed)'
        if re.fullmatch(explicit + '|' + denial, predicate):
            decisive = not re.search(r'\b(?:may|might|could) be\b', sentence, re.I)
            return match['subject'], 'withdrawn' if decisive else 'unconfirmed'
        if re.fullmatch(tentative, predicate):
            return match['subject'], 'unconfirmed'
    future = re.fullmatch(r'(?:(?:the (?:publisher|organizers?)|we) will (?:publish|announce|confirm) '
                          + subject + r'|'+ subject.replace('(?P<subject>', '(?P<passive>') +
                          r' will be (?:published|announced|confirmed)) (?:separately|later|in due course)[.!]?', sentence, re.I)
    if future:
        return future['subject'] or future['passive'], 'unconfirmed'
    return None


def date_purpose(reference):
    if re.search(r'\b(?:event|workshop|conference|attendance)\b', reference, re.I):
        return EVENT
    if re.search(r'\bpayment\b', reference, re.I):
        return 'payment deadline'
    return _role_cue(reference)


def _joint_uncertainty(sentence):
    named = (re.search(r'\b(?:both|neither|two)\b.*?\b(?:changes?|new dates?|amendments?|revisions?)\b',sentence,re.I)
             or (re.search(r'\b(?:attendance|workshop|event|meeting|session|activity|forum|conference)\b',sentence,re.I)
                 and _role_cue(sentence)==SUBMIT and re.search(r'\b(?:and|nor|neither|both)\b',sentence,re.I)))
    uncertain = re.search(r'\b(?:provisional(?:ly)?|tentative(?:ly)?|conditional(?:ly)?|pending|unapproved|unconfirmed|withdrawn|rescinded)\b'
                          r'|\bnot (?:yet )?(?:been )?(?:approved|confirmed|final(?:ized)?)\b'
                          r'|\bneither\b.*?\b(?:approved|confirmed|final(?:ized)?)\b',sentence,re.I)
    return bool(named and uncertain)


def _submission_day(sentence):
    match=re.fullmatch(rf'(?i)(?:(?:the )?deadline for (?:abstract |paper )?submissions? (?:is|is on)|'
                       rf'(?:abstracts?|papers?) (?:must|should) be submitted by|'
                       rf'(?:participants|authors|researchers|applicants) must submit (?:their |an? )?abstracts? by) ({ISO})\.',sentence)
    return match.group(1) if match and iso_day(match.group(1)) else None


def _dated_clock_cutoff(sentence):
    from notice_clock_evidence import CLOCK, minute_value, zone_at

    match = re.fullmatch(rf'(.+?{ISO})\s*,?\s+(?:at\s+)?(.+)', sentence, re.I)
    if match:
        cutoff, suffix = deadline_line(match[1]), match[2]
    else:
        reversed_ = re.fullmatch(rf'(.+?) (?:at|by|is) (.+?) on ({ISO})\.', sentence, re.I)
        if not reversed_:
            return None
        cutoff = deadline_line(reversed_[1] + ' on ' + reversed_[3])
        suffix = reversed_[2]
    clock = CLOCK.match(suffix)
    if not cutoff or cutoff[0] not in (SUBMIT, REGISTER) or not clock or minute_value(clock[0]) is None:
        return None
    zone, zone_status, end = zone_at(suffix, clock.end())
    if zone_status == 'unrecognized' or suffix[end:].strip() not in ('', '.', ').'):
        return None
    # Keep wall time and its source zone together. No zone conversions or alarm times.
    clock_key = (minute_value(clock[0]), zone.casefold()) if zone else None
    return cutoff, clock_key


def _contextual_submission(sentence):
    """Explicitly separate prior editions and proposals declared not in force."""
    if _role_cue(sentence) != SUBMIT or not re.search(ISO, sentence):
        return None
    if re.search(r"\b(?:(?:last|previous|prior|earlier) (?:year|edition|round|cycle)|"
                 r"(?:last|previous|prior) year['’]s|historical (?:example|record)|for the previous call)\b", sentence, re.I):
        return 'historical'
    proposal = re.search(r'\b(?:draft|proposal|proposed|suggested)\b', sentence, re.I)
    pending = re.search(r'\b(?:pending|awaiting|requires?|needs?|subject to) (?:[^.,;]{0,30} )?approval\b'
                        r'|\b(?:not (?:yet )?(?:approved|adopted|in (?:force|effect))|has not been approved)\b', sentence, re.I)
    return 'proposed' if proposal and pending else None


def _venue(sentence):
    return bool(re.match(r'(?i)^(?:(?:the|our|an?|new|updated|final) )*(?:venue|location|room|address|hall|building)\b',sentence)
                or re.match(r'(?i)^(?:the |our )?(?:event|workshop|session|forum) (?:venue|location|room)\b',sentence))


def _lifecycle_bulletin(clauses):
    """Read a complete, affirmative publisher notice about a specific submission day."""
    if not 1 <= len(clauses) <= 3:
        return None
    first, last = clauses[0], clauses[-1]
    heading = first
    statement = last
    modifiers = r'(?:(?:now|hereby|formally|explicitly|officially) ){0,3}'
    verb = r'(?P<verb>reinstates?|restores?|reconfirms?|withdraws?|rescinds?)'
    cutoff = r'(?:the )?(?:(?:previously|formerly) )?(?:(?:withdrawn|rescinded|cancelled|canceled) )?(?:abstract |paper )?submission deadline'
    named = rf'(?P<issuer>{NAME_PATTERN}?) {modifiers}{verb} {cutoff}'
    named_title = rf'for (?P<title>{NAME_PATTERN})'
    day = rf'(?P<day>{ISO})'
    # A standalone notice names all four pieces: publisher, action, call and date.
    if len(clauses) == 1:
        match = re.fullmatch(rf'{named} (?:of |on ){day} {named_title}\.', first[2])
        if not match:
            match = re.fullmatch(rf'{named} {named_title} (?:of |on |as |as of |to ){day}\.', first[2])
        if not match:
            return None
        issuer, title, action, dated = match.group('issuer', 'title', 'verb', 'day')
        if not action.endswith('s'):
            return None
    else:
        # A second exact form binds a publisher's decision to the date in that bulletin.
        heading_action = re.fullmatch(
            rf'(?P<issuer>{NAME_PATTERN}?) {modifiers}{verb} the call for research abstracts: (?P<title>{NAME_PATTERN})\.',
            first[2])
        if heading_action:
            if len(clauses) != 2:
                return None
            issuer, title, action = heading_action.group('issuer', 'title', 'verb')
            if not action.endswith('s'):
                return None
        else:
            identity = _call_heading(first[2])
            if not identity or identity[0] == 'review' or len(clauses) != 3:
                return None
            _, issuer, title = identity
            publisher = rf'(?:{re.escape(issuer)}|[Tt]he publisher|[Tt]he organizer|[Ww]e)'
            declaration = re.fullmatch(
                rf'{publisher} {modifiers}{verb} {cutoff}(?: (?:of |on |as |to ){day})?\.', last[2])
            if not declaration:
                return None
            action = declaration['verb']
            if action.endswith('s') == bool(re.match(r'[Ww]e ', last[2])):
                return None
        date_clause = clauses[1][2]
        stated = (read_cutoff(date_clause, 'open') or (None, None))[1]
        if not stated and _scope_references(date_clause, title):
            purpose = deadline_line(date_clause)
            if purpose and purpose[0] == SUBMIT:
                stated = purpose[1]
        if not stated or (not heading_action and declaration['day'] and declaration['day'] != stated):
            return None
        dated = stated
        if heading_action:
            statement = heading
    if not iso_day(dated) or any(not _name(value, limit) or _nonpublisher_context(value) or _qualification(value)
                                 for value, limit in ((issuer,70), (title,100))):
        return None
    if action.startswith('reconfirm') and not re.search(r'\b(?:previously|formerly) (?:withdrawn|rescinded|cancelled|canceled)\b', statement[2]):
        return None
    restoring = action.startswith(('restore', 'reinstate', 'reconfirm'))
    fact = located_fact('restore' if restoring else 'review', issuer, title, None,
                        dated if restoring else None, heading, statement)
    fact['sentence'] = statement[2]
    fact['evidence_lines'] = [dict(line=line, quote=quote)
                              for line, quote in dict.fromkeys((r[0],r[1]) for r in clauses)]
    if not restoring:
        fact['qualified_day'] = dated
        fact['reason'] = 'The publisher explicitly withdrew the named submission deadline.'
    return dict(issuer=issuer, title=title, attendance=None, submissions=[fact], reported_attendance=[],
                contextual_submissions=[], registration=[], reviews=[])


def parse_mixed(text):
    clauses=numbered_clauses(text)
    bulletin = _lifecycle_bulletin(clauses)
    if bulletin:
        return bulletin
    if len(clauses)<2:
        return None
    def canonical(source):
        sentence = source[2].rstrip()
        return sentence if sentence.endswith(('.', '?', '!')) else sentence + '.'

    events = [(c, f) for c in clauses if (f := _event(canonical(c)))]
    calls = [(c, f) for c in clauses if (f := _call_heading(canonical(c)))]
    structured = structured_call(clauses)
    metadata = set()
    title_source = None
    if structured:
        row, identity, metadata = structured
        # A formal declaration can itself contain the words “Open Call”. Its
        # established publisher/title pair takes precedence over display text.
        formal = [(c, f) for c, f in calls if c in metadata and read_heading(canonical(c))]
        if formal:
            row, declared = formal[0]
            identity = declared if declared[1] == identity[1] else ('review', declared[1], declared[2])
        title_source = row if formal else next((c for c in metadata
            if re.sub(r'^#{1,6}\s+', '', c[2]).strip('* ').rstrip('.') == identity[2]), None)
        calls = [(row, identity)] + [(c, f) for c, f in calls if c not in metadata]
    if not events and not calls:
        return None
    header, identity = (calls or events)[0]
    _, issuer, title = identity[:3]
    heading = header
    reported_attendance = []
    for row in metadata:
        attached_date = invitation_attendance(row[2])
        if attached_date:
            event_name, day = attached_date
            reported_attendance.append(dict(role=EVENT, issuer=issuer, title=event_subject(event_name, title), day=day,
                                            line=row[0], quote=row[1], sentence=row[2]))
    clock_facts = []
    contextual = []
    reviews=[]
    attendance=[]
    submissions=[]
    registration=[]
    submission_notes=[]
    disavowed = []
    previous_qualification = None
    def claim(kind, old, new, source):
        fact=located_fact(kind,issuer,title,old,new,heading,source)
        fact['sentence']=source[2]
        return fact
    def issue(role,source,reason):
        reviews.append(_date_issue(role,source,reason))
    call_ids = {(f[1], f[2]) for _, f in calls}
    event_ids = {(f[1], f[2]) for _, f in events}
    owners = {f[1] for _, f in calls + events}
    ambiguity = len(call_ids) > 1 or len(owners) > 1 or (not calls and len(event_ids) > 1)
    # A call and a separately named attendance announcement can coexist under
    # one publisher. The second subject never becomes the submission UID.
    separate_event = bool(calls and any(identity != (issuer, title) for identity in event_ids))

    identifiable = metadata | {c for c, _ in events + calls}
    # A quoted example or staff note does not grant publisher authority to the
    # otherwise well-formed declaration that follows it.
    first_header = next(i for i, c in enumerate(clauses) if c in identifiable)
    preamble = clauses[:first_header]
    def heading_line(value):
        return value.lstrip('# ').rstrip('.: ').casefold()
    def publication_title(value):
        label = heading_line(value)
        return (label == title.casefold() or
                bool(re.fullmatch(r'(?:(?:research|official|publisher) )?(?:announcement|bulletin|notice)|'
                                  r'call for (?:research )?(?:abstracts|papers|submissions)', label)))
    framed = (any(not publication_title(c[2]) for c in preamble) or
              any(re.match(r'^\s*(?:>|```|~~~)', c[1]) for c in clauses))
    for source, info in events:
        kind, owner, subject, old, new = info
        if ambiguity or framed or kind == 'review':
            issue(EVENT, source, 'Attendance publisher, subject, or date change requires verification.')
        elif separate_event:
            if kind == 'open':
                reported_attendance.append(dict(role=EVENT, issuer=owner, title=subject, day=new,
                                                line=source[0], quote=source[1], sentence=source[2]))
            else:
                for day, status in ((old, 'historical'), (new, 'reported')):
                    reported_attendance.append(dict(role=EVENT, issuer=owner, title=subject, day=day, status=status,
                                                    line=source[0], quote=source[1], sentence=source[2]))
        else:
            attendance.append(claim(kind, old, new, source))
    for source, info in calls:
        if ambiguity or framed or info[0] == 'review':
            issue(SUBMIT, source, 'The call is unconfirmed or its publisher or subject requires verification.')
    relevant = bool(calls) or framed
    for index, source in enumerate(clauses):
        if source in identifiable or source in preamble:
            continue
        sentence = canonical(source)
        if sentence.lstrip('# ').rstrip('.: ').casefold() == title.casefold():
            continue
        background = _contextual_submission(sentence)
        if background:
            for day in re.findall(ISO, sentence):
                if iso_day(day):
                    contextual.append(dict(role=SUBMIT, day=day, status=background, line=source[0], quote=source[1], sentence=source[2]))
            continue
        if _joint_uncertainty(sentence):
            relevant=True
            for role in (EVENT,SUBMIT):
                issue(role,source,'The publisher qualifies both the attendance change and the submission change.')
            continue
        qualification = date_qualification(sentence)
        if qualification:
            reference, status = qualification
            relevant = True
            previous = clauses[index - 1] if index else None
            role = date_purpose(reference)
            previous_role = None
            if previous:
                previous_role = date_purpose(previous[2])
                if previous_qualification and previous_qualification[0] == index - 1:
                    previous_role = previous_qualification[1]
            purpose = role or previous_role
            if not purpose:
                # An unbound date qualifier in a call cannot establish a firm cutoff.
                purpose = SUBMIT if calls else EVENT
            previous_qualification = index, purpose
            issue(purpose, source, 'The publisher qualifies this date. Confirm the binding date before using it.')
            if purpose == SUBMIT and status == 'withdrawn' and calls and not (ambiguity or framed):
                candidates = [s for s in submissions if s['kind'] in ('open', 'move')]
                if not role:
                    candidates = [s for s in candidates if previous and
                                  (s['line'], s['sentence']) == (previous[0], previous[2])]
                days = {s['new'] for s in candidates}
                if len(days) == 1:
                    disavowed.append((days.pop(), source))
            continue
        term=sentence.replace(' extended only the abstract submission deadline',' extended the abstract submission deadline',1)
        extended=extension_terms(term)
        if extended:
            relevant=True
            sender,subject,old,new=extended
            if not ambiguity and not framed and sender==issuer and (not subject or subject==title):
                submissions.append(claim('move',old,new,source))
            else:
                issue(SUBMIT,source,'The submission amendment has a different publisher or subject.')
            continue
        if re.fullmatch(r'(?i)the (?:old|earlier|previous|original) (?:(?:abstract )?submission )?(?:deadline|date) no longer applies\.',sentence):
            relevant=True
            submission_notes.append(source)
            continue
        changed = read_cutoff(sentence, 'move')
        if changed:
            relevant = True
            if (not ambiguity and not framed and any(info[0] == 'move' for _, info in calls)):
                submissions.append(claim('move', *changed, source))
            else:
                issue(SUBMIT, source, 'A submission amendment needs a matching publisher declaration.')
            continue
        reported_move = _reported_event_move(sentence) if calls else None
        if reported_move and not ambiguity and not framed:
            target, old, new = reported_move
            for day, status in ((old, 'historical'), (new, 'reported')):
                reported_attendance.append(dict(role=EVENT, issuer=issuer, title=target, day=day, status=status,
                                                line=source[0], quote=source[1], sentence=source[2]))
            continue
        stated = _reported_attendance(sentence, title)
        if stated:
            relevant = True
            if ambiguity or framed:
                issue(EVENT, source, 'The source does not identify a unique publisher and event.')
            else:
                label, day = stated
                reported_attendance.append(dict(role=EVENT, issuer=issuer, title=event_subject(label, title), day=day,
                                                line=source[0], quote=source[1], sentence=source[2]))
            continue
        clock_cutoff = _dated_clock_cutoff(sentence)
        cutoff=deadline_line(sentence) or (clock_cutoff[0] if clock_cutoff else None)
        extra=_submission_day(sentence) if not cutoff else None
        if cutoff or extra:
            relevant=True
            role,day=cutoff or (SUBMIT,extra)
            if ambiguity or framed or not _scope_references(sentence,title):
                issue(role,source,'The source does not identify a unique matching subject for this date.')
            elif role == SUBMIT and (framed or (calls and all(info[0] != 'open' for _, info in calls))):
                issue(SUBMIT, source, 'The source does not establish an initial submission deadline for this call.')
            elif role == SUBMIT and clock_cutoff:
                clock_facts.append((day, source, clock_cutoff[1]))
            elif role==SUBMIT:
                submissions.append(claim('open',None,day,source))
            elif role==REGISTER:
                registration.append(dict(role=role,day=day,line=source[0],quote=source[1],sentence=source[2]))
            continue
        if _neutral_registration(sentence) or (_venue(sentence) and not _role_cue(sentence)):
            relevant=True
            # A venue note can mention a booking day. It cannot change attendance.
            if re.search(ISO,sentence):
                issue('venue date',source,'Venue note has a date; check it separately from attendance.')
            continue
        cue=_role_cue(sentence)
        event_cue=(title.casefold() in sentence.casefold() or bool(re.search(
            r'\b(?:workshop|event|meeting|attendance|activity|forum|conference|seminar|symposium|session|move[sd]?|cancel(?:ed|led)?|postpon\w*|reschedul\w*)\b',
            sentence,re.I)))
        if not cue and (_qualification(sentence) or _nonpublisher_context(sentence)):
            # A general qualification (e.g. "Dates are provisional") applies
            # to the active publisher declaration. Never silently drop it.
            relevant = True
            if not event_cue or calls:
                issue(SUBMIT, source, 'A qualification or indirect attribution requires publisher verification.')
            if event_cue or events:
                issue(EVENT, source, 'The attendance statement needs publisher verification.')
        elif cue and (re.search(r'\d|\b(?:date|deadline|cutoff|by|until|due|suspend\w*|withdraw\w*|reopen\w*|cancel\w*|close[sd]?|extended?|instead|moved?|noon|midnight)\b', sentence, re.I)
                      or _qualification(sentence) or _nonpublisher_context(sentence)):
            relevant=True
            issue(cue,source,'The source does not establish one affirmative date for this purpose.')
        elif event_cue and (re.search(r'\d|\b(?:date|move\w*|cancel\w*|postpon\w*|reschedul\w*)\b',sentence,re.I) or _qualification(sentence)):
            relevant=True
            confirmed=re.fullmatch(rf'(?i)(?:the )?(?:workshop|event|meeting|forum|conference|seminar|session|{re.escape(title)}) on ({ISO}) is confirmed\.',sentence)
            if not confirmed or confirmed.group(1) not in {f['new'] for f in attendance}:
                issue(EVENT,source,'The source contains an unverified attendance statement.')
        elif re.search(ISO,sentence):
            relevant=True
            issue(UNASSIGNED,source,'This source date could not be linked to any supported purpose.')
    if not relevant and len(events)==1:
        return None

    def evaluate(records,role):
        records=unique_claims(records)
        opens=[r for r in records if r['kind']=='open']
        moves=[r for r in records if r['kind']=='move']
        if len(opens)>1 or len(moves)>1 or (opens and moves and opens[0]['new']!=moves[0]['old']):
            for r in records:
                issue(role,(r['line'],r['quote'],r['sentence']),'Competing dates for the same purpose require review.')
        pending=[r for r in reviews if r['role']==role]
        if pending:
            for fact in records:
                source = (fact['line'], fact['quote'], fact['sentence'])
                if not any(r['line']==source[0] and r['sentence']==source[2] for r in pending):
                    issue(role, source, 'This date remains under review alongside the other claim for this purpose.')
            r=pending[0]
            held=claim('review',None,None,(r['line'],r['quote'],r['sentence']))
            held['reason']=r['reason']
            all_evidence=[(x['line'],x['quote']) for x in records+pending]
            held['evidence_lines']=[dict(line=n,quote=q) for n,q in dict.fromkeys(all_evidence)]
            return [held]
        return opens+moves
    if submission_notes and not any(s['kind']=='move' for s in submissions):
        for source in submission_notes:
            issue(SUBMIT,source,'Supersession is stated without a matching affirmative submission amendment.')
    time_keys = {}
    for day, _, key in clock_facts:
        time_keys.setdefault(day, set()).add(key)
    for day, source, key in clock_facts:
        if key is None:
            issue(SUBMIT, source, 'The time zone is missing. Check the publisher before relying on this cutoff.')
        elif len(time_keys[day]) > 1:
            issue(SUBMIT, source, 'The stated submission times or time zones differ. Verify the intended cutoff.')
        elif day in {r['new'] for r in submissions}:
            contextual.append(dict(role=SUBMIT, day=day, status='reported', line=source[0], quote=source[1], sentence=source[2]))
        else:
            issue(SUBMIT, source, 'The reported time needs a matching confirmed submission date for this call.')
    if calls and not submissions and not any(r['role'] == SUBMIT for r in reviews):
        issue(SUBMIT, heading, 'The publisher has not provided a confirmed submission deadline.')
    submission_rows=evaluate(submissions,SUBMIT)
    if len(submission_rows) == 1 and submission_rows[0]['kind'] == 'review' and disavowed:
        days = {day for day, _ in disavowed}
        dated_claims = {s['new'] for s in submissions}
        if len(days) == 1 and days == dated_claims and all(info[0] != 'review' for _, info in calls):
            day, source = disavowed[0]
            held = submission_rows[0]
            held.update(qualified_day=day, line=source[0], quote=source[1], sentence=source[2],
                        reason='The publisher explicitly identifies this date as nonbinding.')
    event_rows=evaluate(attendance,EVENT)
    if len({r['day'] for r in registration})>1:
        for r in registration:
            issue(REGISTER,(r['line'],r['quote'],r['sentence']),'Competing registration deadlines require review.')
    return dict(issuer=issuer,title=title,title_source=title_source,attendance=event_rows[-1] if events and not separate_event and event_rows else None,
                submissions=submission_rows,reported_attendance=reported_attendance,contextual_submissions=contextual,
                registration=registration,reviews=reviews)
