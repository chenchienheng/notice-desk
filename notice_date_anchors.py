import re
from collections import defaultdict

from notice_date_log import iso_day, proper_name, uncertain_name
from notice_date_roles import deadline_line, role_from_target
from notice_study import date_literals, schedule_cue, schedule_tokens


ISO_DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
ACTIVITY = (r"(?:event|workshop|conference|meeting|session|seminar|forum|exhibition|"
            r"exhibit|showcase|screening|demonstration)")
UNSETTLED = re.compile(
    r"\b(?:no|not|never|if|whether|unless|assuming|pending|permitting|provided|possibly|"
    r"probably|estimated|hypothesized|supposed|possible|potential|draft|preliminary|could|might|may|tentative(?:ly)?|proposed|provisional|withdrawn|revoked|"
    r"cancelled|canceled|unconfirmed|hypothetical|subject to|reportedly|according to)\b", re.I)


def stated_attendance(q):
    days = re.findall(ISO_DAY, q)
    if len(days) != 1 or not iso_day(days[0]) or UNSETTLED.search(q):
        return None
    day = re.escape(days[0])
    # A public activity label may specify a season, medium or format. Keep the
    # expansion inside the label and exclude words naming other obligations.
    modifier = r"(?!(?:submission|registration|payment|deadline|cutoff|due|unofficial|former|previous|rumored|unapproved)\b)[a-z]+(?:-[a-z]+)? "
    activity = rf"(?:(?:public|open) (?:{modifier}){{0,2}})?{ACTIVITY}"
    label = rf"(?:the )?(?:{activity}|attendance) date(?: is(?: on)?|:)\s*"
    named = (r"([\w' -]+?) (?:takes place|will take place|will be held|is held|"
             r"is scheduled|opens|begins|starts) on ")
    match = re.fullmatch(named + day + r"\.?", q, re.I)
    if match and proper_name(match[1], 100) and not uncertain_name(match[1]) and not role_from_target(match[1]):
        return "attendance", days[0]
    if re.fullmatch(label + day + r"\.?", q, re.I):
        return "attendance", days[0]
    # In an invitation, the day can modify an explicitly named exhibition or
    # event. An unspecified due date or a date attached to submitting stays open.
    if (re.search(r"\b(?:invit(?:e|es|ed)|welcomes?|seek(?:s)?|accepting)\b", q, re.I)
            and not re.search(r"\b(?:deadline|due|by|before|cutoff|closes?)\b", q, re.I)
            and re.search(rf"\b(?:for|at|in) (?:[\w'-]+ ){{0,6}}{activity} "
                          rf"(?:(?:scheduled|taking place|to be held|opening) )?on {day}\.?$", q, re.I)):
        return "attendance", days[0]
    return None


def source_binding(q):
    hit = deadline_line(q)
    if hit:
        return hit
    day_pattern = "(" + ISO_DAY + ")"
    match = re.fullmatch(r"([A-Z][A-Za-z0-9' -]+?) announces (.+?) on " + day_pattern + r"\.?", q)
    if not match:
        return stated_attendance(q)

    publisher, title, day = match.groups()
    if (not proper_name(publisher, 70) or not proper_name(title, 100)
            or uncertain_name(title) or uncertain_name(publisher)
            or not iso_day(day) or len(re.findall(day_pattern, q)) != 1):
        return None

    return (role_from_target(title) or "attendance", day)


def collect_anchors(pairs):
    anchors = []
    unknown = []

    for loc, q in dict.fromkeys(pairs):
        if not schedule_tokens(q) and not schedule_cue(q):
            continue

        # Source cards can contain independent clauses on one physical line.
        # Only classify a combined quote when every clause has an explicit role.
        clauses = re.split(r";\s*|(?<=\d),?\s+and\s+", q.strip()) if len(q) <= 220 else []
        hits = [source_binding(part.strip()) for part in clauses]
        if hits and all(hits):
            for part, (role, day) in zip(clauses, hits):
                row = {'role': role, 'day': day, 'locator': loc, 'quote': q}
                if len(clauses) > 1:
                    row['sentence'] = part
                anchors.append(row)
        else:
            unknown.append({'locator': loc, 'quote': q[:220]})

    return anchors, unknown


def bind_proven_dates(card, tags, day):
    for tag, status_text in tags.items():
        if status_text in ("accepted event reschedule", "confirmed event date"):
            locator, quote = tag
            line = {'locator': locator, 'quote': quote}
            if line in card['unclassified_date_evidence']:
                card['date_anchors'].append({'role': 'attendance', 'day': day, 'locator': locator, 'quote': quote})
                card['unclassified_date_evidence'].remove(line)


def distinct_bindings(card):
    if card.get("unclassified_date_evidence"):
        return False

    known = {}
    for row in card.get("date_anchors", []):
        role, day = row["role"], row["day"]
        if role in known and known[role] != day:
            return False
        known[role] = day
    return True


