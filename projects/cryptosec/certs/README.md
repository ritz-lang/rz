# The vendored CA bundle

`ca-certificates.crt` is curl's redistribution of the Mozilla trusted root
program (<https://curl.se/ca/cacert.pem>), pinned here rather than read from
whatever the build host happens to have at `/etc/ssl` — AGAST #6082: a guest
TLS client has no certificates to verify against until this is on disk, and
a build host's own bundle is neither reproducible nor present on every host.

`lib/ca_store.ritz` loads it like any other system bundle; `projects/harland/tools/mkinitramfs.py`
installs it into every Indium image at `/etc/ssl/certs/ca-certificates.crt`
(and, since Harland has no symbolic links, a second copy at
`/etc/ssl/cert.pem` rather than a link to it).

| | |
|---|---|
| Upstream | Mozilla's CA certificate list, via curl's `cacert.pem` |
| Version | 2026-12-03 ("Certificate data from Mozilla as of: Thu Dec  3 04:12:02 2026 GMT") |
| sha256 | `e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12` (`ca-certificates.crt.sha256`) |
| Certificates | 113 |

## Regenerating

```sh
python3 projects/cryptosec/tools/update_ca_bundle.py
```

The script downloads curl's current `cacert.pem` and its published
`.sha256`, refuses to write anything if the two don't match, and then
updates `ca-certificates.crt` and `ca-certificates.crt.sha256` together, so
the pin always moves in one commit. Update the table above by hand from the
bundle's own header line and `wc`.
