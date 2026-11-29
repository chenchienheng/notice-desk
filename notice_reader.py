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

import re

PDF_REASON = "PDF format is unsupported. No passages were read from this file."
_PDF_HEADER = re.compile(rb"%PDF-[0-9]+\.[0-9]+[ \t]*(?:\r\n?|\n)")
_PDF_OBJECT = re.compile(rb"(?<!\S)[0-9]+\s+[0-9]+\s+obj\b")
_PDF_END_OBJECT = re.compile(rb"(?<![A-Za-z0-9])endobj\b")


class UnsupportedPDF(ValueError):
    pass


def is_pdf(data):
    # A versioned header plus a complete indirect object identifies the
    # container without decoding its streams. Header and EOF examples alone
    # also appear in ordinary text.
    start = 3 if data.startswith(b'\xef\xbb\xbf') else 0
    while start < min(len(data), 1024) and data[start] in b' \t\r\n':
        start += 1
    header = _PDF_HEADER.match(data, start)
    if header is None:
        return False
    first_object = _PDF_OBJECT.search(data, header.end())
    return first_object is not None and _PDF_END_OBJECT.search(data, first_object.end()) is not None


def decode_plain(data):
    if is_pdf(data):
        raise UnsupportedPDF(PDF_REASON)
    return data.decode('utf-8-sig', errors='replace').replace('\r\n', '\n').replace('\r', '\n')


def read_content(file_path):
    if not isinstance(file_path, (str, Path)):
        return ''
    file_path = Path(file_path)
    if file_path.suffix in ['.txt', '.md']:
        return decode_plain(file_path.read_bytes()).strip()
    if file_path.suffix in ['.eml']:
        return read_mail(file_path)
    if file_path.suffix in ['.html', '.htm']:
        return read_html(file_path)
    return ''
import json
import os
import sqlite3
import re
from datetime import datetime
from typing import List, Dict
