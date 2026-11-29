from notice_study import build_brief, safe_trace
from notice_review import hold_legacy
from datetime import datetime, timezone

def utc_stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')

def ics_escape(s):
    return (s.replace('\\', '\\\\').replace('\r\n', '\n').replace('\r', '\n')
             .replace('\n', '\\n').replace(',', '\\,').replace(';', '\\;'))


def fold_ics(line):
    parts = []
    width = 0
    for char in line:
        size = len(char.encode('utf-8'))
        if width + size > 75:
            parts.append('\n ')
            width = 1
        parts.append(char)
        width += size
    return ''.join(parts)

from notice_sources import records
from notice_sources import matching_pages
from notice_sources import dates
import contextlib
import tempfile
import os
import pathlib

@contextlib.contextmanager
def atomic_text(path, mode='w', **kwargs):
    temp_name = tempfile.NamedTemporaryFile(mode=mode, delete=False, dir=os.path.dirname(path), **kwargs).name
    try:
        with open(temp_name, mode, **kwargs) as file:
            yield file
            file.flush()
        file.close()
        os.replace(temp_name, path)
    except Exception as e:
        os.remove(temp_name)
        raise e
import email.parser
import email.policy

def read_mail(path):
    with path.open('rb') as f:
        msg = email.parser.BytesParser(policy=email.policy.default).parse(f)
        body = msg.get_body(preferencelist=('plain',))
        return body.get_content().strip() if body else ''
from pathlib import Path
from html.parser import HTMLParser

class MyHTMLParser(HTMLParser):

    def __init__(self):
        super().__init__()
        self.text_list = []

    def handle_data(self, data):
        if data.strip():
            self.text_list.append(data.strip())

def read_html(path):
    parser = MyHTMLParser()
    parser.feed(path.read_text(encoding='utf-8'))
    return '\n'.join(parser.text_list)
import email.parser
from email.policy import default
from html.parser import HTMLParser
from pathlib import Path

from notice_reader import PDF_REASON, read_content
import json
import os
import sqlite3
import re
from datetime import datetime
from typing import List, Dict

def details_setup(db):
    db.execute("CREATE TABLE IF NOT EXISTS event_reader_details(uid TEXT PRIMARY KEY,audience TEXT,action TEXT)")

def sync_details(db, uid, audience, action):
    if audience is None and action is None:
        db.execute("DELETE FROM event_reader_details WHERE uid=?", (uid,))
    else:
        db.execute("INSERT OR REPLACE INTO event_reader_details(uid, audience, action) VALUES(?,?,?)", (uid, audience, action))

def stored_details(db, uid):
    return db.execute("SELECT audience, action FROM event_reader_details WHERE uid=?", (uid,))

def detail_text(row):
    if row is None:
        return ""
    
    audience, action = row
    
    parts = []
    if audience:
        parts.append("Audience: " + audience)
    if action:
        parts.append("Action: " + action)
    
    return " | ".join(parts)

def accepted_details(facts):
    if not facts:
        return None, None

    if len(facts) == 5:
        return facts[3], facts[4]
    else:
        return None, None

import uuid

def ensure_history(db):
    # Create the event_source_history table if it doesn't exist
    cursor = db.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS event_source_history (
            uid TEXT,
            person TEXT,
            title TEXT,
            date TEXT,
            audience TEXT,
            action TEXT
        )
    ''')
    db.commit()

def ensure_files(db):
    with db:
        cursor = db.cursor()
        
        # Create the table if it doesn't exist
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS local_source_ids (
                filename TEXT PRIMARY KEY,
                uid TEXT UNIQUE NOT NULL
            )
        ''')

