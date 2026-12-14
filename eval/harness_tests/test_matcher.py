from harness.labels import Label, load_all
from harness.matcher import Prediction, match
from harness.metrics import calibration, percentile, prf, summarize

L1 = Label("X-001", "a.py", 10, 12, "security.injection", "high")
L2 = Label("X-002", "a.py", 30, 30, "bug.logic", "medium")


def P(
    start: int,
    end: int | None = None,
    cat: str = "security.injection",
    conf: float = 0.9,
    file: str = "a.py",
    sev: str = "high",
) -> Prediction:
    return Prediction(file, start, end or start, cat, conf, severity=sev)


def test_overlap_is_tp_strict() -> None:
    r = match([P(12)], [L1], tol=0)
    assert len(r.tp) == 1 and not r.fp and not r.fn


def test_adjacent_line_needs_tolerance() -> None:
    assert len(match([P(13)], [L1], tol=0).fp) == 1
    assert len(match([P(14)], [L1], tol=2).tp) == 1


def test_top_level_category_must_match() -> None:
    assert len(match([P(10, cat="security.xss")], [L1]).tp) == 1  # subcategory may differ
    r = match([P(10, cat="bug.logic")], [L1])
    assert r.fp and r.fn


def test_file_must_match() -> None:
    assert match([P(10, file="b.py")], [L1]).fp


def test_each_label_matches_once_extra_is_duplicate() -> None:
    r = match([P(10, conf=0.9), P(11, conf=0.5)], [L1])
    assert len(r.tp) == 1 and len(r.duplicates) == 1 and not r.fp
    assert r.tp[0][0].confidence == 0.9  # greedy by confidence


def test_closest_label_wins() -> None:
    a = Label("A", "a.py", 10, 10, "bug.logic", "low")
    b = Label("B", "a.py", 12, 12, "bug.logic", "low")
    r = match([P(12, cat="bug.logic"), P(10, cat="bug.logic", conf=0.1)], [a, b], tol=2)
    assert {lb.id for _, lb in r.tp} == {"A", "B"}


def test_alternates_are_excluded() -> None:
    alt = Label("ALT-0", "a.py", 50, 50, "quality.naming", "low")
    r = match([P(50, cat="quality.naming")], [L1], [alt])
    assert r.excluded and not r.fp


def test_metrics() -> None:
    assert prf(0, 0, 0)["precision"] is None
    assert prf(3, 1, 1) == {
        "tp": 3,
        "fp": 1,
        "fn": 1,
        "precision": 0.75,
        "recall": 0.75,
        "f1": 0.75,
    }
    r = match(
        [P(10, conf=0.9), P(30, cat="bug.logic", conf=0.6, sev="low"), P(99, conf=0.3)], [L1, L2]
    )
    s = summarize([r])
    assert s["overall"]["tp"] == 2 and s["overall"]["fp"] == 1
    assert s["severity_agreement"] == {"exact": 1, "within_1": 2, "of": 2}
    cal = calibration([r])
    assert cal[0]["fp"] == 1 and cal[3]["tp"] == 1
    assert percentile([1, 2, 3, 4], 0.5) == 2.5


def test_committed_labels_are_valid() -> None:
    labels = load_all()
    assert sum(len(r.issues) for r in labels.values()) >= 50
    assert {"clean-py", "clean-ts", "injection"} <= set(labels)
