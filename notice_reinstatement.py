import os

import secrets

import sqlite3

from pathlib import Path

class OutputGuard:
    def __init__(self, output):
        self.output = output
        self.connection = None
        self.locked = False

    def __enter__(self):
        # Create output directory recursively if needed
        os.makedirs(self.output, exist_ok=True)
        
        # Open a separate sqlite3 connection to output/.notice_writer.sqlite with timeout=300
        self.connection = sqlite3.connect(os.path.join(self.output, '.notice_writer.sqlite'), timeout=300)
        
        # Acquire SQLite write lock via BEGIN IMMEDIATE before yielding
        self.connection.execute("BEGIN IMMEDIATE")
        self.locked = True
        
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if not self.locked:
            raise ValueError("Lock was not acquired")

        try:
            # Rollback and close the connection including exceptions
            if exc_type is not None:
                self.connection.rollback()
            else:
                self.connection.commit()
        finally:
            self.connection.close()

def get_hold(db, uid):
    cursor = db.cursor()
    cursor.execute("SELECT * FROM cancellation_holds WHERE uid=?", (uid,))
    result = cursor.fetchone()
    if result:
        return result
    else:
        return None

def new_ref():
    return secrets.token_hex(12)

def set_hold(db, uid, issuer, title):
    cancel_ref = new_ref()
    db.execute("INSERT OR IGNORE INTO cancellation_holds (uid, issuer, title, cancel_ref) VALUES (?, ?, ?, ?)", (uid, issuer, title, cancel_ref))
    return get_hold(db, uid)

def hold_receipt(row, hold, filename):
    # Copy id from uid
    row['id'] = hold['uid']
    
    # Copy source from filename
    row['source'] = filename
    
    # Copy issuer, title and cancel_ref
    row['issuer'] = hold['issuer']
    row['title'] = hold['title']
    row['cancel_ref'] = hold['cancel_ref']

def new_hold_receipt():
    return {"decision": "held_cancelled", "reason": "Cancelled; explicit publisher confirmation is required."}

def has_active(db, uid):
    cursor = db.cursor()
    query = "SELECT 1 FROM notices WHERE id=?"
    cursor.execute(query, (uid,))
    return bool(cursor.fetchone())

def lookup_inactive_history(db, uid):
    # Construct the SQL query to select the latest historical record for the given user ID
    sql = "SELECT person, title FROM event_source_history WHERE uid=? ORDER BY rowid DESC LIMIT 1"
    
    # Execute the query with the provided user ID
    cursor = db.cursor()
    cursor.execute(sql, (uid,))
    
    # Fetch the result of the query
    result = cursor.fetchone()
    
    return result

def same_owner(facts, issuer, title):
    if not facts:
        return False

    # Ensure the first two elements are equal to issuer and title
    if facts[0] != issuer or facts[1] != title:
        return False

    return True

def usable(row):
    if not isinstance(row, dict):
        return False
    
    decision = row.get("decision")
    
    if decision != "cancelled" and decision != "applications_closed":
        return False
    
    uid = row.get("id")
    
    if uid is None or not isinstance(uid, str):
        return False
    
    return bool(uid.strip())

def hold_key(row):
    return (row["uid"], row["issuer"], row["title"], row["cancel_ref"])

def same_key(row, confirmation):
    return confirmation == (row["uid"], row["issuer"], row["title"], row["cancel_ref"])

def drop_confirmed(db, key):
    cursor = db.execute("DELETE FROM cancellation_holds WHERE uid=? AND issuer=? AND title=? AND cancel_ref=?", key)
    return cursor.rowcount == 1

TABLE_SQL = """
CREATE TABLE IF NOT EXISTS cancellation_holds (
    uid TEXT PRIMARY KEY,
    issuer TEXT NOT NULL,
    title TEXT NOT NULL,
    cancel_ref TEXT NOT NULL
);
"""

def has_hold_table(db):
    # Check if the cancellation_holds table exists in the database
    cursor = db.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='cancellation_holds'")
    table_exists = cursor.fetchone() is not None
    return table_exists

def recover_previous(db, traces):
    if not isinstance(traces, list):
        return

    for row in traces:
        usable_row = row if usable(row) else None
        if usable_row is None:
            continue

        uid = usable_row["id"]
        skip = has_active(db, uid)

        if skip:
            continue

        memory = lookup_inactive_history(db, uid)
        if memory and memory["person"] and memory["title"]:
            set_hold(db, uid, memory["person"], memory["title"])

def report_hold(trace, hold, filename):
    row = new_hold_receipt()
    hold_receipt(row, hold, filename)
    trace.append(row)

def record_cancellation(db, uid, identity, filename, row):
    # Assuming set_hold and hold_receipt functions are defined elsewhere
    hold = set_hold(db, uid, *identity)
    if hold:
        hold_receipt(row, hold, filename)

def must_hold(hold, confirmation, error):
    return hold is not None and (error is True or not same_key(hold, confirmation))

def blocked_match(hold, parsed):
    if hold is None:
        return False
    return not same_owner(parsed, hold["issuer"], hold["title"])

def after_accept(desk, hold, row):
    if hold is None:
        return

    result = drop_confirmed(desk.db, hold_key(hold))
    if not result:
        raise RuntimeError("Failed to drop confirmed hold")

    desk.did_restore = True
    row["decision"] = "restored"
    row["cancel_ref"] = hold["cancel_ref"]

def confirm_and_run(desk, confirmation):
    desk.operator_confirmation = confirmation
    desk.run()
    return desk.did_restore

def initialize_holds(db, prior, loader):
    if has_hold_table(db):
        return
    
    db.execute("BEGIN IMMEDIATE")
    db.execute(TABLE_SQL)
    recover_previous(db, loader(prior))