def file_uid(db, filename, preferred):
    # Check if the given filename exists in the database
    cursor = db.cursor()
    cursor.execute("SELECT uid FROM local_source_ids WHERE filename = ?", (filename,))
    result = cursor.fetchone()

    if result:
        # If the filename already has a row, return its stored uid string
        return result[0]

    else:
        # If the filename does not exist, check if the preferred uid is taken by another file
        cursor.execute("SELECT uid FROM local_source_ids WHERE uid = ?", (preferred,))
        result = cursor.fetchone()

        if result:
            # If the preferred uid is taken by another file, give this file a fresh random UUID string instead
            new_uid = str(uuid.uuid4())
            cursor.execute("INSERT INTO local_source_ids (filename, uid) VALUES (?, ?)", (filename, new_uid))
            return new_uid

        else:
            # For all other new filenames, give it the preferred string exactly
            cursor.execute("INSERT INTO local_source_ids (filename, uid) VALUES (?, ?)", (filename, preferred))
            return preferred

def identify_files(stream, db, resolve):
    for uid, name, text, error in stream:
        if name.endswith(('.txt', '.md', '.eml')):
            chosen_uid = resolve(db, name, uid)
            yield chosen_uid, name, text, error
        else:
            yield uid, name, text, error

def absent_ids(db, seen):
    cursor = db.cursor()
    cursor.execute("SELECT DISTINCT id FROM notices")
    active_ids = {row[0] for row in cursor.fetchall()}
    
    if not seen:
        return list(active_ids)
    
    return [id for id in active_ids if id not in seen]

def mark_seen(stream, seen):
    for item in stream:
        yield item
        seen.add(item[0])

def finish(db, seen, trace, find_missing, retire):
    for uid in find_missing(db, seen):
        retire(db, uid, trace)

SNAPSHOT_SQL = 'INSERT INTO event_source_history (uid, person, title, date, audience, action)\nSELECT T1.id, T1.person, T1.title, T1.date, T2.audience, T2.action \nFROM notices AS T1 \nLEFT JOIN event_reader_details AS T2 ON T1.id = T2.uid \nWHERE T1.id = ?'

def retire(db, uid, trace):
    # Apply the snapshot SQL statement
    db.execute(SNAPSHOT_SQL, (uid,))
    
    # Delete the uid from notices and event_reader_details tables
    db.execute("DELETE FROM notices WHERE id=?", (uid,))
    db.execute("DELETE FROM event_reader_details WHERE uid=?", (uid,))
    
    # Append a new dict to trace with id equal to uid and decision equal to 'source_missing'
    trace.append({'id': uid, 'decision': 'source_missing'})

def get_candidates(inbox):
    candidates = {}
    for entry in inbox.iterdir():
        if entry.is_file() and (entry.suffix == '.txt' or entry.suffix == '.md'):
            stem = entry.stem
            basename = entry.name
            if stem not in candidates:
                candidates[stem] = set()
            candidates[stem].add(basename)
    return candidates

def matches_fields(row, expected):
    return isinstance(row, dict) and all(key in row and row[key] == expected.get(key) for key in expected)

def sole_name(values):
    if not values:
        return None
    
    unique_values = set(values)
    
    if len(unique_values) == 1:
        return next(iter(unique_values))
    
    return None

def source_name(row, allowed):
    if "source" in row and "decision" in row:
        source = row["source"]
        decision = row["decision"]
        if source in allowed and decision in ["added", "updated", "duplicate"]:
            return source
    return None

def load_trace(path):
    try:
        with open(path, 'r', encoding='utf-8') as file:
            data = json.load(file)
            if isinstance(data, list):
                return data
    except FileNotFoundError:
        pass
    except json.JSONDecodeError:
        pass
    except Exception:
        pass
    return []

def prior_hold(prior, uid):
    for entry in prior:
        if isinstance(entry, dict) and 'id' in entry and 'reason' in entry and entry['id'] == uid and entry['reason'] == "Legacy identity is ambiguous":
            return True
    return False

def accepted_stream(stream, blocked):
    for item in stream:
        if item[0] not in blocked:
            yield item

def ambiguous_row(uid, filename):
    return {
        'id': uid,
        'source': filename,
        'decision': 'review',
        'reason': 'Legacy identity is ambiguous'
    }

def should_check(count, prior_ambiguity):
    return count > 1 or prior_ambiguity

def retired_local_name(uid):
    return '\0retired' + uid

def vanished_pending(old, groups, prior, was_pending):
    return [id for id in old if id not in groups and was_pending(prior, id)]

