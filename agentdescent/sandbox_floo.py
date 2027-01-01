"""A sandbox on Floo: the remote/microVM row of the isolation table.

`docs/sandboxes.md` has listed ``remote / microVM: not implemented`` since the
container provider landed. This is that row, backed by Floo sandboxes through
the optional ``floo-sandbox`` SDK (``pip install "agentdescent[floo]"``):
candidate code runs in an isolated micro-VM on Floo's infrastructure instead
of on this machine, so the host filesystem, network and credentials are not
reachable from it at all -- a stronger boundary than a container, which still
shares the host kernel.

**Why an optional SDK here when the container provider refused one.** The
container provider could shell out to a CLI that is already on the machine;
there is no Floo CLI on the machine, and hand-rolling its wire protocol would
be worse than depending on its SDK. So the SDK is imported lazily, only when
a `FlooProvider` is constructed, and the core still installs and runs with no
Floo dependency. The SDK needs Python >= 3.10 while this package supports
3.9, so the ``floo`` extra carries the same version marker as ``mcp`` and
construction on 3.9 says why it cannot proceed.

**Why execution goes through a shim subprocess.** `runners._sh` runs a gate
command locally, in front of whatever prefix the sandbox offers
(`exec_prefix`). A container can offer ``docker exec``; a remote sandbox has
no local command, so the prefix is this module run as a script
(``python -m agentdescent.sandbox_floo``), which reconnects to the sandbox by
id, syncs the staged workspace up, runs the command there, syncs the result
back, and exits with the command's exit code. Staging therefore stays
exactly where it is -- host-side, `FileTree`, frozen overlay and fixtures
unchanged -- and only execution moves, as with the container provider.

Sync is overwrite-only in both directions: a file deleted on one side is not
deleted on the other, and symlinks are not followed. That is the honest
limit of a file-API sync, and it is why reuse still resets both sides.

**Credentials.** The SDK reads ``FLOO_API_KEY`` (and ``FLOO_ORG_ID`` for a
person's key); ``FLOO_KEY`` is accepted as an alias and mapped onto it for
the SDK calls only. The key never enters a `SandboxSpec`, the candidate
environment, or an argv: the shim inherits the host environment because it
runs on the host, and forwards only the spec's allowlisted names into the
sandbox, by value over the SDK connection -- never on a command line.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence

from .policies import SandboxSpec

__all__ = [
    "FLOO_WORKDIR",
    "FlooError",
    "FlooProvider",
    "FlooSandbox",
]

#: Where the workspace lives inside the Floo sandbox. Same fixed path as the
#: container provider's mount, so a command written against one provider
#: names the same paths under the other.
FLOO_WORKDIR = "/work"

_WS_PREFIX = "agentdescent-ws-"
_APP_NAME = "agentdescent"


class FlooError(RuntimeError):
    """Floo could not provision or reach a sandbox, with the remedy attached."""


@contextmanager
def _sdk_env() -> Iterator[None]:
    """Present ``FLOO_KEY`` to the SDK under the name it reads, then restore.

    The SDK captures the key into its client at lookup/creation time, so the
    alias only has to be visible for the duration of the call -- leaving it
    set would hand a credential to every later subprocess this process
    spawns, which is the leak `SandboxSpec` refuses to carry."""
    if os.environ.get("FLOO_API_KEY") or not os.environ.get("FLOO_KEY"):
        yield
        return
    os.environ["FLOO_API_KEY"] = os.environ["FLOO_KEY"]
    try:
        yield
    finally:
        del os.environ["FLOO_API_KEY"]


def _load_sdk() -> Any:
    if sys.version_info < (3, 10):
        raise FlooError(
            "the Floo sandbox provider needs Python >= 3.10 (the "
            "floo-sandbox SDK does); this interpreter is "
            f"{sys.version_info.major}.{sys.version_info.minor}. The "
            "default local provider and the container provider still work.")
    try:
        import floo_sandbox
    except ImportError as e:
        raise FlooError(
            "the Floo sandbox provider needs the floo-sandbox SDK: "
            'pip install "agentdescent[floo]" (or pip install '
            "floo-sandbox), and set FLOO_API_KEY (or FLOO_KEY) to a Floo "
            "API key. Without it, the default local provider still works, "
            "but it is not a boundary (see docs/sandboxes.md).") from e
    if not (os.environ.get("FLOO_API_KEY") or os.environ.get("FLOO_KEY")):
        raise FlooError(
            "no Floo API key: set FLOO_API_KEY (or FLOO_KEY) to a Floo API "
            "key; for a person's key also set FLOO_ORG_ID to the org the "
            "sandboxes belong in. Failing at construction, not at the first "
            "rollout, is the point.")
    return floo_sandbox


@dataclass
class FlooSandbox:
    """A Floo sandbox, plus the host directory staged into it."""

    id: str
    root: str                  # host path -- staging still happens here
    fingerprint: str
    lease_id: str
    sandbox_id: str
    env_allowlist: Sequence[str] = ()
    acquired_at: float = 0.0

    #: The SDK object, kept so release/kill need no reconnect. Excluded from
    #: repr/eq: it is a live connection, not part of the sandbox's identity.
    _remote: Any = field(default=None, repr=False, compare=False)
    _killer: Optional[Callable[[], None]] = field(
        default=None, repr=False, compare=False)

    def exec_prefix(self) -> List[str]:
        """What to put in front of a command so it runs in this sandbox.

        The prefix is this module as a script: it reconnects by sandbox id,
        syncs `root` up to `FLOO_WORKDIR`, runs the command there with
        ``HOME``/``PWD`` naming paths inside the sandbox, syncs back, and
        exits with the command's code. Only allowlisted variable *names*
        ride the argv; the shim reads their values from the host environment
        it inherits and forwards them over the SDK connection."""
        prefix = [sys.executable, "-m", "agentdescent.sandbox_floo",
                  "--sandbox-id", self.sandbox_id, "--root", self.root]
        for name in self.env_allowlist:
            if not name.endswith("*"):   # same refusal as the container provider
                prefix += ["--env-name", name]
        prefix.append("--")
        return prefix

    def kill(self) -> None:
        """Terminate the sandbox. Called on timeout, where killing the local
        shim would only have killed the messenger."""
        if self._killer is not None:
            self._killer()


class FlooProvider:
    """Provisions Floo sandboxes, one per lease.

    Implements the same three methods as `WorkspaceProvider` and
    `ContainerProvider` (plus `reset`/`renew`/`kill`, as they do), so
    `SandboxPool` bounds remote sandboxes with the same ceiling as local
    ones. ``sdk`` is injectable for the same reason the container provider's
    command runner is: the mapping from spec to SDK call is the logic, and
    it can be asserted exactly with no network and no key.
    """

    def __init__(self, image: Optional[str] = None, *,
                 app_name: str = _APP_NAME, ttl: float = 300.0,
                 timeout: int = 3600, sdk: Any = None) -> None:
        # `image=None` means the SDK's default Debian+Python image; a string
        # is a registry tag, the same spelling SandboxSpec.image carries.
        self.image = image
        self.app_name = app_name
        self.ttl = ttl
        # The sandbox's own lifetime ceiling, not a per-command timeout
        # (runners enforce that): generous by default so a long rollout is
        # ended by its lease, not by a clock nobody set. A spec's
        # timeout_s, when given, wins per sandbox.
        self.timeout = timeout
        self._sdk = sdk if sdk is not None else _load_sdk()
        self._app: Any = None
        self._n = 0

    # -- spec -> SDK call ------------------------------------------------------

    def create_kwargs(self, spec: SandboxSpec) -> Dict[str, Any]:
        """The `Sandbox.create` arguments for one spec. Public: it is the logic.

        Defaults are closed, as the container provider's are: no network
        unless the spec says ``"inherit"``, no environment beyond the
        allowlisted names that are actually set."""
        image = spec.image or self.image
        kwargs: Dict[str, Any] = {
            "image": (self._sdk.Image.from_registry(image) if image
                      else self._sdk.Image.debian_slim()),
            "timeout": int(spec.timeout_s) if spec.timeout_s else self.timeout,
            # Closed unless asked, per field: only "inherit" connects it.
            "block_network": spec.network != "inherit",
        }
        env = {name: os.environ[name] for name in spec.env_allowlist
               if not name.endswith("*") and os.environ.get(name) is not None}
        if env:
            kwargs["env"] = env
        if spec.cpu:
            kwargs["cpu"] = spec.cpu
        if spec.memory_mb:
            kwargs["memory"] = int(spec.memory_mb)   # MiB, as the spec spells it
        return kwargs

    def _lookup_app(self) -> Any:
        if self._app is None:
            with _sdk_env():
                self._app = self._sdk.App.lookup(
                    self.app_name, create_if_missing=True)
        return self._app

    # -- SandboxProvider ------------------------------------------------------

    def acquire(self, spec: SandboxSpec) -> FlooSandbox:
        ws = tempfile.mkdtemp(prefix=_WS_PREFIX, dir=spec.workspace_root)
        remote = None
        try:
            lease_id = uuid.uuid4().hex
            with _sdk_env():
                remote = self._sdk.Sandbox.create(
                    app=self._lookup_app(), **self.create_kwargs(spec))
                # Our own clock, as the container provider labels it: reap
                # ages orphans by this tag, not by a listing timestamp
                # whose format is the service's to change.
                remote.set_tags({"agentdescent.lease": lease_id,
                                 "agentdescent.started": str(int(time.time()))})
                remote.filesystem.make_directory(FLOO_WORKDIR)
        except Exception:
            # Create may have succeeded before set_tags / make_directory
            # failed; without a started tag, reap will not reclaim it.
            if remote is not None:
                try:
                    remote.terminate()
                except Exception:
                    pass
            shutil.rmtree(ws, ignore_errors=True)
            raise
        self._n += 1
        sandbox = FlooSandbox(
            id=f"floo-{os.getpid()}-{self._n}", root=ws,
            fingerprint=spec.fingerprint(), lease_id=lease_id,
            sandbox_id=remote.object_id,
            env_allowlist=tuple(spec.env_allowlist),
            acquired_at=time.time(), _remote=remote)
        sandbox._killer = lambda: self.kill(sandbox)
        return sandbox

    def release(self, sandbox: FlooSandbox) -> None:
        """Terminate the sandbox and remove the workspace. Never raises:
        release runs from a `finally`, including on the path where the
        rollout already failed."""
        try:
            if sandbox._remote is not None:
                sandbox._remote.terminate()
        except Exception:
            pass
        shutil.rmtree(sandbox.root, ignore_errors=True)

    def reset(self, sandbox: FlooSandbox) -> None:
        """Empty both sides for reuse. Clearing only the host directory
        would leave the previous candidate's files in the sandbox, which is
        the leak reuse must not have; the remote tree goes first, then the
        host one, so a failure mid-reset cannot hand back a dirty sandbox
        that looks clean."""
        if sandbox._remote is not None:
            fs = sandbox._remote.filesystem
            try:
                fs.remove(FLOO_WORKDIR, recursive=True)
            except Exception:
                pass
            fs.make_directory(FLOO_WORKDIR)
        for name in os.listdir(sandbox.root):
            path = os.path.join(sandbox.root, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    os.remove(path)
                except OSError:
                    pass

    def renew(self, sandbox: FlooSandbox) -> None:
        """No-op: a remote sandbox's liveness is Floo's to track, and its
        `timeout` is the backstop for an owner that never releases."""

    def kill(self, sandbox: FlooSandbox) -> None:
        """Terminate the sandbox now. Used on timeout: the sandbox is
        per-lease and disposable, so ending it is simpler and more complete
        than hunting the process inside it."""
        try:
            if sandbox._remote is not None:
                sandbox._remote.terminate()
        except Exception:
            pass

    def reap(self, older_than: Optional[float] = None) -> int:
        """Terminate this app's sandboxes whose lease nobody renewed.

        The same idea as the workspace lease file and the container label,
        asked of Floo instead: anything in the app carrying our started tag
        and older than the TTL is an orphan of a killed run. A sandbox
        whose age cannot be read is left alone -- leaking one costs only
        until its own `timeout` ends it, deleting a live one costs
        somebody's rollout."""
        ttl = self.ttl if older_than is None else older_than
        removed = 0
        try:
            with _sdk_env():
                app = self._lookup_app()
                candidates = list(self._sdk.Sandbox.list(app_id=app.app_id))
        except Exception:
            return 0
        for remote in candidates:
            try:
                started = float(remote.get_tags().get("agentdescent.started", ""))
            except Exception:
                continue
            if time.time() - started <= ttl:
                continue
            try:
                remote.terminate()
                removed += 1
            except Exception:
                continue
        return removed


