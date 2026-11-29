from notice_review import has_month_day
from notice_reader import read_content, UnsupportedPDF
import re

def mail_urls(text):
    return set(re.findall('https?://\\S+', text))
from html.parser import HTMLParser

class CanonicalURLParser(HTMLParser):

    def __init__(self):
        super().__init__()
        self.canonical_urls = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'link' and 'rel' in attrs and ('canonical' in attrs['rel']):
            href = attrs.get('href', '')
            if href.startswith(('http://', 'https://')):
                self.canonical_urls.add(href)

def canonical(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as file:
        content = file.read()
        parser = CanonicalURLParser()
        parser.feed(content)
        return next(iter(parser.canonical_urls), None) if len(parser.canonical_urls) == 1 else None

def matching_pages(mail_text, directory):
    matches = []
    for path in Path(directory).glob('*.html'):
        canonical_url = canonical(path)
        if canonical_url and canonical_url in mail_urls(mail_text):
            matches.append((canonical_url, path))
    return matches
import re
from pathlib import Path

def linked_page(mail_text, directory):
    matches = matching_pages(mail_text, directory)
    if len(matches) == 1:
        return matches[0]
    else:
        return (None, None)
import os
from pathlib import Path
import hashlib

def records(inbox):
    for path in sorted(Path(inbox).iterdir()):
        if not path.is_file():
            continue
        if path.suffix in ('.txt', '.md'):
            try:
                content = read_content(path)
            except UnsupportedPDF as error:
                yield (path.stem, path.name, '', str(error))
            else:
                yield (path.stem, path.name, content, None)
        elif path.suffix == '.eml':
            mail_text = read_content(path)
            exact_url, html_path = linked_page(mail_text, inbox)
            if exact_url:
                stable_uid = hashlib.sha256(exact_url.encode()).hexdigest()
                official_text = read_content(html_path)
                yield (stable_uid, path.name + ' + ' + html_path.name, official_text, None)
            else:
                yield (path.stem, path.name, '', 'missing or ambiguous public source URL')
import re

def dates(path):
    try:
        content = read_content(path)
    except UnsupportedPDF:
        return {'source_file': path.name, 'excerpts': []}
    excerpts = []
    for line in content.split('\n'):
        if re.search('\\b\\d{4}-\\d{2}-\\d{2}\\b', line) or has_month_day(line):
            excerpts.append(line)
    return {'source_file': path.name, 'excerpts': excerpts[:12]}
