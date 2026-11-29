"""Read-only clock evidence from individual, disclosure-checked reading passages."""

import re
from collections import defaultdict
from datetime import date
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from notice_review import MONTH


DATE = re.compile(
    rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|{MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}\.?(?:\s+\d{{4}})?"
    r"|\d{1,2}/\d{1,2}(?:/\d{4})?|\d{1,2}(?:st|nd|rd|th))\b", re.I)
MERIDIEM = r"(?:[ap]m|[ap]\.m\.?)"
CLOCK = re.compile(
    rf"(?<![\w:+/-])(?:\d{{1,2}}:\d{{2}}(?:\s*{MERIDIEM})?|\d{{1,2}}\s*{MERIDIEM}|noon|midnight)"
    r"(?![\w:]|\.\d)", re.I)
OFFSET = r"[+-](?:(?:0?\d|1[0-3])(?::?[0-5]\d)?|14(?::?00)?)"
ZONE = re.compile(
    rf"\s*\(?\s*(?P<label>(?:UTC|GMT)\s*{OFFSET}|{OFFSET}|UTC|GMT|Z|AoE|"
    r"EST|EDT|ET|CST|CDT|CT|MST|MDT|MT|PST|PDT|PT|HST|AKST|AKDT|"
    r"BST|CET|CEST|EET|EEST|IST|JST|KST|HKT|SGT|AEST|AEDT|NZST|NZDT|"
    r"(?:Eastern|Central|Mountain|Pacific)(?: (?:Standard|Daylight))? Time|"
    r"Central European(?: Summer)? Time|Anywhere on Earth|local time)"
    r"(?![\w:+/\-]|\s*[+\-]\d)", re.I)
SUBMIT = r"submissions?|submit(?:ted)?|applications?|apply|abstracts?|proposals?|manuscripts?|papers?|entries"
REGISTER = r"registration|register|rsvp|sign[ -]?up|enrol(?:l)?ment"
SESSION = r"sessions?|seminars?|webinars?|lectures?|workshops?|talks?|symposi(?:um|a)|meetings?|events?|conference"
DEADLINE = r"deadlines?|cut[ -]?offs?|clos(?:e|es|ing)|due|accept(?:s|ed|ing)?|until|through"
SESSION_CUE = r"starts?|begins?|opens?|held|takes? place|scheduled|meets?|ends?"
PURPOSE = rf"{SUBMIT}|{REGISTER}|{SESSION}|{DEADLINE}|attendance"
REVISION = r"revised|updated|new|current|now|extended|corrected|previous|previously|prior|original|originally|former|formerly|old"
QUALIFIER = re.compile(r"\b(?:if|unless|whether|maybe|perhaps|possibly|tentative(?:ly)?|proposed|might|could|"
                       r"not|never|unconfirmed|subject to|no longer)\b|\?", re.I)
PLAYBACK = re.compile(r"\b(?:playback|recording starts?|recording ends?|runtime|time[ -]?code|timestamp|clip length|duration|"
                      r"video (?:position|marker)|slide (?:id|number)|reference (?:id|number))\b", re.I)
HEADER = re.compile(rf"\s*(?:(?:the|a|an|final|early|late|{REVISION})\s+)*(?:{PURPOSE})\b", re.I)
DIVIDER = re.compile(r"\s*(?:[,;|]|\b(?:and|but|while|whereas|however|although|yet)\b)\s*", re.I)
DATE_LINK = re.compile(r"\s*(?:[,(]\s*)?(?:(?:at|by|on)\s+)?", re.I)


def word(pattern, text):
    return re.search(rf"\b(?:{pattern})\b", text, re.I)


def minute_value(clock):
    """A wall-clock key for comparing spelling variants, never a converted instant."""
    if clock.casefold() in ("noon", "midnight"):
        return 720 if clock.casefold() == "noon" else 0
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?m?\.?", clock, re.I)
    hour, minute, half = match.groups()
    hour, minute = int(hour), int(minute or 0)
    if minute >= 60 or (half and not 1 <= hour <= 12) or (not half and hour > 23):
        return None
    if half:
        hour = hour % 12 + (12 if half.lower() == "p" else 0)
    return hour * 60 + minute


def clocks(text):
    for hit in CLOCK.finditer(text):
        if minute_value(hit[0]) is None:
            continue
        before, after = text[:hit.start()], text[hit.end():]
        if before.rstrip().endswith("[") and after.lstrip().startswith("]"):
            continue
        if re.search(r"\b(?:at\s+)?(?:timestamp|timecode|id|playback|offset)\s*[:#=]?\s*$", before, re.I):
            continue
        if re.match(r"\s+(?:into\b|elapsed\b|of (?:the )?(?:recording|video|clip)\b)", after, re.I):
            continue
        if not before.strip() and re.match(r"\s+(?:[A-Z][\w .-]{0,32}:|[-–—])", after):
            continue
        yield hit


