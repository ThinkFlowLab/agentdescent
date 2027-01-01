"""A Floo sandbox is mostly its spec-to-SDK mapping, so that is what is asserted.

Two halves, as in `test_sandbox_container.py`:

* **construction** -- which `Sandbox.create` arguments a spec produces, the
  exec-shim prefix, and the sync-up/run/sync-back sequence, all against a
  fake SDK object. This needs no network and no key, so it runs everywhere.
* **behaviour** -- does the candidate actually run in a micro-VM on Floo.
  That needs a real key and is skipped without one (`FLOO_API_KEY` or
  `FLOO_KEY` in the environment, plus the `floo` extra installed).

Only the second half can prove isolation, so the first half is written to
make the second half's failures obvious rather than to stand in for it.
"""

import os
import sys
import time

import pytest

from agentdescent.policies import SandboxProvider, SandboxSpec
from agentdescent.sandbox_floo import (
    FLOO_WORKDIR, FlooError, FlooProvider, FlooSandbox, run_remote,
)


class FakeFilesystem:
    """An in-memory stand-in for `Sandbox.filesystem` (absolute paths)."""

    def __init__(self):
        self.files = {}
        self.dirs = {"/"}

    def make_directory(self, path):
        parts = path.strip("/").split("/") if path.strip("/") else []
        for i in range(len(parts)):
            self.dirs.add("/" + "/".join(parts[:i + 1]))

    def write_bytes(self, data, path):
        self.make_directory(os.path.dirname(path))
        self.files[path] = bytes(data)

    def read_bytes(self, path):
        return self.files[path]

    def remove(self, path, recursive=False):
        self.files = {p: d for p, d in self.files.items()
                      if not (p == path or p.startswith(path + "/"))}
        self.dirs = {d for d in self.dirs
                     if not (d == path or d.startswith(path + "/"))}

    def list_files(self, path):
        prefix = path.rstrip("/") + "/"
        entries = []
        for d in sorted(self.dirs):
            if d.startswith(prefix) and "/" not in d[len(prefix):]:
                entries.append(FakeEntry(d, is_dir=True))
        for f in sorted(self.files):
            if f.startswith(prefix) and "/" not in f[len(prefix):]:
                entries.append(FakeEntry(f, is_dir=False))
        return entries


class FakeEntry:
    def __init__(self, path, is_dir):
        self.path = path
        self._is_dir = is_dir

    def is_dir(self):
        return self._is_dir

    def is_file(self):
        return not self._is_dir


class FakeStream:
    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text


class FakeProcess:
    def __init__(self, out="", err="", code=0):
        self.stdout = FakeStream(out)
        self.stderr = FakeStream(err)
        self._code = code

    def wait(self):
        return self._code


class FakeRemote:
    """One fake Floo sandbox: records execs, holds an in-memory tree."""

    def __init__(self, object_id="sbx-1"):
        self.object_id = object_id
        self.filesystem = FakeFilesystem()
        self.tags = {}
        self.execs = []
        self.terminated = False
        self.next_process = FakeProcess()

    def set_tags(self, tags):
        self.tags = dict(tags)

    def get_tags(self):
        return dict(self.tags)

    def exec(self, *cmd, workdir=None, env=None):
        self.execs.append((list(cmd), workdir, dict(env or {})))
        return self.next_process

    def terminate(self):
        self.terminated = True


class FakeImage:
    @staticmethod
    def debian_slim():
        return ("debian_slim", None)

    @staticmethod
    def from_registry(tag):
        return ("from_registry", tag)


class FakeApp:
    app_id = "app-1"

    @staticmethod
    def lookup(name, create_if_missing=False):
        FakeSDK.lookups.append((name, create_if_missing))
        return FakeApp()


class FakeSandboxClass:
    @staticmethod
    def create(app=None, **kwargs):
        FakeSDK.creates.append((app, kwargs))
        remote = FakeRemote(object_id=f"sbx-{len(FakeSDK.creates)}")
        FakeSDK.remotes.append(remote)
        return remote

    @staticmethod
    def list(app_id=None):
        return iter(list(FakeSDK.remotes))


class FakeSDK:
    App = FakeApp
    Image = FakeImage
    Sandbox = FakeSandboxClass
    lookups = []
    creates = []
    remotes = []

    @classmethod
    def reset(cls):
        cls.lookups, cls.creates, cls.remotes = [], [], []


@pytest.fixture(autouse=True)
def fake_sdk():
    FakeSDK.reset()
    yield FakeSDK


def provider(**kw):
    return FlooProvider(sdk=FakeSDK, **kw)


# ---------------------------------------------------------------------------
# Defaults are closed
# ---------------------------------------------------------------------------