def bind_owners(db, bindings, resolve):
    for uid, filename in bindings.items():
        resolve(db, filename, uid)

UNBOUND_LEGACY = 'SELECT id, person, title, date \nFROM notices \nWHERE id NOT IN (SELECT uid FROM local_source_ids);'

from notice_study import split_passage

def cancellation_forms(issuer, title):
    return {
        f"{issuer} has canceled {title}",
        f"{issuer} has cancelled {title}",
        f"{title} has been canceled",
        f"{title} has been canceled",
        f"{title} is canceled"
    }

def contains_quote(text):
    return '"' in text or '”' in text or '>' in text

def note_cancelled(trace, filename):
    trace[-1]['decision'] = 'cancelled'
    trace[-1]['source'] = filename
    trace[-1]['reason'] = "Publisher explicitly cancelled the named event."

def any_declaration(text, split_sentences, accepts):
    # Remove Markdown blockquote
    text = re.sub(r'`{3}.*?`{3}', '', text)
    
    # Split sentences while ignoring quoted sections
    sentences = [sentence.strip() for sentence in split_sentences(text) if not sentence.startswith('"')]
    
    # Iterate through each sentence and check if it ends with a period or exclamation mark
    for sentence in sentences:
        if sentence.endswith(('.', '!')):
            # Strip surrounding whitespace, terminal punctuation, and casefold the string
            cleaned_sentence = re.sub(r'[\s.,!?]+$', '', sentence).casefold()
            
            # Call accepts on the cleaned sentence
            if accepts(cleaned_sentence):
                return True
    
    return False

def matches_forms(sentence, issuers, titles, phrases):
    for issuer in issuers:
        for title in titles:
            for phrase in phrases(issuer, title):
                if phrase == sentence:
                    return True
    return False

def normalize_whitespace(label):
    if not label:
        return ()
    
    # Normalize whitespace
    normalized_label = ' '.join(label.split())
    
    # Casefold to lowercase
    lowercased_label = normalized_label.casefold()
    
    # Remove initial "the "
    if lowercased_label.startswith('the '):
        bare_string, prefixed_string = lowercased_label[4:], f"the {lowercased_label}"
    else:
        bare_string, prefixed_string = lowercased_label, lowercased_label
    
    return (bare_string, prefixed_string)

def article_pair(bare):
    return bare, f"the {bare}"

def later_reversal(text):
    phrases = [
        "not cancelled",
        "not canceled",
        "never cancelled",
        "never cancelled",
        "cancellation was withdrawn",
        "cancellation withdrawn",
        "cancellation reversed",
        "reinstated",
        "reopened",
        "remains open",
        "still open",
        "will go ahead",
        "will proceed",
        "rescheduled"
    ]
    
    text_lower = text.lower()
    for phrase in phrases:
        if phrase in text_lower:
            return True
    
    return False

def deadline_closed_sentences(title):
    return {
        "applications for {} are closed.".format(title),
        "Applications for {} are now closed.".format(title),
        "Submissions for {} are closed.".format(title),
        "Submissions for {} are now closed.".format(title),
        "Registration for {} is closed.".format(title),
        "Registration for {} is now closed.".format(title)
    }

def stop_action_phrase(action):
    return f"do not {action.lower().strip()}"

def historical_date(line, day):
    words = line.lower().split()
    date_found = any(word == day for word in words)
    label_found = any(word in ["deadline", "cutoff"] for word in words)
    context_found = any(word == "historical" for word in words)
    
    return date_found and label_found and context_found

def explain_closed(last, filename):
    last["decision"] = "applications_closed"
    last["source"] = filename
    last["reason"] = "Submissions closed; former deadline retained in history."

def application_reversal(text):
    # Convert to lowercase for case-insensitive matching
    lower_text = text.lower()
    
    # Define patterns that match the terms we're interested in
    patterns = [
        r"reopened|reopens|are open|remain open|is open|still accepting|accepting again",
        r"closure was reversed"
    ]
    
    # Check if any of the patterns are found in the text
    return any(re.search(pattern, lower_text) for pattern in patterns)