IANA_LABEL = re.compile(r"\s*\(?\s*(?P<label>[A-Za-z][A-Za-z0-9_+-]{0,24}(?:/[A-Za-z][A-Za-z0-9_+-]{0,31}){1,3})(?![\w/+.-]\w|/)")


@lru_cache(maxsize=256)
def known_zone(label):
    try:
        ZoneInfo(label)
        return True
    except (ValueError, ZoneInfoNotFoundError):
        return False


def zone_at(text, end):
    tail = text[end:]
    named = IANA_LABEL.match(tail)
    if named:
        if known_zone(named["label"]):
            return named["label"], "as written", end + named.end()
        return None, "unrecognized", end
    match = ZONE.match(tail)
    if match:
        return match["label"], "as written", end + match.end()
    suspect = re.match(r"\s*\(?\s*(?:(?:UTC|GMT)\s*[+-]|[+-]\d|[A-Z]{2,6}\b|[A-Z][a-z]+/)", tail)
    return None, "unrecognized" if suspect else "not stated", end


def follows_dotted_time(before, after):
    if not re.search(r"\b\d{1,2}(?::\d{2})?\s*[ap]\.m\.$", before, re.I):
        return False
    if zone_at(after, 0)[0]:
        return True
    return DATE.match(re.sub(r"^on\s+", "", after, flags=re.I)) is not None


def sentence_parts(text):
    # A period inside a written month or time can precede the day or a zone.
    start = 0
    for end in re.finditer(r"(?<=[.!?])\s+|[;|]", text):
        left = text[start:end.start()]
        right = text[end.end():]
        if end[0].isspace():
            if re.search(rf"\b{MONTH}\.$", left, re.I) and re.match(r"\d", right):
                continue
            if follows_dotted_time(left, right):
                continue
        if left.strip():
            yield left.strip()
        start = end.end()
    if text[start:].strip():
        yield text[start:].strip()


def clause_parts(text):
    start = 0
    for sep in DIVIDER.finditer(text):
        left = text[start:sep.start()]
        right = text[sep.end():]
        # A leading date is often the subject of the entire following clause.
        independent = word("but|while|whereas|however|although|yet", sep[0]) and word(PURPOSE, right)
        if independent or ((CLOCK.search(left) or (DATE.search(left) and word(PURPOSE, left))) and HEADER.match(right)):
            yield left.strip()
            start = sep.end()
    if text[start:].strip():
        yield text[start:].strip()


def purpose_of(text):
    submission = word(SUBMIT, text)
    registration = word(REGISTER, text)
    session = word(SESSION + "|attendance", text)
    cutoff = word(DEADLINE, text)
    if submission and registration:
        return None
    if registration or submission:
        action = registration or submission
        kind = "registration" if registration else "submission"
        if session and session.start() < action.start() and word(SESSION_CUE, text[session.end():action.start()]):
            return None
        if word(r"opens?|opening|starts?|begins?", text) and not cutoff:
            return kind + " opening"
        if cutoff or re.search(r"\bby\b", text, re.I):
            return kind + " deadline"
        if re.search(rf"\b(?:{SUBMIT if submission else REGISTER})\s*(?:at\b|:|—|–)", text, re.I):
            return kind
    if cutoff and not (registration or submission):
        return "deadline"
    if session and (word(SESSION_CUE, text) or re.search(r"\bat\b|:", text, re.I)):
        return "session"
    return None


# Source words inside the statement take precedence over the carrier filename.
ACCOUNT_CUES = (("slide", r"slides?|projected|projection|on[- ]?screen|screen|whiteboard"),
                ("transcript", r"transcripts?|recordings?|speaker|presenter|lecturer|captions?|meeting minutes"))
REPORT_VERB = r"says?|said|reads?|shows?|showed|states?|stated|lists?|listed|reports?|reported|notes?|noted|gives?|gave|sets?|mentions?|mentioned"
ATTRIBUTION_PREFIX = re.compile(
    rf"^(?:\[\d{{1,2}}:\d{{2}}(?::\d{{2}})?\]\s*)?(?:according to\s+)?(?:the\s+)?"
    rf"(?:slides?(?: deck)?|transcript|recording|speaker|presenter|lecturer|caption|screen|whiteboard)"
    rf"(?:\s+(?!(?:{REPORT_VERB})\b)[\w'-]+){{0,3}}?"
    rf"(?:\s*[:,–—]\s*|\s+(?:{REPORT_VERB})\b[,:]?\s*(?:that\s+)?)", re.I)


