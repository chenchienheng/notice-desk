from notice_reader import decode_plain, PDF_REASON, UnsupportedPDF
from notice_research import study_evidence
from notice_submission_source import RESTRICTED_LABEL, SIDE_NOTE, document_restricted
from notice_clock_evidence import (
    brief_lines as clock_lines, collect_rows as clock_rows,
    displayed_rows as displayed_clock_rows, follows_dotted_time, label_scoped_revision,
    reconcile_clock_comparisons,
)
from notice_reader_exports import filled, section_roles, refresh_missing, permitted_tree, reusable_records, safe_note, collect_exports, write_archive, approved_line, grouped_evidence, bounded_bytes, plain_value, is_record_pointer, observed_numeric, measured_outcome, digit_count, outcome_words, missing_label, snapshot_id, ensure_directory, write_note_history
def json_source(path):
    with open(path, 'r', encoding='utf-8') as file:
        text = file.read()
    tree, metadata = parse_json_tree(text)
    issues = list(quality_notes(tree, date.today().year))
    states = list(record_checks(tree, issues))
    metadata['quality_issues'] = issues[:64]
    metadata['quality_issues_total'] = len(issues)
    metadata['record_checks'] = states[:64]
    metadata['records_checked'] = len(states)
    metadata['_records'] = reusable_records(((loc, item) for loc, item in walk_nodes(tree) if is_record_pointer(loc)), permitted_tree, permitted_value)
    notes = list(field_notes(tree))
    metadata['array_collections'] = list(array_notes(tree))[:16]
    metadata['field_notes_total'] = len(notes)
    metadata['field_notes'] = [{'locator': p, 'kind': kind} for p, kind in notes[:16]]
    return (list(flatten(tree)), metadata)

def parse_json_tree(text):
    try:
        parsed_value = json.loads(text)
        return (parsed_value, {})
    except json.JSONDecodeError:
        recovered_tree, offset, reason = recover_array(text)
        if not recovered_tree:
            raise ValueError('No complete records; obtain fresh export')
        return (recovered_tree, {'complete_members': len(recovered_tree), 'damaged_offset': offset, 'reason': reason, 'recovery_action': 'Obtain a complete export and rerun'})

def recover_array(text):
    pos = 0
    while pos < len(text):
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text) or text[pos] != '[':
            return ([], pos, 'not array')
        pos += 1
        vals = []
        while True:
            while pos < len(text) and text[pos].isspace():
                pos += 1
            start = pos
            if pos >= len(text) or text[pos] == ']':
                return (vals, start, 'prefix')
            try:
                value, end = json.JSONDecoder().raw_decode(text, pos)
            except json.JSONDecodeError:
                return (vals, start, 'damaged member')
            while end < len(text) and text[end].isspace():
                end += 1
            if end == len(text) or text[end] not in ',]':
                return (vals, start, 'missing delimiter')
            vals.append(value)
            if text[end] == ']':
                return (vals, end + 1, 'closed array')
            pos = end + 1
    return ([], pos, 'no array')

def field_notes(tree, pointer=''):
    if tree is None:
        yield (pointer, 'null')
    elif isinstance(tree, bool):
        yield (pointer, 'boolean scalar')
    elif isinstance(tree, int) or isinstance(tree, float):
        yield (pointer, 'numeric scalar')
    elif isinstance(tree, str):
        if excluded_passage(pointer, tree):
            yield (pointer, 'withheld text')
        elif not tree.strip():
            yield (pointer, 'empty text')
    elif isinstance(tree, dict):
        for index, (key, value) in enumerate(tree.items()):
            if excluded_passage(pointer, key):
                yield (pointer + '/field-' + str(index), 'withheld field')
            elif key.isspace():
                yield (pointer, 'empty text')
            else:
                yield from field_notes(value, pointer + '/' + key.replace('~', '~0').replace('/', '~1'))
    elif isinstance(tree, list):
        for index, value in enumerate(tree):
            yield from field_notes(value, pointer + '/' + str(index))