def same_sentence(candidate, templates):
    for template in templates:
        if template.casefold().strip() == candidate.casefold().strip():
            return True
    return False

def submission_action(action):
    # Define the list of verbs that denote sending material or registering
    verbs = ["submit", "send", "apply", "register"]
    
    # Remove leading and trailing whitespace from the input action string
    action = action.strip()
    
    # Convert the action to lowercase to make the comparison case-insensitive
    action = action.lower()
    
    # Check if the action starts with any of the defined verbs
    return action.startswith(tuple(verbs))

HISTORY_IDENTITY_SQL = 'SELECT * \nFROM event_source_history \nWHERE uid = ? ORDER BY rowid DESC LIMIT 1'

from notice_reinstatement import (OutputGuard, TABLE_SQL, get_hold, has_hold_table, recover_previous,
                                 record_cancellation, report_hold, same_key, same_owner, drop_confirmed, hold_key, must_hold, blocked_match, initialize_holds, after_accept, confirm_and_run)

from notice_date_roles import announced_facts, candidate_role, role_receipt
from notice_mixed_workflow import capture_mixed, apply_mixed
from notice_submission_state import init_calls, active_submission, history_submission
from notice_submission_workflow import capture_call, apply_calls, pending_by_uid, review_detail, locate_current_sources, citation
from notice_date_log import REVISION_SQL, handle_move
from notice_date_log_view import calendar_date_note, publish_date_log

class Notice:

    def __init__(self, id: str, person: str, title: str, date: datetime):
        self.id = id
        self.person = person
        self.title = title
        self.date = date

