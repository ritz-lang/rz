"""Generate the vectors checked into this directory.

Independent oracle: Python `cryptography` 50.0.2, whose ChaCha20 is the
original DJB construction (16-byte nonce = 64-bit counter LE || 64-bit
nonce LE), plus Poly1305 and AES-256-CTR.  Every primitive and the composed
OpenSSH stream were cross-checked against OpenSSL 3.5 (`openssl enc
-chacha20`, `openssl mac ... POLY1305`, `openssl enc -aes-256-ctr`).

chacha20-poly1305@openssh.com follows OpenSSH's PROTOCOL.chacha20poly1305:
  key  = K_2 (main, first 32 bytes) || K_1 (header, last 32 bytes)
  nonce = the packet sequence number, big-endian as OpenSSH POKE_U64 writes it
  enc_len = pt[0:4] XOR ChaCha20(K_1, counter 0)
  ct_body = pt[4:]  XOR ChaCha20(K_2, counter 1)
  poly_key = first 32 bytes of ChaCha20(K_2, counter 0)
  tag = Poly1305(poly_key, enc_len || ct_body)

Run: python3 -I generate.py
"""
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import poly1305


def chacha_keystream(key, counter, seqno, n):
    nonce16 = counter.to_bytes(8, "little") + seqno.to_bytes(8, "big")
    return Cipher(algorithms.ChaCha20(key, nonce16), mode=None).encryptor().update(
        b"\x00" * n
    )


def xor(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def openssh_seal(key64, seqno, pt):
    k2, k1 = key64[:32], key64[32:]
    poly_key = chacha_keystream(k2, 0, seqno, 32)
    enc_len = xor(pt[:4], chacha_keystream(k1, 0, seqno, 4))
    body = xor(pt[4:], chacha_keystream(k2, 1, seqno, len(pt) - 4))
    ct = enc_len + body
    return ct, poly1305.Poly1305.generate_tag(poly_key, ct)


def block64(key, counter, nonce8):
    # 64-bit counter, 64-bit nonce in DJB layout.
    nonce16 = counter.to_bytes(8, "little") + nonce8
    return Cipher(algorithms.ChaCha20(key, nonce16), mode=None).encryptor().update(
        b"\x00" * 64
    )


OPENSSH_CASES = [
    ("seqno_zero_32B", bytes(range(0x00, 0x40)), 0),
    ("seqno_one_104B", bytes(range(0x40, 0x80)), 1),
    ("seqno_be_word_order", bytes(range(0x80, 0xC0)), 0x0102030405060708),
    ("seqno_high", bytes(range(0xC0, 0x100)), 0xFFFFFFFFFFFFFFFE),
]
OPENSSH_PT = [
    bytes.fromhex("0000001c") + bytes(range(0x00, 0x1C)),
    bytes.fromhex("00000064") + bytes(range(0x00, 0x64)),
    bytes.fromhex("00000010") + bytes(range(0x10)),
    bytes.fromhex("00000003") + bytes.fromhex("a1b2c3"),
]

if __name__ == "__main__":
    print("=== chacha20_block64 ===")
    for counter, nonce8 in [
        (1, bytes.fromhex("0001020304050607")),
        (0x0102030405060708, bytes.fromhex("0001020304050607")),
    ]:
        ks = block64(bytes(range(32)), counter, nonce8)
        print("counter", "%016x" % counter, "nonce", nonce8.hex())
        print("keystream", ks.hex())

    print("=== openssh chacha20-poly1305 ===")
    for (name, key, seqno), pt in zip(OPENSSH_CASES, OPENSSH_PT):
        ct, tag = openssh_seal(key, seqno, pt)
        print(name, "seqno=%016x" % seqno)
        print("key", key.hex())
        print("pt ", pt.hex())
        print("ct ", ct.hex())
        print("tag", tag.hex())

    print("=== NIST SP 800-38A F.5.5/F.5.6 AES-256-CTR ===")
    nist_key = bytes.fromhex(
        "603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4"
    )
    nist_ctr = bytes.fromhex("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff")
    nist_pt = bytes.fromhex(
        "6bc1bee22e409f96e93d7e117393172a"
        "ae2d8a571e03ac9c9eb76fac45af8e51"
        "30c81c46a35ce411e5fbc1191a0a52ef"
        "f69f2445df4f9b17ad2b417be66c3710"
    )
    print("key", nist_key.hex())
    print("ctr", nist_ctr.hex())
    print("pt ", nist_pt.hex())
    print("ct ", Cipher(algorithms.AES(nist_key), modes.CTR(nist_ctr)).encryptor().update(nist_pt).hex())

    print("=== AES-256-CTR counter rollover ===")
    rkey = bytes(range(32))
    rctr = bytes.fromhex("ff" * 16)
    rpt = bytes(range(32))
    print("key", rkey.hex())
    print("ctr", rctr.hex())
    print("pt ", rpt.hex())
    print("ct ", Cipher(algorithms.AES(rkey), modes.CTR(rctr)).encryptor().update(rpt).hex())
