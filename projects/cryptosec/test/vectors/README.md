# cryptosec test vectors: how they were made

These files hold the expected bytes for the primitives that have no published
specification of their own. `generate.py` regenerates them.

The oracle is Python `cryptography` 50.0.2: its ChaCha20 is the original DJB
construction (a 16-byte nonce is a 64-bit counter followed by a 64-bit nonce),
and it provides Poly1305 and AES-256-CTR. Every value here was then
cross-checked against OpenSSL 3.5.5:

```sh
openssl enc  -chacha20        -K <key> -iv <counter||nonce>
openssl mac  -macopt hexkey:<poly key> -in <file> POLY1305
openssl enc  -aes-256-ctr     -K <key> -iv <counter>
```

The RFC 8439 §2.5.2 Poly1305 vector and the RFC 8439 §2.4.2 ChaCha20 block
also match, so the oracle's DJB layout is the one OpenSSH uses.

## `openssh_chacha20poly1305.txt`

The OpenSSH construction, `chacha20-poly1305@openssh.com`, from OpenSSH's
`PROTOCOL.chacha20poly1305` and the behaviour of `cipher-chachapoly.c`:

- 64-byte key: `K_2` (main) is the first 32 bytes, `K_1` (header) the last 32.
- The nonce is the 64-bit packet sequence number, written big-endian as
  OpenSSH's `POKE_U64` does, into the original 64-bit ChaCha20 nonce words.
- The encrypted length is `pt[0:4] XOR ChaCha20(K_1, counter 0)`.
- The encrypted body is `pt[4:] XOR ChaCha20(K_2, counter 1)`.
- The Poly1305 one-time key is the first 32 bytes of `ChaCha20(K_2, counter 0)`.
- The tag is `Poly1305(poly key, encrypted length || encrypted body)`.

The plaintext packets start with the 4-byte big-endian SSH packet length, as
the cipher sees them on the wire. The `seqno_high` case is there so a wrong
byte order in the 64-bit nonce cannot pass: `seqno_zero` alone would.

## `nist_aes256_ctr.txt`

NIST SP 800-38A, F.5.5 (CTR-AES256.Encrypt) and F.5.6 (Decrypt): the
published 256-bit key, initial counter block and four plaintext blocks. The
expected ciphertext is the published value, reproduced by both oracles.

The counter is 128 bits, incremented as a big-endian integer. The rollover
case starts at all ones so the second block wraps to zero.
