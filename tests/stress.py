#!/usr/bin/env python3
"""Move thousands of generated files and put them back; then again, killing the process partway."""
import hashlib, json, random, subprocess, sys, tempfile, time
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "scripts/putback.py"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 15000


def run(*args):
    r = subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


def tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and ".putback" not in p.parts}


def trial(base, kill):
    root = base / ("killed" if kill else "whole")
    root.mkdir()
    for i in range(N):
        (root / f"IMG_{i:05d}.jpg").write_bytes(b"\xff\xd8\xff" + bytes(random.getrandbits(8) for _ in range(64)))
    before = tree(root)
    plan = base / "plan.json"
    plan.write_text(json.dumps({"root": str(root), "moves": [
        {"from": n, "to": f"Photos/{2011 + i % 15}/{n}"} for i, n in enumerate(sorted(before))]}), encoding="utf-8")
    code = run("check", plan).split()[-1]
    if kill:
        p = subprocess.Popen([sys.executable, "-I", str(TOOL), "apply", str(plan), "--ok", code], stdout=subprocess.DEVNULL)
        while p.poll() is None and sum(1 for _ in (root / "Photos").rglob("*.jpg")) < N // 3:
            time.sleep(0.01)
        p.kill(); p.wait()
    else:
        print(run("apply", plan, "--ok", code).splitlines()[0])
    after = tree(root)
    moved = sum(k.startswith("Photos/") for k in after)
    assert sorted(after.values()) == sorted(before.values()), "a file was lost or changed"
    print(f"{'Killed partway' if kill else 'Finished'}: {moved} moved, {len(after)} of {N} files present")
    print(run("undo", root))
    assert tree(root) == before, "undo did not restore everything"
    print("Identical to the start.\n")


with tempfile.TemporaryDirectory() as t:
    base = Path(t).resolve()
    trial(base, kill=False)
    trial(base, kill=True)
