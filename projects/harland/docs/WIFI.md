# WiFi on Harland: the MT7921, the 802.11 layer, the supplicant and netd

| | |
|---|---|
| Epic | AGAST #6996 |
| Status | Scanning works on the simulated radio (`wifi scan`, `tools/test_wifi_boot.sh`). No chip driver, no joining. Aaron decided #6998, #6999 and #7006 on 2026-12-23 ("Decisions") |
| Depends on | D9: NIC drivers are libraries in `/bin/netd` (`RING2_NET.md` "Drivers inside netd (D9)"); a translating IOMMU |
| Hardware | MediaTek MT7921 [14c3:7961] at 02:00.0 on chungus (Acer A315-24PT), its only network. Later: Intel CNVi AX211 [8086:7a70] on bangerang (ThinkPad P16) |

Facts marked **(dump)** come from chungus's hardware inventory in
`hardware/acer-aspire-a315-24pt/`. Facts about how the chip behaves come from
Linux v6.12 (`drivers/net/wireless/mediatek/mt76`), read for behaviour, not
copied; function names are Linux's. Nothing here has run on the chip yet.

## Goal

Chungus boots the stick, `wifi connect <ssid>` joins a WPA2 network, netd gets
a DHCP lease, and `ping` and `dig` work. CI proves everything above the chip
driver on a simulated radio.

**v1 is a station on one network at a time**: 2.4 and 5 GHz, open networks,
WPA2-PSK with CCMP, then WPA3-SAE with protected management frames (PMF).

Out of scope for v1: AP mode, mesh, P2P, roaming between APs, 6 GHz, power
save (the chip is kept awake), WEP, TKIP, WPA-Enterprise (802.1X), and frame
aggregation. Aggregation is a throughput cost, covered in "The data path".

## The shape

```
 wifi (CLI), Prism panel        CPL 3, WIFI capability: read / write
        │  scan, connect, forget, status        (WifiAttach exchange)
 /bin/wifid                     CPL 3, no device; WIFI capability: assign
        │  BSS table, auth/assoc, reconnect policy, 4-way handshake, SAE,
        │  saved networks, firmware files
        │  radio exchange: commands, management frames, EAPOL, events
 /bin/netd                      CPL 3, holds the NIC's MMIO, IRQ and DMA domain
        │  IPv4/IPv6, DHCP, TCP  ── Queue / NicControl (802.3 frames)
        │  radio relay           ── Radio
        │  nic/src/mt7921*.ritz    or   nic/src/simradio.ritz
 kernel                         probe, grant, DMA domain, quiesce
```

| Part | Runs in | Why there |
|---|---|---|
| Chip driver | netd, a library in `projects/harland/nic/` | D9. A data frame costs no extra process switch |
| 802.11 management and supplicant | `/bin/wifid`, a new service | It parses frames anyone in radio range can send, and holds passphrases. It has no device and no socket |
| Link as seen by the stack | netd, unchanged | The driver gives it 802.3 frames and a link that goes up and down |
| Probe, grant, quiesce | kernel | As for `e1000e` |

Every part except the kernel's runs at CPL 3; "ring 1" and "ring 2" are tier
names (D8). The epic's first draft asked for a ring-1 driver process. D9
replaced that shape for every NIC, and WiFi has no reason to differ.

**Alternatives rejected.**

- *Everything in netd.* Fewest parts, but a bug in a beacon parser would then
  own the NIC, every socket and the passphrases.
- *The driver in wifid.* Each data frame would cross two processes, which is
  what D9 removed.

**What the split does not buy.** netd installs the session keys and sees all
traffic, so a compromised netd reads the current session. It never sees the
passphrase or the PMK.

## What the chip does and what we do

The MT7921 is a softMAC part with a lot of firmware. Its MCU takes commands;
the host still builds the management frames.

| Job | Who |
|---|---|
| Scan: tune, dwell, send probe requests | chip (hw scan command); results come back as ordinary beacon and probe-response frames, then a scan-done event |
| Keep the radio on the AP's channel for auth/assoc | chip, on request (remain-on-channel grant) |
| Build and parse auth, assoc, deauth, EAPOL | wifid |
| Rate control, ACKs, retries, beacon-loss detection | chip |
| 802.3 ↔ 802.11 header conversion | chip, both directions |
| CCMP encrypt/decrypt and MIC check | chip |
| **CCMP replay check (packet numbers)** | **driver.** Linux does it on the host too (`mt76_check_ccmp_pn`) |
| **Reordering inside an aggregation session** | host; v1 opens no session |
| Handshake, key derivation, when to install a key | wifid |

