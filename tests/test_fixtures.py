import subprocess


def test_origin_refs_exist(docs_repo):
    for ref in ("origin/brazil", "origin/zurich"):
        r = subprocess.run(
            ["git", "-C", str(docs_repo), "rev-parse", "--verify", ref],
            capture_output=True, text=True,
        )
        assert r.returncode == 0, r.stderr
    branch = subprocess.run(
        ["git", "-C", str(docs_repo), "branch", "--show-current"],
        capture_output=True, text=True,
    ).stdout.strip()
    assert branch == "brazil"
