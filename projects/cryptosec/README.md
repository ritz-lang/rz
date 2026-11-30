# Cryptosec

Cryptographic primitives and security library for Ritz - pure Ritz implementation targeting TLS 1.3.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Cryptosec provides the cryptographic foundation for the Ritz ecosystem. It implements hashing, symmetric encryption, asymmetric cryptography, and the full TLS 1.3 handshake in pure Ritz with no C dependencies. The primary integration target is the Valet HTTP server, which uses cryptosec for HTTPS support.

All implementations aim for constant-time execution to resist timing side-channel attacks. The library uses the `getrandom` syscall for cryptographically secure random number generation. SIMD acceleration via AES-NI and AVX2 is planned for hot paths.

Cryptosec is also used by Goliath (content-addressable filesystem) for SHA-256 content hashing.

## Features

- SHA-256, SHA-384, SHA-512 hash functions
- HMAC-SHA256, HMAC-SHA384
- HKDF key derivation (RFC 5869)
- AES-128-GCM and AES-256-GCM (AEAD)
- AES-256-CTR stream cipher (SSH's `aes256-ctr`)
- ChaCha20-Poly1305 (AEAD)
- `chacha20-poly1305@openssh.com` (OpenSSH's SSH cipher, not RFC 8439)
- X25519 key exchange (Diffie-Hellman); P-256 ECDHE when a TLS server's HelloRetryRequest selects it
- Ed25519 digital signatures
- P-256/ECDSA (for TLS compatibility)
- P-384/ECDSA verification (X.509 chains through P-384 CAs, TLS CertificateVerify)
- Full TLS 1.3 handshake support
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

# Run the test suite (615 [[test]] functions; takes several minutes)
./rz test cryptosec
```

## Usage

```ritz
import lib.sha256

# SHA-256 hash
var digest: [32]u8
sha256(data, data_len, @digest[0])

# HMAC-SHA256
var mac: [32]u8
hmac_sha256(key, key_len, message, msg_len, @mac[0])
```

```ritz
import lib.aes_gcm

# AES-256-GCM encryption. Both calls return Result<i64, CryptoError>:
# Err(MessageTooLong) past the NIST SP 800-38D limits (nothing is written),
# Err(AuthenticationFailed) on a bad tag (plaintext is left untouched).
var ctx: AesGcm256
aes256_gcm_init(@ctx, key)
var ciphertext: [MAX_LEN]u8
var tag: [16]u8
match aes256_gcm_encrypt(@ctx, nonce, 12, aad, aad_len, plaintext, pt_len, @ciphertext[0], @tag[0])
    Ok(n) => n
    Err(e) => return -1

# AES-256-GCM decryption (authenticated)
match aes256_gcm_decrypt(@ctx, nonce, 12, aad, aad_len, @ciphertext[0], ct_len, @tag[0], @plaintext[0])
    Ok(n) => n
    Err(e) => return -1
```

```ritz
import lib.x25519

# X25519 key exchange
var public_key: [32]u8
var shared_secret: [32]u8
x25519_keygen(private_key, @public_key[0])
x25519_shared(private_key, peer_public, @shared_secret[0])
```

## Dependencies

- `ritzlib` - Standard library (uses `getrandom` syscall for entropy)

## Status

**Active development** - `./rz build cryptosec` is green. AES-GCM,
ChaCha20-Poly1305, X25519, Ed25519, P-256, SHA-2, HMAC and the TLS 1.3 handshake
all have implementations in `lib/` with tests — this README described them as
"in progress" long after they landed. 615 `[[test]]` functions are present; run
`./rz test cryptosec` for the current pass count (it takes several minutes).

## License

MIT License - see LICENSE file
