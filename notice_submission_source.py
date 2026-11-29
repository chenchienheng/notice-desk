"""Read English research calls and locate the publisher and submission evidence."""
import re
from datetime import date


def read_heading(line):
    word = r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*"
    label = r"[A-Z0-9][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*" + r"(?: " + word + r"){0,23}"
    pattern = rf"({label}) (announces|amends|withdraws|cancels|suspends) the call for research abstracts: ({label})\."
    match = re.fullmatch(pattern, line)
    if match:
        issuer = match.group(1).strip()
        title = match.group(3).strip()
        if re.search(r"\b(?:not|never|might|could|reportedly|conditionally|possibly|denies|claims)\b", issuer, re.I):
            return None
        if match.group(2) not in ('announces','amends'):
            return ('review', issuer, title)
        return ('open', issuer, title) if match.group(2) == 'announces' else ('move', issuer, title)
    return None


def read_cutoff(line, kind):
    try:
        if kind == 'open' and (match := re.fullmatch(r'Submission deadline: (\d{4}-\d{2}-\d{2})\.', line)):
            return None, date.fromisoformat(match.group(1)).isoformat()
        
        elif kind == 'move' and (match := re.fullmatch(r'Submission deadline moved from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})\.', line)):
            old_date = date.fromisoformat(match.group(1))
            new_date = date.fromisoformat(match.group(2))
            if old_date != new_date:
                return old_date.isoformat(), new_date.isoformat()
            else:
                return None
        
        else:
            return None
    except ValueError:
        return None


def numbered_lines(text):
    return [(i + 1, line) for i, line in enumerate(text.splitlines()) if line.strip()]


NAME_PATTERN = r"[A-Z0-9][A-Za-z0-9]*(?:[-'][A-Za-z0-9]+)*(?: [A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*){0,23}"


def invite_heading(sentence):
    match = re.fullmatch(rf'(?P<issuer>{NAME_PATTERN}) invites abstracts for (?P<title>{NAME_PATTERN})\.', sentence)
    if match:
        return match.group('issuer'), match.group('title')
    else:
        return None


def extension_terms(sentence):
    if not sentence or 'extended the abstract submission deadline' not in sentence:
        return None
    
    match = re.fullmatch(
        rf'(?P<issuer>{NAME_PATTERN}?) (?:has )?extended the abstract submission deadline(?: for (?P<title>{NAME_PATTERN}))? '
        r'from (?P<old>\d{4}-\d{2}-\d{2}) to (?P<new>\d{4}-\d{2}-\d{2})\.',
        sentence
    )
    
    if not match:
        return None
    
    issuer = match.group('issuer')
    title = match.group('title') or ''
    old = match.group('old')
    new = match.group('new')
    
    if not read_cutoff(f'Submission deadline moved from {old} to {new}.', 'move'):
        return None
    
    # Check for distinct dates
    if old >= new:
        return None
    
    return (issuer, title, old, new)


def natural_call(lines):
    clauses = [(n, raw, statement) for n, raw in lines
               for statement in re.split(r'(?<=\.)\s+', raw.strip())]
    hline, hraw, first = clauses[0]
    invited = invite_heading(first)
    extension = extension_terms(first) if not invited else None
    if not invited and not extension:
        return None
    issuer, title = invited if invited else extension[:2]
    if title and not read_heading(f'{issuer} announces the call for research abstracts: {title}.'):
        return None

    def facts(kind, location, old, new):
        number, raw, _ = location
        return {'kind': kind, 'issuer': issuer, 'title': title, 'old': old, 'new': new,
                'header_line': hline, 'header_quote': hraw, 'line': number, 'quote': raw}

    def review(reason, location):
        result = facts('review', location, None, None)
        result['reason'] = reason
        result['evidence_lines'] = [{'line': n, 'quote': q} for n, q in lines]
        return result

    if not title:
        return review('A standalone extension must explicitly name the call.', clauses[0])
    prior = None
    offset = 0
    if invited:
        if len(clauses) < 2:
            return review('The invitation needs a dated submission deadline for the same call.', clauses[0])
        n, raw, statement = clauses[1]
        prefix = f'Abstract submissions for {title} close on '
        dates = read_cutoff('Submission deadline: ' + statement[len(prefix):], 'open') if statement.startswith(prefix) else None
        if dates is None:
            return review('The dated closing statement must identify the same call.', clauses[1])
        prior = facts('open', clauses[1], None, dates[1])
        if len(clauses) == 2:
            return prior
        offset = 2
        extension = extension_terms(clauses[offset][2])
        if extension and not extension[1] and extension[0] == issuer:
            extension = (issuer, title, extension[2], extension[3])
    if extension is None or extension[:2] != (issuer, title) or (prior and extension[2] != prior['new']):
        return review('The extension must name the same publisher, call and prior submission deadline.', clauses[offset])
    tail = [statement for _, _, statement in clauses[offset + 1:]]
    if tail and not (len(tail) == 1 and re.fullmatch(r'The (?:previous|original|old) (?:submission )?(?:deadline|date) no longer applies\.', tail[0])):
        return review('Additional source statements require review before extending this deadline.', clauses[offset + 1])
    result = facts('move', clauses[offset], extension[2], extension[3])
    if prior:
        result['original_facts'] = prior
    return result


