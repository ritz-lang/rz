# AWS Session Manager on Indium: `ssmd`

AWS Session Manager opens a session on an EC2 instance through a connection
the instance itself dialled out to AWS. No inbound port is open, and IAM
decides who may start one. This is the design for reaching Indium that way,
from AGAST #7308 (release 1.1 Afterglow). Its core is built, in
`projects/ssmd`: bytes in, bytes out, with no sockets. The service is not.

Aaron has one decision to make, #7329 (section 5). Every code card waits on
it.

Related: [FIRST_BOOT.md](FIRST_BOOT.md) "EC2" (the launch key),
`EC2_METADATA.md` (the metadata library and the watcher, not on `main` yet,
#7318), [SUPERVISOR.md](../../harland/docs/SUPERVISOR.md) (services and their
capabilities).

## 1. The answers

| Question | Answer |
|---|---|
| Which agent? | Our own, in Ritz: `ssmd`. Amazon's Linux binary can't run on most instances, and would open its shell in the wrong system (section 3) |
| Is the protocol documented? | No. It is readable in Amazon's open source and has changed slowly. We track it from there (section 3) |
| What may a session do? | Recommended: carry ssh to our sshd, and nothing else. For Aaron, #7329 (section 5) |
| How is it turned on? | `ssm=ssh` on the boot line, off by default, and five IAM actions in the instance's role (section 7) |
| Does it replace the console password (O11 #7255)? | No, it sits beside it. A person who lost their key can't use it (section 8) |
| What does it cost? | About 2,300 lines of Ritz and 1,600 of tests, in five cards (section 10). An estimate |

## 2. Before building it: AWS already has a tunnel to port 22

[EC2 Instance Connect Endpoint](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connect-with-ec2-instance-connect-endpoint.html)
is a TCP tunnel to port 22, authorised by IAM, for instances with no public
address. **It needs no agent and no code of ours.** With sshd running and the
launch key on the account:

```
ssh -i key indium@i-0123456789abcdef0 \
  -o ProxyCommand='aws ec2-instance-connect open-tunnel --instance-id %h'
```

| | Instance Connect Endpoint | `ssmd` carrying ssh |
|---|---|---|
| Code on Indium | none | five cards |
| Port 22 | open to the endpoint's security group | not open at all |
| Set up in AWS | one endpoint per VPC | a role on the instance |
| Instance needs a way out to AWS | no | yes: internet, NAT, or VPC endpoints |
| Limits | 20 connections at once, 1 hour each | those of Session Manager |
| The person's key | needed | needed |

So `ssmd` adds two things: port 22 is not served to any network, and an
instance outside a prepared VPC is reachable with only a role. If those are
not worth five cards, the endpoint is the answer. It is the route to document
until `ssmd` exists.

Neither works on a t3 today. Indium has no TCP on an instance without an
IOMMU (#7327).

## 3. The agent

### 3.1 Amazon's binary under `lx`: no

Amazon's agent is a Go program for Linux, macOS and Windows. On Indium it
would run under `lx`, and `lx` runs Linux programs in a virtual machine
([POSIX_PERSONALITY.md](../../harland/docs/POSIX_PERSONALITY.md), PX-D2).

- That needs hardware virtualization inside the instance. AWS offers it on
  [some Intel families](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/amazon-ec2-nested-virtualization.html)
  only, turned on per instance, and supports KVM and Hyper-V as the
  hypervisor. The t3 is not among them.
- Its shell would be a shell in the Linux guest, not on Indium.
- It brings Run Command, a root-capable `ssm-user`, plugins and a
  self-updater.

### 3.2 The protocol: not documented, but readable and slow to change

AWS documents the client's side
([StartSession](https://docs.aws.amazon.com/systems-manager/latest/APIReference/API_StartSession.html))
and the names of the agent's calls. It calls those
[special operations](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-setting-up-messageAPIs.html)
used by Systems Manager and doesn't describe their contents. The source is
the only specification:

- [`aws/amazon-ssm-agent`](https://github.com/aws/amazon-ssm-agent), the
  instance's end, read for this design at `3f067584afc1` (2026-12-09,
  version 3.3.0.0). The parts we need are 4,362 lines of Go.
- [`aws/session-manager-plugin`](https://github.com/aws/session-manager-plugin),
  the person's end.

Its history says how much it moves. The file that defines the message layout
has 14 commits since July 2018. The latest (2026-08-20) adds a bounds check.
The header layout has not changed, `MessageSchemaVersion` is still `"1.0"`,
and additions have been new message and payload types. An agent that refuses
types it doesn't know survives those.

**The risk we accept:** AWS may change it without telling us. `ssmd` pins the
commit it was written from. A change shows up as sessions that stop working,
so Session Manager must never be the only way into a machine (section 8).

### 3.3 The protocol in short

```
ssmd                                    AWS
 │ POST ssm.<region>       UpdateInstanceInformation      at start, then every 5 min
 │ GET  ssmmessages.<region>/v1/control-channel/<instance>   upgrade to a WebSocket
 │ POST ssmmessages.<region>/v1/control-channel/<instance>   answers a TokenValue (XML)
 │ ──── OpenControlChannel {TokenValue} ──────────────►
 │ ◄─── interactive_shell {session id, principal, document} ── someone started a session
 │ POST, GET .../v1/data-channel/<session>   the same three steps, one per session
 │ ◄──► handshake, then input_stream_data / output_stream_data
 │ ──── agent_task_complete ──────────────────────────►
```

- HTTP requests and WebSocket upgrades are signed with SigV4 and the role's
  credentials.
- A message is binary and big-endian: header length, a 32-byte type, schema,
  time, sequence number, flags, UUID, SHA-256 digest, payload type, payload
  length, payload.
- The data channel has its own reliable stream above the WebSocket: payloads
  of at most 1,024 bytes, an acknowledgement for each, resends, and delivery
  in order.
- The Go agent does not verify the digest or the payload length when it
  receives. Ours does.

Both hosts negotiate TLS 1.3, which is all our client speaks. Our own `grab`,
built for Linux, completed a request to each with the system trust store on
2026-12-26. That was unsigned, so it shows the transport only.

## 4. What we lack

Sizes are estimates, in lines of Ritz without tests.

| Piece | Today | To do | Size | Card |
|---|---|---|---|---|
| Role credentials and the region | `projects/imds`: `role_credentials()`, `None` when there is no role, and `get("placement/region")` | nothing | done | #7322 |
| Renewing them | nothing | ask again at half their life. `ssmd` calls the library itself; the metadata watcher never holds credentials | 50 | SM4 #7333 |
| SigV4 | `projects/ssmd/lib/sigv4.ritz` | nothing | done | SM1 #7330 |
| Messages, the reliable stream, the policy | `projects/ssmd/lib/` | nothing | done | SM1 #7330 |
| WebSocket | `projects/http/lib/websocket.ritz`: `upgrade()` takes extra headers and a payload bound; a refusal gives its status and body | nothing | done | SM2 #7331 |
| The session's terminal | sshd's, on a pty | none of our own: ssh carries it. Give sshd the stream | 300 | SM3 #7332 |
| The service, its boot word, reconnects | nothing | `ssmd` | 600 | SM4 #7333 |
| TCP on an EC2 instance | none without an IOMMU | netd drives the ENA | not ours | #7327 |

**The clock.** AWS refuses most requests signed
[more than five minutes](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv.html)
from its own time. A refusal for that reason is logged as a wrong clock, not
as a missing permission.

**Not planned:** KMS encryption of sessions (never used for port sessions),
session logs to S3 or CloudWatch (AWS doesn't log ssh sessions), and Default
Host Management. That last one manages instances with no role of their own.
The agent must first register an RSA key pair, then trade signatures made
with it for credentials. It can be added later without changing what is here.

## 5. What a session may do (decision #7329)

IAM decides who starts a session. The instance sees no key belonging to the
person, so nothing in the session can sign an elevation (O9 #7252). What the
session may do is therefore ours to choose.

| | A session may | Lost the key? | Who becomes an administrator |
|---|---|---|---|
| **A. ssh only** | reach sshd. The person logs in with their key and elevates as over any ssh | no help | nobody new |
| **B. A, and a shell that may elevate** | open a shell as an operator, with no key | recovers | everyone with `ssm:StartSession` on the instance, and everyone who can grant it |
| **C. A, and a shell that can't elevate** | look, not repair | no help | nobody, but it is a login with no key |
| **D. Build nothing** | use section 2's endpoint | no help | nobody new |

**Recommended: A.** It reuses the keys, the forwarded agent, the views and the
elevation we already have or are building. AWS is only the wire: the ssh host
key protects the session from everything between the person and sshd, as long
as the person checks that key the first time. It also keeps `ssmd` powerless
(section 6.1).

**B only if asked for**, as its own boot word (`ssm=shell`), off by default,
in a card not yet filed. Two costs to weigh:

- IAM permission to start a session is often granted broadly
  (`ssm:StartSession` on `*`). On such an account, B gives all those people
  the machine.
- Any program on the instance that can reach the metadata service can take
  the role's credentials and open the control channel in `ssmd`'s place. In
  A it gains a stream it can't read. In B it would receive what the person
  types.

**C is not worth building.** **D is reasonable** if following an undocumented
protocol is not worth the two gains in section 2.

## 6. `ssmd`

```
person: ssh ── aws ssm start-session ── AWS ◄── ssmd dialled out
                                                 │ sshd.tunnel (a channel, by name)
                                                 ▼
                                                sshd ── authd ── rzsh in the account's view
```

### 6.1 What it holds

```toml
name = "ssmd"
exec = "/bin/ssmd"
restart = "always"

[[cap]]
kind = "connect"
name = "net"

[[cap]]
kind = "connect"
name = "resolver"

[[cap]]
kind = "connect"
name = "sshd.tunnel"

[[cap]]
kind = "namespace"
path = "/etc/ssl/certs"
rights = ["read"]
```

It is a sketch: `connect` is #7021's key, and SM4 settles how a service gets
the network on the day it is built.

**What is missing matters most.** There is no `spawns`, no `logins` and no
write to any file. An `ssmd` that is taken over can offer sshd a connection,
and sshd still wants a key. AWS's Run Command arrives on the same control
channel, and `ssmd` could not run one if it tried.

### 6.2 Reaching sshd

By a registry name, not by TCP. netd has no loopback: it sends `127.0.0.0/8`
to the gateway (`netstack/src/ipv4.ritz:170`, by reading). A local port would
also be open to every program on the machine.

- sshd serves `sshd.tunnel`. The first message on a connection names the
  session and the IAM principal; the rest is the ssh byte stream.
- That name goes into the log and the throttle. **It never counts towards
  authentication.** The throttle blocks an address after five failures, so
  tunnelled connections are counted by principal, or one person's failures
  would lock out everybody.
- sshd can run with no TCP port at all, serving the tunnel only.

### 6.3 What it accepts

AWS's document `AWS-StartSSHSession` asks for a session of type `Port` with a
port number. The caller picks the number, so the instance must check it.

| Asked for | Answer |
|---|---|
| type `Port`, port 22, no `host` | accepted, four at a time |
| `Port`, any other port | refused |
| `Port` with a `host` (forwarding to another machine) | refused: it would make the instance a way into the VPC, the metadata service included |
| `Port` with `LocalPortForwarding`, or any other forwarding `type` | refused |
| `Standard_Stream` (the console's **Connect** button, plain `start-session`), `InteractiveCommands`, any other type | refused |
| `agent_job` (Run Command, whoever sends it) | refused, with the code Amazon's agent uses where it doesn't support one (`ContainerNotSupported`) |
| a parameter naming a Parameter Store value (`{{ssm:...}}`) | refused, not looked up |

Each refusal is logged with its reason. Whether the person sees that reason is
one of the things SM5 finds out.

### 6.4 When things go wrong

| Fault | What `ssmd` does |
|---|---|
| No role on the instance | one log line naming what is missing; asks again every 5 minutes |
| The role lacks a permission (403) | the same, with the action AWS refused |
| The control channel drops | reconnects after 5 s, doubling with jitter, up to 40 minutes, as Amazon's agent does |
| A data channel drops | five attempts, then the ssh connection ends |
| Credentials expire | renewed at half their life. A failed renewal keeps the old ones until they expire |
| A malformed message | that channel closes. No length from the wire is trusted, and buffers are bounded (64 messages where Amazon's holds 100,000) |
| `ssmd` crashes | svcd restarts it; open sessions end |

The log never holds a credential, a token or a byte of a session.

## 7. Turning it on

### 7.1 On the instance

`ssm=ssh` is an init word, after `--`, beside `setup=ec2`. The default is
`ssm=off`, on the EC2 image too. With `sshd=on` missing, `ssm=ssh` starts sshd
with no TCP port. **The words together say what is reachable:**

| Boot line | Port 22 | Session Manager |
|---|---|---|
| `setup=ec2 sshd=on` (today's EC2 image) | open | no |
| `setup=ec2 sshd=on ssm=ssh` | open | yes |
| `setup=ec2 ssm=ssh` | not served | yes |

The word is on the image's boot line, so choosing it means building an AMI
with it. User data could choose it for one instance, but #7307 limits user
data to public keys. This design leaves that limit alone.

### 7.2 In AWS

The instance's role needs these five actions, from
[AWS's own minimal policy](https://docs.aws.amazon.com/systems-manager/latest/userguide/getting-started-create-iam-instance-profile.html):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "ssm:UpdateInstanceInformation",
      "ssmmessages:CreateControlChannel",
      "ssmmessages:CreateDataChannel",
      "ssmmessages:OpenControlChannel",
      "ssmmessages:OpenDataChannel"
    ],
    "Resource": "*"
  }]
}
```

The managed policy `AmazonSSMManagedInstanceCore` works too, and grants more
than `ssmd` uses. With no internet route, the VPC needs endpoints for `ssm`
and `ssmmessages`.

The person needs `ssm:StartSession` on the instance and on the document
`AWS-StartSSHSession`, the AWS CLI with its Session Manager plugin, and in
`~/.ssh/config`
([AWS's page](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-getting-started-enable-ssh-connections.html)):

```
Host i-*
  User indium
  ProxyCommand sh -c "aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters 'portNumber=%p'"
```

Taking the permission away is not instant: AWS says removing
`OpenControlChannel` can take up to an hour to cut a live channel.

## 8. Beside the console password, not instead of it

| What went wrong | ssh over Session Manager | Serial console and password (O11 #7255) |
|---|---|---|
| Port 22 blocked, or no public address | works | works |
| The ssh key is lost | no | works |
| The network, netd or sshd is broken | no | works |
| The role or IAM is broken | no | works, if the person may still open the serial console |
| AWS changed the protocol | no | works |
| The password was never set, or is lost | works, with the key | no |

O11 stays the recovery path. Form B would add recovery from a lost key, but
none of the other rows change, so even B doesn't replace O11.

## 9. Not known until a real session is tried

No AWS API was called with credentials for this design. What follows is read
from source and documentation, and SM5 #7334 settles it:

1. **Does the service accept us?** AWS's documents ask for a minimum agent
   version for ssh (2.3.672.0 on one page, 3.0.222.0 on another), and Indium
   is not a supported system. `ssmd` reports the version of the agent it was
   written from, `PlatformType` `Linux` (the source knows only Linux, Windows
   and macOS, and writes it `linux` when it opens the control channel) and `PlatformName` `Indium`. If AWS refuses that, the design
   fails, so it is tried before the AMI is ready: SM4 also builds `ssmd` for
   Linux, and SM5's first half runs that on an ordinary Linux instance.
2. **The exact text of `AWS-StartSSHSession`.** Section 6.3 rests on a
   third-party copy. SM5 commits the real one as a test vector.
3. **Whether the 20-minute idle timeout applies to ssh sessions.** The
   documents don't say.
4. **What the person sees when a session is refused.**

## 10. The cards

| Card | Builds | Waits on | Size, Ritz + tests |
|---|---|---|---|
| #7329 | the decision, section 5 | Aaron | |
| SM1 #7330 | `projects/ssmd` core: SigV4, messages, the stream, the policy; no sockets | #7329 | 900 + 800 |
| SM2 #7331 | one WebSocket client in `projects/http` | #7329 | 450 + 200 |
| SM3 #7332 | `sshd.tunnel`, and sshd with no TCP port | #7329, #7021 | 300 + 300 |
| SM4 #7333 | the service, `ssm=ssh`, the boot test against a local stand-in for AWS | SM1-SM3, #7322 | 650 + 300 |
| SM5 #7334 | the real AWS: a Linux instance, then a t3 | SM4; #7327 for the t3 | manual |

SM1, SM2 and SM3 touch different packages and can be built at the same time.
Elevating over the tunnel comes with O9 #7252 and needs nothing here.

SM4's boot test gates the service on every change: `tools/ssm_fixture.py`
plays `ssm` and `ssmmessages` as `tools/imds_fixture.py` plays the metadata
service, and a stock `ssh` client logs in through it with no TCP port open on
the guest. The stand-in is written from the same source as `ssmd`, so it
can't catch a misreading of that source. Only SM5 can.