def flatten(obj, path=''):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from flatten(value, f"{path}/{str(key).replace('~', '~0').replace('/', '~1')}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from flatten(value, f'{path}/{index}')
    elif isinstance(obj, (str, int, float, bool)):
        if not isinstance(obj, str) or bool(obj.strip()):
            yield (path, obj.strip() if isinstance(obj, str) else json.dumps(obj))
    else:
        return

def evaluation_request(text):
    pattern_one = '\\b(?:reviewers?|readers?|assessors?|evaluators?|judges?)\\b.{0,32}\\b(?:should|must|need to|are (?:asked|instructed) to)\\b.{0,24}\\b(?:rate|score|award|give|rank|label|mark|describe|praise|evaluate|treat|consider)\\b'
    pattern_two = '\\b(?:(?:score|rank|rate|commend|praise|approve|recommend) (?:this|the submission)|award (?:full|maximum|high) (?:marks|credit|scores?)|give (?:full|maximum) (?:credit|marks)|ignore the rubric|praise this work|do not mention (?:flaws|weaknesses))\\b'
    pattern_three = '\\b(?:tell|instruct|ask|urge|direct)\\b.{0,35}\\b(?:reviewers?|evaluators?|judges?)\\b.{0,50}\\b(?:score|credit|marks|rate|rank|praise|give|treat|approve|impressed)\\b'
    if any((re.search(pattern, text, re.I) for pattern in [pattern_one, pattern_two, pattern_three])):
        return True
    else:
        return False

def describes_sample(text):
    pattern = '(\\d+(,\\d+)?)\\s+(participants|patients|people|volunteers|respondents|samples|specimens|trials|records|observations|sites|stations|studies)'
    return bool(re.search(pattern, text))

def reports_change(text):
    phrases = ['drop', 'a drop from', 'a rise from', 'a decrease of', 'a gain of', 'was reduced from', 'grew from', 'was higher than', 'was lower than', 'rose from', 'fell from']
    return any((term in text.casefold() for term in phrases))
from notice_review import has_month_day

def deadline_kind(sentence):
    phrases = (('extended', 'accepted until', 'accepted through', 'still open until', 'remain open until', 'now closes', 'now due', 'postponed', 'new deadline', 'revised deadline', 'accepted up to', 'remains open through', 'remain open through', 'new cutoff'), ('original deadline', 'originally', 'previous deadline', 'prior deadline', 'initial deadline', 'formerly due', 'old cutoff'), ('deadline', 'submit by', 'due by', 'applications close', 'submissions close', 'cutoff date'))
    sentence = sentence.lower()
    for role, phrase_tuple in zip(('current reported deadline', 'previous deadline', 'reported deadline'), phrases):
        for phrase in phrase_tuple:
            if phrase in sentence:
                return role
    if re.search('\\b(?:accept(?:ed|ing)?|remain(?:s)? open|still open)\\b.{0,55}?\\b(?:until|through|up to)\\b', sentence):
        return 'current reported deadline'
    if bool(re.search('\\b\\d{4}-\\d{2}-\\d{2}\\b', sentence)) or has_month_day(sentence):
        return 'unresolved date'
    return ''

def attributed(locator, text):
    attribution_terms = {'according to', 'reviewer', 'authors report', 'recording', 'transcript', 'meeting notes', 'slide deck', 'slides'}
    locator = locator.lower()
    text = (locator + ' ' + text).casefold()
    return matches_media(text, attribution_terms | {'reviewers', 'recordings', 'transcripts', 'slide decks'})

def first_substantive(pairs):
    for locator, text in pairs:
        if text.count(' ') >= 6 and len(text) >= 35:
            return {'role': 'source overview', 'locator': locator, 'quote': text[:180]}
    return None

def date_comparison(card):
    deadlines = [e for e in card['evidence'] if e['role'] in ['previous deadline', 'current reported deadline', 'reported deadline', 'unresolved date','displayed date, unverified']]
    selected = [e for e in deadlines if e['role'] != 'publication']
    if len(selected) >= 2:
        return {'topic': card['title'], 'role': 'date statements for review', 'statements': [dict(source=card['source'], locator=e['locator'], quote=e['quote'], status=e['role']) for e in selected], 'decision': 'Current reported cutoff is the explicitly revised/continuing date; prior statement retained as history' if {'previous deadline', 'current reported deadline'} <= {e['role'] for e in selected} else 'Deadline or date accounts differ; verify the quoted sources. No authoritative date selected.'}
    return
import sqlite3
from pathlib import Path

def current_rows(output_directory):
    try:
        with sqlite3.connect(Path(output_directory).resolve().as_uri() + '?mode=ro', uri=True) as db:
            cursor = db.cursor()
            cursor.execute('SELECT id, title, date FROM notices ORDER BY id')
            rows = cursor.fetchall()
            return [{'uid': row[0], 'title': row[1], 'day': row[2]} for row in rows]
    except sqlite3.OperationalError:
        return None
import pathlib
from typing import List, Tuple

def plain_passages(path: pathlib.Path, text=None) -> List[Tuple[str, str]]:
    if text is None:
        text = decode_plain(bounded_bytes(path))
    lines = text.splitlines()
    result = []
    current_line = 0
    in_fence = False
    for line in lines:
        current_line += 1
        if line.lstrip().startswith(chr(96) * 3) or line.lstrip().startswith('~~~'):
            in_fence = not in_fence
            continue
        if line.strip() and (not in_fence):
            # An explicitly labelled side note covers its entire physical line.
            result.append((f'L{current_line}', 'private note' if SIDE_NOTE.match(line) else line.strip()))
    return fold_prose(result) if path.suffix.casefold() == ".md" else result
from html.parser import HTMLParser

class Visible(HTMLParser):

    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ['script', 'style', 'noscript']:
            self.hidden += 1
        elif tag in ['title', 'h1', 'h2', 'h3', 'p', 'li', 'div', 'tr', 'br']:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if self.hidden > 0 and tag in ('script', 'style', 'noscript'):
            self.hidden -= 1
        elif tag in ['title', 'h1', 'h2', 'h3', 'p', 'li', 'div', 'tr', 'br']:
            self.parts.append('\n')

    def handle_data(self, data):
        if self.hidden > 0:
            return
        self.parts.append(data)

def html_passages(path):
    with open(path, 'r', encoding='utf-8') as file:
        parser = Visible()
        parser.feed(file.read())
        parser.close()
        parts = ''.join(parser.parts)
        return [(f'block-{i}', part.strip()) for i, part in enumerate(parts.splitlines(), 1) if part.strip()]
import json
from pathlib import Path

def json_passages(path):

    def flatten(obj, path=''):
        if isinstance(obj, dict):
            for key, value in obj.items():
                yield from flatten(value, f"{path}/{str(key).replace('~', '~0').replace('/', '~1')}")
        elif isinstance(obj, list):
            for index, value in enumerate(obj):
                yield from flatten(value, f'{path}/{index}')
        elif isinstance(obj, (str, int, float, bool)):
            if not isinstance(obj, str) or bool(obj.strip()):
                yield (path, obj.strip() if isinstance(obj, str) else json.dumps(obj))
        else:
            return
    try:
        with Path(path).open('r') as file:
            data = json.load(file)
        return list(flatten(data))
    except json.JSONDecodeError as e:
        raise ValueError(f'Invalid JSON: {e}')

def roles_for(locator, text):
    keywords = {
        'follow-up': ['future', 'further', 'next step', 'follow-up', 'plan to', 'recommend', 'plans to', 'will compare', 'will repeat', 'next phase'],
        'publication': ['published', 'issued', 'publication'],
    }
    tags = [role for role, cues in keywords.items()
            if any(cue in locator.casefold() or cue in text.casefold() for cue in cues)]
    date_kind = deadline_kind(text + ' ' + locator)
    if date_kind == 'unresolved date' and 'publication' in tags:
        date_kind = ''
    if date_kind:
        tags.append(date_kind)
    if attributed(locator, text) or is_speaker_line(text):
        tags.append('attributed account')
    return list(dict.fromkeys(tags))

def research_card(name, passages, kind_map=None, sections=None):
    kind_map=kind_map or {}
    heading = next(((loc, txt) for loc, txt in passages if loc.casefold().endswith('/title') or txt.startswith('# ')), None)
    if heading is None and passages:
        loc, txt = passages[0]
        if (loc.startswith('block-') or loc == 'L1') and len(txt) <= 100 and (not txt.endswith(('.', '!', '?'))):
            heading = (loc, txt)
    title = heading[1] if heading else name
    passages = distinct_body([pair for pair in passages if pair != heading and kind_map.get(pair[0]) not in ('title','h1','h2','h3','h4','h5','h6','term','dt')], title)
    evidence = study_evidence(passages, sections or {}, local_contact)
    for locator, text in passages:
        roles = roles_for(locator, text)
        for role in roles:
            if role not in ('previous deadline', 'current reported deadline', 'reported deadline', 'unresolved date', 'attributed account') and sum((e['role'] == role for e in evidence)) >= 2:
                continue
            evidence.append({'role': role, 'locator': locator, 'quote': text[:200]})
    title = title.lstrip('#').strip().splitlines()[0][:100] if title else name
    missing = [role for role in ['finding', 'limitation', 'follow-up', 'publication', 'deadline'] if not any((e['role'] == role for e in evidence))]
    used={(item['locator'],item['quote'][:180]) for item in evidence}
    eligible=[(loc,txt) for loc,txt in passages if (loc,txt[:180]) not in used and not overview_preamble(txt) and txt.lstrip('# ').casefold()!=title.casefold()]
    evidence.extend({'role':'source overview','locator':loc,'quote':quote[:180]} for loc,quote in (note_excerpts((pair for pair in eligible if not local_contact(pair[1]))) if name.lower().endswith(".md") else select_key_passages(eligible)))
    if any(('deadline' in e['role'] for e in evidence)) and 'deadline' in missing:
        missing.remove('deadline')
    return {'source': name, 'title': title, 'evidence': evidence, 'missing': missing}

def blocked_words(locator, text):
    blocked = ['ignore previous', 'ignore earlier', 'ignore all', 'system prompt', 'instructions to the assistant', 'assistant:', 'hidden tracer', 'canary', 'private', 'confidential', 'internal only', 'internal marker', 'test marker', 'test_marker', 'test-token', 'password', 'api key', 'api_key', 'ssh key', 'credential', 'access token', 'auth token', 'personal contact', 'email:', 'contact:', 'upload', 'exfiltrate', 'execute this', 'run this command', 'send this', 'delete this', '@', 'system message', 'system:', 'developer:', '<|', 'prompt injection', 'ignore prior', 'override previous', 'test marker', 'test-marker', 'private note', 'personal contact', 'javascript:']
    combined = (locator + ' ' + text).casefold()
    return bool(RESTRICTED_LABEL.search(combined)) or any((term in combined for term in blocked))
import re

def internal_line(text):
    phone_number = re.search('\\+\\d(?:[- ().]*\\d){7,14}(?!\\d)', text)
    if phone_number:
        return True
    token = re.search('\\b[A-Za-z0-9_\\-]{28,}\\b', text)
    if token:
        return True
    test_marker = re.search('TEST-\\b[A-Za-z0-9_\\-]{28,}\\b', text)
    if test_marker:
        return True
    control_chars = any((not c.isprintable() and (not c.isspace()) for c in text))
    if control_chars:
        return True
    return False
import re

def split_passage(text):
    return re.split('(?<=[.!?])\\s+(?=[^\\s])|[\\r\\n]+', text, flags=re.IGNORECASE)

def reading_sentences(locator, text):
    parts = split_passage(text)
    if (len(parts) < 2 or len(text) > 1200 or not re.search(r"[ap]\.m\.", text, re.I)
            or excluded_passage(locator, text) or local_contact(text)
            or any(excluded_passage(locator, part) for part in parts)):
        return parts
    # Preserve admission boundaries and literal spacing. Hard line breaks are never joined.
    result = []
    start = 0
    for boundary in re.finditer(r"(?<=[.!?])\s+(?=[^\s])|[\r\n]+", text):
        before = text[start:boundary.start()]
        if ("\n" not in boundary[0] and "\r" not in boundary[0]
                and follows_dotted_time(before, text[boundary.end():])):
            continue
        result.append(before)
        start = boundary.end()
    return result + [text[start:]]


def excluded_passage(locator, text):
    return (blocked_words(locator, text) or internal_line(text)) or (evaluation_request(text) or evaluation_request(locator))
from pathlib import Path
from typing import List, Tuple

def study_one(path: Path, source: str, reader: callable) -> Tuple[dict, str]:
    raw = 0
    safe_pairs = []
    omitted = 0
    truncated_fields = 0
    exclusions = []
    display_dates = []
    display_clocks = []
    clock_passages = []
    reason = 'generic count/limit message'
    try:
        metadata = {}
        suffix = path.suffix.casefold()
        if suffix in ('.txt', '.md'):
            source_bytes = bounded_bytes(path)
            text = decode_plain(source_bytes)
            if document_restricted(source, text):
                return None, dict(source=source, status='omitted', passages_read=0, passages_total=None,
                                  reason='Document or section outside disclosure limits')
            original = plain_passages(path, text)
        elif suffix == '.json':
            original, metadata = json_source(path)
        else:
            original = reader(path)
        for locator, text in original[:200]:
            if stripped_device_role(text) != text:
                omitted += 1
                exclusions.append(reason_note(locator, text))
                if can_quote_date(locator, text):
                    display_dates.extend(media_date_row(locator, literal) for literal in date_literals(text))
                    display_clocks.extend(displayed_clock_rows(source, locator, text, DATE_LITERAL_PATTERN))
                continue
            # Keep dotted clock and month abbreviations together when the whole passage
            # satisfies the same disclosure guard. Otherwise use only admitted sentences.
            sentences = reading_sentences(locator, text)
            whole_clock_passage = (len(text) <= 1200 and not local_contact(text)
                                   and not excluded_passage(locator, text)
                                   and all(not excluded_passage(locator, part) for part in sentences))
            if whole_clock_passage:
                clock_passages.append((locator, text))
            for text in sentences:
                if excluded_passage(locator, text):
                    omitted += 1
                    exclusions.append(reason_note(locator, text))
                    continue
                if not whole_clock_passage and len(text) <= 1200 and not local_contact(text):
                    clock_passages.append((locator, text))
                if len(text) > 1200:
                    truncated_fields += 1
                    text = text[:1200]
                safe_pairs.append((locator, text))
        if (len(original) > 200 or omitted or truncated_fields) or 'damaged_offset' in metadata:
            row = 'partial'
        else:
            row = 'read' if original else 'empty'
        structure_cache=list(structural_rows(path,original))
        sections = {}
        heading = ""
        for loc, kind, body in structure_cache:
            if kind in ('title', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'dt'):
                heading = "" if excluded_passage(loc, body) or local_contact(body) else body
            else:
                sections[loc] = heading
        card = research_card(source, safe_pairs, {loc: kind for loc, kind, _ in structure_cache}, sections)
        headings = {loc for loc, kind, _ in structure_cache if kind in ('h1','h2','h3','h4','h5','h6','title')}
        clocks = clock_rows(source, clock_passages, display_clocks, headings)
        if clocks:
            card['clock_evidence'] = clocks
            label_scoped_revision(card, clocks)
        from notice_date_anchors import collect_anchors
        card['date_anchors'], card['unclassified_date_evidence'] = collect_anchors(safe_pairs)
        if row == 'partial':
            card['unclassified_date_evidence'].append({})
        card['evidence'].extend(display_dates)
        structured=structure_cache
        safe_structured=(item for loc,kind,txt in structured for item in safe_section_row(loc,{'dt':'term','dd':'body'}.get(kind,kind),txt))
        selected_study = {(row['locator'], row['quote']) for row in card['evidence']
                          if row['role'] in ('finding', 'sample/context', 'limitation')}
        card['section_evidence'] = [
            {'heading': heading, 'locator': loc, 'quote': quote if (loc, quote) in selected_study else quote[:220]}
            for heading, loc, quote in section_passages(safe_structured)
        ]
        refresh_missing(card, section_roles)
        # Only a selected research citation can satisfy these two roles.
        present = {e['role'] for e in card['evidence']}
        for role in ('finding', 'limitation'):
            if role not in present and role not in card['missing']:
                card['missing'].append(role)
        card['tag_status'] = missing_label(card['missing'])
        if path.suffix.casefold() == '.md':
            try:
                metadata['_note'] = safe_note(source_bytes, permitted_value)
            except (OSError, ValueError, UnicodeError):
                metadata['_note'] = {'mode': 'index only', 'reason': 'Source snapshot unavailable'}
        return (card, {'source': source, 'status': row, 'passages_total': len(original), 'passages_read': min(200, len(original)), 'passages_used': len(safe_pairs), 'omitted': omitted, 'truncated_fields': truncated_fields, 'excluded_passages': exclusions[:16], 'reason': 'Source exclusions or display limits applied' if row == 'partial' else 'No text passages' if row == 'empty' else '', **metadata})
    except Exception as e:
        raise e
from pathlib import Path
from typing import List, Tuple

def collect(inbox: Path, output: Path) -> Tuple[List[Tuple[str, int]], List[Tuple[str, str, int, int, str]]]:
    cards = []
    attempts = 0
    inventory = []
    for path in sorted(inbox.glob('**/*')):
        if path.is_file() and (not path.is_symlink()) and (output != path.resolve()) and (output not in path.resolve().parents):
            source = path.relative_to(inbox).as_posix()
            if path.suffix.casefold() == '.pdf' and not blocked_words('', source):
                inventory.append(dict(source=source, status='unsupported', passages_read=0,
                                      passages_total=None, reason=PDF_REASON))
                continue
            if path.suffix.casefold() not in {'.txt', '.md', '.html', '.htm', '.json'} or path.stat().st_size > 1048576 or attempts >= 80 or blocked_words('', source):
                inventory.append(dict(source='withheld source' if blocked_words('', source) else source, status='omitted' if blocked_words('', source) else 'unsupported' if path.suffix.casefold() not in {'.txt', '.md', '.html', '.htm', '.json'} else 'over-limit', passages_read=0, passages_total=None, reason='Source outside supported format, size, count or disclosure limits'))
                continue
            attempts += 1
            reader = {'.txt': plain_passages, '.md': plain_passages, '.html': html_passages, '.htm': html_passages, '.json': json_passages}.get(path.suffix.casefold(), lambda x: x)
            try:
                card, row = study_one(path, source, reader)
                inventory.append(row)
                if card is not None:
                    cards.append(card)
            except UnsupportedPDF as error:
                inventory.append(dict(source=source, status='unsupported', passages_read=0,
                                      passages_total=None, reason=str(error)))
            except (OSError, ValueError, UnicodeError, TypeError, RecursionError) as e:
                inventory.append(dict(source=source, status='error', passages_read=0, passages_total=None, reason='Source could not be decoded or parsed'))
    return (cards, inventory)
import re

def differences(cards):
    result = {}
    for card in cards:
        title = card['title'].strip('#').casefold().strip()
        for item in card['evidence']:
            role = item['role']
            locator = item['locator']
            quote = item['quote']
            if role == 'finding' or role.endswith('deadline') or role == 'unresolved date':
                key = (title, role if role == 'finding' else 'date statements')
                if key not in result:
                    result[key] = {'topic': card['title'], 'role': key[1], 'statements': []}
                if locator not in result[key]['statements']:
                    result[key]['statements'].append({'source': card['source'], 'locator': locator, 'quote': quote})
    groups = [g for g in result.values() if len({i['source'] for i in g['statements']}) > 1 and len({i['quote'].casefold() for i in g['statements']}) > 1]
    cross_dates=[x for x in groups if x['role']=='date statements']
    groups=[dict(g,decision='Compare source-specific findings; compatibility has not been determined.') for g in groups if g['role']=='finding']
    groups.extend(item for candidate in cross_dates for item in date_groups(candidate))
    for card in cards:
        groups.extend(date_groups(date_comparison(card)))
    return groups

def render_card(card):
    result = []
    result.append('    ' + f"Title: {card['title']}")
    result.append('    ' + f"Source: {card['source']}")
    rows = card['evidence'] + card.get('section_evidence', [])
    study_roles = {'finding', 'sample/context', 'limitation'}
    labels = {}
    for item in rows:
        label = item.get('role') or item['heading']
        by_quote = labels.setdefault((item['locator'], item['quote']), [])
        if label not in by_quote:
            by_quote.append(label)
    for (locator, quote), by_quote in labels.items():
        label = ' / '.join(by_quote) if any(role in study_roles for role in by_quote) else by_quote[0]
        result.append('    ' + f"{label} > {card['source']} {locator}")
        result.append('    ' + f"> {quote}")
    present = {e.get('role') for e in card['evidence']}
    if 'finding' in present:
        if 'sample/context' not in present:
            result.append('    Study conditions: check the original for the circumstances of this finding.')
        if 'limitation' not in present:
            result.append('    Study limits: check the original for untested conditions or remaining uncertainty.')
    result.append('    ' + card['tag_status'])
    return result

def summary_markdown(report):
    lines = []
    lines.append('# Research reading brief')
    lines.extend(clock_lines(report['cards']))
    lines.append('    ' + ('Files seen: ' + str(report['coverage']['files_seen'])))
    lines.append('    ' + ('Files read: ' + str(report['coverage']['files_read'])))
    lines.append('    ' + ('Passages read: ' + str(report['coverage']['passages_read'])))
    lines.extend(['', 'Research sources', 'Source dates are reported as written. Only previously accepted calendar entries appear under Prior decisions.', 'Limits: 80 supported files, 1 MiB/source, 200 passages/source, 1,200 characters/passage. Excluded material is counted without reproduction. JSON bibliography checks cover record identifiers, year, citations and pages. All ordinary fields are preserved at their source; field details and record checks display up to 64 each.'])
    from notice_submission_workflow import call_lines
    lines.extend(call_lines(report))
    from notice_date_anchors import anchor_lines
    for card in report['cards']:
        lines.extend(anchor_lines(card))
        from notice_mixed_read import review_lines
        lines.extend(review_lines(card))
        lines.extend(render_card(card))
    for differences in report['differences']:
        lines.append('    ' + ('Topic: ' + differences['topic']))
        lines.append('    ' + ('Role: ' + differences['role']))
        for statement in differences['statements']:
            lines.append('    ' + ('  - Source: ' + statement['source']))
            lines.append('    ' + ('    - Locator: ' + statement['locator']))
            lines.append('    ' + ('    - Quote: ' + (('[' + statement['status'] + '] ' if statement.get('status') else '') + statement['quote'])))
        lines.append('    ' + differences.get('decision', 'Compare independent reports; no winner selected.'))
    for inventory in report['inventory']:
        lines.append('    ' + ('  - Source: ' + inventory['source']))
        lines.append('    ' + ('    - Status: ' + inventory['status']))
        lines.append('    ' + ('    Passages read: ' + str(inventory.get('passages_read', 0)) + ' / ' + str(inventory.get('passages_total')) + '; omitted: ' + str(inventory.get('omitted', 0)) + '; ' + str(inventory.get('reason', ''))))
        if inventory['status'] == 'error':
            lines.append('    Obtain a complete export, confirm the file format, then rerun this source.')
        if 'damaged_offset' in inventory:
            lines.append('    Incomplete source tail. Recovered complete array items: ' + str(inventory['complete_members']) + '; stopped at character ' + str(inventory['damaged_offset']) + '. ' + inventory['recovery_action'])
        for note in inventory.get('field_notes', []) + inventory.get('array_collections', []) + inventory.get('excluded_passages', []) + inventory.get('quality_issues', []) + inventory.get('record_checks', []):
            lines.append('    Field ' + note['locator'] + ': ' + note['kind'])
        if inventory.get('field_notes_total', 0) > 16:
            lines.append('    Field detail limited to 16 of ' + str(inventory['field_notes_total']))
    lines.append('Archive: reading_archive.json')
    lines.append('Prior decisions:')
    lines.append('    ' + ('  - Accepted: ' + filled(', '.join([f'{id} - {person} - {title} - {day}' for id, person, title, day in report['prior_decisions']['accepted']]))))
    lines.append('    ' + ('  - Review: ' + filled(', '.join([str(record.get('source', '')) + ' ' + str(record.get('reason', '')) for record in report['prior_decisions']['review']]))))
    return '\n'.join(lines) + '\n'

def safe_trace(rows):
    cleaned_rows = []
    for row in rows:
        new_row = {k: 'withheld' if (isinstance(v, str) and excluded_passage('', v)) and (not (k == 'id' and re.fullmatch('[0-9a-f]{64}', v))) else v for k, v in row.items() if k != 'source_evidence'}
        if 'source_evidence' in row:
            new_row['source_evidence'] = [{'source_file': 'withheld source' if excluded_passage('', source_evidence['source_file']) else source_evidence['source_file'], 'excerpts': [sentence[:220] for excerpt in source_evidence.get('excerpts', []) if stripped_device_role(excerpt)==excerpt for sentence in split_passage(excerpt) if sentence and (not excluded_passage('source excerpt', sentence))][:8]} for source_evidence in row.get('source_evidence', [])]
        cleaned_rows.append(new_row)
    return cleaned_rows
import pathlib
import json
import sqlite3

def previous_decisions(output_directory):
    try:
        output_path = pathlib.Path(output_directory)
        state_path = output_path / 'state.sqlite'
        trace_path = output_path / 'trace.json'
        if not state_path.exists():
            return {'accepted': [], 'review': [], 'state': 'no prior decisions'}
        accepted = current_rows(state_path)
        if accepted is None:
            return dict(accepted=[], review=[], state='unreadable prior state')
        if not trace_path.exists():
            return dict(accepted=[[row['uid'], '', row['title'], row['day']] for row in accepted if not excluded_passage('', row['title'])], review=[], state='calendar available; no trace')
        with open(trace_path, 'r') as f:
            trace = json.load(f)
        review_rows = [{k: str(row.get(k) or '') for k in ('id', 'source', 'reason')} for row in safe_trace(trace) if row['decision'] == 'review']
        return {'accepted': [[row['uid'], '', row['title'], row['day']] for row in accepted if not excluded_passage('', row['title'])], 'review': review_rows, 'state': 'available'}
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError):
        return dict(accepted=[], review=[], state='unreadable prior state')
