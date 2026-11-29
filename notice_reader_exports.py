import os
import hashlib
import json
import re

def filled(text):
    if any(c.isprintable() for c in text):
        return text
    else:
        return "none"

def section_roles(heading, quote):
    # Casefold both inputs
    heading = heading.lower()
    quote = quote.lower()

    # Start empty set
    roles = set()

    # Add finding only for headings containing results, findings, outcomes or conclusion
    if 'results' in heading or 'findings' in heading or 'outcomes' in heading or 'conclusion' in heading:
        roles.add('finding')

    # Add follow-up only if heading contains next steps, homework or next reading, or if the quote starts with one of "reading for next", "read for next", "read the assigned", "homework for", "for next class"
    if 'next steps' in heading or 'homework' in heading or 'next reading' in heading or (quote.startswith("reading for next") or quote.startswith("read for next") or quote.startswith("read the assigned") or quote.startswith("homework for") or quote.startswith("for next class")):
        roles.add('follow-up')

    # Add limitation only if heading contains limitation
    if 'limitation' in heading:
        roles.add('limitation')

    if observed_numeric(quote) and (measured_outcome(quote) or outcome_words(quote)):
        roles.add('finding')
    return roles

def refresh_missing(card, classify):
    # Combine classification of every section using its heading
    combined_classifications = {role for section_evidence in card['section_evidence'] for role in classify(section_evidence['heading'], section_evidence['quote'])}
    
    # Combine classification of every evidence quote using the empty heading
    combined_classifications.update({role for evidence in card['evidence'] for role in classify('', evidence['quote'])})
    
    # Filter the old missing list, keeping its order and only removing role names in the combined classifications
    card['missing'] = [role for role in card['missing'] if role not in combined_classifications]

def permitted_tree(value, allowed):
    if isinstance(value, str):
        return allowed(value)
    elif isinstance(value, list):
        return all(permitted_tree(item, allowed) for item in value)
    elif isinstance(value, dict):
        return all(allowed(key) and permitted_tree(value[key], allowed) for key in value)
    else:
        return True

def reusable_records(pairs, permitted, allowed):
    result = []
    for location, value in pairs:
        # Skip if value is not a dict
        if not isinstance(value, dict):
            continue
        
        
        # Skip if allowed(location) is false
        if not allowed(location):
            continue
        
        # Skip if permitted(value, allowed) is false
        if not permitted(value, allowed):
            continue
        
        # Append {"locator":location,"record":value} to the result only after all guards
        result.append({"locator": location, "record": value})
        
        # Limit the number of records to 200
        if len(result) >= 200:
            break
    
    return result

def safe_note(data, approved):
    # Compute SHA256 hex digest
    digest = hashlib.sha256(data).hexdigest()
    
    # Decode exact text and obtain lines using splitlines()
    lines = data.decode('utf-8').splitlines()
    
    # Check if more than 200 lines
    if len(lines) > 200:
        return {'sha256': digest, 'mode': "index only"}
    
    # Check if all lines pass approved(line)
    for line in lines:
        if not approved(line):
            return {'sha256': digest, 'mode': "redacted", 'text': '\n'.join([line for line in lines if approved(line)])}
    
    return {'sha256': digest, 'mode': "original", 'text': data.decode('utf-8')}

def collect_exports(inventory):
    notes = {}
    biblio = {}

    for item in inventory:
        if '_note' in item:
            note_data = item.pop('_note')
            notes[item['source']] = note_data

        if '_records' in item:
            records_data = item.pop('_records')
            biblio[item['source']] = records_data

    return {'notes': notes, 'bibliographies': biblio}

def write_archive(output, archive, atomic_text):
    with atomic_text(output / 'reading_archive.json', 'w', encoding='utf-8') as f:
        json.dump(archive, f, ensure_ascii=False, indent=2)

def approved_line(text, excluded, strip_role, contact):
    if excluded("", text):
        return False
    
    if strip_role(text) != text:
        return False
    
    if contact(text):
        return False
    
    # Check for embedded HTML or markdown links/images (including reference links)
    if re.search(r'<[^>]*>', text):
        return False
    
    # Check for command-like fenced code
    if re.match(r'`{3}.*?`{3}', text):
        return False
    
    # Check for indented code
    if re.match(r'^\s+.*$', text):
        return False
    
    return True