class NoticeDesk:

    def __init__(self, inbox, output):
        self.inbox = inbox
        self.output = output
        os.makedirs(output, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(output, 'state.sqlite'))
        self.db.row_factory = sqlite3.Row
        self.cursor = self.db.cursor()
        self.trace = []
        self.operator_confirmation = None
        self.did_restore = False
        self.create_table()

    def create_table(self):
        self.cursor.execute('\n            CREATE TABLE IF NOT EXISTS notices (\n                id TEXT PRIMARY KEY,\n                person TEXT,\n                title TEXT,\n                date TEXT\n            )\n        ')
        ensure_history(self.db)
        ensure_files(self.db)
        details_setup(self.db)
        self.db.execute(REVISION_SQL)
        init_calls(self.db)
        self.db.commit()

    def read_files(self):
        self.trace = []
        initialize_holds(self.db, Path(self.output) / "trace.json", load_trace)
        old = {row[0]: tuple(row[1:]) for row in self.db.execute(UNBOUND_LEGACY)}
        bindings = {}
        blocked = set()
        if old:
            prior = [row for row in load_trace(Path(self.output) / 'trace.json') if matches_fields(row, {})]
            groups = get_candidates(Path(self.inbox))
            for uid in vanished_pending(old, groups, prior, prior_hold):
                bindings[uid] = retired_local_name(uid)
            for uid, names in groups.items():
                if uid not in old or not should_check(len(names), prior_hold(prior, uid)):
                    continue
                issuer, title, day = old[uid]
                expected = dict(id=uid, person=issuer, title=title, date=day)
                candidates = (source_name(row, tuple(names)) for row in prior if matches_fields(row, expected))
                owner = sole_name(name for name in candidates if name is not None)
                if owner is not None:
                    bindings[uid] = owner
                else:
                    blocked.add(uid)
                    self.trace.extend(ambiguous_row(uid, name) for name in sorted(names))
        bind_owners(self.db, bindings, file_uid)
        seen = set(blocked)
        call_sources = []
        mixed_sources = []
        local_records = identify_files(accepted_stream(records(self.inbox), blocked), self.db, file_uid)
        for source_id, filename, content, source_error in mark_seen(local_records, seen):
            if source_error == PDF_REASON:
                hold = get_hold(self.db, source_id)
                if hold:
                    report_hold(self.trace, hold, filename)
                    self.trace[-1]['source_error'] = source_error
                else:
                    active = self.db.execute('SELECT date FROM notices WHERE id=?', (source_id,)).fetchone()
                    self.trace.append(dict(id=source_id, source=filename, decision='review',
                                           date=active['date'] if active else None, reason=source_error))
                continue
            mixed = capture_mixed(self.inbox, filename, content, source_error)
            if mixed is not None:
                mixed_sources.append((source_id, *mixed))
                continue
            call = capture_call(self.inbox, filename, content, source_error)
            if call is not None:
                call_sources.append(call)
                continue
            active = self.db.execute('SELECT * FROM notices WHERE id = ?', (source_id,)).fetchone()
            last_event = active or self.db.execute(HISTORY_IDENTITY_SQL, (source_id,)).fetchone()
            identity = (last_event['person'], last_event['title']) if last_event else None
            if identity and not source_error and not contains_quote(content) and not application_reversal(content):
                details = stored_details(self.db, source_id).fetchone() if active else last_event
                action = details['action'] if details else None
                if action and submission_action(action):
                    names = article_pair(normalize_whitespace(identity[1])[0])
                    templates = [phrase for name in names for phrase in deadline_closed_sentences(name)]
                    closed_for_title = any_declaration(content, split_passage, lambda s: same_sentence(s + '.', templates))
                    action_stopped = any_declaration(content, split_passage, lambda s: s == stop_action_phrase(action))
                    old_date_named = any_declaration(content, split_passage, lambda s: historical_date(s, last_event['date']))
                    if closed_for_title and action_stopped and old_date_named:
                        if active:
                            retire(self.db, source_id, self.trace)
                        else:
                            self.trace.append({'id': source_id})
                        explain_closed(self.trace[-1], filename)
                        record_cancellation(self.db, source_id, identity, filename, self.trace[-1])
                        continue
            if identity and not source_error and not contains_quote(content) and not later_reversal(content):
                issuers = article_pair(normalize_whitespace(identity[0])[0])
                titles = article_pair(normalize_whitespace(identity[1])[0])
                accepted = lambda sentence: matches_forms(sentence.replace('cancelled', 'canceled'), issuers, titles, cancellation_forms)
                if any_declaration(content, split_passage, accepted):
                    if active:
                        retire(self.db, source_id, self.trace)
                    else:
                        self.trace.append({'id': source_id})
                    note_cancelled(self.trace, filename)
                    record_cancellation(self.db, source_id, identity, filename, self.trace[-1])
                    continue
            hold = get_hold(self.db, source_id)
            if must_hold(hold, self.operator_confirmation, bool(source_error)):
                report_hold(self.trace, hold, filename)
                continue
            if hold is None and not source_error and handle_move(
                    self.db, source_id, filename, content, active, Path(self.inbox) / filename, self.trace):
                continue
            if hold_legacy(self.db, source_id, content, '27b0ac0c7be5163492b83c8108e4217c9e2f1262ea2439bebfb578ed48a470fc'):
                source_error = 'English-month source date requires review'
                match = None
            else:
                match = announced_facts(content)
            if blocked_match(hold, match):
                report_hold(self.trace, hold, filename)
                continue
            if match and hold is None:
                role = candidate_role(match)
                if role:
                    self.trace.append(role_receipt(source_id, filename, role, match[2], active['date'] if active else None))
                    continue
                if active and (active['person'], active['title']) != tuple(match[:2]):
                    self.trace.append({'id': source_id, 'source': filename, 'decision': 'review',
                                       'date': active['date'], 'observed_date': match[2],
                                       'reason': 'Publisher or title differs from the active event. Check the source.'})
                    continue
            previous_details = stored_details(self.db, source_id).fetchone()
            if match:
                person, title, day = match[:3]
                audience, action = accepted_details(match)
                try:
                    datetime.strptime(day, '%Y-%m-%d')
                    sync_details(self.db, source_id, audience, action)
                    existing_row = self.db.execute('SELECT * FROM notices WHERE id = ?', (source_id,)).fetchone()
                    if existing_row:
                        if existing_row['person'] == person and existing_row['title'] == title and (existing_row['date'] == day) and tuple(previous_details or (None, None)) == (audience, action):
                            self.trace.append({'id': source_id, 'source': filename, 'person': person, 'title': title, 'date': day, 'decision': 'duplicate'})
                        else:
                            self.db.execute('UPDATE notices SET person = ?, title = ?, date = ? WHERE id = ?', (person, title, day, source_id))
                            self.trace.append({'id': source_id, 'source': filename, 'person': person, 'title': title, 'date': day, 'decision': 'updated'})
                    else:
                        self.db.execute('INSERT INTO notices (id, person, title, date) VALUES (?, ?, ?, ?)', (source_id, person, title, day))
                        self.trace.append({'id': source_id, 'source': filename, 'person': person, 'title': title, 'date': day, 'decision': 'added'})
                    after_accept(self, hold, self.trace[-1])
                except ValueError:
                    self.trace.append({'id': source_id, 'source': filename, 'person': person, 'title': title, 'date': day, 'decision': 'review', 'reason': source_error or 'The source did not establish a single verifiable deadline and matching facts.', 'source_evidence': [dates(path) for url, path in matching_pages(read_content(Path(self.inbox) / filename.split(' + ')[0]), self.inbox)] if filename.split(' + ')[0].endswith('.eml') else [dates(Path(self.inbox) / filename)]})
            else:
                self.trace.append({'id': source_id, 'source': filename, 'person': None, 'title': None, 'date': None, 'decision': 'review', 'reason': source_error or 'The source did not establish a single verifiable deadline and matching facts.', 'source_evidence': [dates(path) for url, path in matching_pages(read_content(Path(self.inbox) / filename.split(' + ')[0]), self.inbox)] if filename.split(' + ')[0].endswith('.eml') else [dates(Path(self.inbox) / filename)]})
        apply_mixed(self.db, mixed_sources, call_sources, seen, self.trace)
        apply_calls(self.db, call_sources, self.trace)
        finish(self.db, seen, self.trace, absent_ids, retire)
        self.db.commit()

    def store_notice(self, person: str, title: str, date: datetime, review: bool=False):
        if review:
            print(f'Reviewing: {person} announces {title} on {date}')
            return
        self.cursor.execute('\n            INSERT OR REPLACE INTO notices (id, person, title, date)\n            VALUES (?, ?, ?, ?)\n        ', (self.generate_id(), person, title, date))
        self.db.commit()

    def generate_id(self):
        self.cursor.execute('\n            SELECT id FROM notices ORDER BY id DESC LIMIT 1\n        ')
        last_id = self.cursor.fetchone()
        return str(int(last_id[0]) + 1) if last_id else '1'

    def export_calendar(self):
        self.cursor.execute('SELECT id, person, title, date FROM notices ORDER BY id')
        events = self.cursor.fetchall()
        calls = {row['uid']: row for row in active_submission(self.db)}
        locate_current_sources(self.inbox, calls.values())
        history = history_submission(self.db)
        pending = pending_by_uid(self.trace, history)
        revisions = {}
        for row in history:
            revisions[row['uid']] = revisions.get(row['uid'], -1) + 1
        events += [(uid, row['issuer'], 'Submission deadline: ' + row['title'], row['new_date']) for uid, row in calls.items()]
        with atomic_text(os.path.join(self.output, 'calendar.ics'), 'w', newline='\r\n') as f:
            f.write('BEGIN:VCALENDAR\n')
            f.write('VERSION:2.0\n')
            f.write('PRODID:-//Notice Desk//EN\n')
            for event in events:
                id, person, title, date = event
                date = date.replace('-', '')
                f.write(f'BEGIN:VEVENT\n')
                f.write(f'UID:{id}\n')
                call = calls.get(id)
                stamp = call['recorded_at'] if call else utc_stamp()
                f.write(f'DTSTAMP:{stamp}\n')
                if call:
                    f.write(f'SEQUENCE:{revisions[id]}\n')
                reviews = pending.get(id) if call else None
                if reviews:
                    title += ' — update under review'
                summary = 'SUMMARY:' + ics_escape(title)
                f.write((fold_ics(summary) if reviews else summary) + '\n')
                if reviews:
                    description = f"Published by {call['issuer']}. " + review_detail(call, reviews)
                elif call:
                    description = f"Submission deadline for {call['title']}. Published by {call['issuer']}. {citation(call)}"
                else:
                    description = detail_text(stored_details(self.db, id).fetchone())
                    description = calendar_date_note(self.db, id, description)
                if description:
                    field = 'DESCRIPTION:' + ics_escape(description)
                    f.write((fold_ics(field) if reviews else field) + '\n')
                f.write(f'DTSTART;VALUE=DATE:{date}\n')
                f.write('END:VEVENT\n')
            f.write('END:VCALENDAR\n')

    def get_notices(self):
        self.cursor.execute('SELECT * FROM notices')
        return [Notice(*row) for row in self.cursor.fetchall()]

    def export_trace(self):
        with atomic_text(os.path.join(self.output, 'trace.json'), 'w', encoding='utf-8') as file:
            json.dump(safe_trace(self.trace), file, indent=4)

    def run(self):
        self.read_files()
        self.export_calendar()
        self.export_trace()
