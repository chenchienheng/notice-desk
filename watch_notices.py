import os
import ctypes
import subprocess
import select
import struct
import stat
import time
import json
import sys
import datetime
from pathlib import Path

libc = ctypes.CDLL(None, use_errno=True)

import pathlib

def prepare_inbox(inbox: pathlib.Path, resuming: bool):
    if resuming:
        if not inbox.is_dir():
            raise FileNotFoundError(f"Expected {inbox} to be a directory")
    else:
        inbox.mkdir(parents=True, exist_ok=True)

IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_DELETE = 0x00000200
IN_Q_OVERFLOW = 0x00004000
IN_ISDIR = 0x40000000
INOTIFY_EVENT = struct.Struct("=iIII")

def watch_mask():
    return IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_DELETE

def one_signature(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISREG(info.st_mode):
        return (str(path), info.st_mtime_ns, info.st_size, info.st_dev,
                info.st_ino, info.st_ctime_ns)
    return None

def sorted_present(values):
    return [value for value in values if value is not None]

def measures(directory, metric):
    return (metric(child) for child in directory.iterdir())

def resume_state(out):
    return os.path.exists(os.path.join(out, 'state.sqlite'))

def available_signature(inbox, last_good, signature):
    try:
        return signature(inbox)
    except FileNotFoundError:
        return last_good

def open_watch(path):
    fd = libc.inotify_init1(os.O_NONBLOCK)
    if fd < 0:
        raise OSError(f"Failed to initialize inotify: {os.strerror(libc.errno)}")
    
    wd = libc.inotify_add_watch(fd, os.fsencode(path), watch_mask())
    if wd < 0:
        raise OSError(f"Failed to add watch: {os.strerror(libc.errno)}")
    
    return fd

def get_current_signature(inbox):
    return sorted(sorted_present(measures(inbox, one_signature)))

def log_interrupted(out, reason, timestamp):
    with open(out / 'wake.jsonl', 'a') as file:
        file.write(json.dumps({'phase': 'interrupted', 'reason': reason, 'time': timestamp}) + '\n')

def process(inbox, out, reason):
    with open(out / "wake.jsonl", "a") as f:
        f.write(json.dumps({"reason": reason, "phase": "start", "ts": datetime.datetime.now(datetime.timezone.utc).isoformat()}) + "\n")
    
    try:
        result = subprocess.run([sys.executable, Path(__file__).with_name("notice_desk.py"), inbox, out], capture_output=True, text=True)
    except KeyboardInterrupt:
        log_interrupted(out, reason, datetime.datetime.now(datetime.timezone.utc).isoformat())
        raise
    
    with open(out / "wake.jsonl", "a") as f:
        f.write(json.dumps({"phase": "end", "returncode": result.returncode, "reason": reason, "time": datetime.datetime.now(datetime.timezone.utc).isoformat()}) + "\n")
    
    return result.returncode == 0

def recorded_input_was_written(events, known_names):
    # The kernel pads each name to the length stored in the inotify header.
    offset = 0
    while offset < len(events):
        _, mask, _, name_length = INOTIFY_EVENT.unpack_from(events, offset)
        offset += INOTIFY_EVENT.size
        name = events[offset:offset + name_length].rstrip(b"\0")
        offset += name_length
        if mask & IN_Q_OVERFLOW:
            return True
        if (not mask & IN_ISDIR and mask & (IN_CLOSE_WRITE | IN_MOVED_TO)
                and name in known_names):
            return True
    return False

def wait_for_change(fd, known_names=None):
    if not select.select([fd], [], [], 30)[0]:
        return "recovery_scan"
    force_scan = False
    while True:
        try:
            events = os.read(fd, 65536)
        except BlockingIOError:
            return "input_write" if force_scan else "filesystem"
        if known_names is not None and not force_scan:
            force_scan = recorded_input_was_written(events, known_names)

MAX_COVERAGE_BYTES = 4 * 1024 * 1024

def brief_stamp(path):
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_COVERAGE_BYTES:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

def show_files_read(path, before):
    current = brief_stamp(path)
    if current is None or current == before:
        return
    try:
        with path.open("rb") as source:
            data = source.read(MAX_COVERAGE_BYTES + 1)
        if len(data) > MAX_COVERAGE_BYTES:
            return
        coverage = json.loads(data)["coverage"]
        read, seen = coverage["files_read"], coverage["files_seen"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return
    if type(read) is int and type(seen) is int and 0 <= read <= seen:
        print(f"Files read: {read} of {seen}", file=sys.stderr)

def show_scan_success(inbox, out, first_success, resuming, empty_inbox, before):
    if first_success:
        if resuming:
            print(f"Resumed with saved state in: {out.absolute()}", file=sys.stderr)
        if empty_inbox:
            waiting = "a notice" if resuming else "your first notice"
            print(f"Ready. Waiting for {waiting}.", file=sys.stderr)
        else:
            print("Ready.", file=sys.stderr)
        print(f"Copy a UTF-8 .txt or .md file into: {inbox.absolute()}", file=sys.stderr)
    show_files_read(out / "reading_brief.json", before)
    brief = out.absolute() / "reading_brief.md"
    if brief.is_file():
        print(f"Scan complete. Open the reading brief: {brief}", file=sys.stderr, flush=True)
    else:
        print(f"Scan finished without a reading brief at: {brief}", file=sys.stderr, flush=True)

def run_watch(inbox, out):
    resuming = resume_state(out)
    terminal = sys.stderr.isatty()
    try:
        prepare_inbox(inbox, resuming)
    except FileNotFoundError:
        if not terminal or not resuming:
            raise
        raise SystemExit(f"Cannot resume. The original inbox directory is missing at: {inbox.absolute()}\n"
                         f"Reconnect the original inbox and the saved output folder ({out.absolute()}), "
                         "then start the watcher again.") from None
    os.makedirs(out, exist_ok=True)
    fd = open_watch(inbox)
    last_good = None
    reason = 'startup'
    first_success = True
    last_failed = None
    try:
        if terminal:
            print(f"Watching inbox: {inbox.absolute()}\nRunning startup scan. Press Ctrl-C to stop.", file=sys.stderr, flush=True)
        while True:
            sig = available_signature(inbox, last_good, get_current_signature)
            if sig != last_good:
                before = brief_stamp(out / "reading_brief.json") if terminal else None
                if process(inbox, out, reason):
                    last_good = sig
                    if terminal:
                        show_scan_success(inbox, out, first_success, resuming, not sig, before)
                    first_success = False
                    last_failed = None
                elif terminal and sig != last_failed:
                    print(f"Scan failed. The watcher will retry. Any existing brief may be out of date. "
                          f"See: {out.absolute() / 'wake.jsonl'}", file=sys.stderr, flush=True)
                    last_failed = sig
            known_names = {os.fsencode(Path(entry[0]).name) for entry in sig or ()}
            reason = wait_for_change(fd, known_names)
            if reason == "input_write":
                # A write may preserve the entire stat signature or arrive during a scan.
                last_good = None
                reason = "filesystem"
    except KeyboardInterrupt:
        pass
    finally:
        os.close(fd)

if __name__ == "__main__":
    inbox = Path(sys.argv[1])
    output = Path(sys.argv[2])
    run_watch(inbox, output)