def grouped_evidence(rows):
    seen = set()
    result = []
    
    for row in rows:
        if (row['locator'], row['quote']) not in seen:
            seen.add((row['locator'], row['quote']))
            result.append(row)
    
    return result

def bounded_bytes(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as file:
        data = file.read(1048577)
        if len(data) > 1048576:
            raise ValueError("Byte count exceeds 1048576")
        return data

def plain_value(s):
    return len(s) <= 1200 and not any(substring in s for substring in [']', '[', '][', ']:', '<>', '`', '~'])

def is_record_pointer(pointer):
    components = pointer.split('/')
    if "withheld-field" in components:
        return False
    if digit_count(components) != 1 or not components[-1].isdigit():
        return False
    return True

def observed_numeric(text):
    text = text.lower()
    if not any(char.isdigit() for char in text) or '?' in text:
        return False
    for word in ['will ', 'plan to ', 'aim to ', 'hypothesis', 'target of ', 'might ']:
        if word in text:
            return False
    return True

def measured_outcome(sentence):
    # Casefold the text
    sentence = sentence.lower()
    
    # Define patterns for numeric outcomes and comparative cues
    outcome_pattern = r'\d+ vs \d+'
    cue_pattern = r'compared|versus|against baseline|relative to|compared with|outperformed|improvement'
    
    # Check if there is a match for either pattern in the sentence
    return bool(re.search(outcome_pattern, sentence) or re.search(cue_pattern, sentence))

def digit_count(words):
    return sum(1 for word in words if word.isdigit())

def outcome_words(text):
    # Convert text to lowercase for case-insensitive matching
    text_lower = text.lower()
    
    # List of words/phrases to search for
    keywords = [
        "improv",
        "outperform",
        "outperforming",
        "better than",
        "higher than",
        "lower than",
        "error reduction",
        "accuracy gain",
        "reduced",
        "reduction",
        "gain over",
        "gain in",
        "gains over",
        "advantage over",
        "lift over"
    ]
    
    # Create a regular expression pattern from the list of keywords
    keyword_pattern = re.compile("|".join(keywords))
    
    # Search for any of the keywords in the text
    if keyword_pattern.search(text_lower):
        return True
    else:
        return False

def missing_label(roles):
    if not roles:
        return "All tracked roles were tagged."
    else:
        return f"Not automatically tagged; check the source: {', '.join(roles)}"

def snapshot_id(source, note):
    # Convert the JSON list to a string without spaces for the filename stem
    filename_stem = json.dumps([source, note], sort_keys=True, ensure_ascii=False)
    
    # Encode the filename stem in UTF-8
    encoded_filename_stem = filename_stem.encode('utf-8')
    
    # Compute the SHA-256 hash of the encoded filename stem
    sha256_hash = hashlib.sha256(encoded_filename_stem).hexdigest()
    
    return sha256_hash.lower()

def ensure_directory(parent):
    # Ensure the parent exists
    if not parent.exists():
        raise FileNotFoundError(f"Parent directory {parent} does not exist")
    
    # Create the note_history directory under the parent with mode 0o700 and exist_ok=True
    child_path = parent / "reading_history"
    child_path.mkdir(mode=0o700, exist_ok=True)

    # Check if the child is a symbolic link or not a directory
    if child_path.is_symlink() or not child_path.is_dir():
        raise OSError(f"{child_path} is either a symlink or not a directory")

    return child_path

def write_note_history(output, notes, atomic_text, identify):
    note_history_dir = ensure_directory(output)

    for source, note in notes.items():
        filename = identify(source, note) + ".json"
        file_path = note_history_dir / filename
        
        if file_path.is_symlink() or file_path.exists():
            continue
        
        with atomic_text(file_path, 'w', encoding='utf-8') as f:
            json.dump({"source": source, "snapshot": note}, f, ensure_ascii=False, indent=2)
