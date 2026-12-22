"""A new inventory gives ids to other items, so labels and sheets from the old one must go."""
import os

import common


def test_clear_labels_removes_everything_keyed_by_inventory_id(tmp_path, monkeypatch):
    data, work = tmp_path / "data", tmp_path / "work"
    (work / "labels").mkdir(parents=True)
    (work / "sheets").mkdir()
    data.mkdir()
    monkeypatch.setattr(common, "DATA", str(data))
    monkeypatch.setattr(common, "WORK", str(work))
    monkeypatch.setattr(common, "LABELS", str(work / "labels"))
    monkeypatch.setattr(common, "JEV_OUT", str(work / "jev.json"))
    monkeypatch.setattr(common, "OVERRIDES", str(work / "overrides.json"))
    for f in (work / "labels" / "claude_00.json", work / "sheets" / "sheet_00.json", data / "labels.json",
              data / "dupes.json", work / "jev.json", work / "overrides.json"):
        f.write_text("{}")
    keep = data / "inventory.json"
    keep.write_text("[]")
    common.clear_labels()
    assert sorted(os.listdir(data)) == ["inventory.json"]
    assert sorted(os.listdir(work)) == []
