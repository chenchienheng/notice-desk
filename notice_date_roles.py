"""Verified date roles for explicit English source forms."""
import re
from datetime import date


TITLE_RULES = (
    ('registration deadline', r'\bregistrations?(?: (?:deadline|cutoff|closing date|due date|due|closes))?$|\b(?:deadline|cutoff|due date) for (?:early |late )?registrations?$|\bregistrations? (?:deadline|cutoff|due date|closing date) for\b|^(?:the )?(?:(?:new|revised|early|late) )*registrations? for\b'),
    ('payment deadline', r'\bpayments?(?: (?:deadline|cutoff|closing date|due date|due|closes))?$|\b(?:deadline|cutoff|due date) for (?:early |late )?payments?$|\bpayments? (?:deadline|cutoff|due date|closing date) for\b|^(?:the )?(?:(?:new|revised|early|late) )*payments? for\b'),
    ('submission deadline', r'\b(?:(?:abstract|paper|proposal|manuscript) )?submissions?(?: (?:deadline|cutoff|closing date|due date|due|closes))?$|\b(?:deadline|cutoff|due date) for (?:early |late )?(?:(?:abstract|paper|proposal|manuscript) )?submissions?$|\b(?:(?:abstract|paper|proposal|manuscript) )?submissions? (?:deadline|cutoff|due date|closing date) for\b|^(?:the )?(?:(?:new|revised|early|late) )*(?:(?:abstract|paper|proposal|manuscript) )?submissions? for\b'),
    ('action deadline', r'\b(?:deadline|cutoff|due date)$|^(?:the )?(?:deadline|cutoff) for\b'),
)


def pick_role(text, rules):
    if not text:
        return ''
    
    # Normalize the text to lowercase words separated by one space
    normalized_text = ' '.join(word.lower() for word in text.replace('-', ' ').replace('_', ' ').split())
    
    # Iterate through each rule and check if it matches the normalized text
    for role_name, regex in rules:
        if re.search(regex, normalized_text):
            return role_name
    
    # If no match is found, return an empty string
    return ''


def action_role(action):
    # Normalize to lower-case, collapse whitespace, remove optional leading 'please '
    action = ' '.join((action or '').lower().split()).removeprefix('please ')
    
    # Define mappings for complete starting verbs or 'sign up'
    mappings = {
        "sign up": "registration deadline",
        "register": "registration deadline",
        "pay": "payment deadline",
        "remit": "payment deadline",
        "submit": "submission deadline",
        "file": "submission deadline",
        "upload": "submission deadline"
    }
    
    # Check if the action matches any of the mappings
    for verb, role in mappings.items():
        if action == verb or action.startswith(verb + ' '):
            return role
    return ''


def role_from_target(title, action=None):
    return pick_role(title, TITLE_RULES) or action_role(action)


def candidate_role(facts):
    if len(facts) == 5:
        publisher, title, due, audience, action = facts
        return role_from_target(title, action) or 'action deadline'
    return role_from_target(facts[1])


def normalize_named_clause(prefix):
    subject = r'(?P<subject>(?:early |late )?registration|payments?|(?:(?:abstract|paper|proposal|manuscript) )?submissions?)'
    name = r"(?P<name>[a-z0-9]+(?:[-'][a-z0-9]+)*(?: [a-z0-9]+(?:[-'][a-z0-9]+)*){0,11})"
    predicate = r'(?P<predicate>(?:closes?|ends?|is due|are due) (?:on|by))'
    pattern = subject + ' for ' + name + ' ' + predicate
    match = re.fullmatch(pattern, prefix)
    if match:
        qualifier = match.group('name')
        if re.search(r"\b(?:if|not|never|cannot|can't|won't|might|may|should|could|would|will|possibly|perhaps|tentative|reportedly|unless|no longer)\b", qualifier):
            return prefix
        return match.group('subject') + ' ' + match.group('predicate')
    else:
        return prefix


def prefix_role(prefix):
    # Normalize and strip colon from the prefix
    normalized_prefix = re.sub(r':$', '', prefix.lower().removeprefix('the '))
    
    normalized_prefix = normalize_named_clause(normalized_prefix)
    if re.fullmatch(r'(?:the )?(?:delegates|attendees|participants|applicants|students|members) must (?:register|sign up)(?: online)? by', normalized_prefix):
        return 'registration deadline'

    # Define patterns for each role with optional early registration variant
    patterns = {
        'registration deadline': r'(?:please )?(?:register|sign up)(?: for [\w -]+)? by|(?:early |late )?registration (?:deadline|cutoff|closing date|due date)(?: (?:is|on|is on))?|(?:early |late )?registration (?:closes|ends|is due)(?: on| by)?',
        'payment deadline': r'(?:please )?(?:pay|remit)(?: (?:the )?(?:fee|payment))? by|(?:early |late )?payment (?:deadline|cutoff|due date)(?: (?:is|on|is on))?|payment (?:is due|due)(?: on| by)?',
        'submission deadline': r'(?:please )?(?:submit|file|upload)(?: (?:your |the |an? )?(?:papers?|abstracts?|proposals?|applications?|manuscripts?|entries|entry))? by|(?:(?:abstract|paper|proposal|manuscript) )?submissions? (?:deadline|cutoff|due date|closing date)(?: (?:is|on|is on))?|(?:(?:abstract|paper|proposal|manuscript) )?submissions? (?:close|closes|due|are due|is due)(?: on| by)?|(?:papers?|abstracts?|proposals?|manuscripts?|entries) (?:due|are due|is due)(?: on| by)?'
    }
    
    # Check if the normalized prefix matches any of the defined patterns
    for role, pattern in patterns.items():
        if re.fullmatch(pattern, normalized_prefix):
            return role
    
    # Return an empty string if no match is found
    return ''


def deadline_line(line):
    normalized_prefix = line.strip().lower()
    
    match = re.fullmatch(r'(.+?)(?:\s*:\s*|\s+)(\d{4}-\d{2}-\d{2})(?:\.?)', normalized_prefix)
    if match:
        prefix, day = match.groups()
        role = prefix_role(' '.join(prefix.split()))
        if not role:
            return None
        try:
            date.fromisoformat(day)
            return (role, day)
        except ValueError:
            return None
    else:
        return None


def announced_line(text):
    pattern = r'(?P<issuer>\w+) announces (?P<title>.+?) on (?P<day>\d{4}-\d{2}-\d{2})\.'
    match = re.fullmatch(pattern, text)
    if match:
        return (match.group('issuer'), match.group('title'), match.group('day'))
    else:
        return None


def announced_facts(text):
    facts = None
    for line in text.splitlines():
        line = line.strip()
        if not line or deadline_line(line):
            continue
        new = announced_line(line)
        if facts or not new:
            return None
        try:
            date.fromisoformat(new[2])
        except ValueError:
            return None
        facts = new
    return facts


def role_receipt(uid, filename, role, source_day, active_day):
    return {
        "id": uid,
        "source": filename,
        "decision": "review",
        "date": active_day,
        "date_role": role,
        "observed_date": source_day,
        "reason": f"{role} observed on {source_day}"
    }
