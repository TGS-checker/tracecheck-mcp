"""Check call log lines against the 0.6.0 allowlist (and optional canary strings).

Usage: python scripts/check_log_line.py <file with log lines | -> [--canary TEXT ...]
Exit 0 when every call line passes: only allowlisted fields, every value in its allowed shape, no canary text.
Prints field names and line numbers only, never values."""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TRACECHECK_DATA_DIR", os.path.join(os.environ.get("TMPDIR", "/tmp"), "tracecheck-check-log-line"))
import server  # noqa: E402


def main(argv):
    args, canaries = [], []
    it = iter(argv)
    for a in it:
        if a == "--canary":
            canaries.append(next(it).lower())
        else:
            args.append(a)
    text = sys.stdin.read() if not args or args[0] == "-" else pathlib.Path(args[0]).read_text()
    bad, n = 0, 0
    marker = server.log_line_prefix("call") + " "
    for no, raw in enumerate(text.splitlines(), start=1):
        if marker not in raw:
            continue
        n += 1
        entry = json.loads(raw.split(marker, 1)[1])
        problems = sorted(k for k in entry if k not in server.LOG_FIELDS)
        checked = server.validate_log_entry(entry)
        problems += [k for k in checked.get("log_dropped", []) if k not in problems]
        if entry.get("log_dropped"):
            problems.append("log_dropped present")
        body = json.dumps({k: v for k, v in entry.items() if k != "agent_name"}).lower()
        problems += [f"canary #{i + 1}" for i, c in enumerate(canaries) if c in body]
        if problems:
            bad += 1
            print(f"line {no}: FAIL {', '.join(problems)}")
        else:
            print(f"line {no}: ok (schema {entry.get('schema_version')}, {len(entry)} fields)")
    if not n:
        print("no call log lines found")
        return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