## The chip-neutral interface

A WiFi driver implements the two traits every NIC has, `Queue` and
`NicControl`, plus a third, `Radio`, in
[`nic/src/radio.ritz`](../nic/src/radio.ritz):

```ritz
# What a radio does beyond carrying 802.3 frames. No call waits: what takes
# time finishes in poll, and its outcome is an event.
pub trait Radio
    fn firmware(self: @&Self, part: FirmwarePart, bytes: [u8]) -> Result<(), RadioError>
    fn scan(self: @&Self, request: @ScanRequest) -> Result<(), RadioError>
    fn send_mgmt(self: @&Self, channel: Channel, frame: [u8]) -> Result<(), RadioError>
    fn send_eapol(self: @&Self, frame: [u8]) -> Result<(), RadioError>
    fn join(self: @&Self, bss: @BssParams) -> Result<(), RadioError>
    fn install_key(self: @&Self, key: @RadioKey) -> Result<(), RadioError>
    fn authorise(self: @&Self) -> Result<(), RadioError>     # raises the link
    fn leave(self: @&Self)                                   # lowers it, drops keys and BSS
    fn poll(self: @&Self, now_ms: u64)
    fn next_due(self: @Self) -> Option<u64>
    fn next_event(self: @&Self) -> Option<RadioEvent>
```

`RadioEvent` is one of: firmware wanted (naming the file), ready (with the
MAC address, bands and what the chip offloads), a management frame with
channel and signal, an EAPOL frame, scan done, transmit status, beacon loss,
or chip reset.

Rules that keep it neutral:

- No MediaTek type, ring or command appears in `radio.ritz` or in wifid. The
  driver names its own firmware files.
- The asker names a scan's channels, and which of them it may probe. The
  regulatory rules are wifid's (`wifi/src/scan_plan.ritz`), not the driver's.
- An offload the chip lacks is the driver's to supply. Header conversion and
  the CCMP replay check are shared code in `nic/` that a driver calls.
- `iwlwifi` runs more of the connection in firmware and has its own file
  format and queues. It fits behind the same operations as far as its Linux
  driver shows, but nobody has tried it: expect `Radio` to change once when
  the second chip arrives.

### netd ↔ wifid: the radio exchange

netd serves application exchanges (`net_abi/src/app.ritz`). The request kind
`APP_RADIO` turns one into the radio's control channel, as `APP_QUEUE` and
`APP_VF` do for their own uses. netd relays `Radio` calls and events
(`system/src/radio_relay.ritz`, records in `nic/src/radio_wire.ritz`) and
interprets neither.

- The asker must hold `CAP_TYPE_WIFI` with the assign right. The kernel holds
  the capability tables, so netd asks it with `RadioCheck`.
- One holder at a time. If wifid dies, netd calls `leave()`: the link drops
  and no keys outlive their owner.
