from codeguardian.findings.validator import Candidate, normalize, validate

LINES = {
    "f1": [
        "import os",
        "",
        "def load(user_id):",
        '    q = f"SELECT * FROM users WHERE id={user_id}"',
        "    return db.execute(q)",
        "",
        "def other():",
        "    return 1",
    ]
}


def cand(**kw) -> Candidate:  # type: ignore[no-untyped-def]
    base = dict(
        file_id="f1",
        start_line=4,
        end_line=4,
        category="security.injection",
        severity="high",
        quote='q = f"SELECT * FROM users WHERE id={user_id}"',
    )
    base.update(kw)
    return Candidate(**base)  # type: ignore[arg-type]


def test_exact_quote_is_evidence_backed() -> None:
    r = validate(cand(), LINES)
    assert r.ok and r.verification_status == "evidence_backed" and r.evidence_match == "exact"


def test_whitespace_is_normalized() -> None:
    r = validate(cand(quote='q   =  f"SELECT * FROM users   WHERE id={user_id}"'), LINES)
    assert r.ok and r.evidence_match == "exact"


def test_quote_within_two_line_window() -> None:
    r = validate(cand(start_line=3, end_line=3, quote="return db.execute(q)"), LINES)
    assert r.ok and r.start_line == 3


def test_off_by_several_lines_is_repaired_by_fuzzy_match() -> None:
    r = validate(
        cand(start_line=8, end_line=8, quote='q = f"SELECT * FROM users WHERE id={user}"'), LINES
    )
    assert r.ok and r.start_line == 4 and r.evidence_match == "fuzzy"


def test_fabricated_quote_is_rejected() -> None:
    r = validate(cand(quote="os.system(request.args['cmd'])"), LINES)
    assert not r.ok and r.rejection_reason == "quote_mismatch"


def test_no_quote_is_uncertain_and_capped_at_medium() -> None:
    r = validate(cand(quote="", severity="critical"), LINES)
    assert r.ok and r.verification_status == "uncertain" and r.severity == "medium"


def test_unknown_file() -> None:
    assert validate(cand(file_id="nope"), LINES).rejection_reason == "unknown_file"


def test_bad_line_ranges() -> None:
    assert validate(cand(start_line=0), LINES).rejection_reason == "bad_line_range"
    assert validate(cand(start_line=5, end_line=4), LINES).rejection_reason == "bad_line_range"
    assert validate(cand(end_line=99), LINES).rejection_reason == "bad_line_range"


def test_range_too_wide() -> None:
    lines = {"f1": ["x"] * 100}
    r = validate(cand(start_line=1, end_line=40, quote="x"), lines)
    assert r.rejection_reason == "range_too_wide"


def test_enum_checks() -> None:
    assert validate(cand(category="security.made_up"), LINES).rejection_reason == "invalid_category"
    assert validate(cand(severity="urgent"), LINES).rejection_reason == "invalid_severity"


def test_agent_must_stay_in_its_lane() -> None:
    r = validate(cand(), LINES, allowed_top_level="quality")
    assert r.rejection_reason == "category_not_allowed"


def test_normalize() -> None:
    assert normalize("  a \n\t b  ") == "a b"
