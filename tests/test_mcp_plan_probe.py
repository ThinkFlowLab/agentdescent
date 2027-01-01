"""The MCP `plan` tool can run the #1048 preflight (#1094).

The CLI has had `plan --probe` since #1048, but a host that drives the MCP
server (Claude Code, Codex, dsh, OpenCode, Grok Bot) could only call `plan`,
which runs nothing. So the first real answer about an expired subscription or a
wrong model name arrived after `start`, as a failed run store entry -- exactly
what the flag exists to prevent on the CLI side. The same is true of the host
skill: it teaches `plan` -> user yes -> `start`, and never mentions the probe.

These rows pin the tool contract (`probe` is opt-in, reports the same payload
`probe_payload` returns, and a refusal makes `ok` false with a repair `next`),
the one probe verdict both surfaces publish (`ready`, #1175) and the host
template (every generated SKILL.md teaches the probe).
"""
from __future__ import annotations

import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from agentdescent import cli
from agentdescent.integrations import HOSTS, host_status, install
from agentdescent.mcp import Tools

OK = {"choices": [{"message": {"content": "ok"}}],
      "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

#: Volcengine Ark Coding, an expired plan, on HTTP 400 as measured in #1006.
ARK_SUBSCRIPTION = {
    "error": {
        "code": "InvalidSubscription",
        "message": ("Your account does not have a valid CodingPlan subscription, "
                    "or your subscription has expired."),
    }
}
#: An endpoint that answers but does not serve the model named.
UNSUPPORTED_MODEL = {
    "error": {"code": "UnsupportedModel",
              "message": "The model `m` does not exist."},
}
GENERIC_SERVER_ERROR = {
    "error": {"code": "Internal", "message": "boom"},
}

#: What `Tools().plan(spec)` returns on the default (no-probe) path, for the
#: spec below: a fresh key set or a dropped key is a shape change a host
#: would see, so the default path is pinned key by key. `next` was added in
#: #1296 so a host that called plan directly still sees the preflight and
#: the capped start; `ready` / `probe` stay off this path.
BASE_PLAN_KEYS = {
    "artifact_id", "estimate", "evolve_kwargs", "kind", "notes", "next", "ok",
    "spec", "tasks", "warnings",
}


class _Handler(BaseHTTPRequestHandler):
    url: str = ""
    body: bytes = b"{}"
    code: int = 400
    hits = 0
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with type(self).lock:
            type(self).hits += 1
        payload = (json.dumps(OK).encode() if type(self).code == 200
                   else type(self).body)
        self.send_response(type(self).code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):  # noqa: D401
        pass


@pytest.fixture
def endpoint(monkeypatch):
    _Handler.hits = 0
    _Handler.code = 400
    _Handler.body = b"{}"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Handler.url = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("FAKE_KEY", "sk-not-real")
    monkeypatch.setenv("FAKE_BASE_URL", _Handler.url)

    def use(*, code=400, body=None):
        _Handler.code = code
        _Handler.body = json.dumps(body if body is not None else {}).encode()
        _Handler.hits = 0

    yield use
    server.shutdown()
    server.server_close()


def _spec():
    model = {"ref": "openai_compatible", "model": "m", "api_key_env": "FAKE_KEY",
             "base_url_env": "FAKE_BASE_URL", "retries": 1}
    return {
        "version": 1,
        "kind": "text",
        "target": "You are a helpful assistant.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "zzz"} for i in range(8)]},
        "agent": dict(model),
        "reflect": dict(model),
        "evolve": {"rounds": 1, "n_workers": 1, "seed": 0},
    }


def test_a_refused_probe_makes_the_mcp_plan_refuse_the_start(tmp_path, endpoint):
    endpoint(code=400, body=ARK_SUBSCRIPTION)
    out = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)
    assert out["ok"] is False, out
    assert out["probe"]["ok"] is False
    failed = [row for row in out["probe"]["rows"] if row["state"] == "failed"]
    assert failed, out["probe"]["rows"]
    assert "start" not in out["next"].lower(), out["next"]
    assert _Handler.hits == 1          # one probe call, nothing else ran


