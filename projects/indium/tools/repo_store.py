"""repo_store.py - where a package repository's files are kept.

A store holds the files of one channel, by their path in it
(`repo.signed`, `pkgs/steven/steven-0.1.0+g3ceb9cc744e1.rzpkg`), and can
reach no other channel's. `open_store` takes a URI:

    dir:<path>              a directory, to serve or copy from
    s3://<bucket>[/<prefix>] an S3 bucket, through the `aws` CLI (2.22 or
                            newer, for conditional writes) and its login

A package is only ever added (`add`), and the index is replaced only if it
is still the one that was read (`replace`), so neither a second publisher
nor a retry can undo what is published. The store is not trusted: whoever
reads from it checks what they get.

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple


class StoreError(Exception):
    """The store refused, or could not be reached."""


class Conflict(StoreError):
    """Something else is there already, or changed since it was read."""


class Held(NamedTuple):
    """A stored file and the tag that names this version of it."""
    data: bytes
    tag: str


class DirStore:
    """A channel in a local directory. One publisher at a time: the caller
    holds the channel's lock."""

    def __init__(self, root: Path, channel: str):
        self._root = root / channel

    def get(self, key: str) -> Held | None:
        try:
            data = (self._root / key).read_bytes()
        except FileNotFoundError:
            return None
        return Held(data, hashlib.sha256(data).hexdigest())

    def add(self, key: str, data: bytes) -> None:
        if (self._root / key).exists():
            raise Conflict(f"{key} exists")
        self._write(key, data)

    def replace(self, key: str, data: bytes, tag: str | None) -> None:
        held = self.get(key)
        if (held.tag if held else None) != tag:
            raise Conflict(f"{key} changed since it was read")
        self._write(key, data)

    def _write(self, key: str, data: bytes) -> None:
        path = self._root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_bytes(data)
        os.replace(partial, path)

    def keys(self, prefix: str) -> list[str]:
        found = (p.relative_to(self._root).as_posix() for p in self._root.rglob("*") if p.is_file())
        return sorted(k for k in found if k.startswith(prefix))

    def delete(self, key: str) -> None:
        (self._root / key).unlink(missing_ok=True)


# A package's bytes never change; the index does with every publish.
_CACHE_PACKAGE = "public, max-age=31536000, immutable"
_CACHE_INDEX = "no-cache"
_ABSENT = re.compile(r"\((NoSuchKey|404)\)")
_CONFLICT = re.compile(r"\((PreconditionFailed|ConditionalRequestConflict|412|409)\)")


class S3Store:
    """A channel under `bucket`/`prefix`, with the login of `profile`."""

    def __init__(self, bucket: str, prefix: str, channel: str, profile: str | None):
        self._bucket = bucket
        self._root = "/".join(p for p in (prefix, channel) if p) + "/"
        self._profile = ["--profile", profile] if profile else []

    def _aws(self, operation: str, *options: str) -> dict:
        argv = ["aws", "s3api", operation, *self._profile, "--output", "json",
                "--bucket", self._bucket, *options]
        try:
            ran = subprocess.run(argv, capture_output=True, text=True)
        except OSError as err:
            raise StoreError(f"can't run the `aws` CLI: {err}") from None
        if ran.returncode != 0:
            message = f"aws s3api {operation}: {ran.stderr.strip()}"
            raise (Conflict if _CONFLICT.search(ran.stderr) else StoreError)(message)
        return json.loads(ran.stdout) if ran.stdout.strip() else {}

    def get(self, key: str) -> Held | None:
        with tempfile.NamedTemporaryFile(prefix="indium-repo-") as f:
            try:
                answer = self._aws("get-object", "--key", self._root + key, f.name)
            except StoreError as err:
                if _ABSENT.search(str(err)):
                    return None
                raise
            return Held(Path(f.name).read_bytes(), answer["ETag"])

    def add(self, key: str, data: bytes) -> None:
        self._put(key, data, _CACHE_PACKAGE, "--if-none-match", "*")

    def replace(self, key: str, data: bytes, tag: str | None) -> None:
        unchanged = ("--if-none-match", "*") if tag is None else ("--if-match", tag)
        self._put(key, data, _CACHE_INDEX, *unchanged)

    def _put(self, key: str, data: bytes, cache: str, *condition: str) -> None:
        with tempfile.NamedTemporaryFile(prefix="indium-repo-") as f:
            f.write(data)
            f.flush()
            self._aws("put-object", "--key", self._root + key, "--body", f.name,
                      "--content-type", "application/octet-stream", "--cache-control", cache,
                      *condition)

    def keys(self, prefix: str) -> list[str]:
        answer = self._aws("list-objects-v2", "--prefix", self._root + prefix)
        return sorted(o["Key"].removeprefix(self._root) for o in answer.get("Contents") or [])

    def delete(self, key: str) -> None:
        self._aws("delete-object", "--key", self._root + key)


_S3_URI = re.compile(r"s3://([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])(?:/([A-Za-z0-9._/-]*[A-Za-z0-9._-]))?/?")


def _s3_place(uri: str) -> tuple[str, str]:
    """The bucket and prefix an `s3:` URI names."""
    match = _S3_URI.fullmatch(uri)
    if match is None:
        raise StoreError(f"{uri!r} is not s3://<bucket>[/<prefix>]")
    return match[1], match[2] or ""


def open_store(uri: str, channel: str, profile: str | None = None) -> DirStore | S3Store:
    """The store of `channel` in the repository at `uri`."""
    if uri.startswith("dir:") and len(uri) > len("dir:"):
        return DirStore(Path(uri.removeprefix("dir:")), channel)
    if uri.startswith("s3:"):
        bucket, prefix = _s3_place(uri)
        return S3Store(bucket, prefix, channel, profile)
    raise StoreError(f"{uri!r} is not dir:<path> or s3://<bucket>[/<prefix>]")


def s3_policy(uri: str, channel: str) -> dict:
    """The IAM policy of a login that publishes `channel` and can touch
    nothing else."""
    bucket, prefix = _s3_place(uri)
    root = "/".join(p for p in (prefix, channel) if p)
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow",
             "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
             "Resource": f"arn:aws:s3:::{bucket}/{root}/*"},
            {"Effect": "Allow",
             "Action": "s3:ListBucket",
             "Resource": f"arn:aws:s3:::{bucket}",
             "Condition": {"StringLike": {"s3:prefix": f"{root}/*"}}},
        ],
    }