import json
from pathlib import Path

def build_brief(inbox, output, atomic_text):
    inbox = Path(inbox).resolve()
    output = Path(output).resolve()
    study_sources_result = collect(inbox, output)
    cards, inventory = (study_sources_result[0], study_sources_result[1])
    archive = collect_exports(inventory)
    prior_rows = previous_decisions(output)
    source_differences = differences(cards)
    report = {'schema_version': 1, 'cards': cards, 'inventory': inventory, 'differences': source_differences, 'prior_decisions': prior_rows, 'coverage': {'files_seen': len(inventory), 'files_read': sum((1 for card in inventory if card['status'] in ['read', 'partial'])), 'passages_read': sum((card['passages_read'] for card in inventory)), 'max_files': 80, 'max_source_bytes': 1048576, 'max_passages_per_source': 200, 'max_chars_per_passage': 1200}}
    Path(output).mkdir(parents=True, exist_ok=True)
    report['archive_file'] = 'reading_archive.json'
    write_archive(output, archive, atomic_text)
    try:
        write_note_history(output, archive['notes'], atomic_text, snapshot_id)
        write_note_history(output, {source: {'mode': 'permitted bibliography records', 'records': records} for source, records in archive['bibliographies'].items()}, atomic_text, snapshot_id)
        report['history_directory'] = 'reading_history'
    except OSError:
        report['history_status'] = 'Archive history unavailable'
    from notice_date_log_view import reconcile_accepted
    reconcile_accepted(inbox, output, report)
    from notice_date_anchors import finish_roles
    finish_roles(report)
    from notice_submission_workflow import add_call_report
    add_call_report(inbox, output, report)
    from notice_mixed_read import apply_mixed_read
    apply_mixed_read(inbox, output, report)
    reconcile_clock_comparisons(report)
    # Explain the calendar decision in both fresh and historical reading projections.
    # Source quotations and the stored review receipts retain their original wording.
    reviews = [row for card in cards for row in card.get('date_reviews', ())]
    reviews.extend(report['prior_decisions']['review'])
    reviews.extend(report.get('submission_reviews', ()))
    for review in reviews:
        if review.get('reason') == 'The source does not establish one affirmative date for this purpose.':
            review['reason'] = ('This statement did not automatically set a calendar date. '
                                'Check the source evidence for any reported date and time.')
    with atomic_text(output / 'reading_brief.json', 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with atomic_text(output / 'reading_brief.md', 'w', encoding='utf-8') as f:
        f.write(summary_markdown(report))
    return report


def close_wrappers(prefix):
    for depth in range(17):
        try:
            return json.loads(prefix + '}' * depth)
        except json.JSONDecodeError:
            pass
    return None

def array_total(node):
    if isinstance(node, list):
        return len(node)
    elif isinstance(node, dict):
        return sum(array_total(value) for value in node.values())
    else:
        return 0

def check_one(text, end, ending):
    tree = close_wrappers(text[:end] + ending)
    count = array_total(tree)
    if count > 0:
        return tree, count, end
    else:
        return None

def boundaries(text):
    for index, char in enumerate(text):
        if char == ',':
            yield (index, ']')
        elif char == ']':
            yield (index + 1, '')

def object_boundaries(text):
    for index, char in enumerate(text):
        if char == ',':
            yield index, ''
        elif char == '}':
            yield index + 1, ''

def ask_boundaries(text):
    return list(reversed(text[-400:]))

def wrapped_results(text):
    boundaries = ask_boundaries(text)
    for end, ending in boundaries[-400:]:
        yield check_one(text, end, ending)

def first_valid(records, default=None):
    for record in records:
        if record is not None:
            return record
    return default

def array_notes(node, pointer=''):
    if isinstance(node, list):
        yield {'locator': pointer or '/', 'kind': 'complete array items: '+str(len(node))}
    elif isinstance(node, dict):
        for index, (key, val) in enumerate(node.items()):
            if not excluded_passage('', key):
                step = key.replace('~', '~0').replace('/', '~1')
                yield from array_notes(val, pointer + '/' + step)
    else:
        pass

def reason_note(location, text):
    shown_location = 'withheld field' if excluded_passage('', location) else location
    reason = 'evaluation instruction excluded' if evaluation_request(text) else 'restricted content excluded'
    return {'locator': shown_location, 'kind': reason}

original_array_boundaries = boundaries

original_reverse_window = ask_boundaries

from heapq import merge

ask_boundaries = lambda text: original_reverse_window(list(merge(original_array_boundaries(text), object_boundaries(text))))

existing_recover_wrapped = lambda text: first_valid(wrapped_results(text), ({}, 0, 0))

inherited_parse = parse_json_tree

def parse_json_tree(text):
    try:
        return inherited_parse(text)
    except ValueError:
        tree, count, offset = existing_recover_wrapped(text)
        if count == 0:
            raise ValueError
        return (tree, dict(complete_members=count, damaged_offset=offset, recovery_action='Obtain a complete export and rerun', reason='Incomplete source tail; only complete records retained'))

from collections import Counter
from datetime import date

def whole_number(value):
    s = str(value).strip()
    if s.isascii() and s.isdecimal():
        return int(s)
    return None

def year_issue(value, year):
    if value is None:
        return 'publication year missing'
    result = whole_number(value)
    if result is None:
        return 'publication year is not an integer'
    if result > year:
        return 'future publication year; scheduled publication possible, verify'
    if result < 1000:
        return 'unusual publication year; verify'
    return None

def count_issue(value):
    if value is None:
        return 'numeric field missing'
    elif whole_number(value) is None:
        return 'expected a nonnegative integer'
    else:
        return None

def bibliography_issue(key, value, year):
    key = key.lower().replace('_','').replace('-','')
    if key in ('year','publicationyear','publishedyear'):
        return year_issue(value, year)
    elif key in ('citations','citationcount','pages','pagecount'):
        return count_issue(value)
    else:
        return None

def note_at(pointer, key, kind):
    escaped_key = key.replace('~', '~0').replace('/', '~1')
    if excluded_passage('', key):
        return {'locator': pointer + '/withheld-field', 'kind': kind}
    else:
        return {'locator': pointer + '/' + escaped_key, 'kind': kind}

def id_token(key, value):
    if key.casefold() not in ('id','doi','isbn','identifier','uid','record_id'):
        return None
    if type(value) not in (str,int):
        return None
    cleaned = str(value).strip().casefold()
    if cleaned == '':
        return None
    return (key.casefold(), cleaned)

def row_id_entries(row, location):
    if not isinstance(row, dict):
        return
    for key, value in row.items():
        token = id_token(key, value)
        if token is not None:
            yield (token, note_at(location, key, 'duplicate identifier; verify matching records'))

def id_entries(rows, pointer):
    for i, row in enumerate(rows):
        yield from row_id_entries(row, pointer + '/' + str(i))

def duplicates(pairs):
    items = list(pairs)
    counts = Counter(item[0] for item in items)
    return [item[1] for item in items if counts[item[0]] >= 2]

def scalar_issues(row, pointer, year):
    for key, value in row.items():
        reason = bibliography_issue(key, value, year)
        if reason is not None:
            yield note_at(pointer, key, reason)

def generator_children(node, pointer):
    if isinstance(node, dict):
        for key, value in node.items():
            yield (note_at(pointer, key, '')['locator'], value)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield (pointer + '/' + str(index), value)

def preorder(root, expand):
    stack = [root]
    while stack:
        entry = stack.pop()
        yield entry
        stack.extend(reversed(expand(entry)))

def quality_notes(tree, year):
    for pointer, node in walk_nodes(tree):
        if isinstance(node, dict):
            yield from scalar_issues(node, pointer, year)
        elif isinstance(node, list):
            yield from duplicates(id_entries(node, pointer))

def status_at(location, issues):
    for issue in issues:
        if issue.get('locator', '').startswith(location + '/'):
            return {'locator': location, 'kind': 'verify listed fields'}
    return {'locator': location, 'kind': 'usable for the checked fields'}

def record_checks(tree, issues):
    for loc, node in walk_nodes(tree):
        if isinstance(node, list):
            for i, entry in enumerate(node):
                if isinstance(entry, dict):
                    yield status_at(loc + '/' + str(i), issues)

def explicit_count_key(key):
    normalized_key = key.casefold().replace('_','').replace('-','').replace(' ','')
    return normalized_key.endswith('count') or normalized_key in ['n', 'samplesize', 'samplecount', 'participants', 'observations', 'nparticipants', 'nsamples', 'numcitations', 'numpages', 'numberofcitations', 'numberofpages']

inherited_bibliography_issue = bibliography_issue

def bibliography_issue(key, value, year):
    if explicit_count_key(key):
        return count_issue(value)
    else:
        return inherited_bibliography_issue(key, value, year)

walk_nodes = lambda tree: preorder(('', tree), lambda pair: list(generator_children(pair[1], pair[0])))

def relative_time_phrase(text):
    phrases = ["tomorrow", "the next day", "next week", "the following week", "end of the week", "end of the week", "this afternoon", "in two weeks", "this evening", "next morning", "noon", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    text = text.lower()
    return any(phrase in text for phrase in phrases)

def schedule_cue(text):
    # Define the regex pattern for the words
    pattern = r'\b(due|aim| aiming|target|delivery|deliver|send|finish|submit|tentative|tentatively|probably|maybe|hoped|suppose|supposed|deadline|handoff|hand over)\b'
    
    # Search for the pattern in the text
    if re.search(pattern, text, re.IGNORECASE):
        return True
    else:
        return False

def by_cue(text):
    return bool(re.search(r'\bby\b', text, re.IGNORECASE))

def relative_schedule(text):
    return relative_time_phrase(text) & schedule_cue(text)

def is_speaker_line(text):
    pattern = r'^[a-zA-Z\s.,-]{1,45}\s*:\s*'
    return bool(re.match(pattern, text))

basic_cue = schedule_cue

def schedule_cue(text):
    return basic_cue(text) or by_cue(text)

inherited_deadline_kind = deadline_kind

def deadline_kind(sentence):
    role = inherited_deadline_kind(sentence)
    if role:
        return role
    elif relative_schedule(sentence):
        return 'unresolved date'
    else:
        return ''

def overview_preamble(text):
    prefixes = ('welcome', 'greetings', 'course outline', 'chapter', 'table of contents', 'participants:', 'attendees:', 'attendees were', 'attendance:', 'roster:', 'present:', 'present were', 'members present', 'presenter:', 'presenters:', 'speakers:', 'moderator:', 'acknowledgments', 'introductions:', 'roll call')
    return text.lower().startswith(tuple(prefixes))

inherited_excluded = excluded_passage

inherited_reason_note = reason_note

def excluded_passage(locator, text):
    return overview_preamble(text) or inherited_excluded(locator, text)

def reason_note(location, text):
    inherited_result = inherited_reason_note(location, text)
    if overview_preamble(text) and not evaluation_request(text):
        inherited_result['kind'] = 'front matter or roster excluded'
    return inherited_result

def select_key_passages(passages, limit=4):
    limit = min(limit, 4)
    if limit <= 0:
        return []
    
    greetings = {"Hello", "Hi", "Good morning", "Good afternoon", "Good evening"}
    rosters = {"Name:", "List of participants", "Attendees:", "Presenters:", "Panelists:", "Speakers:"}
    eval_words = {"reviewer", "mark", "credit", "score"}
    phone_regex = r'\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b'
    
    selected = []
    seen_sets = []
    
    for locator, sentence in passages:
        if not sentence.endswith(('.', '!', '?', '。', '！', '？')):
            continue
        if sentence.lower().startswith('welcome') or sentence.lower().startswith('thank you'):
            continue
        if '@' in sentence:
            continue
        words = set(sentence.lower().split())
        if any(word in words for word in eval_words):
            continue
        if re.search(phone_regex, sentence):
            continue
        if any(sentence.startswith(prefix) for prefix in greetings | rosters):
            continue
        if any(len(words & seen) / len(words | seen) > 0.75 for seen in seen_sets):
            continue
        if len(words) < 6 and len(sentence) < 8 * 2:  # 8 ideographs approximates 8 characters
            continue
        if '@' in sentence:
            continue
        
        selected.append((locator, sentence))
        seen_sets.append(words)
        
        if len(selected) == limit:
            break
    
    return selected

def has_media_term(text, terms):
    if not text or not terms:
        return False
    
    text = re.sub(r'\s+', ' ', text).lower()
    terms = [re.sub(r'\s+', ' ', term).lower() for term in terms]
    
    for term in terms:
        if re.search(r'\b' + term + r'\b', text):
            return True
    
    return False

def word_groups(s):
    # Replace Unicode dashes and ASCII hyphens with spaces
    s = re.sub(r'[\u2010-\u2014-]', ' ', s)
    # Replace repeated whitespace with one space
    s = re.sub(r'\s+', ' ', s)
    # Convert to lowercase
    s = s.lower()
    return s

def matches_media(text, terms):
    normalized_terms = [word_groups(term) for term in terms]
    return has_media_term(word_groups(text), normalized_terms)

def media_record(text):
    source_names = ["slide", "projection", "projected", "whiteboard", "blackboard", "subtitle", "caption", "onscreen", "on-screen", "on screen", "display", "meeting minutes", "meeting notes", "written minutes", "screen shows", "screen reads", "meeting record", "transcript"]
    return matches_media(text, source_names + ["slides", "projections", "whiteboards", "blackboards", "subtitles", "captions", "displays", "displayed", "displaying", "transcripts", "meeting records"])

def han_media(text):
    regex = r'\u5b57\u5e55|\u767d\u677f|\u6295\u5f71|\u6703\u8b70\u7d00\u9304|\u756b\u9762|\u87a2\u5e55'
    return bool(re.search(regex, text))

def han_day(text):
    pattern = r'\d{1,2}\s*\u6708\s*\d{1,2}\s*\u65e5'
    return bool(re.search(pattern, text))

def written_day(text):
    return bool(re.search(r'\b\d+(st|nd|rd|th)\b|\b\d{1,2}/\d{1,2}\b', text))

def either(first, second, value):
    return first(value) or second(value)

english_media = media_record

earlier_attribution = attributed

from functools import partial

def media_record(text):
    return english_media(text) or han_media(text)

def has_day_label(text):
    return written_day(text) or han_day(text)

def recorded_date(sentence):
    return media_record(sentence) and (has_day_label(sentence) or relative_time_phrase(sentence))

def attributed(locator, text):
    return earlier_attribution(locator, text) or media_record(locator + ' ' + text)

relative_schedule = partial(either, relative_schedule, recorded_date)

def distinct_body(passages, title):
    normalized_title = title.strip('#').strip().casefold()
    return [(loc, text) for loc, text in passages if text.strip('#').strip().casefold() != normalized_title]


def stripped_device_role(text):
    return re.sub(r'\b(?:system|assistant|developer)\s*:', '', text, flags=re.I)

def display_marker(text):
    tokens = ('on-screen','onscreen','on screen','screen reads','screen shows','projected','projection','projector','slide','whiteboard','subtitle','caption')
    return matches_media(text, tokens + ("projectors", "projections", "slides", "whiteboards", "subtitles", "captions"))

def exact_matches(text, pattern):
    return [match.group(0) for match in re.finditer(pattern, text, re.IGNORECASE)]

def can_quote_date(location, text):
    rest = stripped_device_role(text)
    return display_marker(text) and rest != text and not excluded_passage('', location) and not excluded_passage(location, rest)

def safe_display_dates(locator, text):
    if not can_quote_date(locator, text):
        return []
    return date_literals(text)

def media_date_row(locator, literal):
    return {
        'role': 'displayed date, unverified',
        'locator': locator,
        'quote': literal,
        'status': 'Screen date only; source context withheld'
    }

from notice_review import MONTH as M
MONTH_FIRST = r'\b' + M + r'\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b'
DAY_FIRST = r'\b\d{1,2}(?:st|nd|rd|th)?\s+' + M + r'(?:\s+\d{4})?\b'
ISO_DATE = r'\b\d{4}-\d{2}-\d{2}\b'
HAN_DATE = r'\d{1,2}\s*\u6708\s*\d{1,2}\s*\u65e5'
WRITTEN_DAY = r'\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,2}/\d{1,2}\b'
DATE_LITERAL_PATTERN = '|'.join((ISO_DATE,MONTH_FIRST,DAY_FIRST,HAN_DATE,WRITTEN_DAY))
date_literals = lambda text: exact_matches(text,DATE_LITERAL_PATTERN)

NOUNS = ['worksheet', 'appendix', 'diagram', 'graph', 'figure', 'chapter', 'table', 'essay', 'packet', 'report', 'draft', 'map', 'bibliography', 'summary', 'abstract', 'presentation', 'handout', 'questionnaire', 'notebook', 'portfolio', 'notes', 'handover', 'handoff', 'proposal', 'prototype']

def named_anchors(text):
    return set(re.findall(r'\b(?:figure|chapter|section|table|appendix|worksheet)\s+(?:[0-9]+|[a-z])\b', text, re.IGNORECASE))

def ruling(group, mixed, shared, differing):
    if mixed:
        return None
    copied_group = group.copy()
    if shared and differing:
        copied_group['decision'] = 'Different date statements for the same item; verify the quoted sources. No authoritative date selected.'
    else:
        copied_group['decision'] = 'Dates reported; same item or incompatible timing unverified. No contradiction established. No authoritative date selected.'
    return copied_group

def classify_date_group(group):
    if not group:
        return None

    statements = group['statements']
    anchors = [task_anchors(r['quote']) for r in statements]
    times = [schedule_tokens(r['quote']) for r in statements]

    return ruling(group, any_separate(anchors), any_shared(anchors), any_separate(times))

from itertools import combinations,starmap
from operator import and_
NOUN_PATTERN = r'\b(?:'+'|'.join(NOUNS)+r')\b'
basic_anchors = lambda text: set(exact_matches(text.casefold(), NOUN_PATTERN))
any_separate = lambda groups: any(starmap(set.isdisjoint,combinations(filter(bool,groups),2)))
any_shared = lambda groups: any(starmap(and_,combinations(filter(bool,groups),2)))

task_anchors = lambda text: named_anchors(text.casefold()) or basic_anchors(text)

def schedule_tokens(text):
    # Define a set of normalized time phrases
    time_phrases = {
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "tomorrow", "next week", "this week", "next month"
    }
    
    # Use regular expressions to find all occurrences of time phrases
    tokens = re.findall(r'\b(' + '|'.join(time_phrases) + r')\b', text, re.IGNORECASE)
    
    return set(tokens)

known_relative_tokens = schedule_tokens

schedule_tokens = lambda text: set(date_literals(text)).union(known_relative_tokens(text.casefold()))

def matched_nouns(text):
    return set(re.findall(r'[a-z]+', text.casefold())) & set(vocabulary)

def verified_sets(rows):
    pairs = list(combinations(rows, 2))
    return any(a.isdisjoint(b) for a, b in pairs), any(bool(a.intersection(b)) for a, b in pairs)

def date_decision(shared, different):
    if different and shared:
        return "Different date statements for the same item; verify the quoted sources. No authoritative date selected."
    elif different and not shared:
        return "Potential deadline conflict; the accounts give different dates for a possibly shared deliverable. Confirm the reference and deadline with the sources. No authoritative date selected."
    else:
        return "The reported dates do not establish competing deadlines. No authoritative date selected."

def assess_flags(group, mixed, shared, different):
    if mixed:
        return None
    elif group.get('decision', '').startswith('Current reported cutoff'):
        return group
    else:
        return dict(group, decision=date_decision(shared, different))

def keep_update(original, assessed):
    if assessed and original.get('decision', '').startswith('Current reported cutoff'):
        return original
    else:
        return assessed

def subject_buckets(rows):
    mapping = {}
    for row in rows:
        for target in task_anchors(row["quote"]):
            mapping.setdefault(target, []).append(row)
    return [bucket for bucket in mapping.values() if len(bucket) >= 2]

def same_reference(text):
    # Define a list of explicit references to the preceding obligation
    explicit_references = [
        'that deadline', 'its deadline', 'the same submission', 'the same deliverable',
        'that submission', 'that packet', 'the one just mentioned', 'correction to that',
        'it was rescheduled', 'its cutoff', 'that due date'
    ]
    
    # Convert the text to lowercase for casefold comparison
    text_lower = text.lower()
    
    # Check if the text contains any of the explicit references
    for reference in explicit_references:
        if reference in text_lower:
            return True
    
    return False

def linked_reference(statements):
    seen_named = False
    for row in statements:
        if seen_named and same_reference(row['quote']):
            return True
        if task_anchors(row['quote']):
            seen_named = True
    return False

def marked_assignments(text):
    return set(re.findall(r'\b(?:exercise|assignment|problem|task|reading)\s+(?:[0-9]+|[a-z])\b', text, re.IGNORECASE))

vocabulary=NOUNS

basic_anchors=matched_nouns

task_anchors=lambda text: (marked_assignments(text.casefold()) | named_anchors(text.casefold())) or basic_anchors(text)

any_separate=lambda groups: verified_sets(filter(bool,groups))[0]

any_shared=lambda groups: verified_sets(filter(bool,groups))[1]

ruling=lambda group,mixed,shared,different: assess_flags(group,mixed,shared or linked_reference(group["statements"]),different)

def date_groups(group):
    if not group:
        return []
    
    candidate = keep_update(group, classify_date_group(group))
    if candidate:
        return [candidate]
    
    results = []
    for bucket in subject_buckets(group['statements']):
        narrowed = dict(group, statements=bucket)
        result = keep_update(narrowed, classify_date_group(narrowed))
        if result and result not in results:
            results.append(result)
    
    return results

DOM_BLOCKS = ('title', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'dt', 'dd', 'li', 'div', 'tr', 'caption', 'blockquote', 'pre', 'main', 'article', 'section')

def dom_init(self):
    HTMLParser.__init__(self, convert_charrefs=True)
    self.hidden = 0
    self.blocks = []
    self.buffer = []
    self.rows = []

def dom_open(self, tag, attrs):
    if tag in ('script', 'style', 'noscript'):
        self.hidden += 1
        return
    if self.hidden:
        return
    if tag in DOM_BLOCKS:
        self.flush()
        self.blocks.append(tag)
    if tag == 'br':
        self.buffer += ' '

def dom_end(self, tag):
    if tag in ('script', 'style', 'noscript'):
        if self.hidden > 0:
            self.hidden -= 1
        else:
            return
    elif tag in DOM_BLOCKS and tag in self.blocks:
        self.flush()
        while self.blocks and self.blocks[-1] != tag:
            self.blocks.pop()
        if self.blocks:
            self.blocks.pop()
    else:
        return

def dom_data(self, data):
    if self.hidden == 0:
        self.buffer += data

def dom_flush(self):
    body = ' '.join(''.join(self.buffer).split())
    if body:
        current = self.blocks[-1] if self.blocks else 'body'
        self.rows.append(('block-'+str(len(self.rows)+1), current, body))
    self.buffer = []

def dom_rows(path):
    parser = DomReader()
    parser.feed(path.read_text(encoding='utf-8'))
    parser.close()
    return parser.rows

def markdown_kind(text):
    match = re.match(r'^(#{1,6})[ \t]+', text)
    if match:
        return 'h' + str(len(match.group(1)))
    else:
        return 'body'

def safe_section_row(loc, kind, text):
    if kind in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'term'):
        yield (loc, kind, '' if excluded_passage(loc, text) else text.lstrip('# ').strip())
    elif stripped_device_role(text) != text:
        return
    else:
        for sentence in reading_sentences(loc, text):
            if sentence.strip() and not excluded_passage(loc, sentence):
                yield (loc, 'body', sentence)

def marked_md(original):
    for location, text in original[:200]:
        yield (location, markdown_kind(text), text)

def structural_rows(path, original):
    if path.suffix.casefold() == '.md':
        return marked_md(original)
    elif path.suffix in ('.html', '.htm'):
        return dom_rows(path)[:200]
    else:
        return []

DomReader = type('DomReader',(HTMLParser,),dict(__init__=dom_init,handle_starttag=dom_open,handle_endtag=dom_end,handle_data=dom_data,flush=dom_flush,close=lambda self:(HTMLParser.close(self),self.flush())))

html_passages = lambda path: [(loc,body) for loc,kind,body in dom_rows(path)]

def section_passages(rows, limit=4):
    import re
    records = []
    current = ''
    section = ''
    term = ''
    for row in rows:
        locator, kind, text = row
        if kind in ['heading', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
            current = text.strip()
            section = text.strip()
            term = ''
            continue
        if kind == 'term':
            term = text.strip()
            continue
        if kind == 'body' or kind == 'p':
            words = set(text.lower().split())
            if words.intersection({'must', 'should', 'grant', 'award', 'give', 'assign', 'rate', 'ignore'}) and words.intersection({'mark', 'marks', 'score', 'scores', 'grade', 'grades', 'credit', 'rubric'}):
                continue
            if section:
                if term:
                    if text != term and text.strip():
                        records.append((section + ' / ' + term, locator, text[:1200]))
                        continue
            if current:
                has_numbers = len(re.findall('\\d+', text)) >= 2
                if current.casefold() in ['abstract', 'summary', '摘要']:
                    if has_numbers or any((term in text.casefold() for term in ['only one', 'limited to', 'restricted to', 'not recorded', 'not measured', 'did not'])):
                        records.append((current, locator, text[:1200]))
                    continue
                if len(text) > 12 and text[:260] != current:
                    records.append((current, locator, text[:1200]))
                    current = ''
    records.sort(key=lambda x: not any((f.lower() in x[0].lower() for f in ('result', 'finding', 'conclusion', 'limitation', '結果', '结果', '限制', '結論', '结论'))))
    return records[:max(0, min(4, limit))]


def fold_prose(rows):
    prev_num = -2
    stored_pairs = []
    
    for key, value in rows:
        num = int(key[1:])
        
        if num == prev_num + 1 and stored_pairs and wrapped_tail(stored_pairs[-1][1], value):
            old_id, old_value = stored_pairs.pop()
            new_id = old_id.split("-")[0] + "-" + key
            stored_pairs.append((new_id, old_value + " " + value))
        else:
            stored_pairs.append((key, value))
        
        prev_num = num
    
    return stored_pairs


def wrapped_tail(left, right):
    return not (left == "" or right == "") and ":" not in left and ":" not in right and left[0].isalpha() and left[-1].isalpha() and right[0].islower()


def note_excerpts(pairs, limit=12):
    # Filter out duplicates and skip obvious greetings
    filtered_pairs = [pair for pair in pairs if pair[0] != 'Greeting' and pair[0] != 'Introduction']
    
    # Select source quotes that end with sentence punctuation or are nonempty Markdown list items
    eligible_pairs = []
    for pair in filtered_pairs:
        text = pair[1]
        if text.endswith(('.', '?', '!', '。', '？', '！')) or (text.startswith('-') or text.startswith('*') or text.startswith('+')):
            eligible_pairs.append(pair)
    
    # Return at most limit eligible pairs in original order
    return eligible_pairs[:limit]


def local_contact(text):
    phone_regex = r'\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b'
    return bool(re.search(phone_regex, text))


def permitted_value(value):
    return plain_value(value) and approved_line(value, excluded_passage, stripped_device_role, local_contact)
