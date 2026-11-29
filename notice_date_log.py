from notice_date_roles import announced_facts, deadline_line, role_from_target, role_receipt

import hashlib

import re

from datetime import date, datetime

REVISION_SQL = """
CREATE TABLE IF NOT EXISTS notice_date_revisions (
    seq INTEGER PRIMARY KEY,
    uid TEXT NOT NULL,
    issuer TEXT NOT NULL,
    title TEXT NOT NULL,
    old_date TEXT NOT NULL,
    new_date TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    source_line INTEGER NOT NULL,
    UNIQUE (uid, source_hash)
);
"""

def move_fields(line):
    pattern = r'(?P<publisher>.*?) has moved (?P<title>.*?) from (?P<old>.*?) to (?P<new>.*?)\.'
    match = re.fullmatch(pattern, line)
    if not match:
        return None
    
    publisher, title, old, new = match.groups()
    
    # The notice may use a leading article for the title.
    title = title.removeprefix('the ')
    
    return (publisher, title, old, new)

def iso_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False

def uncertain_name(name):
    # Define the list of potential words to match
    potential_words = [
        "if", "might", "could", "may", "perhaps", "maybe",
        "reportedly", "says", "said", "heard", "believes",
        "allegedly", "proposes", "proposal", "thinks", "possible",
        "tentative", "rumored"
    ]
    
    # Convert all words in the name to lowercase for case-insensitive comparison
    lower_name = name.lower()
    
    # Use regex to find any of the potential words in the name
    if re.search(r'\b(' + '|'.join(potential_words) + r')\b', lower_name):
        return True
    else:
        return False

def proper_name(value, limit):
    words = value.split(" ")
    return 0 < len(value) <= limit and all(bool(re.fullmatch("[A-Za-z0-9][A-Za-z0-9'-]*", word)) for word in words)

def valid_move(parts):
    if parts is None:
        return None
    
    issuer, title, old, new = parts
    
    if uncertain_name(issuer) or uncertain_name(title) or not proper_name(issuer, 70) or not proper_name(title, 100) or \
       not iso_day(old) or not iso_day(new) or old == new:
        return None
    
    return parts

def registration_line(line):
    prefix = "Please register by "
    return line.startswith(prefix) and line.endswith(".") and iso_day(line[len(prefix):-1])

def safe_extra(line, new_date):
    confirmation = f"The workshop on {new_date} is confirmed."
    rooms = ("The room has not been confirmed.", "The room is to be confirmed.")
    
    if line == "" or line == confirmation or line.removeprefix(confirmation + " ") in rooms:
        return True
    
    return deadline_line(line) is not None or registration_line(line)

def change_position(text):
    lines = text.splitlines()
    moves = [(i, facts) for i, line in enumerate(lines)
             if (facts := valid_move(move_fields(line.strip()))) is not None]
    if len(moves) != 1:
        return None
    index, facts = moves[0]
    if any(not safe_extra(line.strip(), facts[3]) for i, line in enumerate(lines) if i != index):
        return None
    return index + 1, facts

def read_change(text):
    located = change_position(text)
    return located[1] if located else None


def needs_date_review(text):
    text = text.casefold()
    
    # Check for literal substrings from the tuple after calling text.casefold()
    if any(substring in text for substring in [" has moved ", " may move ", " might move ", " could move ", " will move ", 
                                          " has rescheduled ", " was rescheduled ", " is rescheduled ", " is postponed ", 
                                          " has postponed ", " would move "]):
        return True
    
    # Use re.search to find "from " followed by an ISO day, " to ", and a second ISO day
    if re.search(r" from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})", text):
        return True
    
    return False

def capture_source(path, text):
    try:
        with open(path, 'rb') as f:
            raw = f.read()
        
        # Normalize line endings to \n
        normalized = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        
        if not text or normalized.strip() != text or normalized.splitlines()[0] != text.splitlines()[0]:
            return None
        
        return (hashlib.sha256(raw).hexdigest(), raw)
    except UnicodeError:
        return None
    except OSError:
        return None

def latest_change(db, uid):
    cursor = db.cursor()
    query = """
    SELECT * FROM notice_date_revisions 
    WHERE uid = ? 
    ORDER BY seq DESC 
    LIMIT 1;
    """
    cursor.execute(query, (uid,))
    result = cursor.fetchone()
    return result

