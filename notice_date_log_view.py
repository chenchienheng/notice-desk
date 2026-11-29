import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from notice_study import permitted_value, split_passage


def history_line(row):
    return f"- Previous date {row['old_date']} -> {row['new_date']} (revision {row['seq']}; {row['source_name']}, line {row['source_line']}, sha256 {row['source_hash'][:12]})"


def clean_revision(row):
    return {
        "seq": row["seq"],
        "uid": display_uid(row["uid"]),
        "issuer": plain_label(row["issuer"]),
        "title": plain_label(row["title"]),
        "old_date": row["old_date"],
        "new_date": row["new_date"],
        "active_date": row["active_date"],
        "source_name": plain_label(row["source_name"]),
        "source_hash": row["source_hash"],
        "source_line": row["source_line"]
    }


def prepend_notes(path, notes, atomic_text):
    if not notes:
        return "Notes are empty."
    if not path.is_file():
        return "Path does not exist or is not a file."

    previous = path.read_text(encoding="utf-8")
    
    with atomic_text(path, "w", encoding="utf-8") as f:
        f.write(notes + previous)


VIEW_SELECT = """
SELECT r.seq, r.uid, r.issuer, r.title, r.old_date, r.new_date, r.source_name, r.source_hash, r.source_line, n.date AS active_date, n.person AS active_issuer, n.title AS active_title 
FROM notice_date_revisions AS r 
LEFT JOIN notices AS n ON n.id = r.uid 
ORDER BY r.seq
"""


def heading(row):
    return f"### {row['title']}\n{'**Current event date: ' + row['active_date'] + '**' if row['active_date'] else '**No active reminder**'}"


def plain_label(s):
    if not isinstance(s, str) or not s or len(s) > 140 or not permitted_value(s):
        return "withheld"
    if not all(c.isprintable() for c in s):
        return "withheld"
    return s


def display_uid(value):
    if re.fullmatch(r'(?:[0-9a-f]{64}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})', value):
        return value
    else:
        label = plain_label(value)
        if label == "withheld":
            return f"withheld-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:20]}"
        else:
            return label


def revision_notes(rows):
    if not rows:
        return ""
    
    lines = ["## Confirmed date changes", ""]
    
    for by_uid_batch in by_uid(rows).values():
        lines.append(heading(by_uid_batch[-1]))
        
        for row in by_uid_batch:
            lines.append(history_line(row))
        
        lines.append("")
    
    lines.append("Source material follows below.")
    lines.append("")
    return "\n".join(lines) + "\n"


def read_revisions(output):
    path = Path(output) / "state.sqlite"
    
    if not path.is_file():
        return []
    
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notice_date_revisions'").fetchone() is None:
            return []
        
        db.row_factory = sqlite3.Row
        return list(db.execute(VIEW_SELECT))


def save_revisions(path, rows, atomic_text):
    with atomic_text(path, "w", encoding="utf-8") as f:
        json.dump({"schema_version": 1, "revisions": rows}, f, ensure_ascii=False, indent=2)
        f.write("\n")


def publish_date_log(output, atomic_text):
    output = Path(output)
    
    # Collect cleaned rows
    cleaned_rows = [clean_revision(row) for row in read_revisions(output)]
    
    # Save cleaned rows to date_history.json
    save_revisions(output / "date_history.json", history_only(cleaned_rows), atomic_text)
    
    # Prepend notes to reading_brief.md
    prepend_notes(output / "reading_brief.md", revision_notes(cleaned_rows), atomic_text)


def by_uid(rows):
    buckets = {}
    for row in rows:
        buckets.setdefault(row["uid"], []).append(row)
    return buckets


