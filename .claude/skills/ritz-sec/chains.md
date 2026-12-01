# Chains: from primitives to an exploit theory

CHAIN's page. A primitive says what the code can be made to do. A chain says
who makes it do that, with what input, and what they get.

## The three parts

```text
entry  ->  primitive, primitive, ...  ->  impact
```

- **Entry**: where the attacker's bytes come in. Name it as the caller sees
  it, and name who the attacker is.

  | Entry | The attacker is |
  |---|---|
  | a socket read before authentication | anyone who can reach the port |
  | a socket read after authentication | a user with an account |
  | a reply from a server the program called | that server, or anyone on the path |
  | a file the user was sent, an archive, a document | whoever made the file |
  | an argument, an environment variable, a config file | another user of the machine |
  | a shared-memory ring, a device register, a boot table | the other side of the boundary |

- **Primitives**: in the order the input meets them.
- **Impact**: one grant from `primitives.md`, and what it is of: `READ` of
  the heap after the reply buffer, `FORGE` of the session's user, `STOP` of
  the worker.

## Composing

A primitive has `grants` and `needs`. Chain two where the first grants what
the second needs. The useful joins:

| First | Then | Together |
|---|---|---|
| `LEN`: a size passes its check | `IDX`: that size is an index or a copy length | `READ` or `WRITE` past the buffer |
| `LEN`: a count wraps small | `CAP`: the buffer is sized by the small count, filled by the real one | `WRITE` past the allocation |
| `SHAPE`: trailing or duplicate fields accepted | `OPEN`: the checker reads the first, the user reads the last | `FORGE` |
| `SHAPE`: a name with `..` or a NUL | a file call on it | `READ` or `WRITE` outside the root |
| `OPEN`: a check errors and is taken as a yes | whatever the check guarded | that thing, unauthenticated |
| `IDX` read past a buffer | the bytes are echoed to the peer | `LEAK` of what lay next to it |
| `LEAK` of a key, a token or an address | any primitive that needed it | the second primitive, without its precondition |
| `STOP` in a child | a parent that restarts it with fresh state | `SPIN`, or a reset the attacker times |
| `RACE` on a path | a file call that trusts the earlier check | `WRITE` where the check said no |

Then ask it backwards, of every primitive you could not reach: what would
the attacker need for this one, and does anything in the ledger grant it?
Three weak findings that join are worth more than one strong one alone.

## The theory

One sentence, with every blank filled in:

```text
If <entry> carries <the exact input>, then <P> <does what>,
[which lets <P'> <do what>,] so the attacker <impact>.
```

"A crafted packet may cause problems" is not a theory. "A response whose
answer count is 65,535 and whose body is 12 bytes makes `parse_message`
reserve 65,535 records before reading one" is. If you cannot name the input,
you have a primitive, not a chain: go back and trace.

## Ranking

Severity is the impact weighed by the entry.

| | before authentication, remote | authenticated, or a server's reply | a local file or argument |
|---|---|---|---|
| `WRITE`, `FORGE` | critical | high | medium |
| `READ`, `LEAK` of a secret | high | high | medium |
| `STOP`, `SPIN` | high | medium | low |

A chain through a library every package uses takes the rank of its worst
caller. Prove from the top of the list.

## After each proof

A `PROVEN` chain is a capability the attacker now holds. Go through the
`THEORY` and unreachable entries again with it in hand. This is where the
catastrophic ones are found, and it has to happen before SEAL: a fixed
primitive hides the chains that ran through it.

## Choosing what to seal

Count, for each primitive, the chains it appears in. Seal the one in the
most chains first, at the lowest layer that owns it. One check in a ritzlib
accessor ends every chain that crossed it, including the ones nobody wrote
down.
