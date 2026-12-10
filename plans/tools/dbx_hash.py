"""Print the Dropbox content hash of each file named (Dropbox's own algorithm: the SHA-256 of the SHA-256s of its 4 MiB
blocks), one a line, beside the file's position in the arguments, never its name. Compare it with the content_hash the
Dropbox connector gives for the same file (get_file_metadata, or download_link's result) after a download.

usage: python3 -I -B plans/tools/dbx_hash.py <file> [<file> ...]"""
import hashlib
import sys


def dbx_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(4 * 1024 * 1024)
            if not b:
                break
            h.update(hashlib.sha256(b).digest())
    return h.hexdigest()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__.split("\n\n")[-1])
    for i, p in enumerate(sys.argv[1:], 1):
        print(i, dbx_hash(p))
