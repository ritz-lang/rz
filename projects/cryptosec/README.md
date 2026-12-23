# Cryptosec

Cryptographic primitives and security library for Ritz - pure Ritz implementation targeting TLS 1.3.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Cryptosec provides the cryptographic foundation for the Ritz ecosystem. It implements hashing, symmetric encryption, asymmetric cryptography, and the full TLS 1.3 handshake in pure Ritz with no C dependencies. The primary integration target is the Valet HTTP server, which uses cryptosec for HTTPS support.

All implementations aim for constant-time execution to resist timing side-channel attacks. The library uses the `getrandom` syscall for cryptographically secure random number generation. AES-NI drives AES-256-XTS and, with PCLMULQDQ, AES-GCM on CPUs that have them (the software fallback for GCM is bitsliced AES and a carry-less GHASH multiply, constant-time by construction); AVX2 is planned for other hot paths.

Cryptosec is also used by Goliath (content-addressable filesystem) for content hashing.

## Features

- SHA-384 and SHA-512 hash functions (SHA-256 is `ritzlib.sha256`)
- BLAKE2b-256 and BLAKE3-256, the block hashes behind the id-keyed hash API
  (id 1 and id 2); BLAKE3 is freestanding for the Harland kernel
- HMAC-SHA256, HMAC-SHA384
- HKDF key derivation (RFC 5869)
- AES-128-GCM and AES-256-GCM (AEAD)
- AES-256-CTR stream cipher (SSH's `aes256-ctr`)
- AES-256-XTS with AES-NI (IEEE 1619) for full-disk sectors; refuses rather
  than use a table-based AES when the instruction is absent
- ChaCha20-Poly1305 (AEAD)
- `chacha20-poly1305@openssh.com` (OpenSSH's SSH cipher, not RFC 8439)
- X25519 key exchange (Diffie-Hellman); P-256 ECDHE when a TLS server's HelloRetryRequest selects it
- Ed25519 digital signatures
- P-256/ECDSA (for TLS compatibility)
- P-384/ECDSA verification (X.509 chains through P-384 CAs, TLS CertificateVerify)
- Full TLS 1.3 handshake support
- Full-disk-encryption header and keyslot codec (`fde_header`): the primary
  and backup volume header, Argon2id slot parameters, and the
  ChaCha20-Poly1305 wrap whose associated data binds the volume identity.
  `fde_cipher` dispatches the payload on the header's cipher id: ChaCha20
  or AES-256-XTS
- An FDE formatter (`fde_format`, binary `fde_format format`): draws the
  master key and volume UUID, writes both header copies and seals a
  passphrase keyslot at a calibrated Argon2id cost, with an optional
  printed recovery code (`fde_recovery`). The Indium image build calls it
  (`projects/indium/docs/FDE_IMAGE.md`)
- FDE credential management in the same binary (`src/fde_cli/`):
  `add-key`, `change-key` and `remove-key` for passphrase, key-file and
  recovery-code slots, each authorized by a credential the volume already
  has (`fde_keyslots`); `check-key` unlocks with one and names its slot;
  `header-backup` and `header-restore` save the header to an owner-only
  file and write it back (`fde_backup`). `fde_format <command> --help`
  lists each command's flags
- Benches (`./rz bench cryptosec`): `bench/fde_cipher.ritz` times both
  payload ciphers on 512-byte sectors, `bench/primitives.ritz` the AEADs and
  hashes on a 16 KiB TLS record
- Certificate validation
- Constant-time implementations (side-channel resistant)
- No C dependencies - pure Ritz

## Installation

```bash
# As a dependency in ritz.toml:
# [dependencies]
# cryptosec = { path = "../cryptosec" }

# Build from source (run from the monorepo root; `rz` sets RITZ_PATH itself)
./rz build cryptosec

# Run the test suite (takes several minutes)
./rz test cryptosec
```

## Usage

```ritz
import ritzlib.sha256 { Sha256 }
import cryptosec.hmac

# SHA-256 over a byte slice; the digest is a [32]u8.
var h = Sha256.new()
h.update(payload)              # payload: [u8]
var digest: [32]u8 = h.finish()

# HMAC-SHA256 over slices.
let mac: [32]u8 = hmac_sha256(key, message)
```

```ritz
import cryptosec.hash { HASH_ID_BLAKE3, hash_256 }

# A 256-bit digest under the algorithm a format's hash id names: id 1 is
# BLAKE2b-256, id 2 is BLAKE3-256. An unknown id is refused.
var digest: [32]u8
match hash_256(HASH_ID_BLAKE3, payload, @digest)
    Ok(_) => pass
    Err(_) => return -1          # UnknownId or ShortOut
```

```ritz
import cryptosec.aes_gcm

# AES-256-GCM. seal returns the 16-byte tag; open verifies it. Both return
# Result: Err(MessageTooLong) past the NIST SP 800-38D limits (nothing is
# written), Err(AuthenticationFailed) on a bad tag (plaintext untouched).
let cipher = Aes256Gcm.new(key)            # key: [32]u8
var ciphertext: [MAX_LEN]u8
let ct: [u8] = ciphertext.slice(0, plaintext.len)
let tag: [16]u8 = match cipher.seal(nonce, aad, plaintext, ct)
    Ok(t) => t
    Err(e) => return -1

# AES-256-GCM decryption (authenticated)
var plaintext_out: [MAX_LEN]u8
let pt: [u8] = plaintext_out.slice(0, ct.len)
match cipher.open(nonce, aad, ct, tag, pt)
    Ok(_) => pass
    Err(e) => return -1                    # AuthenticationFailed
```

```ritz
import cryptosec.x25519

# X25519 key exchange. Secrets are wiped when they drop.
let secret = X25519Secret.from_bytes(private_key)   # [32]u8
let public_key: [32]u8 = secret.public().to_bytes()
let peer = X25519PublicKey.from_bytes(peer_public)
match secret.diffie_hellman(@peer)
    Ok(shared) => let shared_secret: [32]u8 = shared.to_bytes()
    Err(_) => return -1                             # SmallOrderPoint
```

## Dependencies

- `ritzlib` - Standard library (uses `getrandom` syscall for entropy)

## Status

**Active development** - `./rz build cryptosec` is green. AES-GCM,
ChaCha20-Poly1305, X25519, Ed25519, P-256, SHA-2, HMAC and the TLS 1.3 handshake
all have implementations in `lib/` with tests — this README described them as
"in progress" long after they landed. Run `./rz test cryptosec` for the
current count and pass rate (it takes several minutes).

## License

MIT License - see LICENSE file