def calendar_date_note(db, uid, description):
    row = db.execute("SELECT old_date,new_date FROM notice_date_revisions WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
    if row is None:
        return description
    note = "Previous date: {} -> {}".format(row[0], row[1])
    if description:
        return description + " | " + note
    else:
        return note


def history_only(rows):
    result = []
    for row in rows:
        copy_row = {key: value for key, value in row.items() if key != 'active_date'}
        result.append(copy_row)
    return result


def compatible_group(group, name, tags):
    if "date" not in group.get("role", "").casefold():
        return False
    rows = group.get("statements", [])
    
    for row in rows:
        if row.get("source") != name:
            return False
        
        locator = row.get("locator")
        quote = row.get("quote")
        
        if (locator, quote) not in tags:
            return False
    
    return bool(rows)


def patch_group(group, row, tags):
    for statement in group["statements"]:
        statement["status"] = tags[(statement["locator"], statement["quote"])]
    group["role"] = "accepted event and source dates"
    group["decision"] = f"Current event date: {row['new_date']}. Previous event date: {row['old_date']}."


def apply_issuer(report, row):
    for decision in report["prior_decisions"]["accepted"]:
        if decision[0] == row["uid"] and decision[2] == row["title"] and decision[3] == row["new_date"] and plain_label(row["issuer"]) != "withheld":
            decision[1] = row["issuer"]


def reconcile_accepted(inbox, output, report):
    from notice_date_anchors import bind_proven_dates, distinct_bindings
    revisions = read_revisions(output)
    
    for row in newest_rows(revisions):
        text = proof_text(inbox, row)
        if text is None:
            continue
        
        name = row["source_name"]
        tags = quote_tags(text, row)
        ready = False
        
        for card in report["cards"]:
            if card["source"] == name:
                bind_proven_dates(card, tags, row["new_date"])
                ready = distinct_bindings(card)
                patch_card(card, row, tags)
        
        for group in report["differences"]:
            if ready and compatible_group(group, name, tags):
                patch_group(group, row, tags)
        
        apply_issuer(report, row)


def patch_card(card, row, tags):
    for evidence in card["evidence"] + card.get("section_evidence", []):
        if evidence.get("locator") and evidence.get("quote"):
            label = tags.get((evidence.get("locator"), evidence.get("quote")))
            if label and evidence.get("role") in ("unresolved date", "previous deadline", "current reported deadline", "reported deadline", "source overview", "displayed date, unverified"):
                evidence["role"] = label
                # Remove 'deadline' from missing if present
                if any(tag.endswith("deadline") for tag in tags.values()) and "deadline" in card["missing"]:
                    card["missing"].remove("deadline")
                    card["tag_status"] = f"Not automatically tagged; check the source: {', '.join(card['missing'])}"


def quote_tags(text, row):
    lines = text.splitlines()
    result = {}
    from notice_mixed_event import mixed_move_sentence
    first = mixed_move_sentence(text, row) or lines[row["source_line"] - 1].strip()

    for number, line in enumerate(lines, start=1):
        sentences = split_passage(line.strip())
        for q in sentences:
            label = tag_quote(q, row, first)
            if label:
                result[(f"L{number}", q)] = label

    return result


def newest_rows(rows):
    result = {}
    for row in rows:
        if row['uid'] not in result or row['seq'] > result[row['uid']]['seq']:
            result[row['uid']] = row
    return list(result.values())


def proof_text(inbox, row):
    from notice_date_log import read_change
    name = row["source_name"]
    # Ensure the row meets the required conditions
    if not (row["new_date"] == row["active_date"] and 
            row["issuer"] == row["active_issuer"] and 
            row["title"] == row["active_title"] and 
            Path(row["source_name"]).name == name):
        return None
    
    try:
        # Read raw bytes from the file
        with open(Path(inbox) / name, 'rb') as f:
            raw = f.read(1048577)
        from notice_reader import is_pdf
        if len(raw) > 1048576 or is_pdf(raw):
            return None
        
        # Verify the SHA-256 hash of the raw data
        if hashlib.sha256(raw).hexdigest() != row["source_hash"]:
            return None
        
        # Decode the raw data to UTF-8
        text = raw.decode('utf-8-sig')
        
        # Check if the read change matches the expected values
        from notice_mixed_event import verified_mixed_position
        expected = tuple(row[k] for k in ("issuer", "title", "old_date", "new_date"))
        if read_change(text.strip()) == expected or verified_mixed_position(raw) == (row['source_line'], expected):
            return text
        else:
            return None
    
    except (OSError, UnicodeError):
        return None


def tag_quote(q, row, first):
    from notice_date_roles import deadline_line
    binding = deadline_line(q)
    if binding:
        return binding[0]
    else:
        return {
            first: "accepted event reschedule",
            "The workshop on "+row["new_date"]+" is confirmed.": "confirmed event date",
            "The room has not been confirmed.": "room pending confirmation",
            "The room is to be confirmed.": "room pending confirmation"
        }.get(q)