def repeated_change(db, uid, digest):
    cursor = db.cursor()
    query = """
    SELECT EXISTS (
        SELECT 1 
        FROM notice_date_revisions 
        WHERE uid = ? AND source_hash = ?
    );
    """
    cursor.execute(query, (uid, digest))
    return cursor.fetchone()[0]

def already_transitioned(db, uid, old_day, new_day):
    cursor = db.cursor()
    query = "SELECT 1 FROM notice_date_revisions WHERE uid=? AND old_date=? AND new_date=? LIMIT 1"
    cursor.execute(query, (uid, old_day, new_day))
    return cursor.fetchone() is not None

def permits_move(active, last, change):
    if active:
        return active['person'] == change[0] and active['title'] == change[1] and active['date'] == change[2]
    elif not last:
        return True
    else:
        return False

def has_archived_event(db, uid):
    return db.execute("SELECT 1 FROM event_source_history WHERE uid=? LIMIT 1", (uid,)).fetchone() is not None

def append_change(db, uid, change, filename, digest, source_line):
    # Prepare the SQL query with placeholders for parameters
    sql = """
    INSERT INTO notice_date_revisions (
        uid,
        issuer,
        title,
        old_date,
        new_date,
        source_name,
        source_hash,
        source_line
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """
    
    db.execute(sql, (uid,) + change + (filename, digest, source_line))

def accept_change(db, uid, change, filename, digest, source_line):
    issuer, title, old_day, new_day = change
    
    db.execute("INSERT INTO notices (id,person,title,date) VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET date=excluded.date", (uid, issuer, title, new_day))
    
    append_change(db, uid, change, filename, digest, source_line)

def preserve_revision(db, uid, digest, raw):
    # Create the table if it doesn't exist
    db.execute("CREATE TABLE IF NOT EXISTS notice_date_evidence(uid TEXT NOT NULL, source_hash TEXT NOT NULL, source_bytes BLOB NOT NULL, PRIMARY KEY(uid,source_hash))")
    
    # Insert the data into the table
    db.execute("INSERT INTO notice_date_evidence(uid, source_hash, source_bytes) VALUES(?,?,?)", (uid, digest, raw))

def move_receipt(uid, filename, status, day, why):
    return {
        'id': uid,
        'source': filename,
        'decision': status,
        'date': day,
        'reason': why
    }

def handle_unverified(last, text, active, trace, uid, name):
    if last is None and not needs_date_review(text):
        return False
    trace.append(move_receipt(uid, name, 'review', active['date'] if active is not None else None, 'No verified change. Review the source before moving the event.'))
    return True

def apply_move(db, uid, change, active, last, capture, name):
    day = active['date'] if active else None
    if capture is None:
        return move_receipt(uid, name, "review", day, "Source changed while reading.")
    digest, raw = capture
    
    if repeated_change(db, uid, digest) or already_transitioned(db, uid, change[2], change[3]):
        return move_receipt(uid, name, 'date_change_replay', day, 'Previously accepted revision.')
    
    if not permits_move(active, last, change):
        return move_receipt(uid, name, 'review', day, 'Source identity or previous date does not match.')
    
    if (active is None and has_archived_event(db, uid)):
        return move_receipt(uid, name, 'review', day, 'Source identity or previous date does not match.')
    
    located = change_position(raw.decode("utf-8-sig"))
    if not located or located[1] != change:
        return move_receipt(uid, name, "review", day, "Source location could not be verified.")
    accept_change(db, uid, change, name, digest, located[0])
    preserve_revision(db, uid, digest, raw)
    return move_receipt(uid, name, 'rescheduled', change[3], 'Previous date is in the date log.')

def handle_move(db, uid, name, text, active, path, trace):
    if not name.endswith('.txt') and not name.endswith('.md'):
        return False
    
    last = latest_change(db, uid)
    change = read_change(text)
    
    if change is None:
        if last:
            facts = announced_facts(text)
            role = role_from_target(facts[1]) if facts else ''
            if role:
                trace.append(role_receipt(uid, name, role, facts[2], active['date'] if active else None))
                return True
        return handle_unverified(last, text, active, trace, uid, name)
    
    role = role_from_target(change[1])
    if role:
        trace.append(role_receipt(uid, name, role, change[3], active['date'] if active else None))
        return True
    trace.append(apply_move(db, uid, change, active, last, capture_source(path, text), name))
    return True