def named_date_purpose(quote):
    """Name the role of an unresolved date only when the text actually names it."""
    patterns = {
        "registration deadline": r"\bregistration (?:deadline|cutoff)|\bregistration.{0,35}?\b(?:close[sd]?|ends?|due)\b",
        "submission deadline": r"\bsubmission (?:deadline|cutoff)|\bsubmissions?.{0,35}?\b(?:close[sd]?|due)\b",
        "attendance": rf"\b(?:{ACTIVITY}|attendance) date\b",
    }
    roles = [role for role, pattern in patterns.items() if re.search(pattern, quote, re.I)]
    return roles[0] if len(roles) == 1 else None


def group_roles(group, sources):
    if "date" not in group["role"] or not group["statements"]:
        return
    days = defaultdict(set)
    unclassified = []
    doubtful = set()
    for statement in group["statements"]:
        name, locator, quote = (statement[k] for k in ("source", "locator", "quote"))
        title, by_quote = sources.get(name, ("", {}))
        rows = by_quote.get((locator, quote), ())
        if rows:
            for row in rows:
                days[row["role"]].add(row["day"])
            continue
        if quote.strip("# .").casefold() == title.strip("# .").casefold():
            statement["status"] = "source title"
            continue
        unclassified.append((statement, name + " " + locator))
    if not days:
        return
    # Preserve the reader's explicit prior/current amendment when a single
    # purpose is involved. Verified ledger projections are reconciled later.
    if len(days) == 1 and group.get("decision", "").startswith("Current reported cutoff"):
        return

    unknown = []
    for statement, location in unclassified:
        quote = statement["quote"]
        role = named_date_purpose(quote)
        if role:
            statement["status"] = "source-reported " + role + " (awaiting review)"
            doubtful.add(role)
            days[role].update(date_literals(quote))
        else:
            unknown.append(location)
    competing = [role for role, values in days.items() if len(values) > 1]
    parts = []
    if competing:
        parts.append("Multiple dates are reported for " + ", ".join(competing)
                     + ". Verify the subjects and dates in the quoted statements.")
    elif len(days) > 1:
        parts.append("The quoted dates refer to different purposes.")
    if doubtful:
        parts.append("Check the statements awaiting review for " + ", ".join(sorted(doubtful)) + ".")
    if unknown:
        parts.append("The purpose or status of the date statement at "
                     + ", ".join(dict.fromkeys(unknown)) + " requires review.")
    if parts:
        group["role"] = "source dates awaiting review" if competing or doubtful or unknown else "source dates by purpose"
        group["decision"] = " ".join(parts)


def anchor_lines(card):
    rows = card.get("date_anchors", [])
    if not rows:
        return []
    
    start_lines = ["Dates by purpose (as reported by the source):"]
    seen = set()
    
    for row in sorted(rows, key=lambda r: r["role"] != "attendance"):
        role, day = row["role"], row["day"]
        
        if (role, day) in seen:
            continue
        
        has_conflict = row.get("status") != "historical" and any(
            r["role"] == role and r["day"] != day for r in rows)
        
        line = f"{role}, {day}, {card['source']} {anchor_locators(rows, role, day)}"
        if has_conflict:
            line += " (verify competing dates)"
        
        start_lines.append(line)
        seen.add((role, day))
    
    return start_lines


GENERIC_DATE_LABELS = {
    "unresolved date", "reported deadline", "current reported deadline", "previous deadline",
}


def label_date(evidence, field, by_quote):
    rows = by_quote.get((evidence.get("locator"), evidence.get("quote")), ())
    if rows and evidence.get(field) in GENERIC_DATE_LABELS:
        roles = dict.fromkeys(row["role"] for row in rows)
        evidence[field] = " / ".join("source-reported " + role for role in roles)


def finish_roles(report):
    sources = {}
    for card in report["cards"]:
        by_quote = defaultdict(list)
        for anchor in card.get("date_anchors", ()):
            by_quote[anchor["locator"], anchor["quote"]].append(anchor)
        sources[card["source"]] = card["title"], by_quote
        for item in card["evidence"]:
            label_date(item, "role", by_quote)
        card.pop("unclassified_date_evidence", None)
        if not card.get("date_anchors"):
            card.pop("date_anchors", None)

    for group in report["differences"]:
        for statement in group["statements"]:
            source = sources.get(statement["source"])
            if source:
                label_date(statement, "status", source[1])
        if group["role"] != "accepted event and source dates":
            group_roles(group, sources)


def anchor_locators(rows, role, day):
    seen = set()
    result = []
    
    for row in rows:
        if row["role"] == role and row["day"] == day and row["locator"] not in seen:
            seen.add(row["locator"])
            result.append(row["locator"])
            
    return ', '.join(result)