def test_a_healthy_probe_keeps_the_mcp_plan_ok(tmp_path, endpoint):
    endpoint(code=200)
    out = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)
    assert out["ok"] is True, out
    assert out["probe"]["ok"] is True
    assert [row["state"] for row in out["probe"]["rows"]] == ["ok"]
    assert _Handler.hits == 1
    bound = out["estimate"]["agent_calls_upper_bound"]
    assert bound > 0
    # #1303: after a successful probe, next is the capped start only.
    assert out["next"] == (
        f"call start with `spec` and max_calls={bound}")
    assert "probe=true" not in out["next"]


def test_omitting_the_probe_returns_exactly_the_old_payload(tmp_path):
    out = Tools(str(tmp_path / "runs")).plan(_spec())
    assert set(out) == BASE_PLAN_KEYS, sorted(set(out) ^ BASE_PLAN_KEYS)
    assert "probe" not in out
    bound = out["estimate"]["agent_calls_upper_bound"]
    assert bound > 0
    assert "probe=true" in out["next"]
    assert f"max_calls={bound}" in out["next"]
    assert "do not start" in out["next"]
    assert "start" in out["next"]


def test_every_host_skill_teaches_the_probe(tmp_path):
    for host in HOSTS:
        install(host, home=str(tmp_path))
    skills = sorted(Path(tmp_path).rglob("SKILL.md"))
    assert len(skills) >= 5, skills
    for path in skills:
        text = path.read_text(encoding="utf-8").lower()
        assert "probe" in text, path
    # doctor reads the same host_status: every host is still wired and current.
    for host in HOSTS:
        status = host_status(host, home=str(tmp_path))
        assert status["state"] == "ok", (host, status)
        assert status["skill"] == "ok", (host, status)


def _write_spec(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(_spec()), encoding="utf-8")
    return str(path)


def _cli_plan(spec_path):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["plan", spec_path, "--json", "--probe"])
    return code, out.getvalue(), err.getvalue()


def test_both_surfaces_publish_the_same_refusal_triple(tmp_path, endpoint):
    """#1175: a refused probe prints one contract on both surfaces.

    `(ok, ready, next)` is identical -- ``false``, ``false``, the repair
    sentence. `ok` is not "the spec parsed": a run that cannot start is not
    success on either surface, and a host that ports its check from the CLI to
    MCP (or back) reaches the same verdict from either key.
    """
    endpoint(code=400, body=ARK_SUBSCRIPTION)

    cli_code, cli_out, cli_err = _cli_plan(_write_spec(tmp_path))
    cli_payload = json.loads(cli_out)
    mcp_payload = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)

    assert cli_code == 1, (cli_code, cli_err)
    cli_triple = (cli_payload["ok"], cli_payload["ready"], cli_payload["next"])
    mcp_triple = (mcp_payload["ok"], mcp_payload["ready"], mcp_payload["next"])
    assert cli_triple == mcp_triple, (cli_triple, mcp_triple)
    assert cli_triple[0] is False and cli_triple[1] is False
    assert cli_triple[2].startswith("renew the subscription"), cli_triple[2]
    assert cli_payload["probe"]["ok"] is False
    assert mcp_payload["probe"]["ok"] is False
    assert _Handler.hits == 2                  # one probe call per surface


def test_both_surfaces_publish_ok_and_ready_true_for_a_healthy_probe(tmp_path,
                                                                     endpoint):
    endpoint(code=200)

    cli_code, cli_out, cli_err = _cli_plan(_write_spec(tmp_path))
    cli_payload = json.loads(cli_out)
    mcp_payload = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)

    assert cli_code == 0, (cli_code, cli_err)
    assert (cli_payload["ok"], cli_payload["ready"]) == (True, True)
    assert (mcp_payload["ok"], mcp_payload["ready"]) == (True, True)
    bound = cli_payload["estimate"]["agent_calls_upper_bound"]
    assert bound == mcp_payload["estimate"]["agent_calls_upper_bound"]
    # Same already-probed advice, in each surface's verb: evolve vs start.
    assert "probe" not in cli_payload["next"]
    assert cli_payload["next"].endswith(f"--max-calls {bound}")
    assert mcp_payload["next"] == (
        f"call start with `spec` and max_calls={bound}")