def test_a_spec_that_asks_for_nothing_gets_no_network_and_the_default_image():
    kwargs = provider().create_kwargs(SandboxSpec())
    assert kwargs["block_network"] is True
    assert kwargs["image"] == ("debian_slim", None)
    assert "env" not in kwargs and "cpu" not in kwargs and "memory" not in kwargs


def test_only_inherit_opens_the_network():
    p = provider()
    assert p.create_kwargs(SandboxSpec(network="none"))["block_network"] is True
    assert p.create_kwargs(SandboxSpec(network="inherit"))["block_network"] is False


def test_spec_fields_map_to_create_arguments(monkeypatch):
    monkeypatch.setenv("CANDIDATE_TOKEN", "sekrit")
    monkeypatch.delenv("UNSET_TOKEN", raising=False)
    spec = SandboxSpec(image="python:3.11-slim", cpu=2.0, memory_mb=2048,
                       timeout_s=600,
                       env_allowlist=("CANDIDATE_TOKEN", "UNSET_TOKEN", "BAD*"))
    kwargs = provider(image="ignored:tag").create_kwargs(spec)
    assert kwargs["image"] == ("from_registry", "python:3.11-slim")
    assert kwargs["cpu"] == 2.0 and kwargs["memory"] == 2048
    assert kwargs["timeout"] == 600
    # Allowlisted and set only; a trailing-* name never forwards.
    assert kwargs["env"] == {"CANDIDATE_TOKEN": "sekrit"}


def test_the_provider_image_is_used_when_the_spec_names_none():
    kwargs = provider(image="python:3.12-slim").create_kwargs(SandboxSpec())
    assert kwargs["image"] == ("from_registry", "python:3.12-slim")


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

def test_acquire_creates_tags_and_makes_the_workdir(tmp_path):
    sb = provider().acquire(SandboxSpec(workspace_root=str(tmp_path)))
    assert sb.sandbox_id == "sbx-1" and os.path.isdir(sb.root)
    remote = FakeSDK.remotes[0]
    assert remote.tags["agentdescent.lease"] == sb.lease_id
    assert FLOO_WORKDIR in remote.filesystem.dirs
    assert FakeSDK.lookups == [("agentdescent", True)]


def test_a_failed_create_does_not_leave_a_workspace_behind(tmp_path, monkeypatch):
    def boom(app=None, **kwargs):
        raise RuntimeError("no such image")

    monkeypatch.setattr(FakeSandboxClass, "create", staticmethod(boom))
    with pytest.raises(RuntimeError):
        provider().acquire(SandboxSpec(workspace_root=str(tmp_path)))
    assert os.listdir(tmp_path) == [], "a failed acquire kept its directory"


def test_a_failed_setup_after_create_terminates_the_remote(tmp_path, monkeypatch):
    """If create succeeds but set_tags/make_directory fails, terminate the
    remote: without a started tag, reap would not reclaim it."""
    real_create = FakeSandboxClass.create

    def create_then_fail_tags(app=None, **kwargs):
        remote = real_create(app=app, **kwargs)
        def boom(tags):
            raise RuntimeError("tags rejected")
        remote.set_tags = boom
        return remote

    monkeypatch.setattr(FakeSandboxClass, "create", staticmethod(create_then_fail_tags))
    with pytest.raises(RuntimeError, match="tags rejected"):
        provider().acquire(SandboxSpec(workspace_root=str(tmp_path)))
    assert FakeSDK.remotes and FakeSDK.remotes[0].terminated
    assert os.listdir(tmp_path) == [], "a failed acquire kept its directory"


def test_release_terminates_and_never_raises(tmp_path):
    p = provider()
    sb = p.acquire(SandboxSpec(workspace_root=str(tmp_path)))
    p.release(sb)
    assert FakeSDK.remotes[0].terminated and not os.path.exists(sb.root)

    def boom():
        raise RuntimeError("service went away")

    FakeSDK.remotes[0].terminate = boom
    p.release(sb)                       # second release, failing terminate


def test_reset_empties_both_sides(tmp_path):
    p = provider()
    sb = p.acquire(SandboxSpec(workspace_root=str(tmp_path)))
    with open(os.path.join(sb.root, "host.txt"), "w") as fh:
        fh.write("host")
    FakeSDK.remotes[0].filesystem.write_bytes(b"remote", FLOO_WORKDIR + "/r.txt")
    p.reset(sb)
    assert os.listdir(sb.root) == []
    assert FakeSDK.remotes[0].filesystem.files == {}
    assert FLOO_WORKDIR in FakeSDK.remotes[0].filesystem.dirs