- If netd dies, wifid attaches to the new one and starts again from firmware
  load. A live swap of netd (`svc`'s rehearsed restart) is a reconnect in v1.

### wifi ↔ wifid: `WifiServe` and `WifiAttach`

The same rendezvous resolvd has, on the same code
(`kernel/src/syscall/runtime/exchange.ritz`): the kernel makes a shared object
between wifid and a client, and writes the client's rights in a word the
client can't change. `CAP_TYPE_WIFI` rights:

| Right | Allows |
|---|---|
| read | `wifi status`, `wifi list` |
| write | `wifi scan`; later connect, disconnect, forget, set the country |
| assign | serve, and hold the radio: wifid only |

A scan needs write because it transmits, and because it takes the radio off
its channel once there is a link.

Relaying this through netd would need no new kernel code, but would put every
passphrase in the process that parses internet traffic. The kernel code is
worth it.

### What netd changes

1. **A late MAC address.** The MT7921 reports its MAC only once firmware runs
   (`mt7921_mcu_get_nic_capability`). `netsvc.ritz` keeps the first MAC it
   sees and builds the DHCP client from it. It must accept a new MAC while the
   link is down, and rebuild the DHCP and IPv6 identities.
2. **Link means authorised.** `link_up` is true after the handshake and key
   install, or after association on an open network. DHCP already starts on
   link-up and clears on link-down, so it needs no change.
3. **Start without a link.** The kernel requires netd to park within 5 s
   (`NETD_FIRST_PARK_US`). netd comes up at once with the link down and waits
   for wifid.

One NIC per boot stays the rule. The kernel probes wired NICs first, so WiFi is
used only on a machine with no wired NIC that Harland drives.

## The MT7921 driver

### Kernel side

chungus's card **(dump)**: BAR0 at `0x7ef0200000` (64-bit prefetchable; BAR
sizes aren't in the dump), MSI at `0xe0` (64-bit, maskable, up to 32 messages),
no MSI-X, function-level reset advertised, command register 0 at handoff.

| Work | Detail |
|---|---|
| Probe | 14c3:7961 in the NIC probe order after the wired NICs, and in `pci_find_ring_nic`, so the AMD IOMMU translates it and doesn't pass it through |
| Grant | BAR0, one MSI through `nic_msi_bsp`, a private DMA domain; `NIC_KIND_MT7921` in `driver_abi/src/boot.ritz` |
| **DMA below 4 GiB** | The chip's descriptors hold 32-bit addresses, and Linux sets a 32-bit DMA mask. Harland's private domains hand out addresses from 64 GiB up (`AMDVI_IOVA_BASE`, `VTD_IOVA_BASE`). A domain needs an optional low range, clear of the interrupt window at `0xFEE00000` |
| Quiesce | A new `DeviceReset` variant: stop WFDMA, wait for idle, mask interrupts, reset the WiFi subsystem (`WFSYS_SW_RST_B`). Then the domain is torn down as for any NIC |

The low range gives up one property: the 64 GiB base makes a stray identity
address fault. Only a domain that asks for it should get one.

**Don't use function-level reset.** Linux avoids it on the sibling MT7922. No
report about the MT7921 itself was found either way, so the design relies on
the chip's own reset, with the IOMMU as the backstop.

### Bring-up order

Linux's order, in `mt7921_pci_probe` and `mt7921_run_firmware`:

1. Take ownership from firmware (`MT_TOP_LPCR_HOST_BAND0`), then read the chip
   ID and revision. Registers outside the fixed map go through a remap window.
2. Reset the WiFi subsystem and wait for `WFSYS_SW_INIT_DONE` (Linux allows
   500 ms).
3. Set up the WFDMA rings, 16 bytes per descriptor: transmit data (queue 0),
   firmware download (16), MCU commands (17); receive events and receive data.
4. Load the patch: take the patch semaphore, send each section in chunks of at
   most 4096 bytes, start the patch, release the semaphore.
5. Load the RAM code: the regions named by the file's trailer, then start it
   and poll for ready (Linux allows 1500 ms).
6. Query capabilities (the MAC address is here), load the regulatory tables
   from the RAM file, configure the MAC.

Every wait is bounded and every failure is a named error in the log with the
step it came from. On a second failure in a row the driver reports the radio
dead; netd keeps running with the link down.

### Interrupts, resets, the MCU

One MSI covers all rings. Commands carry a sequence number and are matched to
their reply event; one that gets no answer in 3 s (Linux's limit) means the
MCU is stuck. The driver then resets the chip and raises "chip reset", and
wifid reloads firmware and reconnects.

### The data path

- **Transmit**: a 32-byte descriptor plus a list of payload addresses and a
  token. The buffer belongs to the chip until a "transmit free" event names
  the token. The ring's done bit is *not* enough to reuse it.
- **Receive**: a variable-length descriptor sits before the frame, so the
  driver returns the frame's offset and length after checking both.
- **Dropped by the driver**: frames with a failed MIC, replayed packet
  numbers, any fragment, and any unencrypted data frame once a key is
  installed. EAPOL goes to wifid, never to the stack.
- **A-MSDU**: the chip splits these itself. WIFI-3 must check that a frame
  whose first subframe looks like an LLC/SNAP header is dropped (the
  FragAttacks A-MSDU case).
- **No A-MPDU in v1**: wifid declines block-ack requests and sends none.
  Throughput will be well below what the card can do, but there is no reorder
  buffer to get wrong. Measure on chungus before spending on it.

## Firmware

Two files from linux-firmware, sizes and hashes as fetched on 2026-12-23:

| File in `mediatek/` | Bytes | SHA-256 |
|---|---|---|
| `WIFI_MT7961_patch_mcu_1_2_hdr.bin` | 92,192 | `66adf9aef58a44ae8d3b572f81eb8d9c7ca7a67e72d2367ae9c2972a080d7935` |
| `WIFI_RAM_CODE_MT7961_1.bin` | 888,788 | `2a4718927c29a557463a42b7cb79172dac985bf4a2d9889c61c8c1defece48b8` |

These came from the main branch and are newer than the latest release
(20261124), so they are not the pin. The build pins one linux-firmware release
and records the hashes of the files in it (WIFI-D1).

**Licence** (`LICENSES/LICENCE.mediatek`): MediaTek grants permission "to use
and redistribute" the files "for the use with devices containing MediaTek
chipsets, but not as part of the Linux kernel or in any other form which would
require these files themselves to be covered by the terms of the GNU General
Public License or the GNU Lesser General Public License", with no warranty. So
they may ship as separate files in an image, with the licence text beside them.
This is a reading of the text, not legal advice.

**In the image**: `/share/firmware/mediatek/`, licence included. The image build
downloads the files, checks their hashes and puts them there (WIFI-D1).

**Loading**: netd has no filesystem access and should not gain any. The driver
raises "firmware wanted", wifid reads the files and sends them over the radio
exchange, about 480 messages of 2 KiB. The driver treats them as untrusted: it
checks section counts, offsets and lengths before use, and the IOMMU limits the
chip's DMA to netd's buffers. wifid waits until svcd's netd has taken over from
the kernel-started one (`wait_for_handover`), so firmware loads once per boot.

With no firmware files, `wifi status` says which file is missing and the
machine boots without a network.

## Connecting

1. **Scan.** wifid keeps a table of networks from beacons and probe responses:
   bounded in size, expiring by age, every element length-checked.
2. **Choose.** The strongest AP with the saved SSID and at least the saved
   security. A network saved as WPA3 is never joined as WPA2.
3. **Authenticate and associate.** Open-system for WPA2, SAE for WPA3. Each
   step has a timeout and a limited number of tries.
4. **Handshake.** Four EAPOL messages; keys installed; `authorise()`.
5. **Stay.** Answer group rekeys. On deauth or beacon loss, reconnect with
   growing delays.

**A wrong passphrase** shows up as the AP repeating message 1 or
disconnecting after message 2. wifid reports "wrong passphrase?" and stops
retrying a network that has never worked. One that has worked before keeps
retrying, since a deauth is easy to forge without PMF.

**Regulatory.** Start in the world domain: passive scanning wherever the rules
need it, which includes 5 GHz radar channels. Take the country from the AP's
beacon or from `wifi country <cc>`; an explicit setting wins.

### The supplicant

| Rule | Reason |
|---|---|
| Key install happens once per handshake; a repeated message 3 is answered but does not reinstall | KRACK: a reinstall resets the packet number |
| Replay counters checked, MIC checked before any key data is parsed | hostile input |
| The security element in message 3 must match the beacon's | downgrade |
| WPA2 offers PMF when the AP does; WPA3 requires it | forged deauths |
| SAE uses hash-to-element where the AP offers it; the older loop runs a fixed number of rounds in constant time | timing leaks of the password |
| Secret comparison and P-256 use cryptosec's constant-time calls, never `_vartime` | as above |

wifid, the handshake and the frame parsers are libraries with no system calls
inside, so all of them run as host tests.

**Missing from cryptosec**, added there first with published vectors:

| Primitive | Needed by | Vectors |
|---|---|---|
| HMAC-SHA1, PBKDF2-HMAC-SHA1 | WPA2: PMK, PTK, EAPOL MIC | RFC 2202, RFC 6070 |
| AES key unwrap | group key in message 3 | RFC 3394 |
| AES-CCM | simulated radio (the chip does its own) | RFC 3610 |
| AES-CMAC | WPA3 EAPOL MIC, PMF | RFC 4493 |
| 802.11 PRF and KDF | key derivation | IEEE 802.11 Annex J |
| P-256 field square root, SSWU map | SAE | RFC 9380 (P-256 map) |

cryptosec's SHA-1 already exists: `Sha1Plain` is the one to use. RFC 7664,
which describes SAE's exchange, has no test vectors that a search of its text
could find; SAE's come from the 802.11 standard.

## Credentials

Saved networks live in a system store, `/var/lib/wifi` (WIFI-D3). The rules:

- `wifi connect` prompts for the passphrase with echo off. It is never an
  argument, where process listings and shell history would keep it.
- Only wifid reads the store. No client can read a passphrase back.
- Passphrases, PMKs and session keys never reach a log, at any level. Their
  types have no text form, so printing one doesn't compile. The simulated gate
  searches the serial log for its test passphrase and fails if it is there.
- Buffers holding them are zeroed after use, including the exchange slot.
- **Not in `/etc`**: every session can read it.

WPA2 could store the derived PMK in place of the passphrase, but it opens the
same network, and WPA3 needs the passphrase itself. So the passphrase is stored.

**There is nowhere to save on chungus today.** The stick has no persistent
writable filesystem, and chungus's NVMe holds Ubuntu, which Harland leaves
alone. So a saved network lasts until power-off, and chungus asks for the
passphrase once per boot for now (WIFI-D3). The epic's "no typing after the
first connect" can't be met there until that changes.

## Testing

### The simulated radio

QEMU can't emulate the MT7921, so `nic/src/simradio.ritz` implements `Queue`,
`NicControl` and `Radio` over QEMU's virtio-net. A boot word, `wifi-sim`,
selects it (before the `--` on the kernel's command line). DMA, interrupts and
netd's loop are therefore the real ones.

```
 guest: wifid ─ netd ─ simradio ─ virtio-net
                                     │ one Ethernet frame = one UDP datagram
 host:  tools/wifi_ap.py            ─┘ (-netdev dgram, no root)
        beacons · auth/assoc · WPA2 and SAE · CCMP
                                     │ plain 802.3 frames, one per datagram
        projects/fakelan: ARP · DHCP · DNS · ping
```

Each 802.11 frame, with its channel and signal, travels in an Ethernet frame
under the local-experiment ethertype `0x88B5`. 802.11 headers and CCMP make a
full-size frame larger than Ethernet's, so the simulated link has an MTU of
1442, and netd bounds its frames and TCP's segments by the link's MTU.

The AP also times how long the radio stays on a channel. The radio names each
dwell in a frame of its own (ethertype `0x88B6`), and the AP returns it when
the dwell is over, behind every beacon and answer due by then. A host that
stops the AP, QEMU or the guest for longer than a dwell makes the scan slower,
and it hears the same networks.

What exists is the scan half: `wifi_ap.py` beacons and answers probes, and
`simradio.ritz` answers the calls of a connection with `Unsupported`.

- **The AP is only an AP.** It bridges the data frames it has decrypted to
  `fakelan`, which already serves the wired boot tests on a dgram netdev.
- **The AP is Python, and shares no code with the guest.** If both ends used
  our crypto, a shared mistake would pass. The AP's own primitives are checked
  against the same published vectors.
- **CCMP is real, in software on both ends**, so a wrong key or packet number
  breaks the ping.
- **Rejected: hostapd with Linux's `mac80211_hwsim`.** It is the better AP, but
  needs root and a kernel module on every CI runner. It remains a good manual
  cross-check.

| Gate | Adds |
|---|---|
| WIFI-2 `test_wifi_boot.sh` | scan: the AP's SSID, channel and security are listed, malformed beacons are not; link stays down; a session is refused the radio; wifid survives a netd restart |
| WIFI-3 | open network: associate, DHCP lease, ping, DNS; reconnect after a deauth and after a netd restart |
| WIFI-4 | WPA2: join, group rekey, wrong passphrase, replayed message 3, frame loss, passphrase not in the log |
| WIFI-5 | WPA3 with PMF required; a forged deauth is ignored; no fallback to WPA2 |
| WIFI-6 | saved network joins at boot with no typing |

**What this can't show**: anything about the chip, radio timing, or how real
APs misbehave.

### The chip driver

- **Host tests on a register model**, as `e1000e` has, through the `Regs`
  trait: bring-up order, ring handling, the firmware parser on truncated and
  corrupt files, timeouts, transmit tokens. The model encodes our reading of
  Linux, so it can't catch a misreading.
- **Real silicon**: chungus booted by hand first, a passed-through card in a
  gate later (WIFI-D2).

## Decisions

All three were decided by Aaron on 2026-12-23. The tables keep the options he
chose from.

### WIFI-D1 (#6998): MediaTek's firmware in the image

| Option | For | Against |
|---|---|---|
| (a) Commit the files to the tree | Builds offline; the exact bytes are in history | 1 MB of closed binaries in git for good, and again at each update |
| (b) Fetch at build from a pinned linux-firmware release, check the hash | Tree stays clean; image works out of the box; `tools/alpine_tree.py` already works this way | First build needs the network, and the upstream host to be up |
| (c) Never ship; the user copies them to the stick | No closed code distributed by us | WiFi fails out of the box, on a machine whose only network is WiFi |

**Decided: (b).** The build downloads the two files from a pinned linux-firmware
release and checks their hashes; the files and their licence go into the image.
Nothing closed is committed to the tree. The cost is a closed binary running on
the card, which is true of every option where WiFi works. The IOMMU confines its
DMA to netd's buffers.

### WIFI-D2 (#6999): testing on real silicon

| Option | For | Against |
|---|---|---|
| (a) Chungus by hand | Free; it is the real target | Each try needs Aaron; regressions go unseen between boots |
| (b) An MT7921 card passed through (VFIO) to a Harland guest | A gate drives real silicon; quick retries | Cost of a card; a host with a slot, an IOMMU and an AP in range; the card must reset cleanly between runs |
| (c) Both | (b) for the loop, (a) for the machine that matters | As (b) |

**Decided: (c)**, starting with (a): Aaron boots chungus by hand, and nothing
waits on buying hardware. Later, an MT7921 or MT7922 card passed through to a
Harland guest lets a gate drive real silicon against a real access point. The
card pays off most from WIFI-3 on, when failures depend on timing.

Which card and which host are decided separately, when WIFI-1 is close. What is
known so far: an MT7921 [14c3:7961] is the closer match, since an MT7922 loads
different firmware and has the known reset problem. Candidate hosts are
bangerang and the X99 desktop; a free slot, IOMMU grouping and reset are
unchecked on both. Chungus could also pass its own card to a guest under its
Ubuntu, which costs nothing but still needs the laptop.

### WIFI-D3 (#7006): where saved networks live

| Option | For | Against |
|---|---|---|
| (a) System store, `/var/lib/wifi`, visible only to wifid | Connects at boot, before login; one list per machine | Readable by whoever has the disk, unless it is encrypted |
| (b) Each user's home | Encrypted until that user logs in | No network before login, so none for network login or updates; wifid must reach into homes |
| (c) System store by default, a per-user store on request | Covers both | Two stores to explain and test |

**Decided: (a).** Only wifid can read the store, and a saved network connects at
boot, before login. Per-user stores can be added later without changing it.

The second question was where chungus saves at all, since its stick has no
persistent storage:

| Option | Cost |
|---|---|
| (i) Type the passphrase once per boot, for now | #7005's chungus check waits |
| (ii) A small writable area on the stick | New work: a USB storage write path beyond the crash file. A lost stick leaks the passphrase |
| (iii) Give Harland a partition on chungus's NVMe | Repartitioning a disk that holds Ubuntu |

**Decided: (i).** No writable area on the stick and no NVMe partition for now.
This holds up none of WIFI-1 to WIFI-5.

## The cards

| Card | Delivers | Needs |
|---|---|---|
| WIFI-1 #7000 | Kernel probe, low DMA range, MSI, quiesce; the driver through firmware load and MAC address | The firmware in the image (WIFI-D1), for the chungus half |
| WIFI-2 #7001 | `Radio`, the radio exchange, `CAP_TYPE_WIFI`, wifid's scan path, the simulated radio, the Python AP; the scan gate | |
| WIFI-3 #7002 | Auth/assoc, data path, late MAC, reconnect; the same operations in the MT7921 driver | WIFI-2; WIFI-1 for the chungus half |
| WIFI-4 #7003 | cryptosec's WPA2 primitives, the handshake, key install, `wifi connect` with a prompt | WIFI-3 |
| WIFI-5 #7004 | SAE, PMF and their primitives | WIFI-4 |
| WIFI-6 #7005 | Saved networks, connect at boot, `forget`, the Prism panel | WIFI-4 |

WIFI-1 and WIFI-2 are independent and can run side by side. In WIFI-3 and
WIFI-4 the simulated half comes first and lands on its own; the chungus half
follows. The epic is done when #7003's chungus check passes and the simulated
gates are green.

One thing to settle in WIFI-6: init waits up to 5 s for a lease
(`LEASE_WAIT_MS`), which a radio may well miss. On a WiFi machine it should not
hold up the desktop.

## Risks

| Risk | What we do |
|---|---|
| The chip behaves unlike our reading of Linux | Log each bring-up step, so one boot of chungus says how far it got |
| The stick shows no log after a failure | #6950 (kernel log saved to the stick) makes each of Aaron's boots worth more; land it before WIFI-1's first try |
| `Radio` turns out MediaTek-shaped | Accepted; the simulated radio is a second implementation from the start |
| A new firmware release changes behaviour | Pinned by release and hash; updated on purpose |
