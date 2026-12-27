# EC2 instance metadata: the library, and the watcher

Every EC2 instance can ask its metadata service, at `169.254.169.254`, about
itself: who may log in, what role it has, and whether EC2 is about to take
it away. This is the design (AGAST #7318, release 1.1) for two things that
use it:

- **`projects/imds`**, one client that first-boot setup, the watcher and
  Session Manager (`SESSION_MANAGER.md`, #7308) share.
- **`ec2d`**, a service that watches for notices and posts them as svcd
  events ([SUPERVISOR.md](../../harland/docs/SUPERVISOR.md) section 27),
  so the machine stops in order and does not die as at a power cut.

The library is built and first-boot setup reads its two answers through it
(`src/setup_imds.ritz`, [`FIRST_BOOT.md`](FIRST_BOOT.md), "EC2"). `ec2d` is
not built.

What AWS does is taken from its documentation as read on 2026-12-26, linked
under [Sources](#sources). Where AWS does not say, this page says so.

**It needs #7327 to work on a virtual EC2 instance.** Such an instance has no
IOMMU, so today no netd runs there and there is no TCP (STORAGE_SERVICE.md
section 9.4, SYSTEM.md section 4). This design assumes that netd reaches the
network on EC2. The library and the events can be built before it.

## What it reads

All paths are under `/latest/meta-data/`. 404 is an answer: there is no such
thing now.

| Path | Answer | When there is none | Read by |
|---|---|---|---|
| `spot/instance-action` | `{"action": "stop", "time": "2017-09-18T08:22:00Z"}`; `action` is `stop` or `terminate`, and the time is approximate | 404 | `ec2d` |
| `events/recommendations/rebalance` | `{"noticeTime": "2020-11-05T08:22:00Z"}` | "available only after the notification is emitted": taken as 404 | `ec2d` |
| `events/maintenance/scheduled` | a JSON list, one object an event (below) | AWS does not say: 404 and `[]` both mean none | `ec2d` |
| `instance-life-cycle` | the purchasing option, such as `spot` or `on-demand` | always there | `ec2d`, once |
| `iam/security-credentials/` | the role's name | 404 | the library, for Session Manager |
| `iam/security-credentials/<role>` | the role's temporary credentials (below) | 404 | the same |
| `identity-credentials/ec2/security-credentials/ec2-instance` | the same shape, for the instance identity role | present on every instance | the same |
| `public-keys/0/openssh-key`, `local-hostname` | text | 404 | setup, as today |

`spot/termination-time` is older and covers less. AWS says to use
`instance-action`, so nothing reads it.

A scheduled event:

```json
{ "NotBefore": "21 Jan 2019 09:00:43 GMT", "NotAfter": "21 Jan 2019 09:17:23 GMT",
  "Code": "system-reboot", "Description": "scheduled reboot",
  "EventId": "instance-event-0d59937288b749b32", "State": "active" }
```

`Code` is `instance-stop`, `instance-retirement`, `instance-reboot`,
`system-reboot` or `system-maintenance`. `NotAfter` may be missing. The date
is not the RFC 3339 form the other two use, and has no weekday, so
`ritzlib.datetime.parse_http_date` does not take it as it stands.

## The library

`projects/imds`, `import imds.client`. Generic over the stream, so its
tests run on the host against a fake service (`test/support/fake_imds.ritz`).
Each call is `async`; a path is the part under `/latest/meta-data/`.

| Call | Gives |
|---|---|
| `imds_new<S>(dial, token_ttl_seconds)` | a client. It asks for nothing yet. `imds_with_clock` takes the clock the token's age is read from |
| `get(path, max_bytes)` | `Result<Option<String>, ImdsError>`: `None` is a 404 |
| `role_credentials()` | `Result<Option<Credentials>, ImdsError>`: `None` is an instance with no role |
| `identity_credentials()` | the same, for the instance identity role |

**The token.** IMDSv2 only. `PUT /latest/api/token` with a life of 1 to
21,600 seconds gives a token that every GET carries. The library keeps it,
renews it at three quarters of its life, and once more when a GET is answered
401, which is what an expired token gets. A second 401 is an error. The path
stays `/latest/`: a PUT to a dated path is a 403 by design. The token's
answer travels one hop by default, which is enough for a program on the
instance and not for a guest behind it.

**Errors** are `ImdsError`: the connection, the HTTP exchange, a status, an
answer too long, a token or role name that is not one, and credentials that
do not parse. Setup's own two, a key that is not ssh-ed25519 and a bad host
name, are setup's `IdentityError`. An error is transient when the connection or the HTTP exchange failed, or the
status is 429 or 5xx; AWS says to retry a throttled query with exponential
back-off and does not name the status. A caller owns its retries, since setup
gives up after ten and `ec2d` never does.

**Credentials.**

```
pub struct Credentials
    access_key_id: String
    secret_access_key: Secret          # zeroed on drop
    session_token: Secret
    expiration: UtcDateTime
```

The answer is JSON with `Code`, `LastUpdated`, `Type`, `AccessKeyId`,
`SecretAccessKey`, `Token` and `Expiration`. A `Code` other than `Success`, a
missing field or a date that does not parse is an error naming the field,
never the value. The buffer the answer was read into is zeroed too. The
role's name goes into the second request's path, so a name with a `/`, a
space or a control byte is refused.

**Who does what** (agreed with #7308):

- The library fetches. It holds no credentials between calls.
- The caller decides when to fetch again. AWS puts new credentials there at
  least five minutes before the old ones expire, and asks that they be kept
  until near then, not fetched for each request. So: once the expiry is
  less than five minutes away.
- "One fetch" is one implementation, not one process. The Session Manager
  service calls the library itself.
- `ec2d` never fetches credentials, and no event carries or mentions them.
  Every hearer reads an event, and svcd keeps it.
- `role_credentials()` and `identity_credentials()` are two calls because
  they carry different authority. The first is what the owner granted. The
  second has no AWS permissions beyond saying which instance this is. A
  caller has to choose, and neither falls back to the other.

**What this does not protect.** Any process with the network can ask the
metadata service itself, so every service with the `net` capability, and
every room on a room host, can read the role's credentials. Until `net` can
be narrowed (H-D4, #7230), give an instance only a role that all of its
programs may use. User data is as open (#7307).

## The watcher

### When it runs

`/etc/services/ec2d.toml` ships with `enabled = false`. The init word
`setup=ec2` is on the EC2 disk's line at every boot, and init then writes
`/run/etc/services/ec2d.state`, as `sshd=on` does for sshd (SUPERVISOR.md
section 17.4). So there is no new word, and no guessing:

- **Elsewhere it costs** one manifest that svcd parses and a file in the
  image. No process, no request.
- **Not from SMBIOS.** AWS documents finding EC2 from the system UUID, with
  the caveats that another machine may match and that some versions store it
  little-endian. The kernel reads no SMBIOS, and the line already says it.
- **On a machine with the word and no metadata** (a copy of the EC2 disk
  under QEMU, or an instance with the service turned off), it gets no token.
  After five minutes with none it says so and exits 0. Once it has had one
  answer it never gives up.

```toml
name = "ec2d"
exec = "/bin/ec2d"
enabled = false
restart = "on-failure"
after = ["netd"]
posts = ["machine.reclaim", "machine.at-risk", "machine.maintenance"]
control = true
memory_mib = 32

[[cap]]
kind = "net"
```

It holds the network and its three event names: no file, no resolver, no
POWER. The address is a number, so it needs no DNS.

### What it asks, and how often

| Path | A Spot instance | Any other |
|---|---|---|
| `instance-life-cycle` | at start | at start |
| `spot/instance-action` | every 5 s, as AWS recommends | never |
| `events/recommendations/rebalance` | every 5 s | never |
| `events/maintenance/scheduled` | every 60 s | every 60 s |

An unknown life cycle is polled as Spot. The token lives six hours. That is
about 25 requests a minute on Spot and one elsewhere, each on its own
connection, one at a time. AWS limits queries and connections for each
instance and gives no number there.

A failure backs off from 1 s, doubling, to 15 s. While it lasts nothing is
posted and nothing is cleared: no answer is not good news.

### What it posts

| Answer | Event | Payload | Deadline |
|---|---|---|---|
| an instance action | `machine.reclaim` | `cause = "ec2-spot"`, `action` | its `time`, below |
| a rebalance recommendation | `machine.at-risk` | `cause = "ec2-rebalance"`, `since` | none |
| an active scheduled event | `machine.maintenance` | the earliest one's `code`, `id`, `not_before`, `not_after`, and `count` | its `NotBefore` |

- **The Spot deadline is never more than two minutes away.** The time is
  approximate and this machine's clock may be wrong, so the deadline is the
  sooner of `time` and 120 s after the notice was first seen. A time already
  past is now: stopping early loses a minute of work, stopping late loses
  the pool's last writes.
- **An answer it can't read** (not JSON, an unknown `action`) still means
  the item is there. For `instance-action` that is a reclaim with a deadline
  of 120 s from now and `action = "unknown"`. For the other two it is logged
  and not posted.
- **It clears an event** when the item has been gone twice in a row. A
  maintenance event that is cancelled or done leaves the list.
- **At start** it posts or clears all three, so an event left by an earlier
  run is put right.
- **Hibernation.** An instance set to hibernate gets its notice as the
  hibernation starts, with no two minutes, so `action = "hibernate"` has a
  deadline of now. Indium can't hibernate. Launch it with `terminate` or
  `stop`.

### What a scheduled event does

It is announced, and nothing stops. `NotBefore` opens a window that can be
hours long, and a machine that stopped itself at the start would be down for
all of it. EC2's own stop attempts a graceful shutdown of the operating
system first. Indium can't hear that request yet: it handles no ACPI power
button (SUPERVISOR.md section 27.9). Until it does, such a stop is a power
cut, which costs at most the pool's last 5 s of changes (SYSTEM.md).

## When the machine is reclaimed

svcd acts on `machine.reclaim` (SUPERVISOR.md section 27.6). From AWS's two
minutes:

| Left | What | Who | Budget |
|---|---|---|---|
| 120 s | EC2 publishes the notice | EC2 | |
| 115 s | it is seen, and posted | `ec2d` | 5 s to the next poll, 1 s to ask and post |
| 114 s | the pool is synced | svcd, by svcstore | 5 s, beside what follows |
| 114 s | hearers are told; `start_on` jobs start; `stop_on` services stop | svcd | 1 s to tell them |
| 114 to 30 s | they finish: a room host saves its rooms (below) | each service | 84 s |
| 30 s | the orderly shutdown, dependants first, netd among the last | svcd | 10 s |
| 20 s | logs flushed, the last sync, and `[init] stopped for the reclaim` on the console | svcstore, init | 5 s |
| 15 s | nothing: init parks | | the margin |

AWS calls the notice best effort: it may come late or not at all. So the
first thing done is the sync, and the pool stays consistent through a cut at
any point in the table.

**Why init parks and does not power off.** EC2 can't tell a guest's own
shutdown from a user's: its status for a Spot request then is
`instance-stopped-by-user`, "a user stopped the instance or ran the shutdown
command from the instance".

- An instance EC2 interrupts in its first hour is not charged for. One the
  user stops is, for the seconds used.
- EC2 restarts a `stop` instance it interrupted, when there is capacity. AWS
  does not say that it restarts one the user stopped, and we expect that it
  does not.

If EC2 does not take the machine, init reboots five minutes past the
deadline.

## A room host

A Spot instance running `roomd` ([`ROOM_HOST.md`](ROOM_HOST.md)) has other
people's work on it. `roomd` hears all three events. E5 (#7326) builds this.

| Event | roomd |
|---|---|
| `machine.at-risk` | a new hello with `commands_switch = false`, so Borque places nothing more here. Rooms go on working |
| `machine.maintenance` | the same, from an hour before its deadline |
| `machine.reclaim` | the table below |
| a clear | a hello with `commands_switch = true` |

| Left | On a reclaim | Budget |
|---|---|---|
| 114 s | the hello to Borque, and `failed` for a spawn it had leased but not finished | 5 s |
| 109 s | one line posted to each room: "this host is going away in under two minutes; your work is being saved" | 5 s for all |
| 104 s | for each room, all at once: commit the worktree as it stands, untracked files included, to a commit on no branch, and push it to `refs/borque/reclaim/<room>` | 60 s |
| 44 s | `svc stop` each room. It stays enabled, so it resumes if EC2 starts the instance again | 10 s |
| 34 s | the last heartbeat: which rooms were saved, and the commit of each | 4 s |

- **It doesn't wait for the agents.** A model's turn can take longer than
  there is. The commit uses an index of its own, so it does not disturb what
  the agent is doing meanwhile. deckard needs that commit, and H9 (#7235)
  gives it the push to a ref that is not a branch.
- **The room's branch is left alone.** Borque or the next host decides what
  to do with the saved commit.
- **A step that overruns is dropped** and the next one starts. A room whose
  push failed is named in the last heartbeat.
- **To check in Borque first:** that placement honours `commands_switch =
  false` from a second hello, and what field the heartbeat reports the saved
  commits in. ROOM_HOST.md section 4.3 says placement requires the switch.
  Its repository was not at hand for this design.

## Testing it

- **On the host:** each answer above as AWS prints it, and each one broken;
  the timing on a clock the test holds.
- **Under QEMU:** `tools/imds_fixture.py` behind slirp's `guestfwd`, as
  `test_setup_boot.sh` uses it. The fixture is started once for each
  connection, so a directory of answers that it reads each time is all a test
  needs to change one while the guest runs. A notice dropped in has to reach
  a hearer within 6 s and end in an orderly stop; a boot without `setup=ec2`
  has to make no request at all.
- **On EC2, by hand,** once #7327 is done: a Spot instance, interrupted with
  AWS's Fault Injection Service.

## The cards

Sizes are estimates, in lines of Ritz and lines of tests.

| Card | Builds | Waits on | Size |
|---|---|---|---|
| E1 #7322 | `projects/imds`, setup as its first caller, the fixture's answer directory | nothing | 300 + 300 |
| E2 #7323 | svcd events: posting, hearing, `svc events` | #7021, O1 #7107, O2 #7108, E-D1 | 700 + 600 |
| E3 #7324 | `start_on`, `stop_on`, the stop ahead of a reclaim | E2, O5 #7111, O7 #7113, E-D2 | 350 + 400 |
| E4 #7325 | `ec2d` | E1, E2, E3, #7327 | 350 + 400 |
| E5 #7326 | a room host's part | H6 #7182, H9 #7235, E3, E4 | 250 + 300 |
| #7327 | netd on a virtual EC2 instance, for 1.0 | a decision on trusted DMA for netd | not sized here |

The decisions, E-D1 to E-D3, are in SUPERVISOR.md section 27.

## Sources

All in the Amazon EC2 User Guide,
`https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/`:

| Page | For |
|---|---|
| `spot-instance-termination-notices.html` | the instance action, 5 s polling, best effort, hibernation |
| `rebalance-recommendations.html` | the rebalance recommendation |
| `viewing_scheduled_events.html`, `monitoring-instances-status-check_sched.html` | scheduled events and their codes |
| `instance-metadata-security-credentials.html` | the role's credentials and their renewal |
| `iam-roles-for-amazon-ec2.html` | the instance identity role |
| `configuring-instance-metadata-service.html` | the token, 401, the hop limit |
| `instancedata-data-retrieval.html` | throttling, 403 for a dated token path |
| `ec2-instance-metadata.html` | the table of every path |
| `spot-request-status.html`, `billing-for-interrupted-spot-instances.html`, `interruption-behavior.html` | who stopped it, what is charged, what is restarted |
| `Stop_Start.html` | EC2's graceful shutdown |
| `identify_ec2_instances.html` | the system UUID |
