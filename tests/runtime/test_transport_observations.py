"""双腕の保存観測だけから台への接触・左右同時接触・変位を分離する。"""
import json
import mujoco
import pytest

from tests.runtime.test_video_bundle import saved_trial
from xpotato_sim.cli import main
from xpotato_sim.runtime.experiment.transport_observations import observe, summarize
from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial


def test_recompute_uses_only_verified_trial_and_never_declares_success(tmp_path, monkeypatch):
    path = saved_trial(tmp_path / "trials", "tasks/dynamic-cube-push")
    single = saved_trial(tmp_path / "trials", "tasks/research-spring-plate")
    monkeypatch.setattr(mujoco, "mj_step", lambda *args: pytest.fail("must not simulate"))
    dest = tmp_path / "observations.json"
    args = ["experiment", "transport", "--trial-directory", str(path), "--object-id", "cube",
            "--support-id", "pedestal", "--output", str(dest)]
    assert main(args) == 0
    report = json.loads(dest.read_text(encoding="utf8"))
    trial = load_validated_trial(path)
    assert report["terminal_sha256"] == trial.analysis()["terminal_sha256"]
    assert report["outcome"] is None and report["summary"]["both_ticks"] == 0
    assert len(report["samples"]) == 4
    assert report["samples"][0]["named_support_contact"]
    assert report["samples"][0]["left"]["points"] == 0
    assert report["samples"][0]["left"]["resultant_on_tool_n"] is None
    with pytest.raises(ValueError):
        observe(trial, object_id="cube", support_id="unknown")
    with pytest.raises(ValueError):
        observe(trial, object_id="pedestal", support_id="floor")
    with pytest.raises(ValueError):
        observe(load_validated_trial(single), object_id="plate", support_id="floor")
    data = path / "samples.jsonl"
    data.write_bytes(data.read_bytes() + b" ")
    with pytest.raises(ValueError):
        load_validated_trial(path)


def contact(kind, name, *, force=(1., 0., 0.), reverse=False, target="cube"):
    roles = [{"kind": "object", "id": target}, {"kind": kind, "id": name}]
    if reverse:
        roles.reverse()
    return {"role1": roles[0], "role2": roles[1], "force_on_geom2_world_n": force}


def test_support_loss_other_object_and_missing_force_are_distinct():
    table = contact("object", "table")
    l, r = contact("tool", "b"), contact("tool", "a", reverse=True, force=(2., 0., 0.))
    floor = contact("support", "floor")
    other = contact("tool", "a", target="other")
    missing = contact("tool", "b", force=None)
    contacts = [[l, other, table], [l, r, table], [l, r], [missing, r], [r, l, floor], [r], [l, r, table]]
    rows = [{"tick": i, "simulation_time_s": i / 10, "dynamics": {"contacts": cs,
        "objects": [{"instance_id": "cube", "motion_type": "dynamic", "position_m": [i / 100, 0., i / 100]}]}}
        for i, cs in enumerate(contacts, 1)]
    samples, summary = summarize(rows, endpoints={"left": "b", "right": "a"}, object_id="cube",
        support=("object", "table"), initial=(0., 0., 0.))
    assert not samples[0]["both"]
    assert samples[1]["left"]["resultant_on_tool_n"] == [1., 0., 0.]
    assert samples[1]["right"]["resultant_on_tool_n"] == [-2., 0., 0.]
    assert samples[3]["left"]["resultant_on_tool_n"] is None and samples[3]["left"]["points"] == 1
    assert samples[4]["other_contact"]
    assert summary["both_ticks"] == 5 and summary["both_with_support_ticks"] == 2
    assert summary["both_without_other_contacts_after_support_ticks"] == 2
    assert summary["first_both_tick"] == 2 and summary["both_loss_count"] == 1
    assert summary["both_recontact_count"] == 1 and summary["xy_path_m"] == pytest.approx(.07)
    assert summary["max_delta_z_m"] == pytest.approx(.07)
    assert summary["longest_both_span_s"] == pytest.approx(.3)
    rows[-1]["dynamics"] = None
    with pytest.raises(ValueError, match="dynamics"):
        summarize(rows, endpoints={"left": "b", "right": "a"}, object_id="cube",
            support=("object", "table"), initial=(0., 0., 0.))