def source_account(text, source):
    for passage in (text, re.sub(r"[_./-]", " ", source)):
        found = [label for label, cue in ACCOUNT_CUES if word(cue, passage)]
        if found:
            return " / ".join(found)
    return "source"


def reporting_label(text):
    item = r"(?:(?:submission|registration|application|session) )?(?:deadline|cutoff|date|time)"
    prior = word(r"(?:previous|prior|original|former|old) " + item
                 + r"|(?:previously|formerly|originally) (?:due|set|scheduled|closed|at)", text)
    current = word(r"(?:revised|updated|new|current|extended|corrected) " + item
                   + r"|(?:extended|revised|corrected|moved|changed) (?:to|from)|now (?:due|closes?|at|set)"
                   + r"|(?:deadline|cutoff|date|time) is now", text)
    if prior and current:
        return "review"
    return "previous as reported" if prior else "revised/current as reported" if current else "reported"


def close_date(text, clock, dates):
    direct = [d for d in dates if
              (d.end() <= clock.start() and DATE_LINK.fullmatch(text[d.end():clock.start()]))
              or (d.start() >= clock.end() and DATE_LINK.fullmatch(text[zone_at(text, clock.end())[2]:d.start()]))]
    return direct[0][0] if len(direct) == 1 else None


def fronted_date(clause, day, clock):
    if day.end() > clock.start() or not re.fullmatch(r"\s*(?:(?:on|by)\s+)?", clause[:day.start()], re.I):
        return False
    between = clause[day.end():clock.start()].lstrip(" ,:–—")
    return not re.search(r"[,;:]|\b(?:and|but|whereas|while|yet|although|however)\b", between, re.I)


def revised_dates(clause, dates):
    if len(dates) != 2:
        return False
    before = clause[:dates[0].start()]
    between = clause[dates[0].end():dates[1].start()]
    return (word(r"extended|revised|rescheduled|moved|changed|shifted", before)
            and re.search(r"\bfrom\s*$", before, re.I) and word("to", between))


def valid_day(literal):
    if not literal:
        return True
    month = re.search(MONTH, literal, re.I)
    if month:
        numbers = re.findall(r"\d+", literal)
        day = int(numbers[0])
        year = int(numbers[1]) if len(numbers) == 2 else 2000
        month_number = ("jan feb mar apr may jun jul aug sep oct nov dec".split()
                        .index(month[0][:3].lower()) + 1)
        try:
            date(year, month_number, day)
            return True
        except ValueError:
            return False
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", literal):
        return True
    try:
        date.fromisoformat(literal)
        return True
    except ValueError:
        return False


def quoted(clause, clock):
    if len(clause) <= 240:
        return clause
    start = max(0, min(clock.start() - 100, len(clause) - 240))
    return clause[start:start + 240]


def target_key(clause, dates, hits):
    """Compare only identical stated subjects and qualifiers inside one source scope."""
    masked = list(clause)
    for hit in dates:
        masked[hit.start():hit.end()] = " " * len(hit[0])
    for hit in hits:
        end = zone_at(clause, hit.end())[2]
        masked[hit.start():end] = " " * (end - hit.start())
    words = "".join(masked).casefold()
    words = ATTRIBUTION_PREFIX.sub("", words, count=1)
    words = re.sub(r"\b(?:as reported|is|are|was|were|at|by|on|the|closes?|are due|is due)\b", " ", words)
    words = re.sub(r"\b(?:original|revised|updated|previous|prior|current|new) (?=deadline|cutoff|time)", "", words)
    return " ".join(re.findall(r"[\w'-]+", words))


