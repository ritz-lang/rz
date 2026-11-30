# Zoneinfo on Harland

Harland's userland image ships the IANA time zone files under
`/usr/share/zoneinfo`, and one of them as `/etc/localtime`, so `ritzlib.tz`
works on Harland the way it does on Linux: `TimeZone.load(name)` reads
`/usr/share/zoneinfo/<name>` and `TimeZone.local()` falls back to
`/etc/localtime` when `$TZ` is unset.

## The data

`projects/harland/zoneinfo/` holds the unmodified TZif files from IANA
tzdata **2026f**. It is a subset: the catalog below, the zones the boot test
checks, and enough of the world to show fixed, northern-DST,
southern-DST and half-hour offsets.

| Zone | Notes |
|---|---|
| `UTC` | fixed zero; copied from `Etc/UTC` and also installed as `/etc/localtime` |
| `America/New_York` | northern DST, `EST`/`EDT` |
| `Europe/London` | northern DST, `GMT`/`BST` |
| `Asia/Kathmandu` | fixed `+05:45` |
| `Australia/Lord_Howe` | southern DST with a 30-minute shift |

`UTC` is a copy rather than IANA's symlink to `Etc/UTC` because Harland has
no symbolic links.

`tools/mkinitramfs.py` installs the tree at `/usr/share/zoneinfo` and
`zoneinfo/UTC` at `/etc/localtime` in every image it builds, unless
`--zoneinfo-dir` or `--localtime` says otherwise.

## Regenerating

On a host with the same tzdata release:

```sh
cd projects/harland/zoneinfo
for z in UTC America/New_York Europe/London Asia/Kathmandu Australia/Lord_Howe; do
    src="$z"
    [ "$z" = UTC ] && src=Etc/UTC
    mkdir -p "$(dirname "$z")"
    cp "/usr/share/zoneinfo/$src" "$z"
done
```

The four zones that ritzlib's tz tests also ship are compared byte for byte
against those fixtures by `projects/ritz/tools/test_harland_zoneinfo.py`, so
the pin moves in one commit: regenerate both trees from the same release.
