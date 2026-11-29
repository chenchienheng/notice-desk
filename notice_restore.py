from pathlib import Path
import os
import sys
from notice_desk import run_published

def separate_directories(a, b):
    # Resolve both paths to absolute paths
    abs_a = a.resolve()
    abs_b = b.resolve()

    # Check if the paths are equal
    if abs_a == abs_b:
        return False

    # Refuse either path being relative_to the other or equal
    if abs_a.is_relative_to(abs_b) or abs_b.is_relative_to(abs_a):
        return False

    # If all checks pass, the paths are separate trees
    return True

def usable_places(inbox, output):
    return os.path.isdir(inbox) and os.path.isfile(os.path.join(output, "state.sqlite"))

def valid_paths(inbox, output):
    return usable_places(inbox, output) and separate_directories(Path(inbox), Path(output))

def confirm(inbox, output, uid, issuer, title, cancel_ref):
    # Assuming run_published is defined elsewhere
    return run_published(inbox, output, uid, issuer, title, cancel_ref)

def main(argv):
    # Check if the correct number of arguments is provided
    if len(argv) != 6:
        print("Usage: python3 notice_restore.py inbox output uid issuer title ref")
        return 2

    # Extract the required arguments from argv
    inbox = argv[0]
    output = argv[1]
    uid = argv[2]
    issuer = argv[3]
    title = argv[4]
    ref = argv[5]

    # Call valid_paths function to check if paths are valid
    if not valid_paths(inbox, output):
        print("Path error")
        return 2

    # Call confirm function to get user confirmation
    if confirm(*argv):
        return 0
    else:
        print("Declined")
        return 1

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
