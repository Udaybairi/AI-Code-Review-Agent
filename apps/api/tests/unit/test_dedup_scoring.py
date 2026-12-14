from codeguardian.findings.dedup import DedupItem, detect_conflicts, group_findings
from codeguardian.findings.fingerprint import fingerprint, line_bucket
from codeguardian.findings.scoring import ScoreInputs, confidence


def item(
    id_: str,
    line: int,
    cat: str = "security.injection",
    sev: str = "high",
    st: str = "tool",
    name: str = "bandit",
    status: str = "verified",
    title: str = "SQL injection",
) -> DedupItem:
    return DedupItem(id_, "f1", line, line, cat, sev, st, name, status, title)


def test_tool_and_agent_on_same_issue_merge_with_tool_as_primary() -> None:
    groups = group_findings(
        [
            item("a", 10, st="agent", name="security", status="evidence_backed"),
            item("t", 10),
        ]
    )
    assert len(groups) == 1
    g = groups[0]
    assert g.primary.id == "t" and [m.id for m in g.members] == ["a"]
    assert g.tool_corroborated and g.agent_names == {"security"}


def test_different_tools_different_categories_stay_separate() -> None:
    groups = group_findings(
        [item("a", 10, cat="quality.style", name="ruff"), item("b", 10, cat="security.injection")]
    )
    assert len(groups) == 2


def test_far_apart_lines_stay_separate() -> None:
    assert len(group_findings([item("a", 10), item("b", 40)])) == 2


def test_adjacent_bucket_merges_when_overlapping_and_similar() -> None:
    a = item("a", 5)
    b = item("b", 6, st="agent", name="security", status="evidence_backed")
    assert line_bucket(5) != line_bucket(6)
    assert len(group_findings([a, b])) == 1


def test_conflict_on_two_level_severity_gap() -> None:
    groups = group_findings(
        [
            item("t", 10, sev="low"),
            item("a", 10, sev="high", st="agent", name="security", status="evidence_backed"),
        ]
    )
    assert [c.kind for c in detect_conflicts(groups)] == ["severity_disagreement"]
    groups = group_findings(
        [
            item("t", 10, sev="medium"),
            item("a", 10, sev="high", st="agent", name="security", status="evidence_backed"),
        ]
    )
    assert detect_conflicts(groups) == []


def test_fingerprint_stable_and_bucketed() -> None:
    assert fingerprint("f", "bug.logic", 1) == fingerprint("f", "bug.logic", 5)
    assert fingerprint("f", "bug.logic", 1) != fingerprint("f", "bug.logic", 6)


def S(**kw) -> ScoreInputs:  # type: ignore[no-untyped-def]
    base = dict(
        source_type="agent",
        source_name="security",
        category="security.injection",
        evidence_match="exact",
        tool_corroborated=False,
        agreeing_agents=0,
        self_confidence=0.5,
        ruled_against=False,
    )
    base.update(kw)
    return ScoreInputs(**base)  # type: ignore[arg-type]


def test_confidence_formula() -> None:
    assert confidence(S()) == 0.6  # 0.45 + 0.15
    assert confidence(S(evidence_match="fuzzy")) == 0.5
    assert confidence(S(tool_corroborated=True)) == 0.8
    assert confidence(S(agreeing_agents=5)) == 0.8  # capped at +0.20
    assert confidence(S(ruled_against=True)) == 0.4


def test_self_confidence_is_deliberately_tiny() -> None:
    assert (
        abs(confidence(S(self_confidence=1.0)) - confidence(S(self_confidence=0.0))) <= 0.05 + 1e-9
    )


def test_confidence_is_clamped() -> None:
    hi = S(source_type="tool", source_name="ruff", tool_corroborated=True, agreeing_agents=2)
    assert confidence(hi) == 0.99
    lo = S(evidence_match=None, ruled_against=True, self_confidence=0.0)
    assert 0.05 <= confidence(lo) < 0.3


def test_primary_is_deterministic_and_most_severe() -> None:
    a = item("a", 10, sev="medium", name="ruff")
    b = item("b", 10, sev="high", name="semgrep")
    c = item("c", 10, sev="low", name="bandit")
    for order in ([a, b, c], [c, b, a], [b, a, c]):
        [g] = group_findings(order)
        assert g.primary.id == "b"
