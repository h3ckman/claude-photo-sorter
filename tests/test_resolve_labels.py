"""common.resolve_labels must give exactly what apply.py computed before it was moved there."""
import random

from common import resolve_labels

CATS = {"a": {"kind": "photo"}, "b": {"kind": "photo"}, "z": {"kind": "photo"},
        "v": {"kind": "video"}, "vz": {"kind": "video"}}


def before(recs, cats, claude, jev, overrides):
    """apply.py's code as of 0d08676, verbatim apart from the function wrapper."""
    labels, fixed, missing = {}, 0, 0
    for r in recs:
        k = str(r["id"])
        j = jev.get(k, {})
        pick = j.get("key") if j.get("confidence", 0) >= 0.7 or k not in claude else claude.get(k)
        pick = pick or claude.get(k)
        if pick is None:
            missing += 1
        if pick not in cats or cats[pick]["kind"] != r["kind"]:
            fallback = [c for c in cats.values() if c["kind"] == r["kind"]][-1]["key"]
            fixed += pick is not None
            pick = fallback
        labels[k] = pick
    for k, v in overrides.items():
        if k in labels and v in cats:
            labels[k] = v
    return labels, missing, fixed


def test_same_results_as_before_on_random_inputs():
    cats = {k: dict(v, key=k) for k, v in CATS.items()}
    rnd = random.Random(7)
    keys = list(cats) + ["gone", None]
    for _ in range(300):
        recs = [{"id": i, "kind": rnd.choice(["photo", "video"])} for i in range(20)]
        claude = {str(i): rnd.choice(keys) for i in range(20) if rnd.random() < 0.8}
        claude = {k: v for k, v in claude.items() if v}
        jev = {str(i): {"key": rnd.choice(keys[:-1]), "confidence": rnd.random()} for i in range(20) if rnd.random() < 0.4}
        overrides = {str(i): rnd.choice(keys[:-1]) for i in range(25) if rnd.random() < 0.1}
        assert resolve_labels(recs, cats, claude, jev, overrides) == before(recs, cats, claude, jev, overrides)


def test_any_folders_take_both_kinds_and_photos_only_folders_are_never_picked():
    cats = {"docs": {"kind": "photo"}, "trips": {"kind": "any", "from_photos": True},
            "beach": {"kind": "any"}, "everyday": {"kind": "any"}}
    recs = [{"id": 0, "kind": "video"}, {"id": 1, "kind": "video"}, {"id": 2, "kind": "photo"}, {"id": 3, "kind": "photo"}]
    claude = {"0": "beach", "1": "docs", "2": "trips"}
    labels, missing, fixed = resolve_labels(recs, cats, claude, {}, {"3": "trips"})
    assert labels == {"0": "beach", "1": "everyday", "2": "everyday", "3": "everyday"}
    assert (missing, fixed) == (1, 2)
