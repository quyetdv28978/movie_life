from contextlib import nullcontext
import hashlib
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace


REPO = Path(__file__).resolve().parents[1]


def _load_run_modal_mix_stubbed(monkeypatch):
    class _DummyImage:
        def __getattr__(self, _name):
            return lambda *a, **kw: self

    class _DummyApp:
        app_id = "ap-offline-test"

        def function(self, *a, **kw):
            def deco(fn):
                fn.remote = fn
                fn.options = kw
                return fn

            return deco

        def run(self):
            return nullcontext()

    dummy_modal = SimpleNamespace(
        __version__="test-stub",
        Image=SimpleNamespace(from_registry=lambda *a, **kw: _DummyImage()),
        App=lambda *_a, **_kw: _DummyApp(),
        is_local=lambda: False,
        enable_output=nullcontext,
    )
    monkeypatch.setitem(sys.modules, "modal", dummy_modal)
    runner_path = REPO / "infra/modal/run_modal_mix.py"
    spec = importlib.util.spec_from_file_location("run_modal_mix_seg_cache_test", runner_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _compute_all_hashes(mix, segments, project_files, *, plan_name="template_plan.json", seg_extra=None):
    extra = seg_extra or {}
    return {
        seg["id"]: mix.compute_segment_input_sha256(
            idx, seg, segments, "9:16", 30, False, plan_name, project_files, extra
        )
        for idx, seg in enumerate(segments)
    }


def _make_nauru_shared_dir_fixture():
    segments = [
        {
            "id": f"beat0{i}",
            "templateSlug": "v333_lane_a",
            "html": f"scenes/v333_lane_a/beat0{i}.html",
            "duration": float(3 + i),
        }
        for i in range(1, 7)
    ]
    project_files = {
        "template_plan.json": b'{"ep_id":"dia_kinh_te_nauru_short_01"}\n',
        "scenes/v333_lane_a/world_lane_a.js": b"export async function createLaneAWorld(cfg) { return { v: 1 }; }\n",
    }
    for i in range(1, 7):
        project_files[f"scenes/v333_lane_a/beat0{i}.html"] = (
            '<!doctype html><script type="module">\n'
            'import { createLaneAWorld } from "./world_lane_a.js";\n'
            f'const CFG = {{"beat": {i}, "headline": "BEAT {i} V1"}};\n'
            "await createLaneAWorld(CFG);\n"
            "</script>\n"
        ).encode("utf-8")
    return segments, project_files


def test_nauru_shared_dir_edit_beat02_invalidates_only_beat02(tmp_path, monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    segments, project_files = _make_nauru_shared_dir_fixture()
    ckpt_dir = tmp_path / "_seg_ckpt"

    baseline = _compute_all_hashes(mix, segments, project_files)
    assert baseline == _compute_all_hashes(mix, segments, project_files)

    # Save checkpoints for all 6 segments
    for idx, seg in enumerate(segments):
        mp4 = f"fake-mp4-{seg['id']}".encode("utf-8")
        mix._save_segment_checkpoint(
            ckpt_dir,
            idx,
            seg["id"],
            {"mp4_bytes": mp4, "mp4_sha256": hashlib.sha256(mp4).hexdigest()},
            input_sha256=baseline[seg["id"]],
            capture_poster=False,
            attempt=1,
            idempotency_key=f"nauru:{seg['id']}:attempt1",
            reserve_sec=120,
        )

    # Unchanged inputs reuse 6/6 checkpoints
    for idx, seg in enumerate(segments):
        assert mix._load_segment_checkpoint(ckpt_dir, idx, seg["id"], baseline[seg["id"]], False) is not None

    # Edit only beat02.html in the shared directory (no path comment workaround)
    updated_files = dict(project_files)
    updated_files["scenes/v333_lane_a/beat02.html"] = (
        updated_files["scenes/v333_lane_a/beat02.html"].replace(b"BEAT 2 V1", b"BEAT 2 V2 FIXED")
    )
    after = _compute_all_hashes(mix, segments, updated_files)

    assert after["beat02"] != baseline["beat02"]
    assert mix._load_segment_checkpoint(ckpt_dir, 1, "beat02", after["beat02"], False) is None
    for idx, seg in enumerate(segments):
        if seg["id"] == "beat02":
            continue
        assert after[seg["id"]] == baseline[seg["id"]], f"{seg['id']} hash unexpectedly changed"
        assert mix._load_segment_checkpoint(ckpt_dir, idx, seg["id"], after[seg["id"]], False) is not None


def test_nauru_shared_asset_invalidates_dependent_segments_only(monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    segments, project_files = _make_nauru_shared_dir_fixture()
    project_files["scenes/v333_lane_a/world_lane_a.js"] = (
        b'import palette from "./lib/palette.json";\n'
        b"export async function createLaneAWorld(cfg) { return { palette }; }\n"
    )
    project_files["scenes/v333_lane_a/lib/palette.json"] = b'{"bg": "#0b2233"}\n'
    project_files["scenes/v333_lane_a/helper_12.js"] = b"export const HELPER_V = 1;\n"
    for beat_id in ("beat01", "beat02"):
        key = f"scenes/v333_lane_a/{beat_id}.html"
        project_files[key] = b'import { HELPER_V } from "./helper_12.js";\n' + project_files[key]

    baseline = _compute_all_hashes(mix, segments, project_files)

    # Editing world_lane_a.js invalidates all 6 segments
    world_changed = dict(project_files)
    world_changed["scenes/v333_lane_a/world_lane_a.js"] += b"// tweaked lighting\n"
    after_world = _compute_all_hashes(mix, segments, world_changed)
    for seg in segments:
        assert after_world[seg["id"]] != baseline[seg["id"]]

    # Editing transitive dependency lib/palette.json invalidates all 6 segments
    pal_changed = dict(project_files)
    pal_changed["scenes/v333_lane_a/lib/palette.json"] = b'{"bg": "#102a43"}\n'
    after_pal = _compute_all_hashes(mix, segments, pal_changed)
    for seg in segments:
        assert after_pal[seg["id"]] != baseline[seg["id"]]

    # Editing helper_12.js invalidates ONLY beat01 and beat02
    helper_changed = dict(project_files)
    helper_changed["scenes/v333_lane_a/helper_12.js"] = b"export const HELPER_V = 2;\n"
    after_helper = _compute_all_hashes(mix, segments, helper_changed)
    for seg in segments:
        if seg["id"] in ("beat01", "beat02"):
            assert after_helper[seg["id"]] != baseline[seg["id"]]
        else:
            assert after_helper[seg["id"]] == baseline[seg["id"]]


def test_shared_dir_per_beat_assets_and_dynamic_fallback(monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    segments = [
        {
            "id": f"beat0{i}",
            "templateSlug": "v333_toon25d",
            "html": f"scenes/v333_toon25d/beat0{i}.html",
            "duration": 4.0,
        }
        for i in range(1, 7)
    ]
    project_files = {
        "template_plan.json": b'{"ep_id":"an_xua_test"}\n',
        "scenes/v333_toon25d/stage_toon25d.js": b"export async function createToon25DStage() { return 1; }\n",
        "scenes/v333_toon25d/assets/dynamic_fx.png": b"png-v1",
    }
    for i in range(1, 7):
        project_files[f"scenes/v333_toon25d/assets/beat0{i}.jpg"] = f"jpg-{i}-v1".encode("utf-8")
        project_files[f"scenes/v333_toon25d/beat0{i}.html"] = (
            '<!doctype html><script type="module">\n'
            'import { createToon25DStage } from "./stage_toon25d.js";\n'
            f'const CFG = {{"img": "./assets/beat0{i}.jpg"}};\n'
            "await createToon25DStage(CFG);\n"
            "</script>\n"
        ).encode("utf-8")

    baseline = _compute_all_hashes(mix, segments, project_files)

    # Editing assets/beat02.jpg invalidates ONLY beat02
    img_changed = dict(project_files)
    img_changed["scenes/v333_toon25d/assets/beat02.jpg"] = b"jpg-2-v2"
    after_img = _compute_all_hashes(mix, segments, img_changed)
    assert after_img["beat02"] != baseline["beat02"]
    for seg in segments:
        if seg["id"] != "beat02":
            assert after_img[seg["id"]] == baseline[seg["id"]]

    # Editing stage_toon25d.js invalidates all 6
    stage_changed = dict(project_files)
    stage_changed["scenes/v333_toon25d/stage_toon25d.js"] = b"export async function createToon25DStage() { return 2; }\n"
    after_stage = _compute_all_hashes(mix, segments, stage_changed)
    for seg in segments:
        assert after_stage[seg["id"]] != baseline[seg["id"]]

    # Editing unreferenced dynamic asset conservatively invalidates all 6
    dyn_changed = dict(project_files)
    dyn_changed["scenes/v333_toon25d/assets/dynamic_fx.png"] = b"png-v2"
    after_dyn = _compute_all_hashes(mix, segments, dyn_changed)
    for seg in segments:
        assert after_dyn[seg["id"]] != baseline[seg["id"]]


def test_dedicated_segment_dirs_and_cross_dir_imports_preserve_isolation(monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    segments = [
        {"id": "beat01", "templateSlug": "s1", "html": "scenes/beat01/index.html", "duration": 3.0},
        {"id": "beat02", "templateSlug": "s1", "html": "scenes/beat02/index.html", "duration": 4.0},
    ]
    project_files = {
        "template_plan.json": b'{"ep_id":"ded_test"}\n',
        "scenes/shared/common.js": b"export const C = 1;\n",
        "scenes/beat01/index.html": b'<script type="module">import { C } from "../shared/common.js"; const p = "./prop.png";</script>\n',
        "scenes/beat01/prop.png": b"b1-prop-v1",
        "scenes/beat02/index.html": b'<script type="module">import { C } from "../shared/common.js"; const p = "./prop.png";</script>\n',
        "scenes/beat02/prop.png": b"b2-prop-v1",
        "scenes/beat02/shared_shader.js": b"export const SH = 1;\n",
    }
    baseline = _compute_all_hashes(mix, segments, project_files)

    # Editing beat02/index.html or beat02/prop.png leaves beat01 unchanged
    b2_html_changed = dict(project_files)
    b2_html_changed["scenes/beat02/index.html"] += b"<!-- edit -->\n"
    after_b2_html = _compute_all_hashes(mix, segments, b2_html_changed)
    assert after_b2_html["beat02"] != baseline["beat02"]
    assert after_b2_html["beat01"] == baseline["beat01"]

    b2_prop_changed = dict(project_files)
    b2_prop_changed["scenes/beat02/prop.png"] = b"b2-prop-v2"
    after_b2_prop = _compute_all_hashes(mix, segments, b2_prop_changed)
    assert after_b2_prop["beat02"] != baseline["beat02"]
    assert after_b2_prop["beat01"] == baseline["beat01"]

    # Editing scenes/shared/common.js invalidates both
    common_changed = dict(project_files)
    common_changed["scenes/shared/common.js"] = b"export const C = 2;\n"
    after_common = _compute_all_hashes(mix, segments, common_changed)
    assert after_common["beat01"] != baseline["beat01"]
    assert after_common["beat02"] != baseline["beat02"]

    # Cross-dir import from beat01 to ../beat02/shared_shader.js invalidates both
    cross_files = dict(project_files)
    cross_files["scenes/beat01/index.html"] = (
        b'import { SH } from "../beat02/shared_shader.js";\n' + cross_files["scenes/beat01/index.html"]
    )
    cross_base = _compute_all_hashes(mix, segments, cross_files)
    cross_edited = dict(cross_files)
    cross_edited["scenes/beat02/shared_shader.js"] = b"export const SH = 2;\n"
    after_cross = _compute_all_hashes(mix, segments, cross_edited)
    assert after_cross["beat01"] != cross_base["beat01"]
    assert after_cross["beat02"] != cross_base["beat02"]


def test_segments_sharing_same_html_still_hash_html(monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    segments = [
        {"id": "seg01", "templateSlug": "s1", "html": "scenes/shared/main.html", "startTime": 0.0, "duration": 3.0},
        {"id": "seg02", "templateSlug": "s1", "html": "scenes/shared/main.html", "startTime": 3.0, "duration": 3.0},
    ]
    project_files = {
        "template_plan.json": b'{"ep_id":"same_html"}\n',
        "scenes/shared/main.html": b"<script>console.log('v1');</script>\n",
    }
    baseline = _compute_all_hashes(mix, segments, project_files)
    updated = dict(project_files)
    updated["scenes/shared/main.html"] = b"<script>console.log('v2');</script>\n"
    after = _compute_all_hashes(mix, segments, updated)
    assert after["seg01"] != baseline["seg01"]
    assert after["seg02"] != baseline["seg02"]