def reading_result(coverage):
    return {
        'decision': 'reading_complete',
        'report': 'reading_brief.json',
        **coverage
    }

def merge_reading(rows, receipt):
    # Filter out rows where decision is not 'reading_complete'
    filtered_rows = [row for row in rows if row['decision'] != 'reading_complete']
    
    # If there are no filtered rows, return receipt as a single-element list
    if not filtered_rows:
        return [receipt]
    
    # Create a shallow copy of the last dictionary in the filtered list
    last_row_copy = filtered_rows[-1].copy()
    
    # Assign receipt under the 'reading_receipt' key of the copied dictionary
    last_row_copy['reading_receipt'] = receipt
    
    # Replace only the last entry with the modified copy
    filtered_rows[-1] = last_row_copy
    
    return filtered_rows

def load_decisions(path):
    if not path.exists():
        return []
    
    with open(str(path), 'r', encoding='utf-8') as file:
        try:
            return json.load(file)
        except json.JSONDecodeError as e:
            raise e

def publish_trace(path, receipt, atomic_text, merge):
    current = load_decisions(path)

    if not isinstance(current, list):
        raise ValueError("The file content must be a list.")

    merged_list = merge(current, receipt)
    with atomic_text(path, 'w', encoding='utf-8') as f:
        json.dump(merged_list, f, indent=2)

