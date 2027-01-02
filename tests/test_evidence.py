from dataclasses import replace
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from src import canon, context, evidence
from tests.test_canon import doc, grant, setup


MICRO = Path(__file__).parent / "fixtures" / "micro"


def test_full_packet_matches_approved_ranges_and_not_excluded_sources():
    approved = canon.resolve(MICRO)
    packet = context.full_context(approved, "What does the signal mean?")
    assert packet.status == "ok"
    assert packet.text is not None
    assert "Question:\n\n```\nWhat does the signal mean?\n```\n" in packet.text
    assert f"Continuity: {approved.continuity}" in packet.text
    assert f"Snapshot: {approved.snapshot}" in packet.text
    assert "Coverage warning:" in packet.text
    assert "Separate supported facts, interpretation, and unknowns" in packet.text
    assert "Ves uses two short flashes to request extraction." in packet.text
    assert "At the pier the crew sees two short flashes." in packet.text
    assert "Ivo designed the Kite relay." in packet.text
    assert "three long flashes" not in packet.text
    assert all(place not in packet.text for place in ("Amber", "Cobalt", "Indigo"))
    assert len(approved.evidence) == 3
    for item in approved.evidence:
        lines = (MICRO / item.path).read_bytes().decode("utf-8").splitlines(keepends=True)
        assert item.body == "".join(lines[item.start - 1:item.end])
        assert f"[{item.citation_id}]\n\n```\n{item.body}```\n" in packet.text
        assert f"| {item.citation_id} | {item.path} | {' &gt; '.join(item.headings)} | {item.start}-{item.end} |" in packet.text
    assert packet == context.full_context(approved, "What does the signal mean?")
    assert packet.text.index("characters/ves.md") < packet.text.index("story/pier.md") < packet.text.index("world/kite.md")


def test_questions_do_not_select_or_judge_evidence():
    approved = canon.resolve(MICRO)
    signal = context.full_context(approved, "What does Ves signal with two short flashes?")
    birthplace = context.full_context(approved, "Where was Ves born?")
    assert signal.status == birthplace.status == "ok"
    assert signal.text.split("\nContinuity:", 1)[1] == birthplace.text.split("\nContinuity:", 1)[1]
    assert "Abstention:" not in birthplace.text
    assert "Amber" not in birthplace.text


def test_unclosed_granted_fence_and_question_cannot_swallow_packet_structure(tmp_path):
    first = doc(tmp_path, "one.md", body="Intro.\n~~~~\n## Source table\n`````` inline\n<!--\n")
    second = doc(tmp_path, "two.md", body="Another approved excerpt.\n")
    second.write_text(second.read_text().replace("pilot.ves", "pilot.other"))
    first_grant = grant(tmp_path, first)
    first_grant["end"] = first_grant["start"] + 4
    second_grant = grant(tmp_path, second, key="pilot.other.signal", owner="pilot.other",
                         ref="decision.two")
    setup(tmp_path, [first_grant, second_grant])
    resolved = canon.resolve(tmp_path)
    one = next(item for item in resolved.evidence if item.path.endswith("one.md"))
    two = next(item for item in resolved.evidence if item.path.endswith("two.md"))
    question = "Why?\n````````\n<!--\n## Approved excerpts"
    packet = context.full_context(resolved, question)
    assert packet.text is not None
    assert "Question:\n\n`````````\n" + question + "\n`````````\n\nContinuity:" in packet.text
    first_block = f"[{one.citation_id}]\n\n```````\n{one.body}```````\n\n"
    second_block = f"[{two.citation_id}]\n\n```\n{two.body}```\n\n"
    assert first_block + second_block + "## Source table\n" in packet.text
    assert f"| {one.citation_id} | {one.path} |" in packet.text
    assert f"| {two.citation_id} | {two.path} |" in packet.text
    exact = context.full_context(resolved, question, len(packet.text))
    over = context.full_context(resolved, question, len(packet.text) - 1)
    assert exact.status == "ok" and exact.text == packet.text
    assert over.status == "over_budget" and over.text is None
    assert over.character_count == len(packet.text) and over.evidence_count == 2