# ---------------------------------------------------------------------------
# The exec shim: `python -m agentdescent.sandbox_floo --sandbox-id ID
#                 --root WS [--env-name NAME]... -- CMD...`
# ---------------------------------------------------------------------------

def _upload(fs: Any, root: str) -> None:
    """Copy the staged host tree into the sandbox, overwriting same paths."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if not os.path.islink(os.path.join(dirpath, d))]
        rel = os.path.relpath(dirpath, root)
        remote_dir = FLOO_WORKDIR if rel == "." else (
            FLOO_WORKDIR + "/" + rel.replace(os.sep, "/"))
        fs.make_directory(remote_dir)
        for name in filenames:
            local = os.path.join(dirpath, name)
            if os.path.islink(local) or not os.path.isfile(local):
                continue            # symlinks are not followed, by design
            with open(local, "rb") as fh:
                fs.write_bytes(fh.read(), remote_dir + "/" + name)


def _download(fs: Any, root: str, remote_dir: str = FLOO_WORKDIR) -> None:
    """Copy the sandbox tree back over the host workspace, mirroring the
    container provider's bind mount: what the candidate wrote is what the
    host sees afterwards. Overwrite-only; deletions do not propagate."""
    for entry in fs.list_files(remote_dir):
        rel = entry.path[len(FLOO_WORKDIR):].lstrip("/")
        local = os.path.join(root, *rel.split("/")) if rel else root
        if entry.is_dir():
            os.makedirs(local, exist_ok=True)
            _download(fs, root, entry.path)
        elif entry.is_file():
            os.makedirs(os.path.dirname(local), exist_ok=True)
            with open(local, "wb") as fh:
                fh.write(fs.read_bytes(entry.path))
        # symlinks and anything else: not materialised on the host


def run_remote(sandbox: Any, root: str, cmd: Sequence[str],
               env_names: Sequence[str] = ()) -> int:
    """Sync up, run `cmd` in the sandbox, sync back, return its exit code.

    Split from `main` so tests can drive it with a fake SDK object: the
    sync/exec/sync-back sequence is the logic, and it needs no network."""
    fs = sandbox.filesystem
    _upload(fs, root)
    env = {"HOME": FLOO_WORKDIR, "TMPDIR": "/tmp", "PWD": FLOO_WORKDIR,
           "PYTHONDONTWRITEBYTECODE": "1"}
    for name in env_names:
        if os.environ.get(name) is not None:
            env[name] = os.environ[name]
    proc = sandbox.exec(*cmd, workdir=FLOO_WORKDIR, env=env)
    # Drain both streams concurrently while waiting: a command that fills
    # one pipe while we block reading the other is the classic deadlock,
    # remote or not.
    chunks: Dict[str, str] = {}
    readers = [threading.Thread(
        target=lambda name, stream: chunks.__setitem__(name, stream.read()),
        args=(name, stream), daemon=True)
        for name, stream in (("out", proc.stdout), ("err", proc.stderr))]
    for reader in readers:
        reader.start()
    code = proc.wait()
    for reader in readers:
        reader.join()
    out, err = chunks.get("out", ""), chunks.get("err", "")
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    _download(fs, root)
    return int(code)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    sandbox_id, root, env_names = None, None, []
    while args and args[0] != "--":
        flag, args = args[0], args[1:]
        if flag == "--sandbox-id" and args:
            sandbox_id, args = args[0], args[1:]
        elif flag == "--root" and args:
            root, args = args[0], args[1:]
        elif flag == "--env-name" and args:
            env_names.append(args[0])
            args = args[1:]
        else:
            print(f"sandbox_floo: unknown argument {flag!r}", file=sys.stderr)
            return 2
    cmd = args[1:] if args else []
    if not sandbox_id or not root or not cmd:
        print("usage: python -m agentdescent.sandbox_floo --sandbox-id ID "
              "--root WS [--env-name NAME]... -- CMD...", file=sys.stderr)
        return 2
    sdk = _load_sdk()
    with _sdk_env():
        sandbox = sdk.Sandbox.from_id(sandbox_id)
    return run_remote(sandbox, root, cmd, env_names)


if __name__ == "__main__":
    raise SystemExit(main())
