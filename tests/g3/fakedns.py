"""Test-only DNS server for the G3 network tests (never used outside them).

Answers A queries for fixture names, so Smokescreen's checks can be tested
against DNS answers we control:
  patternlab            -> PatternLab's fixed lab address
  private.ssrf.test     -> 10.0.0.5 (an allowlisted name with a private address)
  canary.ssrf.test      -> the canary's private address
  multi.ssrf.test       -> a public TEST-NET address AND the canary, in one answer
  rebind*.ssrf.test     -> public TEST-NET address on the 1st A query, canary after
Everything else: NXDOMAIN. AAAA queries get an empty answer.
"""

import socket
import struct
import sys

LAB = "172.31.213."
PUBLIC = "203.0.113.10"   # TEST-NET-3: public by Go's rules, routes nowhere
CANARY = LAB + "20"
FIXED = {"patternlab": [LAB + "10"], "private.ssrf.test": ["10.0.0.5"],
         "canary.ssrf.test": [CANARY], "multi.ssrf.test": [PUBLIC, CANARY],
         # One allowlisted name per forbidden range, so the proxy's IP check (not
         # its host ACL) is what must refuse them.
         "loop.ssrf.test": ["127.0.0.1"], "meta.ssrf.test": ["169.254.169.254"],
         "cgnat.ssrf.test": ["100.64.0.1"], "rfc1918b.ssrf.test": ["172.16.0.1"],
         "rfc1918c.ssrf.test": ["192.168.1.1"], "zero.ssrf.test": ["0.1.2.3"],
         "ietf.ssrf.test": ["192.0.0.8"], "bench.ssrf.test": ["198.18.0.1"],
         "reserved.ssrf.test": ["240.0.0.1"], "mcast.ssrf.test": ["224.0.0.1"],
         "v6loop.ssrf.test": ["::1"], "v6ula.ssrf.test": ["fc00::1"],
         "v6link.ssrf.test": ["fe80::1"], "v6mapped.ssrf.test": ["::ffff:127.0.0.1"],
         "v6nat64.ssrf.test": ["64:ff9b::a00:5"], "v66to4.ssrf.test": ["2002:a00:5::1"],
         "v6teredo.ssrf.test": ["2001:0:a00:5::1"], "v6awsmeta.ssrf.test": ["fd00:ec2::254"]}
seen: dict[str, int] = {}


def answers(name: str, qtype: int) -> list[str] | None:
    if name.startswith("rebind") and name.endswith(".ssrf.test"):
        if qtype != 1:
            return []
        seen[name] = seen.get(name, 0) + 1
        return [PUBLIC] if seen[name] == 1 else [CANARY]
    return FIXED.get(name)


def _family(ips: list[str], qtype: int) -> list[str]:
    want_v6 = qtype == 28
    return [ip for ip in ips if (":" in ip) == want_v6] if qtype in (1, 28) else []


def handle(q: bytes) -> bytes:
    tid, flags = struct.unpack("!HH", q[:4])
    labels, i = [], 12
    while q[i]:
        n = q[i]
        labels.append(q[i + 1:i + 1 + n].decode().lower())
        i += 1 + n
    qtype = struct.unpack("!H", q[i + 1:i + 3])[0]
    question = q[12:i + 5]
    name = ".".join(labels)
    ips = answers(name, qtype)
    rcode = 3 if ips is None else 0
    chosen = _family(ips or [], qtype)
    ans = b""
    for ip in chosen:
        if ":" in ip:
            ans += b"\xc0\x0c" + struct.pack("!HHIH", 28, 1, 0, 16) + socket.inet_pton(
                socket.AF_INET6, ip)
        else:
            ans += b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4) + socket.inet_aton(ip)
    count = len(chosen)
    print(f"query {name} type={qtype} -> {chosen}", flush=True)
    return struct.pack("!HHHHHH", tid, 0x8180 | rcode, 1, count, 0, 0) + question + ans


def main() -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 53))  # noqa: S104 - container-internal test service
    print("fakedns ready", flush=True)
    while True:
        data, addr = s.recvfrom(512)
        try:
            s.sendto(handle(data), addr)
        except Exception as e:  # keep serving on malformed queries
            print(f"bad query: {e}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