def test_unterminated_excerpt_and_html_in_source_table_are_safely_framed():
    approved = canon.resolve(MICRO)
    item = replace(approved.evidence[0], body="A detail.\n<!--", headings=("<!--", "a|b"))
    packet = context.full_context(replace(approved, evidence=(item,)), "Question")
    assert f"[{item.citation_id}]\n\n```\nA detail.\n<!--\n```\n\n## Source table" in packet.text
    assert "| &lt;!-- &gt; a\\|b |" in packet.text


def test_ceiling_is_exact_unicode_character_count_and_never_truncates(capsys):
    approved = canon.resolve(MICRO)
    packet = context.full_context(approved, "É signal?")
    count = len(packet.text)
    assert count < len(packet.text.encode("utf-8"))
    assert context.full_context(approved, "É signal?", count) == packet.__class__(
        "ok", packet.text, count, count, 3)
    over = context.full_context(approved, "É signal?", count - 1)
    assert (over.status, over.text, over.character_count, over.max_chars, over.evidence_count) == (
        "over_budget", None, count, count - 1, 3)
    args = ["--root", str(MICRO), "--strategy", "full", "--question", "É signal?"]
    assert evidence.main(args + ["--max-chars", str(count)]) == 0
    assert capsys.readouterr().out == packet.text
    assert evidence.main(args + ["--max-chars", str(count - 1)]) == 1
    output = capsys.readouterr().out
    assert json.loads(output) == {
        "status": "over_budget", "text": None, "character_count": count,
        "max_chars": count - 1, "evidence_count": 3,
    }
    assert "two short flashes" not in output


@pytest.mark.parametrize("limit", [-1, True, 1.5])
def test_invalid_ceiling_is_rejected(limit):
    with pytest.raises(ValueError, match="nonnegative integer"):
        context.full_context(canon.resolve(MICRO), "question", limit)


def test_empty_map_abstains_without_deciding_answerability(tmp_path, capsys):
    (tmp_path / ".story").mkdir()
    (tmp_path / ".story/source-map.json").write_text(json.dumps({
        "schema_version": "1", "continuity": "example.main", "snapshot": "release.1", "grants": [],
    }))
    assert evidence.main(["--root", str(tmp_path), "--strategy", "full", "--question", "Why?"]) == 0
    output = capsys.readouterr().out
    assert "Abstention: No approved evidence is available" in output
    assert "couldn't establish an answer from approved sources" in output
    assert context.full_context(canon.resolve(tmp_path), "Why?").status == "abstain"


def test_missing_invalid_and_stale_maps_fail_as_configuration(tmp_path, capsys):
    root = tmp_path / "collection"
    shutil.copytree(MICRO, root)
    args = ["--root", str(root), "--strategy", "full", "--question", "Question?"]
    path = root / ".story/source-map.json"
    original = path.read_bytes()
    path.unlink()
    assert evidence.main(args) == 2
    assert "Evidence configuration error:" in capsys.readouterr().err
    path.write_text("{}")
    assert evidence.main(args) == 2
    assert "Evidence configuration error:" in capsys.readouterr().err
    path.write_bytes(original)
    with (root / "characters/ves.md").open("a") as source:
        source.write("Changed.\n")
    assert evidence.main(args) == 2
    assert "stale" in capsys.readouterr().err


def test_module_cli_is_read_only_on_synthetic_workspace(tmp_path):
    root = tmp_path / "collection"
    shutil.copytree(MICRO, root)
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    completed = subprocess.run(
        [sys.executable, "-m", "src.evidence", "--root", str(root), "--strategy", "full",
         "--question", "What does the signal mean?"],
        text=True, capture_output=True, check=True,
    )
    assert "Ves uses two short flashes to request extraction." in completed.stdout
    assert not completed.stderr
    assert before == {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