def test_the_mcp_plan_without_a_probe_has_no_ready_key(tmp_path):
    out = Tools(str(tmp_path / "runs")).plan(_spec())
    assert "ready" not in out
    assert "probe" not in out
    assert "next" in out


def test_a_successful_mcp_plan_without_a_probe_names_the_preflight_and_cap(tmp_path):
    """#1296: the silent MCP plan success must name probe=true and a capped start."""
    out = Tools(str(tmp_path / "runs")).plan(_spec())
    assert out["ok"] is True, out
    bound = out["estimate"]["agent_calls_upper_bound"]
    assert out["next"] == (
        "call plan with `spec` and probe=true; if that refuses, follow "
        "its next and do not start; otherwise call start with `spec` and "
        f"max_calls={bound}")


def test_a_successful_mcp_plan_with_a_probe_names_only_the_capped_start(tmp_path,
                                                                      endpoint):
    """#1303: a successful probe must not ask to probe again, and must cap start."""
    endpoint(code=200)
    out = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)
    assert out["ok"] is True, out
    assert out["ready"] is True
    bound = out["estimate"]["agent_calls_upper_bound"]
    assert out["next"] == (
        f"call start with `spec` and max_calls={bound}")
    assert "probe=true" not in out["next"]
    assert _Handler.hits == 1


def test_the_plan_description_names_the_already_probed_start():
    from agentdescent.mcp import TOOL_DESCRIPTIONS

    text = TOOL_DESCRIPTIONS["plan"]
    assert "probe=true" in text and "max_calls" in text
    assert "only that capped" in text or "naming only that capped" in text
    # #1309: a refusal next is in tool language, not CLI verbs.
    assert "doctor" in text and "plan --probe" in text
    assert "agentdescent doctor" in text


def _failed_row_next(payload):
    failed = [row for row in payload["probe"]["rows"] if row.get("state") == "failed"]
    assert failed, payload["probe"]["rows"]
    return failed[0]["next"]


def test_a_provider_config_refusal_names_mcp_plan_probe_not_cli(tmp_path, endpoint):
    """#1309: a config refusal must name the plan tool, not `plan --probe`."""
    endpoint(code=404, body=UNSUPPORTED_MODEL)

    cli_code, cli_out, cli_err = _cli_plan(_write_spec(tmp_path))
    cli_payload = json.loads(cli_out)
    mcp_payload = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)

    assert cli_code == 1, (cli_code, cli_err)
    assert (cli_payload["ok"], cli_payload["ready"]) == (False, False)
    assert (mcp_payload["ok"], mcp_payload["ready"]) == (False, False)
    assert cli_payload["next"] == (
        "fix the hint in the error (model name, base URL, or API key "
        "variable) and re-run plan --probe")
    assert mcp_payload["next"] == (
        "fix the hint in the error (model name, base URL, or API key "
        "variable) and call plan with `spec` and probe=true")
    assert "agentdescent" not in mcp_payload["next"]
    assert "plan --probe" not in mcp_payload["next"]
    assert _failed_row_next(mcp_payload) == mcp_payload["next"]
    assert _failed_row_next(cli_payload) == cli_payload["next"]
    assert _Handler.hits == 2


def test_a_generic_probe_refusal_names_mcp_doctor_and_plan_not_cli(tmp_path, endpoint):
    """#1309: a generic refusal must name `doctor` and the plan tool, not CLI verbs."""
    endpoint(code=500, body=GENERIC_SERVER_ERROR)

    cli_code, cli_out, cli_err = _cli_plan(_write_spec(tmp_path))
    cli_payload = json.loads(cli_out)
    mcp_payload = Tools(str(tmp_path / "runs")).plan(_spec(), probe=True)

    assert cli_code == 1, (cli_code, cli_err)
    assert (cli_payload["ok"], cli_payload["ready"]) == (False, False)
    assert (mcp_payload["ok"], mcp_payload["ready"]) == (False, False)
    assert cli_payload["next"] == (
        "run `agentdescent doctor`, then re-run plan --probe")
    assert mcp_payload["next"] == (
        "call doctor, then call plan with `spec` and probe=true")
    assert "agentdescent" not in mcp_payload["next"]
    assert "plan --probe" not in mcp_payload["next"]
    assert _failed_row_next(mcp_payload) == mcp_payload["next"]
    assert _failed_row_next(cli_payload) == cli_payload["next"]
    assert _Handler.hits == 2