def test_reap_terminates_only_stale_tagged_sandboxes():
    p = provider(ttl=300.0)
    stale, fresh, untagged = FakeRemote("a"), FakeRemote("b"), FakeRemote("c")
    stale.tags = {"agentdescent.started": str(int(time.time()) - 10_000)}
    fresh.tags = {"agentdescent.started": str(int(time.time()))}
    FakeSDK.remotes = [stale, fresh, untagged]
    assert p.reap() == 1
    assert stale.terminated and not fresh.terminated and not untagged.terminated


def test_the_provider_satisfies_the_protocol():
    assert isinstance(provider(), SandboxProvider)


def test_construction_without_the_sdk_names_the_install_line(monkeypatch):
    monkeypatch.setitem(sys.modules, "floo_sandbox", None)
    monkeypatch.delenv("FLOO_API_KEY", raising=False)
    monkeypatch.delenv("FLOO_KEY", raising=False)
    if sys.version_info < (3, 10):
        pytest.skip("the 3.9 message is a different one")
    with pytest.raises(FlooError, match=r"agentdescent\[floo\]"):
        FlooProvider()


# ---------------------------------------------------------------------------
# The exec shim
# ---------------------------------------------------------------------------

def test_the_exec_prefix_is_the_shim_with_names_only_on_the_argv():
    sb = FlooSandbox(id="s", root="/host/ws", fingerprint="f", lease_id="l",
                     sandbox_id="sbx-9",
                     env_allowlist=("CANDIDATE_TOKEN", "BAD*"))
    prefix = sb.exec_prefix()
    assert prefix[:4] == [sys.executable, "-m", "agentdescent.sandbox_floo",
                          "--sandbox-id"]
    assert prefix[4] == "sbx-9" and prefix[-1] == "--"
    assert prefix.count("--env-name") == 1
    assert "CANDIDATE_TOKEN" in prefix and "BAD*" not in prefix


def test_run_remote_syncs_up_runs_and_syncs_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CANDIDATE_TOKEN", "sekrit")
    (tmp_path / "main.py").write_text("print('hi')\n")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n")
    remote = FakeRemote()
    remote.filesystem.make_directory(FLOO_WORKDIR)
    remote.next_process = FakeProcess(out="hi\n", err="warn\n", code=3)

    code = run_remote(remote, str(tmp_path), ["python", "main.py"],
                      env_names=("CANDIDATE_TOKEN", "UNSET_TOKEN"))

    assert code == 3
    assert remote.filesystem.files[FLOO_WORKDIR + "/main.py"] == b"print('hi')\n"
    assert remote.filesystem.files[FLOO_WORKDIR + "/pkg/mod.py"] == b"x = 1\n"
    cmd, workdir, env = remote.execs[0]
    assert cmd == ["python", "main.py"] and workdir == FLOO_WORKDIR
    assert env["HOME"] == FLOO_WORKDIR and env["PWD"] == FLOO_WORKDIR
    assert env["CANDIDATE_TOKEN"] == "sekrit" and "UNSET_TOKEN" not in env
    captured = capsys.readouterr()
    assert captured.out == "hi\n" and captured.err == "warn\n"


def test_run_remote_downloads_what_the_candidate_wrote(tmp_path):
    remote = FakeRemote()
    remote.filesystem.write_bytes(b"result", FLOO_WORKDIR + "/out/result.txt")
    assert run_remote(remote, str(tmp_path), ["true"]) == 0
    assert (tmp_path / "out" / "result.txt").read_bytes() == b"result"


# ---------------------------------------------------------------------------
# Behaviour -- only a real Floo key can answer these
# ---------------------------------------------------------------------------

needs_floo = pytest.mark.skipif(
    not (os.environ.get("FLOO_API_KEY") or os.environ.get("FLOO_KEY")),
    reason="no Floo API key in the environment")


@needs_floo
def test_a_candidate_runs_in_the_sandbox_not_on_the_host(tmp_path):
    pytest.importorskip("floo_sandbox")
    from agentdescent.sandbox import SandboxPool

    pool = SandboxPool(FlooProvider(), max_sandboxes=1)
    try:
        with pool.lease(SandboxSpec(workspace_root=str(tmp_path))) as sb:
            with open(os.path.join(sb.root, "probe.py"), "w") as fh:
                fh.write("import os; print(os.getcwd())\n")
            import subprocess
            out = subprocess.run([*sb.exec_prefix(), "python3", "probe.py"],
                                 capture_output=True, text=True, timeout=300)
            assert out.returncode == 0, out.stderr
            assert out.stdout.strip() == FLOO_WORKDIR
    finally:
        pool.close()