def parse_call(text):
    lines = numbered_lines(text)
    if not lines:
        return None
    header_line, first_quote = lines[0]
    heading_info = read_heading(first_quote.strip())
    if not heading_info:
        return natural_call(lines)
    kind, issuer, title = heading_info
    line, quote = lines[1] if len(lines) > 1 else lines[0]
    dates = read_cutoff(quote.strip(), kind) if len(lines) == 2 else None
    old, new = dates if dates else (None, None)
    result = {
        'kind': kind,
        'issuer': issuer,
        'title': title,
        'header_line': header_line,
        'header_quote': first_quote,
        'line': line,
        'quote': quote,
        'old': old,
        'new': new
    }
    
    if dates is None:
        result['kind'] = 'review'
        result['reason'] = 'The source must contain a supported research-call heading and exactly one matching submission deadline declaration.'
        result['evidence_lines'] = [{'line': n, 'quote': q} for n, q in lines]
    return result


# Only a self-contained, explicitly labelled side note may be blanked from a
# publisher document. A document/section restriction has no safe implicit end.
SIDE_NOTE = re.compile(
    r'^\s*(?:[-*] )?(?:\[)?(?:(?:private|confidential|internal|staff[- ]only)'
    r'(?: (?:staff|editorial))?(?: (?:note|comment|aside|instruction))?|staff (?:note|comment))'
    r'(?:\])?\s*:\s*\S', re.I)
RESTRICTED_LABEL = re.compile(r'\b(?:staff[- _](?:notes?|only)|internal[- _]only|leaked|withheld (?:section|line|note)|not for (?:publication|distribution))\b', re.I)


def document_restricted(name, text):
    """An explicit restriction on a whole document or section has no inferred public scope."""
    if RESTRICTED_LABEL.search(name):
        return True
    first = True
    restricted = r'(?:private|confidential|internal[- ](?:only|memo|notes?|section|material)|staff[- ](?:only|notes?|memo)|leaked|withheld)\b'
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        header = line.lstrip('# ').strip()
        if (re.match(restricted, header, re.I) and
                (first or line.startswith('#') or header.endswith(':') or
                 re.fullmatch(restricted + r'(?:\s+[^:]{0,30})?', header, re.I) and not SIDE_NOTE.match(line))):
            return True
        first = False
    return False


def publisher_snapshot(name, raw):
    """Return exactly the admitted source bytes, with omitted lines left blank."""
    from notice_study import excluded_passage, local_contact, stripped_device_role

    from notice_reader import is_pdf

    if excluded_passage('', name) or RESTRICTED_LABEL.search(name) or len(raw) > 1048576 or is_pdf(raw):
        return None
    try:
        source = raw.decode('utf-8-sig')
    except UnicodeError:
        return None
    if document_restricted(name, source):
        return None
    parts = source.splitlines(keepends=True)
    omitted = False
    had_public_line = False
    for index, part in enumerate(parts):
        line = part.rstrip('\r\n')
        if not line.strip():
            continue
        if (excluded_passage('', line) or RESTRICTED_LABEL.search(line)
                or local_contact(line) or stripped_device_role(line) != line):
            if (not had_public_line or not SIDE_NOTE.match(line) or line.lstrip().startswith('#')
                    or line.rstrip().endswith(':') or re.search(r'\b(?:the following|below|next (?:section|paragraph|lines))\b', line, re.I)
                    or (index + 1 < len(parts) and parts[index + 1].startswith((' ', '\t', '>')))):
                return None
            parts[index] = part[len(line):] or ''
            omitted = True
        else:
            had_public_line = True
    if not omitted:
        return raw
    prefix = b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b''
    return prefix + ''.join(parts).encode('utf-8')


