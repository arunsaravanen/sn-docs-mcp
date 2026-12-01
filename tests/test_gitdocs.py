import subprocess

import pytest

from conftest import RESERVE, DELTA_WSD, DELTA_LSD, git
from sn_docs_mcp import gitdocs
from sn_docs_mcp.gitdocs import DocsError


def test_resolve_ref_prefers_origin(docs_repo):
    assert gitdocs.resolve_ref(docs_repo, "brazil") == "origin/brazil"


def test_resolve_ref_unknown(docs_repo):
    assert gitdocs.resolve_ref(docs_repo, "tokyo") is None


def test_resolve_ref_local_only(docs_repo):
    git(docs_repo, "branch", "localonly", "brazil")
    assert gitdocs.resolve_ref(docs_repo, "localonly") == "localonly"


def test_list_families(docs_repo):
    fams = gitdocs.list_families(docs_repo)
    assert [f.name for f in fams] == ["brazil", "main", "store", "zurich"]
    assert all(len(f.commit) == 40 for f in fams)
    assert all(f.ref.startswith("origin/") for f in fams)
    assert all("T" in f.date for f in fams)


def test_release_families_excludes_noise(docs_repo):
    assert [f.name for f in gitdocs.release_families(docs_repo)] == ["brazil", "zurich"]


def test_list_families_adds_local_only(docs_repo):
    git(docs_repo, "branch", "australia", "brazil")
    names = [f.name for f in gitdocs.list_families(docs_repo)]
    assert names == ["australia", "brazil", "main", "store", "zurich"]


def test_iter_markdown_reads_all(docs_repo, docs_upstream):
    listing = git(docs_upstream, "ls-tree", "-r", "--name-only", "brazil", "--", "markdown")
    expected = [p for p in listing.splitlines() if p.endswith(".md")]
    got = dict(gitdocs.iter_markdown(docs_repo, "origin/brazil"))
    assert len(got) == len(expected) > 0
    assert got[RESERVE].startswith("---")


def test_iter_markdown_closes_cleanly(docs_repo):
    it = gitdocs.iter_markdown(docs_repo, "origin/brazil")
    path, text = next(it)
    assert path.endswith(".md") and text
    it.close()
    assert it.gi_frame is None


def test_read_file(docs_repo):
    assert "On behalf of" in gitdocs.read_file(docs_repo, "origin/brazil", RESERVE)


def test_read_file_missing(docs_repo):
    assert gitdocs.read_file(docs_repo, "origin/brazil", "markdown/nope.md") is None


def test_list_dir_delta(docs_repo):
    names = gitdocs.list_dir(docs_repo, "origin/brazil", "markdown/delta-zurich-brazil")
    assert DELTA_WSD.rsplit("/", 1)[1] in names
    assert DELTA_LSD.rsplit("/", 1)[1] in names
    assert len(names) == 2


def test_commit_of(docs_repo):
    assert len(gitdocs.commit_of(docs_repo, "origin/brazil")) == 40


def test_missing_clone_raises(tmp_path):
    with pytest.raises(DocsError) as e:
        gitdocs.list_families(tmp_path / "nope")
    assert "Docs clone not found at" in str(e.value)
    assert "SN_DOCS" in str(e.value)


def test_not_a_repo_raises(tmp_path):
    with pytest.raises(DocsError):
        gitdocs.resolve_ref(tmp_path, "brazil")