def literal_rows(source, locator, text, scope):
    for sentence in sentence_parts(text):
        for clause in clause_parts(sentence):
            hits = list(clocks(clause))
            if not hits:
                continue
            dates = list(DATE.finditer(clause))
            field = locator.rsplit("/", 1)[-1].replace("_", " ") if "/" in locator else ""
            purpose = purpose_of(clause) or (purpose_of(field + ":") if field else None)
            # Office or portal hours describe an interval, including when one endpoint
            # carries the only written date. A moved deadline uses different semantics.
            interval = None
            if len(hits) == 2:
                before = clause[:hits[0].start()]
                between = clause[zone_at(clause, hits[0].end())[2]:hits[1].start()]
                range_words = (word("from", before) and word("to|through|until", between)
                               or word("between", before) and word("and", between))
                if range_words and not word("moved|changed|extended|revised|rescheduled|shifted", before):
                    interval = purpose or ("registration" if word(REGISTER, before) else None)
                    if interval:
                        interval = interval.removesuffix(" opening").removesuffix(" deadline") + " window"
                        purpose = interval
            account = source_account(clause, source)
            if not purpose and not (dates and (account != "source" or word(PURPOSE, clause))):
                continue
            if PLAYBACK.search(clause) and not (purpose and dates):
                continue
            target = target_key(clause, dates, hits)
            label = reporting_label(clause)
            revised_pair = len(hits) == 2 and re.search(
                r"\b(?:moved|changed|extended|revised|rescheduled|shifted)\b.*\bfrom\b", clause[:hits[0].start()], re.I
            ) and word("to", clause[hits[0].end():hits[1].start()])
            alternate = len(hits) == 2 and re.fullmatch(
                r"\s*\)?\s*(?:,?\s*or|/)\s*", clause[zone_at(clause, hits[0].end())[2]:hits[1].start()], re.I)
            paired_dates = revised_dates(clause, dates) if purpose else False
            direct_days = [close_date(clause, hit, dates) for hit in hits]
            if interval and len(dates) == 1 and dates[0].end() <= hits[0].start():
                gap = clause[dates[0].end():hits[0].start()]
                if re.fullmatch(r"\s*,?\s*(?:from|between)\s+", gap, re.I):
                    direct_days[0] = dates[0][0]
            for index, hit in enumerate(hits):
                day = direct_days[index]
                if not day and len(dates) == 1:
                    if ((alternate or interval) and any(direct_days)) or fronted_date(clause, dates[0], hit):
                        day = dates[0][0]
                if PLAYBACK.search(clause) and not close_date(clause, hit, dates):
                    continue
                zone, zone_status, _ = zone_at(clause, hit.end())
                status = ("previous as reported", "revised/current as reported")[index] if revised_pair else label
                if paired_dates and day and dates[0][0] != dates[1][0]:
                    status = "revised/current as reported" if day == dates[1][0] else "previous as reported"
                review = []
                if not day:
                    review.append("date absent or binding unclear")
                if not valid_day(day):
                    review.append("invalid reported date")
                if not purpose or QUALIFIER.search(clause) or (len(hits) > 1 and not (alternate or revised_pair or interval)):
                    review.append("verify purpose and wording")
                    status = "review"
                if hit[0].casefold() == "midnight":
                    review.append("verify which midnight the source intends")
                if zone_status == "unrecognized":
                    review.append("verify zone wording")
                role = interval + (" start", " end")[index] if interval else purpose or "unresolved"
                yield dict(source=source, locator=locator, quote=quoted(clause, hit), purpose=role,
                           date=day, clock=hit[0], zone=zone, zone_status=zone_status, attribution=account,
                           status=status, review=review, _target=(scope, target))


def displayed_rows(source, locator, text, date_pattern):
    """The preexisting display guard permits only the date and immediately attached literals."""
    for day in re.finditer(date_pattern, text[:1200], re.I):
        gap = re.match(r"\s*(?:,\s*)?(?:(?:at|by)\s+)?", text[day.end():], re.I)
        hit = CLOCK.match(text, day.end() + gap.end())
        if not hit or hit.end() > 1200 or minute_value(hit[0]) is None:
            continue
        zone, zone_status, _ = zone_at(text[:1200], hit.end())
        quote = " ".join(v for v in (day[0], hit[0], zone) if v)
        yield dict(source=source, locator=locator, quote=quote, purpose="unresolved",
                   date=day[0], clock=hit[0], zone=zone, zone_status=zone_status,
                   attribution="display (context withheld)", status="review",
                   review=["screen wording withheld; verify purpose"], _target=None)


def collect_rows(source, passages, displayed, sections):
    scope = ""
    heading = ""
    rows = []
    for locator, text in passages:
        if locator in sections:
            scope, heading = locator, text.lstrip("# ").strip()[:100]
        context = locator.rsplit("/", 1)[0] if locator.startswith("/") else scope
        for row in literal_rows(source, locator, text, context):
            if heading:
                row["heading"] = heading
            rows.append(row)
    rows.extend(displayed)
    groups = defaultdict(list)
    for row in rows:
        target = row.pop("_target")
        if target and row["date"] and row["status"] not in ("review", "previous as reported") and not row["review"]:
            groups[target, row["purpose"], row["date"].casefold()].append(row)
    for members in groups.values():
        readings = {minute_value(r["clock"]) for r in members}
        zones = {r["zone"].casefold() for r in members if r["zone"]}
        if len(readings) > 1 or len(zones) > 1:
            for row in members:
                row["review"].append("competing reported clocks; verify both accounts")
    return rows


