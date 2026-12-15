"""init / algorithms run / algorithm_spec --kind plugin name the host the layout is for (#1414)."""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _skill(root, skills_dir="skills"):
    _write(os.path.join(root, skills_dir, "demo", "SKILL.md"),
           "---\nname: demo\ndescription: demo\n---\nDo it.\n")


def _codex_bundle(tmp_path):
    root = str(tmp_path / "codexbundle")
    _skill(root)
    _write(os.path.join(root, "config.toml"), "[mcp_servers]\n")
    return root


def _opencode_bundle(tmp_path):
    root = str(tmp_path / "opencodebundle")
    _skill(root, "skill")
    _write(os.path.join(root, "opencode.jsonc"), "{}\n")
    return root


def _init(capsys, path, out):
    rc = cli.main(["init", path, "--kind", "plugin", "--data", "cases.jsonl",
                   "--out", out])
    return rc, json.loads(open(out).read()), capsys.readouterr()


def test_init_codex_bundle_gets_host_codex(tmp_path, capsys):
    rc, spec, cap = _init(capsys, _codex_bundle(tmp_path), "codex.spec.json")
    assert rc == 0
    assert spec["host"] == "codex"
    assert "host layout" not in cap.out + cap.err


def test_init_opencode_bundle_gets_host_opencode(tmp_path, capsys):
    rc, spec, _ = _init(capsys, _opencode_bundle(tmp_path), "oc.spec.json")
    assert rc == 0
    assert spec["host"] == "opencode"


@pytest.mark.parametrize("marker", [".codex", "config.toml"])
def test_codex_markers(tmp_path, marker):
    root = tmp_path / "cx"
    _skill(str(root))
    if marker == ".codex":
        (root / ".codex").mkdir()
    else:
        _write(str(root / marker), "")
    assert cli.starter_spec(str(root), kind="plugin")["host"] == "codex"


@pytest.mark.parametrize("marker", ["opencode.json", ".opencode"])
def test_opencode_markers(tmp_path, marker):
    root = tmp_path / "oc"
    _skill(str(root))
    if marker == ".opencode":
        (root / ".opencode").mkdir()
    else:
        _write(str(root / marker), "{}")
    assert cli.starter_spec(str(root), kind="plugin")["host"] == "opencode"


def test_claude_code_plugin_keeps_claude_code(tmp_path):
    src = os.path.join(REPO, "integrations", "claude-code")
    assert cli.starter_spec(src, kind="plugin")["host"] == "claude_code"


def test_dsh_plugin_keeps_dsh(tmp_path):
    src = os.path.join(REPO, "integrations", "dsh-agentdescent")
    assert cli.starter_spec(src, kind="plugin")["host"] == "dsh"
    assert cli.detect_plugin_host(src) == ("dsh", None)


def test_dsh_package_json_without_patch_is_dsh(tmp_path):
    root = tmp_path / "dshpkg"
    root.mkdir()
    _write(str(root / "package.json"), json.dumps({"name": "p", "dsh": {"bundle": {}}}))
    assert cli.detect_plugin_host(str(root)) == ("dsh", None)


def test_plain_package_json_is_not_a_dsh_marker(tmp_path):
    root = tmp_path / "npmpkg"
    root.mkdir()
    _write(str(root / "package.json"), json.dumps({"name": "p"}))
    host, note = cli.detect_plugin_host(str(root))
    assert host == "dsh" and note and "`host`" in note


def test_no_marker_keeps_dsh_and_names_the_host_field(tmp_path, capsys):
    root = tmp_path / "plain"
    _skill(str(root))
    rc, spec, cap = _init(capsys, str(root), "plain.spec.json")
    assert rc == 0
    assert spec["host"] == "dsh"
    text = cap.out + cap.err
    assert "no host layout marker" in text and "`host`" in text


def test_ambiguous_layout_names_the_host_field(tmp_path, capsys):
    root = tmp_path / "both"
    _skill(str(root))
    _write(str(root / "config.toml"), "")
    _write(str(root / "opencode.jsonc"), "{}")
    rc, spec, cap = _init(capsys, str(root), "both.spec.json")
    assert rc == 0
    text = cap.out + cap.err
    assert "more than one host" in text and "codex" in text and "opencode" in text


def test_algorithms_run_codex_bundle_gets_host_codex(tmp_path, capsys):
    root = _codex_bundle(tmp_path)
    _write(str(tmp_path / "cases.jsonl"), '{"prompt": "a", "gold": "a"}\n')
    cli.main(["algorithms", "run", "archive_selection", root, "cases.jsonl",
              "--kind", "plugin", "--out", "alg.spec.json"])
    capsys.readouterr()
    assert json.loads(open("alg.spec.json").read())["host"] == "codex"


def test_mcp_algorithm_spec_matches(tmp_path):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _write(str(tmp_path / "cases.jsonl"), '{"prompt": "a", "gold": "a"}\n')
    for bundle, host in ((_codex_bundle(tmp_path), "codex"),
                         (_opencode_bundle(tmp_path), "opencode")):
        out = Tools(str(tmp_path / "runs")).algorithm_spec(
            "archive_selection", path=bundle, cases=str(tmp_path / "cases.jsonl"),
            kind="plugin")
        text = json.dumps(out)
        specs = [p for p in _find_specs(out)]
        assert specs, text
        assert specs[0]["host"] == host, text


def _find_specs(obj):
    if isinstance(obj, dict):
        if obj.get("kind") == "plugin" and "host" in obj:
            yield obj
        for v in obj.values():
            yield from _find_specs(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _find_specs(v)
    elif isinstance(obj, str) and obj.endswith(".json") and os.path.isfile(obj):
        try:
            yield from _find_specs(json.loads(open(obj).read()))
        except ValueError:
            pass
