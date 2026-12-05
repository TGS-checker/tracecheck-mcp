"""Every file server.py reads next to itself must be copied into the image (0.7.4 hotfix: glama.json was missing live)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_dockerfile_copies_every_file_server_reads_at_runtime():
    src = (ROOT / "server.py").read_text(encoding="utf-8")
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = " ".join(l for l in docker.splitlines() if l.startswith("COPY "))
    names = set(re.findall(r'Path\(__file__\)\.with_name\("([^"]+)"\)', src))
    assert "glama.json" in names
    for name in sorted(names):
        assert name in copied, f"Dockerfile does not COPY {name}, so that path would 404 live"
