from sn_docs_mcp.topic import has_term, link_for, parse_topic, strip_html, passages

BASE = "https://github.com/ServiceNow/ServiceNowDocs/blob"


def _doc(extra="", title='"Reserve workplace items"'):
    return (
        "---\n"
        f"title: {title}\n"
        "description: Book desks.\n"
        "release: brazil\n"
        "topic_type: task\n"
        f"{extra}"
        "---\n\nSelect an item.\n"
    )


def test_parse_front_matter():
    t = parse_topic(
        "markdown/a/b.md",
        _doc("canonical_url: https://example.invalid/x.html\n"),
        "brazil",
    )
    assert t.title == "Reserve workplace items"
    assert t.topic_type == "task"
    assert t.description == "Book desks."
    assert t.release == "brazil"
    assert t.link == "https://example.invalid/x.html"


def test_link_fallback_github():
    t = parse_topic("markdown/a/b.md", _doc(), "zurich")
    assert t.link == f"{BASE}/zurich/markdown/a/b.md"
    assert link_for({}, "zurich", "markdown/a/b.md") == f"{BASE}/zurich/markdown/a/b.md"


def test_no_front_matter_uses_heading():
    t = parse_topic("markdown/now-platform/broken.md", "# Broken topic\n\nNo front matter.\n", "brazil")
    assert t.title == "Broken topic"
    assert t.topic_type == ""
    assert "No front matter" in t.body


def test_bad_yaml_falls_back():
    text = "---\ntitle: bad: value: here\nx: [unclosed\n---\n\n# Heading title\n\nBody.\n"
    t = parse_topic("markdown/a/b.md", text, "brazil")
    assert t.title == "Heading title"
    assert "Body." in t.body


def test_title_falls_back_to_stem():
    t = parse_topic("markdown/a/my-topic.md", "Just text.\n", "brazil")
    assert t.title == "my-topic"


def test_title_unescapes():
    t = parse_topic("markdown/a/b.md", _doc(title=r'"Use \\(Beta\\) my\\_item"'), "brazil")
    assert t.title == "Use (Beta) my_item"


def test_strip_html():
    out = strip_html("<td>\n\nZurich\n\n</td>")
    assert "Zurich" in out
    assert "<" not in out


def test_strip_html_collapses_blank_runs():
    assert "\n\n\n" not in strip_html("a\n\n\n\n<p></p>\n\n\nb")


def test_body_excludes_front_matter():
    t = parse_topic("markdown/a/b.md", _doc(), "brazil")
    assert "topic_type" not in t.body
    assert not t.body.startswith("---")
    assert t.body.strip() == "Select an item."


def test_invalid_date_falls_back():
    text = "---\ntitle: T\nrelease: 2026-13-45\n---\n\n# Heading title\n\nBody.\n"
    t = parse_topic("markdown/a/b.md", text, "brazil")
    assert t.title == "Heading title"


def test_strip_html_cells_do_not_glue():
    out = strip_html("<tr><td>Area</td><td>Change</td></tr>")
    assert out == "Area | Change"


def test_strip_html_paragraphs_do_not_glue():
    out = strip_html("<p>one</p><p>two</p>")
    assert "onetwo" not in out
    assert out.split() == ["one", "two"]


def test_strip_html_br_and_inline_tags():
    assert strip_html("one<br>two").split("\n") == ["one", "two"]
    assert strip_html("a<b>b</b>c<span>d</span>") == "a b c d"
    assert strip_html("x   <i>y</i>  z") == "x y z"


def test_passages_keeps_matching_parts_with_their_neighbours():
    body = "\n\n".join(["Intro", "## Limits", "The upload limit is 5 files.", "After", *["Filler text"] * 50])
    assert passages(body, ["upload"], 200) == "[...]\n\n## Limits\n\nThe upload limit is 5 files.\n\nAfter"
    assert passages(body, ["zzz"], 200) == ""
    assert len(passages(body, ["filler"], 200)) <= 210


def test_link_has_no_markdown_escapes():
    assert link_for({"canonical_url": "https://example.invalid/a\\_b.html"}, "brazil", "x.md") == (
        "https://example.invalid/a_b.html"
    )


def test_passages_reads_inside_a_long_table():
    table = "\n".join(["Name | Value", *[f"row{i} | filler" for i in range(100)], "timeout | 30", "last | x"])
    found = passages(f"Intro\n\n{table}", ["timeout"], 200)
    assert "Name | Value" in found and "timeout | 30" in found
    assert len(found) < 250


def test_has_term_matches_singular_and_plural():
    assert has_term("the limit applies", "limits") and has_term("a policy", "policies")
    assert not has_term("acces", "access")