def label_scoped_revision(card, clock_rows):
    # A scoped change of deadline keeps its date role independently of
    # whether the study reader assigned any research role at this locator.
    for row in clock_rows:
        if row["status"] != "revised/current as reported" or not row["purpose"].endswith("deadline"):
            continue
        quote = row["quote"]
        if (not re.search(r"\b(?:extended|revised|changed|moved) only the [\w '-]{0,80}deadline\b", quote, re.I)
                or word("limitation|uncertain|restricted|small sample|cannot|lack|caveat|limited", quote)):
            continue
        evidence = card["evidence"]
        matches = [item for item in evidence if (item["locator"], item["quote"]) == (row["locator"], quote)]
        label = "source-reported revised " + row["purpose"]
        previous = next((item for item in matches if item["role"] == "limitation"), None)
        if previous:
            previous["role"] = label
        elif all(item["role"] != label for item in matches):
            # A clock clause can be shorter than its already admitted source
            # sentence. Reuse exactly the quotation released by the clock reader.
            position = evidence.index(matches[0]) if matches else len(evidence)
            evidence.insert(position, dict(role=label, locator=row["locator"], quote=quote))
    if not any(e["role"] == "limitation" for e in card["evidence"]) and "limitation" not in card["missing"]:
        card["missing"].append("limitation")


def reconcile_clock_comparisons(report):
    """Qualify legacy date-only comparisons only when their exact quotations are known."""
    by_quote = defaultdict(list)
    for card in report["cards"]:
        for row in card.get("clock_evidence", ()):
            by_quote[row["source"], row["locator"], row["quote"]].append(row)
    for group in report["differences"]:
        if group["role"] not in ("date statements", "date statements for review"):
            continue
        statements = group["statements"]
        matches = [by_quote.get((s["source"], s["locator"], s["quote"]), ()) for s in statements]
        if not matches or any(len(rows) != 1 for rows in matches):
            continue
        rows = [match[0] for match in matches]
        competing = {r["purpose"] for r in rows if any("competing" in note for note in r["review"])}
        if competing:
            group["decision"] = ("Competing reported times for " + ", ".join(sorted(competing))
                                 + ". Check the individual source claims before relying on a time.")
            continue
        if any(r["review"] or not r["date"] or r["status"] == "review" for r in rows):
            continue
        readings = defaultdict(set)
        for row in rows:
            readings[row["purpose"]].add((row["date"], minute_value(row["clock"]), row["zone"]))
        if len(readings) > 1 and all(len(values) == 1 for values in readings.values()):
            group["role"] = "source dates by purpose"
            group["decision"] = "The quoted dates and times refer to different purposes."
            for statement, row in zip(statements, rows):
                statement["status"] = "source-reported " + row["purpose"]


def markdown_literal(value):
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_{}\[\]|~])", r"\\\1", value).replace("\n", " ")


def brief_lines(cards, limit=10):
    rows = [r for card in cards for r in card.get("clock_evidence", ())]
    if not rows:
        return []
    rows.sort(key=lambda r: (not any("competing" in issue for issue in r["review"]),
                             r["status"] != "revised/current as reported"))
    lines = ["", "## Reported times by purpose", "",
             "Source claims only. Check related revisions and competing accounts before relying on a cutoff.", ""]
    for row in rows[:limit]:
        zone = row["zone"] or "time zone unknown (" + row["zone_status"] + ")"
        tag = row["status"] + (", " + ", ".join(row["review"]) if row["review"] else "")
        quote = row["quote"]
        if len(quote) > 150:
            quote = quote[:147].rstrip() + "…"
        reference = row["source"] + " " + row["locator"]
        heading = " · " + markdown_literal(row["heading"]) if row.get("heading") else ""
        lines.append(f"- {row['purpose'].capitalize()} · {row['date'] or 'date unconfirmed'} · {row['clock']} {zone}"
                     f" — {markdown_literal(reference)} ({row['attribution']}, {tag}){heading}"
                     f' · “{markdown_literal(quote)}”')
    if len(rows) > limit:
        lines.append(f"- {len(rows) - limit} further statements are in reading_brief.json under clock_evidence.")
    return lines + [""]
