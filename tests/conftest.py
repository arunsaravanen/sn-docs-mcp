import subprocess
from pathlib import Path

import pytest

from sn_docs_mcp.config import Config

GIT_ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]

ESM = "markdown/employee-service-management"


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", *GIT_ID, *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return r.stdout


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def topic(title, description, release, topic_type, body, canonical=None) -> str:
    lines = [
        "---",
        f'title: "{title}"',
        f'description: "{description}"',
        "locale: en-US",
        f"release: {release}",
        f"topic_type: {topic_type}",
    ]
    if canonical:
        lines.append(f"canonical_url: {canonical}")
    lines += ["---", "", body, ""]
    return "\n".join(lines)


RESERVE = f"{ESM}/workplace-reservation-management/reserve-workplace-items.md"
OVERVIEW = f"{ESM}/workplace-reservation-management/wsd-reservation-mgmt-ovw.md"
MOBILE = f"{ESM}/workplace-agent-for-mobile/use-workplace-agent-mobile.md"
BROKEN = "markdown/now-platform/broken.md"
DELTA_WSD = (
    "markdown/delta-zurich-brazil/"
    "brazil-zurich-servicenowottoforworkplaceservicedeliverywsd-release-notes.md"
)
DELTA_LSD = (
    "markdown/delta-zurich-brazil/brazil-zurich-legalservicedelivery-release-notes.md"
)


def _delta(title: str, row: str) -> str:
    return topic(
        title,
        "Changes between releases.",
        "brazil",
        "reference",
        "<table>\n<tr><th>Area</th><th>Change</th></tr>\n"
        f"<tr><td>{row}</td><td>Updated in this release.</td></tr>\n</table>",
    )


@pytest.fixture
def docs_upstream(tmp_path) -> Path:
    up = tmp_path / "upstream"
    up.mkdir()
    git(up, "init", "-q", "-b", "zurich")
    write(
        up,
        RESERVE,
        topic(
            "Reserve workplace items",
            "Book desks and rooms.",
            "zurich",
            "task",
            "Select an item and choose Reserve to book it.",
        ),
    )
    git(up, "add", "-A")
    git(up, "commit", "-q", "-m", "zurich docs")
    git(up, "checkout", "-q", "-b", "brazil")
    write(
        up,
        RESERVE,
        topic(
            "Reserve workplace items",
            "Book desks, rooms and equipment for yourself or others.",
            "brazil",
            "task",
            "Reserve items for a colleague using On behalf of in the form.",
            canonical="https://example.invalid/docs/reserve-workplace-items.html",
        ),
    )
    write(
        up,
        OVERVIEW,
        topic(
            "Workplace reservation management overview",
            "How reservations work.",
            "brazil",
            "concept",
            "Reservations tie users to spaces and items.",
        ),
    )
    write(
        up,
        MOBILE,
        topic(
            "Use the workplace agent on mobile",
            "Mobile agent basics.",
            "brazil",
            "concept",
            "The agent can book on behalf of a requester once.",
        ),
    )
    write(up, BROKEN, "# Broken topic\n\nNo front matter here.\n")
    write(up, DELTA_WSD, _delta("Workplace delta", "Reservation changes"))
    write(up, DELTA_LSD, _delta("Legal delta", "Matter intake changes"))
    git(up, "add", "-A")
    git(up, "commit", "-q", "-m", "brazil docs")
    for extra in ("main", "store"):
        git(up, "checkout", "-q", "-b", extra, "zurich")
        write(up, f"{extra}.txt", f"{extra}\n")
        git(up, "add", "-A")
        git(up, "commit", "-q", "-m", f"{extra} branch")
    git(up, "checkout", "-q", "brazil")
    return up


@pytest.fixture
def docs_repo(tmp_path, docs_upstream) -> Path:
    clone = tmp_path / "docs"
    subprocess.run(
        ["git", "clone", "-q", "-b", "brazil", str(docs_upstream), str(clone)],
        check=True, capture_output=True,
    )
    git(clone, "fetch", "-q", "origin")
    return clone


@pytest.fixture
def notes_dir(tmp_path) -> Path:
    root = tmp_path / "notes"
    write(
        root,
        "wsd/reservable-module.md",
        "---\n"
        'title: "Reservable module basics"\n'
        "product: wsd\n"
        "type: concept\n"
        "release: brazil\n"
        "public: false\n"
        "sources:\n"
        "  - https://example.invalid/docs/reservable-module.html\n"
        "updated: 2026-12-01\n"
        "---\n\n## What it is\n\nA made-up note.\n",
    )
    write(
        root,
        "wsd/broken.md",
        "---\ntitle: bad: value: here\nsources: [unclosed\n---\n\nBody.\n",
    )
    return root


@pytest.fixture
def products_tsv(tmp_path) -> Path:
    p = tmp_path / "products.tsv"
    p.write_text(
        "key\tdocs_globs\tstore_globs\tdelta_glob\n"
        "wsd\temployee-service-management/workplace-reservation-management "
        "employee-service-management/workplace-agent-for-mobile\t-\t*workplace*\n"
        "lsd\temployee-service-management/legal-*.md\t-\t*legal*\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def cfg(tmp_path, docs_repo, notes_dir, products_tsv) -> Config:
    return Config(
        docs_dir=docs_repo,
        cache_dir=tmp_path / "cache",
        products_path=products_tsv,
        notes_dir=notes_dir,
    )