# Cost-cap validation for MCP plan, start and resume (#1457).
_INVALID_MCP_COSTS = [
    (field, value)
    for field in ("budget_usd", "usd_per_call")
    for value in (-1, float("nan"), float("inf"), float("-inf"))
]


@pytest.fixture
def cost_mcp(tmp_path, monkeypatch):
    from agentdescent import mcp, runstore

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid cost options must not probe or create a run")

    monkeypatch.setattr(mcp, "_with_probe", forbidden)
    monkeypatch.setattr(runstore, "create", forbidden)
    store = tmp_path / "runs"
    return Tools(str(store)), store


@pytest.mark.parametrize("command", ["plan", "start", "resume"])
@pytest.mark.parametrize("field,value", _INVALID_MCP_COSTS)
def test_mcp_rejects_negative_or_nonfinite_costs(cost_mcp, command, field, value):
    tools, store = cost_mcp
    kwargs = {field: value}
    if field == "budget_usd":
        kwargs["usd_per_call"] = 0.1
    if command == "resume":
        out = tools.resume("missing-run", **kwargs)
    elif command == "plan":
        out = tools.plan(_spec(), probe=True, **kwargs)
    else:
        out = tools.start(_spec(), **kwargs)
    if command != "resume":
        assert out["ok"] is False, out
    assert f"{field}: must be a non-negative number" in out["error"], out
    assert not store.exists()


@pytest.mark.parametrize("price", [None, 0])
def test_mcp_plan_budget_requires_price_like_start(cost_mcp, price):
    tools, store = cost_mcp
    kwargs = {"budget_usd": 1}
    if price is not None:
        kwargs["usd_per_call"] = price
    planned = tools.plan(_spec(), probe=True, **kwargs)
    started = tools.start(_spec(), **kwargs)
    assert planned["ok"] is False
    assert started["ok"] is False
    assert planned["error"] == started["error"]
    assert "budget_usd needs usd_per_call" in planned["error"]
    assert not store.exists()


@pytest.mark.parametrize("kwargs", [
    {}, {"usd_per_call": 0}, {"usd_per_call": 0.1},
    {"budget_usd": 0, "usd_per_call": 0.1},
    {"budget_usd": 0.01, "usd_per_call": 0.1},
    {"budget_usd": 1000, "usd_per_call": 0.1},
])
def test_mcp_plan_accepts_valid_costs(tmp_path, kwargs):
    out = Tools(str(tmp_path / "runs")).plan(_spec(), **kwargs)
    assert out["ok"] is True, out
    estimate = out["estimate"]
    if "usd_per_call" in kwargs:
        assert estimate["usd_upper_bound"] == pytest.approx(
            round(estimate["agent_calls_upper_bound"] * kwargs["usd_per_call"], 4))
    else:
        assert estimate.get("usd_upper_bound") is None
    warned = any("overshoot" in w for w in out["warnings"])
    assert warned == ("budget_usd" in kwargs and kwargs["budget_usd"] != 1000)


@pytest.mark.parametrize("kwargs", [
    {}, {"usd_per_call": 0},
    {"budget_usd": 0, "usd_per_call": 0.1},
    {"budget_usd": 1000, "usd_per_call": 0.1},
])
def test_mcp_start_accepts_valid_costs(tmp_path, monkeypatch, kwargs):
    from agentdescent import runstore

    class ReachedLaunch(Exception):
        pass

    def reached(*args, **kw):
        raise ReachedLaunch(kw)

    monkeypatch.setattr(runstore, "launch", reached)
    tools = Tools(str(tmp_path / "runs"))
    try:
        out = tools.start(_spec(), **kwargs)
    except ReachedLaunch as e:
        assert e.args[0]["budget_usd"] == kwargs.get("budget_usd")
        assert e.args[0]["usd_per_call"] == kwargs.get("usd_per_call")
    else:
        pytest.fail(f"valid cost options did not reach launch: {out}")