EXHIBIT = r'(?:exhibitions?|exhibits?|showcases?|festivals?|forums?|conferences?|symposi(?:um|a)|sessions?|workshops?|screenings?|presentations?|events?)'


def invitation_attendance(sentence):
    """An explicitly dated venue/event for the work in an invitation."""
    pattern = (rf'\b(?P<label>(?:(?:the|a|an|our|its|public|annual|upcoming|in-person|online) )*(?:[a-z][a-z-]* ){{0,2}}{EXHIBIT})'
               rf'(?: (?:takes place|will take place|is held|will be held|opens|begins|starts|scheduled|held))?'
               rf' on (?P<day>\d{{4}}-\d{{2}}-\d{{2}})\.?$')
    match = re.search(pattern, sentence, re.I)
    if match:
        try:
            return match['label'], date.fromisoformat(match['day']).isoformat()
        except ValueError:
            pass
    return None


def structured_call(clauses):
    """Bind one displayed call title, one publisher, and its affirmative invitation."""
    if len(clauses) < 3:
        return None
    name = r"[A-Z0-9][\w'’.-]*(?: (?:[\w'’.-]+|&)){0,19}"
    title_chars = r"[\w&'’():–— -]{1,120}"
    publisher_field = re.compile(
        r"(?i:(?:publisher\s*[:–—-]|(?:issued|published) by\s*:?))\s*(" + name + r")")
    uncertain = re.compile(
        r"\b(?:hypothetical|unconfirmed|provisional|tentative|pending|draft|sample|example|"
        r"unofficial|reportedly|hearsay|rumou?red|proposed|withdrawn|revoked|cancelled|canceled|"
        r"leaked|private|confidential|staff[- ]only|according to|reports? that|says? that|"
        r"quotes?|copied|transcript|meeting notes?|subject to|not yet approved)\b", re.I)
    invite_cue = re.compile(r"\b(?:invit(?:e|es|ing|ed)|welcomes?|solicits?|seeks?|calling for|"
                            r"accepts?|open for (?:submissions|entries)|(?:is|are) (?:now )?accepting)\b", re.I)
    titles = []
    publishers = []
    for row in clauses:
        heading = re.sub(r"^#{1,6}\s+", "", row[2].strip()).strip("* ").rstrip(".")
        field = heading.replace("**", "")
        if re.search(r"(?i)^(?:publisher\b|(?:issued|published) by\b)", field):
            match = publisher_field.fullmatch(field)
            if not match or uncertain.search(field):
                return None
            publishers.append((row, match[1]))
        elif (re.search(r"\bopen call\b", heading, re.I) and not invite_cue.search(heading)
              and re.fullmatch(title_chars, heading) and not re.search(r'\d{4}-\d{2}-\d{2}', heading)):
            subject = re.sub(r"\bopen call(?: for)?\b", "", heading, flags=re.I).strip(" :–—-")
            if (uncertain.search(heading) or not re.search(r'[A-Za-z]', subject)
                    or subject.casefold() in {'applications', 'submissions', 'papers', 'proposals', 'abstracts', 'entries'}):
                return None
            titles.append((row, heading, subject))
    if len(titles) != 1 or len(publishers) != 1:
        return None
    title_row, title, subject = titles[0]
    publisher_row, issuer = publishers[0]
    if clauses[0] not in (title_row, publisher_row):
        return None

    # An explicit request to submit can name the work in ordinary prose. An
    # invitation to attend or register, even from this publisher, is insufficient.
    people = (r"(?:artists?|creators?|filmmakers?|designers?|makers?|practitioners?|photographers?|writers?|"
              r"researchers?|authors?|scholars?|scientists?|applicants?|teams?|groups?|collectives?|students?|participants?|you)")
    population = rf"(?:(?:all|local|independent|eligible|emerging|international|individual) )?{people}(?:[, /]+(?:and |or )?{people})*"
    requests = r"(?:abstracts?|papers?|proposals?|applications?|entries|submissions?|projects?|artworks?|works?|designs?|manuscripts?|films?|posters?|contributions)"
    # The publisher's own organization noun can introduce its request
    # ("Fir Grove Guild" / "the guild"). A different organization's name cannot.
    institutions = re.findall(r"\b(collective|council|guild|museum|gallery|laboratory|lab|studio|press|"
                            r"society|institute|foundation|association|academy|university|committee|"
                            r"festival|center|centre|network|forum|alliance|team|group|cooperative|club|coalition|ensemble|board)\b", issuer, re.I)
    short_actor = '|(?:the )?(?:' + '|'.join(map(re.escape, institutions)) + ')' if institutions else ''
    actor = rf"(?:we|(?:the )?{re.escape(issuer)}|(?:the|this) (?:open )?call|the (?:publisher|organizers|organisers){short_actor})"
    creative = (r"(?:[a-z][a-z-]* ){0,5}(?:art|artworks?|installations?|prints?|drawings?|paintings?|"
                r"photographs?|photography|images?|illustrations?|films?|videos?|animations?|recordings?|"
                r"sculptures?|ceramics?|posters?|pieces?|compositions?|portfolios?|designs?|models?|"
                r"prototypes?|projects?|artifacts?|artefacts?|objects?|maps?|zines?|books?|textiles?|"
                r"essays?|stories|poems?|poetry|performances?|studies|study|experiments?|works?)")
    voice = re.compile(rf"(?:{actor} (?:(?:is|are) (?:pleased|delighted) to )?(?:invite[s]?|welcome[s]?|seek[s]?|solicit[s]?|request[s]?|"
                       rf"(?:is|are) (?:now )?(?:accepting|calling for|inviting|seeking)) "
                       rf"(?:(?:{population}.{{0,50}}? to (?:submit|send|apply|propose|contribute|enter|share)\b|"
                       rf"(?:(?:an?|original|new|short|research|creative|artistic|visual|moving-image|digital|multimedia|installation|film|video|audio|performance|interdisciplinary|independent) )*{requests}\b))"
                       rf"|{actor} (?:invites?|welcomes?|seeks?|requests?|solicits?) {creative}\b"
                       rf"|{population} (?:are (?:invited|encouraged|welcome) to|may|can) (?:submit|send|apply|propose|contribute|enter|share)\b"
                       rf"|(?:original |new |research |creative )?{requests} (?:are|is) (?:invited|welcome|sought|being accepted)\b"
                       rf"|(?:please )?submit (?:your |an? |original |new )?{requests}\b)", re.I)
    guards = re.compile(r"\b(?:not|never|if|unless|allegedly|might|rumou?r|denies?|whether|"
                        r"previously|formerly|closed|indirectly|on behalf of|as quoted)\b|[?<>]", re.I)
    aliases = {title.casefold(), subject.casefold()}
    aliases.update(re.sub(r'\b(?:19|20)\d{2}\b', '', text).strip(' :–—-') for text in tuple(aliases))
    generic_target = re.compile(rf"(?:this|its|our|an?|the) (?:[a-z-]+ ){{0,5}}(?:{EXHIBIT}|(?:open )?call|program(?:me)?|project|review|consideration|publication|selection)\b", re.I)

    def matches_invitation(sentence):
        action = voice.match(sentence)
        if action and re.search(r'\b(?:attend|attendance|registration|register|guests?|spectators?|visitors?)\b', action[0], re.I):
            return False
        if not action or uncertain.search(sentence) or guards.search(sentence) or len(sentence) > 420:
            return False
        # Don't use an otherwise plausible invitation for someone else's call.
        for hit in re.finditer(r'\b(?:for|to the) (?P<target>[^.;]+)', sentence[action.end():], re.I):
            target = hit['target'].strip(" .").casefold()
            if (any(target == alias or target.startswith(alias + ' ') for alias in aliases if alias)
                    or generic_target.match(target) or re.match(r'(?:this|our) (?:year|season)', target)
                    or re.match(r'(?:presentation|display|screening|exhibition|publication|review|consideration|selection)(?:$| (?:at|in|by) )', target)):
                continue
            return False
        return True

    invites = []
    for row in clauses:
        if row in (title_row, publisher_row):
            continue
        sentence = row[2].strip()
        if matches_invitation(sentence):
            invites.append(row)
        elif invite_cue.search(sentence):
            return None
        elif re.search(r"^(?:#{1,6}\s|[>`~])|\bopen call\b", sentence, re.I):
            return None
        elif uncertain.search(sentence) and not re.search(
                r"\b(?:registration|attendance|venue|location|room)\b", sentence, re.I):
            return None
        elif re.fullmatch(name, sentence) and not sentence.endswith(".") and not re.search(r"\d{4}-\d{2}-\d{2}", sentence):
            return None
    if len(invites) != 1 or invites[0][0] < max(title_row[0], publisher_row[0]):
        return None
    return publisher_row, ('open', issuer, title), {title_row, publisher_row, invites[0]}
