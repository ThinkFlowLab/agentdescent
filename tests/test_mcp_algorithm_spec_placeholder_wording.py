"""MCP algorithm_spec placeholder refusals name tools, not CLI (#1319)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.integrations import FORWARDED_ENV, provider_key_names
from agentdescent.mcp import (
    TOOL_DESCRIPTIONS,
    Tools,
    _mcp_gate_wording,
    _placeholder_refusal_next,
)

from tests.test_mcp_algorithm_spec import _FLAGS, _prompt_and_cases

# A box with ARK_API_KEY also placeholders default_base_url; CI does not.
# Clear provider keys so the refusal path matches a clean host.
_KEYS = tuple(provider_key_names()) + ("OPENAI_API_KEY", "OPENAI_BASE_URL",
                                        "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY")


def _clear_provider_keys(monkeypatch):
    for name in set(_KEYS) | set(FORWARDED_ENV):
        monkeypatch.delenv(name, raising=False)


def test_mcp_gate_wording_rewrites_placeholder_phrases():
    warning = (
        "`agent.model` and `agent.default_base_url` in spec.json are "
        "placeholders: the model (and the endpoint for a non-OpenAI key) "
        "come from you, never a guess. Fill them in, or re-run with "
        "`--model` / `--base-url`; `plan` refuses the spec until then"
    )
    rewritten = _mcp_gate_wording(warning)
    assert "re-call algorithm_spec with `model` and `base_url`" in rewritten
    assert "--model" not in rewritten
    assert "--base-url" not in rewritten

    err = (
        "agent.model is still the placeholder '<your-model>' that `init` "
        "wrote; put the real value there (it comes from the user, never "
        "guess it)"
    )
    rewritten_err = _mcp_gate_wording(err)
    assert "that algorithm_spec wrote" in rewritten_err
    assert "`init`" not in rewritten_err
    assert "is still the placeholder" in rewritten_err
    # Even a model-only placeholder error names both Path A fields,
    # so a clean CI host (no ARK_API_KEY) still hears base_url.
    assert "re-call algorithm_spec with `model` and `base_url`" in rewritten_err
    assert "never guess" in rewritten_err


def test_mcp_algorithm_spec_placeholder_refusal_names_tools_not_cli(
        tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    prompt, cases = _prompt_and_cases(tmp_path, n=12)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases),
        rounds=1, workers=1,
        out=str(tmp_path / "gepa.spec.json"),
    )
    assert r.get("ok") is False, r
    warns = " ".join(w for w in (r.get("warnings") or []) if isinstance(w, str))
    err = r.get("error") or ""
    nxt = r.get("next") or ""
    for text, label in ((warns, "warnings"), (err, "error")):
        assert "algorithm_spec" in text, (label, text)
        assert "model" in text and "base_url" in text, (label, text)
        assert "--model" not in text, (label, text)
        assert "--base-url" not in text, (label, text)
        assert "`init`" not in text, (label, text)
    assert nxt == _placeholder_refusal_next()
    assert "algorithm_spec" in nxt
    assert "model" in nxt and "base_url" in nxt
    assert "never guess" in nxt
    assert "do not start" in nxt
    assert "fix the written spec" not in nxt
    assert "then call plan" not in nxt
    assert "--model" not in nxt


def test_mcp_algorithm_spec_with_model_and_base_url_unchanged(
        tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    prompt, cases = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases),
        rounds=1, workers=1, **_FLAGS,
    )
    assert r.get("ok") is True, r
    assert "probe=true" in r["next"]
    assert "call start" in r["next"]
    assert "max_calls=" in r["next"]
    assert "re-call algorithm_spec" not in r["next"]


def test_cli_algorithms_run_still_speaks_cli_flags(tmp_path, capsys, monkeypatch):
    _clear_provider_keys(monkeypatch)
    prompt, cases = _prompt_and_cases(tmp_path, n=12)
    out = tmp_path / "cli.spec.json"
    rc = cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ])
    assert rc != 0
    payload = json.loads(capsys.readouterr().out)
    text = json.dumps(payload)
    assert "re-run with `--model` / `--base-url`" in text
    assert "that `init` wrote" in text
    assert "re-call algorithm_spec" not in text
    assert "that algorithm_spec wrote" not in text
    nxt = payload.get("next") or ""
    assert "re-run algorithms run with --model / --base-url" in nxt, nxt
    assert "placeholders" in nxt, nxt
    assert f"then agentdescent plan {out} --probe" in nxt, nxt
    assert nxt != f"agentdescent plan {out} --probe"
    assert "re-call algorithm_spec" not in nxt


def test_algorithm_spec_description_names_placeholder_wording():
    text = TOOL_DESCRIPTIONS["algorithm_spec"]
    assert "model" in text and "base_url" in text
    assert "never guess" in text
    assert "--model" in text  # named as what not to say
    assert "`init`" in text or "init" in text
    assert "not a CLI `plan` command" in text