# Rounds and workers validation for MCP plan and start (#1456).
def _count_mcp_spec(counts):
    return {
        "kind": "text", "target": "Be helpful.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "a"} for i in range(8)]},
        "agent": "echo",
        "evolve": {"seed": 0, **counts},
    }


@pytest.mark.parametrize("command", ["plan", "start"])
@pytest.mark.parametrize("field", ["rounds", "n_workers"])
@pytest.mark.parametrize("value", [0, -1, 1.5, True, False, "2"])
def test_mcp_rejects_invalid_rounds_and_workers(tmp_path, monkeypatch, command, field, value):
    from agentdescent import runstore

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid counts must not create or launch a run")

    monkeypatch.setattr(runstore, "create", forbidden)
    monkeypatch.setattr(runstore, "launch", forbidden)
    store = tmp_path / "runs"
    out = getattr(Tools(str(store)), command)(_count_mcp_spec({field: value}))
    assert out["ok"] is False, out
    assert f"evolve.{field}: must be an integer >= 1, got {value!r}" in out["error"]
    assert not store.exists()


@pytest.mark.parametrize("counts", [
    {}, {"rounds": 1, "n_workers": 1}, {"rounds": 2, "n_workers": 3},
    {"rounds": None, "n_workers": None},
])
def test_mcp_accepts_valid_rounds_and_workers(tmp_path, monkeypatch, counts):
    from agentdescent import runstore

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    store = tmp_path / "runs"
    tools = Tools(str(store))
    spec = _count_mcp_spec(counts)
    planned = tools.plan(spec)
    assert planned["ok"] is True, planned
    assert planned["estimate"]["agent_calls_upper_bound"] > 0
    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        tools.start(spec)
    assert not store.exists()


# prompt_template validation for MCP plan and start (#1455).
@pytest.mark.parametrize("kind", ["skill_dir", "skill_library", "agent_dir"])
@pytest.mark.parametrize("index", range(4))
def test_mcp_rejects_invalid_prompt_template(tmp_path, monkeypatch, kind, index):
    from agentdescent import probe, runstore
    from tests.test_evolvespec import (
        INVALID_PROMPT_TEMPLATES, assert_prompt_template_error, prompt_template_spec,
    )

    calls = []

    def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("invalid prompt_template must not probe or create a run")

    monkeypatch.setattr(probe, "probe_payload", forbidden)
    monkeypatch.setattr(runstore, "create", forbidden)
    monkeypatch.setattr(runstore, "launch", forbidden)
    store = tmp_path / "runs"
    tools = Tools(str(store))
    template, detail = INVALID_PROMPT_TEMPLATES[index]
    spec = prompt_template_spec(tmp_path, kind, template)
    results = [tools.plan(spec), tools.plan(spec, probe=True), tools.start(spec)]
    for out in results:
        assert out["ok"] is False, out
        assert_prompt_template_error(out["error"], detail)
        assert out["error"] == results[0]["error"]
    assert calls == []
    assert not store.exists()


@pytest.mark.parametrize("kind", ["skill_dir", "skill_library", "agent_dir"])
@pytest.mark.parametrize("template", [
    "{prompt}", "{tree_dir}", "{name}", "{{literal}}", None, "",
])
def test_mcp_accepts_valid_prompt_templates(tmp_path, monkeypatch, kind, template):
    from agentdescent import runstore
    from tests.test_evolvespec import prompt_template_spec

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    store = tmp_path / "runs"
    tools = Tools(str(store))
    spec = prompt_template_spec(tmp_path, kind, template)
    planned = tools.plan(spec)
    assert planned["ok"] is True, planned
    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        tools.start(spec)
    assert not store.exists()
