"""A stand-in for build.py in test_build_tools.ritz's fake compiler trees.

The tree is <top>/ritz/build.py (this file) and <top>/rllvm. Each run appends
one byte to <top>/runs, so its length counts the producer builds. <top>/mode
says how the build ends: `fail`, `fail-slowly`, or `succeed` (slowly, then
publish a binary and a manifest that prove it current). The manifest names
ritz0 at the hash in <top>/ritz0-hash when that file exists, else a compiler
no rz checks.
"""
import hashlib
import json
import os
import sys
import time

top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(top, "runs"), "a") as runs:
    runs.write("x")
with open(os.path.join(top, "mode")) as f:
    mode = f.read().strip()

# Slow enough that a concurrent request waits on the producer's lock.
if mode != "fail":
    time.sleep(1)
if mode != "succeed":
    print("error: rllvm does not compile")
    sys.exit(1)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


out = os.path.join(top, "rllvm", "build", "debug")
os.makedirs(out, exist_ok=True)
binary = os.path.join(out, "rllvm")
source = os.path.join(top, "rllvm", "main.ritz")
for path, text in ((binary, "binary"), (source, "source")):
    with open(path, "w") as f:
        f.write(text)
manifest = {"binary_sha256": sha(binary), "compiler": "fake",
            "sources": [[source, sha(source)]]}
ritz0_hash = os.path.join(top, "ritz0-hash")
if os.path.exists(ritz0_hash):
    with open(ritz0_hash) as f:
        manifest.update(compiler="ritz0", compiler_hash=f.read())
with open(binary + ".manifest.json", "w") as f:
    json.dump(manifest, f)