def save_alternate(path, receipt, atomic_text):
    with atomic_text(path, 'w', encoding='utf-8') as file:
        json.dump([receipt], file, indent=2)

def publish_with_fallback(path, receipt, save, save_alternate):
    try:
        save(path, receipt)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        save_alternate(path.with_name("reading_trace.json"), receipt)

def scan_and_publish(inbox, output, operator_confirmation, brief_only):
    if not brief_only:
        notice_desk = NoticeDesk(inbox, output)
        confirm_and_run(notice_desk, operator_confirmation)
    report = build_brief(inbox, output, atomic_text)
    publish_date_log(output, atomic_text)
    publish_with_fallback(Path(output) / "trace.json", reading_result(report["coverage"]),
                          lambda path, receipt: publish_trace(path, receipt, atomic_text, merge_reading),
                          lambda path, receipt: save_alternate(path, receipt, atomic_text))
    return not brief_only and notice_desk.did_restore

def run_published(inbox, output, uid=None, issuer=None, title=None, cancel_ref=None, *, brief_only=False):
    with OutputGuard(output):
        if uid:
            confirmation = (uid, issuer, title, cancel_ref)
            return scan_and_publish(inbox, output, confirmation, brief_only)
        else:
            return scan_and_publish(inbox, output, None, brief_only)

if __name__ == '__main__':
    import sys
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] != '--brief'):
        print('Usage: python notice_desk.py INBOX OUTPUT [--brief]')
        sys.exit(1)
    inbox = sys.argv[1]
    output = sys.argv[2]
    run_published(inbox, output, brief_only=len(sys.argv) == 4)
