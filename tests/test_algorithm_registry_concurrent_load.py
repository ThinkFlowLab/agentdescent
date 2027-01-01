"""Concurrent first reads of the algorithm registry all see every card.

``_load_builtin`` used to set ``_loaded`` before importing ``builtin``, so a
thread that arrived while another thread was still importing read an empty or
half-filled registry. An MCP server runs tool calls in parallel, so a host that
sent ``list_algorithms`` / ``describe_algorithm`` / ``algorithm_spec`` together
got ``[]`` or ``unknown algorithm ...; available: []``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

_THREADS = textwrap.dedent("""
    import json, threading
    from agentdescent import algorithms as A
    n = 8
    bar = threading.Barrier(n)
    out = [None] * n
    fns = [A.names, lambda: [a.name for a in A.listing()],
           lambda: [A.get("gepa").name], A.names,
           lambda: [a.name for a in A.listing()], lambda: [A.get("ace").name],
           A.names, lambda: [A.get("evoskill").name]]
    counts = (0, 1, 3, 4, 6)
    def f(i):
        bar.wait()
        try:
            r = fns[i]()
            out[i] = len(r) if i in counts else r
        except Exception as e:
            out[i] = "error: %s" % e
    ts = [threading.Thread(target=f, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print(json.dumps(out))
""")

_MCP_THREADS = textwrap.dedent("""
    import json, threading
    from agentdescent.mcp import Tools
    t = Tools(None)
    n = 4
    bar = threading.Barrier(n)
    out = [None] * n
    def f(i):
        bar.wait()
        try:
            if i % 2 == 0:
                out[i] = sorted(a["name"] for a in t.list_algorithms()["algorithms"])
            else:
                r = t.describe_algorithm("ace")
                out[i] = r.get("name") or r.get("error")
        except Exception as e:
            out[i] = "error: %s" % e
    ts = [threading.Thread(target=f, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print(json.dumps(out))
""")

_FAILED_LOAD = textwrap.dedent("""
    import json, sys, threading
    sys.modules["agentdescent.algorithms.builtin"] = None
    from agentdescent import algorithms as A
    n = 4
    bar = threading.Barrier(n)
    out = [None] * n
    def f(i):
        bar.wait()
        try:
            A.names()
            out[i] = "no error"
        except BaseException as e:
            out[i] = type(e).__name__
    ts = [threading.Thread(target=f, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print(json.dumps(out))
""")

ALL = ["ace", "archive_selection", "dgm", "evoskill", "gepa", "rrsi", "skillopt"]


def _run(code: str):
    env = dict(os.environ)
    env.pop("ARK_API_KEY", None)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, env=env, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_concurrent_first_reads_see_every_builtin_card():
    for _ in range(5):
        out = _run(_THREADS)
        for item in out:
            assert item in (7, ["gepa"], ["ace"], ["evoskill"]), out


def test_concurrent_mcp_list_and_describe_see_every_card():
    for _ in range(5):
        out = _run(_MCP_THREADS)
        for item in out:
            assert item in (ALL, "ace"), out


def test_concurrent_first_reads_of_a_failed_load_all_get_the_load_error():
    out = _run(_FAILED_LOAD)
    assert out and all(e in ("ImportError", "ModuleNotFoundError") for e in out), out
