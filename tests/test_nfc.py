#!/usr/bin/env python3
"""test_nfc.py — the CoffeeSense helper (src/merakiplus_nfc.c; docs/nfc-plan.md §9.1, §9.4, §14).

Needs ./build.sh host (build/merakiplus_nfc_host and the TEST build build/merakiplus_nfc_fake, whose I²C backend is a
register-level chip model with one MIFARE Classic tag — src/merakiplus_nfc_fake.h). Runs:

  * the helper's --selftest (AES FIPS-197 / SP 800-38A, Base64 RFC 4648, JSON, normalization, ELF negatives + fuzz)
  * tools/gen_nfc_fixtures.py --check, then `decode` of every fixture against its expected event
  * the key provider (`keycheck`) against synthetic stock programs carrying the published TEST key: candidate order,
    every structural negative, key-file rules, and a mutation run that must never yield a wrong key
  * the daemon end to end against the chip model: arrival / rest / gone / re-tap, poll off-on, stock guard, gpio0,
    absent reader, exactly 7 authentications and the 20 data blocks (+ sector 0 blocks 1 and 2), Crypto1 + antenna off at every session end,
    7-byte UIDs, non-Classic tags, wrong key A, a tag pulled away mid-read, the model's write trap
  * the roast date record (§14): written only on command, only to block 1, only to the commanded tag + payload, only when
    blocks 1-2 are blank or ours; read back; bound to the payload; refused / interrupted writes
  * writing a recipe (docs/presets-spec.md §6): write mode reports targets and never applies; a write happens only to the
    commanded UID whose payload CRC is still the one shown; only the window blocks (+ the continuation of an over-long
    payload) and block 1; read back; progress; a write cut off part-way resumes (also after a restart) and is undone
    exactly; locked / read-only / foreign tags; malformed and refused commands; the undo store
  * key secrecy: no output of any run contains the test key (raw, hex, Base64)
  * the shipped builds contain none of the TEST build's knobs, and the source has exactly one write command (block 1)

    python3 tests/test_nfc.py [-v]
"""
import base64
import json
import os
import pathlib
import random
import select
import shutil
import struct
import subprocess
import zlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_nfc_fixtures as gf  # noqa: E402

HOST = ROOT / "build" / "merakiplus_nfc_host"
FAKE = ROOT / "build" / "merakiplus_nfc_fake"
ARM = ROOT / "build" / "merakiplus_nfc"
FIX = ROOT / "tests" / "fixtures" / "nfc"
VERBOSE = "-v" in sys.argv
TICK = "40"

n_ok = n_fail = 0
OUTPUTS = []                      # every byte any helper run printed or logged (for the key-secrecy scan)


def check(name, cond, detail=""):
    global n_ok, n_fail
    if cond:
        n_ok += 1
        if VERBOSE:
            print(f"  [OK]   {name}")
    else:
        n_fail += 1
        print(f"  [FAIL] {name}" + (f"  — {detail}" if detail else ""))


# ---- a synthetic stock program (ELF32 LE ARM) ------------------------------------------------------------------------------
def mk_elf(key=gf.TEST_KEY, *, symtab=True, key_size=16, iv_gap=16, iv_bytes=None, key_in_bss=False, past_end=False,
           funcs=("decrypt_aes", "app_nfc_thread"), machine=40, shnum=None, key_type=1, dup_key=False):
    text = b"\0" * 64
    data = bytearray(b"\x5a" * 8 + key + (iv_bytes if iv_bytes is not None else key) + b"\x5a" * 32)
    if iv_gap != 16:
        data = bytearray(b"\x5a" * 8 + key + b"\x77" * (iv_gap - 16) + (iv_bytes or key) + b"\x5a" * 16)
    names = [b"", b"key", b"iv"] + [f.encode() for f in funcs]
    strtab, offs = b"", []
    for n in names:
        offs.append(len(strtab))
        strtab += n + b"\0"
    da = 0x1A5000
    syms = [(0, 0, 0, 0, 0),
            (offs[1], da + 8, key_size, (1 << 4) | key_type, 3 if key_in_bss else 2),
            (offs[2], da + 8 + iv_gap, 16, (1 << 4) | 1, 2)]
    if dup_key:
        syms.append((offs[1], da + 40, 16, (1 << 4) | 1, 2))
    for i, _ in enumerate(funcs):
        syms.append((offs[3 + i], 0x100 + 0x40 * i, 0x40, (1 << 4) | 2, 1))
    symtab_b = b"".join(struct.pack("<IIIBBH", n, v, s, info, 0, ndx) for n, v, s, info, ndx in syms)
    shstr = b"\0.text\0.data\0.bss\0.symtab\0.strtab\0.shstrtab\0"
    o_text = 52
    o_data = o_text + len(text)
    o_sym = o_data + len(data)
    o_str = o_sym + len(symtab_b)
    o_shs = o_str + len(strtab)
    o_sh = (o_shs + len(shstr) + 3) & ~3
    secs = [(0,) * 10,
            (1, 1, 6, 0x100, o_text, len(text), 0, 0, 4, 0),
            (7, 1, 3, da, o_data, 0x100000 if past_end else len(data), 0, 0, 4, 0),
            (13, 8, 3, da, o_data, len(data), 0, 0, 4, 0),
            (18, 2 if symtab else 3, 0, 0, o_sym, len(symtab_b), 5, 1, 4, 16),
            (26, 3, 0, 0, o_str, len(strtab), 0, 0, 1, 0),
            (34, 3, 0, 0, o_shs, len(shstr), 0, 0, 1, 0)]
    hdr = b"\x7fELF\x01\x01\x01" + b"\0" * 9 + struct.pack("<HHIIIIIHHHHHH", 2, machine, 1, 0, 0, o_sh, 0x5000400, 52, 0, 0, 40,
                                                            shnum if shnum is not None else len(secs), 6)
    body = hdr + text + bytes(data) + symtab_b + strtab + shstr
    body += b"\0" * (o_sh - len(body))
    return body + b"".join(struct.pack("<10I", *s) for s in secs)


class Root:
    """a mock system root for the TEST build: /customer, /new_customer, /proc, /sys/class/gpio/gpio0/value, the tag slot"""

    def __init__(self, stock=True, gpio="1"):
        self.d = pathlib.Path(tempfile.mkdtemp(prefix="nfc_root_"))
        for p in ("customer", "new_customer/merakiplus/boot", "proc", "sys/class/gpio/gpio0"):
            (self.d / p).mkdir(parents=True, exist_ok=True)
        (self.d / "sys/class/gpio/gpio0/value").write_text(gpio + "\n")
        if stock:
            self.stock(mk_elf())
        self.slot = self.d / "slot"
        self.slot.write_text("")
        self.log = self.d / "chip.log"

    def stock(self, b):
        (self.d / "customer/demo_v9").write_bytes(b)

    def vendor(self, b):
        (self.d / "new_customer/merakiplus/boot/demo_v9.vendor").write_bytes(b)

    def keyfile(self, text, mode=0o600):
        p = self.d / "new_customer/merakiplus/nfc.key"
        if p.exists():
            p.unlink()
        p.write_text(text)
        os.chmod(p, mode)

    def proc(self, pid, exe, state):
        d = self.d / "proc" / str(pid)
        d.mkdir(exist_ok=True)
        if (d / "exe").is_symlink():
            (d / "exe").unlink()
        os.symlink(exe, d / "exe")
        (d / "stat").write_text(f"{pid} (demo_v9) {state} 1 1 1 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 100 0 0\n")

    def tag(self, name=None, **knobs):
        self.slot.write_text("" if name is None else " ".join([str(FIX / f"{name}.mct")] + [f"{k}={v}" for k, v in knobs.items()]) + "\n")

    def env(self, **extra):
        e = dict(os.environ, MERAKIPLUS_NFC_ROOT=str(self.d), MERAKIPLUS_NFC_TAG=str(self.slot), MERAKIPLUS_NFC_LOG=str(self.log),
                 MERAKIPLUS_NFC_TICK_MS=TICK)
        e.update(extra)
        return e

    def loglines(self):
        t = self.log.read_text() if self.log.exists() else ""
        return t.splitlines()

    def cleanup(self):
        OUTPUTS.append(self.log.read_bytes() if self.log.exists() else b"")
        shutil.rmtree(self.d, ignore_errors=True)


def run(args, env=None):
    r = subprocess.run([str(a) for a in args], env=env, capture_output=True, timeout=60)
    OUTPUTS.append(r.stdout + r.stderr)
    return r


def keycheck(root):
    r = run([FAKE, "keycheck"], root.env())
    try:
        return json.loads(r.stdout.decode().strip().splitlines()[-1])["key"], r.returncode
    except Exception:
        return "?", r.returncode


class Daemon:
    def __init__(self, root, **env):
        self.p = subprocess.Popen([str(FAKE)], env=root.env(**env), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.buf = b""
        self.events = []
        self.raw = b""

    def send(self, line):
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()

    def pump(self, secs):
        end = time.time() + secs
        while True:
            left = end - time.time()
            if left <= 0:
                break
            r, _, _ = select.select([self.p.stdout], [], [], left)
            if not r:
                break
            chunk = os.read(self.p.stdout.fileno(), 65536)
            if not chunk:
                break
            self.raw += chunk
            self.buf += chunk
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                self.events.append(line)

    def wait(self, pred, secs=3.0):
        end = time.time() + secs
        while time.time() < end:
            if any(pred(self.ev(i)) for i in range(len(self.events))):
                return True
            self.pump(0.05)
        return any(pred(self.ev(i)) for i in range(len(self.events)))

    def ev(self, i):
        try:
            return json.loads(self.events[i])
        except Exception:
            return {"_bad": self.events[i]}

    def evs(self, kind=None):
        out = [self.ev(i) for i in range(len(self.events))]
        return [e for e in out if kind is None or e.get("ev") == kind]

    def close(self):
        try:
            self.send("quit")
        except Exception:
            pass
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.pump(0.1)
        try:
            self.p.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass
        err = self.p.stderr.read() or b""
        OUTPUTS.append(self.raw + err)
        return self.p.returncode


def sessions(lines):
    """the chip log split into bus sessions (open .. close)"""
    out, cur = [], None
    for l in lines:
        if l == "open":
            cur = []
        elif l == "close":
            if cur is not None:
                out.append(cur)
            cur = None
        elif cur is not None:
            cur.append(l)
    return out


TAG_CMDS = ("wupa", "reqa", "anticoll", "select", "auth", "read", "write", "hlta")


def clean_end(sess):
    """after the session's last tag command: Crypto1 off and the antenna off"""
    last = max([i for i, l in enumerate(sess) if l.split()[0] in TAG_CMDS], default=-1)
    tail = [l.split()[0] for l in sess[last + 1:]]
    return "crypto1-off" in tail and "antenna-off" in tail


# ======================================================================================================================
def t_selftest():
    r = run([HOST, "--selftest"])
    last = r.stdout.decode().strip().splitlines()[-1] if r.stdout else ""
    a, _, b = last.partition(" ")[0].partition("/")
    check(f"helper --selftest ({last})", r.returncode == 0 and a == b and int(a) > 50, r.stdout.decode()[-500:])


def t_fixtures():
    r = subprocess.run([sys.executable, str(ROOT / "tools/gen_nfc_fixtures.py"), "--check"], capture_output=True)
    check("tools/gen_nfc_fixtures.py --check", r.returncode == 0, r.stdout.decode() + r.stderr.decode())
    cases = json.loads((FIX / "cases.json").read_text())
    root = Root()
    try:
        for name, c in sorted(cases.items()):
            r = run([FAKE, "decode", FIX / f"{name}.mct"], root.env())
            lines = r.stdout.decode().splitlines()
            got = json.loads(lines[0]) if len(lines) == 1 else None
            check(f"decode {name}", got == c["expect"], f"got {lines} want {c['expect']}")
            if got and got.get("kind") == "cs":
                check(f"decode {name}: field order gs,pw,bt,bw then the 13 texts",
                      [k for k in got["cs"]] == [k for k in ("gs", "pw", "bt", "bw", "n1", "n2", "o1", "o2", "o3", "f1", "f2", "f3",
                                                             "el", "pr", "ct", "rl", "bgn") if k in got["cs"]])
                check(f"decode {name}: line <= 1 KiB", len(lines[0].encode()) <= 1024)
        # the other dump formats: a 1024-byte raw dump and the 320-byte payload itself
        m = (FIX / "example.mct").read_bytes()
        win = gf.window_bytes(m)
        full = b"".join(bytes.fromhex(l) for l in m.decode().splitlines() if not l.startswith("+"))
        (root.d / "full.bin").write_bytes(full)
        (root.d / "win.bin").write_bytes(win)
        want = cases["example"]["expect"]
        for f in ("full.bin", "win.bin"):
            r = run([FAKE, "decode", root.d / f], root.env())
            check(f"decode accepts a {f.split('.')[0]} dump", json.loads(r.stdout.decode()) == want, r.stdout.decode())
        r = run([FAKE, "decode", root.d / "nope"], root.env())
        check("decode: an unreadable file -> exit 2, no event", r.returncode == 2 and not r.stdout)
        (root.d / "customer/demo_v9").unlink()
        r = run([FAKE, "decode", FIX / "example.mct"], root.env())
        check("decode without any key source -> err nokey", json.loads(r.stdout.decode()).get("err") == "nokey", r.stdout.decode())
    finally:
        root.cleanup()


def t_keyprovider():
    good = mk_elf()
    neg = {
        "no symbol table": mk_elf(symtab=False),
        "wrong symbol size": mk_elf(key_size=32),
        "iv not adjacent": mk_elf(iv_gap=32),
        "key != iv": mk_elf(iv_bytes=bytes(16 * [0x31])),
        "constant bytes": mk_elf(key=b"A" * 16),
        "key in .bss": mk_elf(key_in_bss=True),
        "section past the end": mk_elf(past_end=True),
        "missing decrypt_aes": mk_elf(funcs=("app_nfc_thread",)),
        "missing app_nfc_thread": mk_elf(funcs=("decrypt_aes",)),
        "not ARM": mk_elf(machine=3),
        "absurd section count": mk_elf(shnum=5000),
        "key is not a data object": mk_elf(key_type=2),
        "two different key symbols": mk_elf(dup_key=True),
        "truncated file": good[:len(good) // 2],
        "empty file": b"",
        "not an ELF": b"#!/bin/sh\n" * 20,
    }
    root = Root(stock=False)
    try:
        check("keycheck: nothing on the machine -> none, exit 1", keycheck(root) == ("none", 1))
        root.stock(good)
        check("keycheck: the stock program -> stock, exit 0", keycheck(root) == ("stock", 0))
        for what, b in neg.items():
            root.stock(b)
            check(f"keycheck negative: {what} -> none", keycheck(root)[0] == "none")
        root.stock(neg["key != iv"])
        root.vendor(good)
        check("keycheck: stock fails the structure check -> the slot B vendor backup", keycheck(root)[0] == "vendor")
        root.vendor(neg["constant bytes"])
        hexkey = gf.TEST_KEY.hex()
        for text, mode, want, what in ((hexkey + "\n", 0o600, "file", "good (32 hex + newline)"), (hexkey, 0o400, "file", "good, no newline"),
                                       (hexkey.upper() + "\r\n", 0o600, "file", "upper case + CRLF"),
                                       (hexkey[:30] + "\n", 0o600, "none", "wrong length"), (hexkey[:31] + "g\n", 0o600, "none", "bad character"),
                                       (hexkey + "\n", 0o644, "none", "world-readable"), (hexkey + "\n", 0o640, "none", "group-readable"),
                                       (hexkey + "00\n", 0o600, "none", "too long")):
            root.keyfile(text, mode)
            check(f"keycheck key file: {what} -> {want}", keycheck(root)[0] == want)
        # the key file is used only when both programs fail; a key file with the WRONG key decodes nothing
        root.keyfile(gf.WRONG_KEY.hex() + "\n")
        r = run([FAKE, "decode", FIX / "example.mct"], root.env())
        check("a key file with a different key -> decode error, never a recipe", json.loads(r.stdout.decode()).get("err") == "decode")
        # mutation run: a structurally damaged program never yields a key that is not the one in the file
        (root.d / "new_customer/merakiplus/nfc.key").unlink()
        (root.d / "new_customer/merakiplus/boot/demo_v9.vendor").unlink()
        rnd = random.Random(1234)
        bad = 0
        for i in range(150):
            m = bytearray(good)
            for _ in range(1 + i % 3):
                m[rnd.randrange(len(m))] ^= 1 << rnd.randrange(8)
            root.stock(bytes(m))
            r = run([FAKE, "decode", FIX / "example.mct"], root.env())
            e = json.loads(r.stdout.decode()) if r.stdout else {}
            if r.returncode != 0 or not (e.get("kind") == "cs" or e.get("err") == "nokey"):
                bad += 1
        check("mutation run (150 damaged programs): the right key or none, never a wrong one", bad == 0, f"{bad} bad")
    finally:
        root.cleanup()


def t_daemon_basic():
    root = Root()
    try:
        d = Daemon(root)
        check("daemon: ready with chip + key source at start", d.wait(lambda e: e.get("ev") == "ready"), str(d.events))
        rd = d.evs("ready")
        check("daemon: ready = {chip 0x92, key stock}", rd and rd[0] == {"ev": "ready", "chip": "0x92", "key": "stock"}, str(rd))
        lines = root.loglines()
        check("daemon: the start probe uses no RF (no antenna-on, no tag command)",
              "antenna-on" not in lines and not any(l.split()[0] in TAG_CMDS for l in lines), str(lines))
        root.tag("example")
        d.pump(0.4)
        check("daemon: polling is OFF at start (a tag is not read)", not d.evs("tag"))
        d.send("diag")
        d.wait(lambda e: e.get("ev") == "diag")
        dg = d.evs("diag")[-1]
        check("diag before any tag: keyst found, guard free, chip", dg.get("keyst") == "found" and dg.get("guard") == "free"
              and dg.get("chip") == "0x92" and dg.get("key") == "stock" and dg.get("last") == "-", str(dg))
        root.log.write_text("")
        d.send("poll on")
        check("tap -> one cs event", d.wait(lambda e: e.get("ev") == "tag"))
        d.pump(1.0)
        tags = d.evs("tag")
        want = json.loads((FIX / "cases.json").read_text())["example"]["expect"]
        check("tap -> exactly ONE tag event while the tag rests (1 s)", len(tags) == 1, str(tags))
        check("tap -> uid of the tag, same fields/pid as decode", tags and tags[0]["uid"] == "3B9C11F0" and tags[0]["cs"] == want["cs"]
              and tags[0]["pid"] == want["pid"], str(tags))
        check("a tag already on the reader at the first poll is marked resting at start (\"rest\":1, nfc-plan §5.7)",
              tags and tags[0].get("rest") == 1, str(tags))
        ss = sessions(root.loglines())
        auths = [l for s in ss for l in s if l.startswith("auth ")]
        reads = [int(l.split()[1]) for s in ss for l in s if l.startswith("read ")]
        check("exactly 8 authentications, key A: blocks 4,8,..,28, then sector 0", auths == [f"auth {b} ok" for b in range(4, 32, 4)] + ["auth 1 ok"], str(auths))
        check("exactly the 20 data blocks, in order, then blocks 1 and 2; no trailer, nothing past 29", reads == gf.WINDOW + [1, 2], str(reads))
        check("a tap never writes", not any(l.startswith("write") for s in ss for l in s))
        check("blank sector 0 -> ext blank, no roast date", tags and tags[0].get("ext") == "blank" and "rd" not in tags[0], str(tags))
        check("every session ends with Crypto1 off and the antenna off", ss and all(clean_end(s) for s in ss))
        check("every session starts with a soft reset", ss and all(s and s[0] == "softreset" for s in ss))
        check("resting: presence polls only (no further reads)", sum(1 for s in ss if any(l.startswith("read") for l in s)) == 1)
        d.send("diag")
        d.wait(lambda e: e.get("ev") == "diag" and e.get("keyst") == "confirmed")
        dg = d.evs("diag")[-1]
        check("diag after a decode: keyst confirmed, last ok, reads 1", dg.get("keyst") == "confirmed" and dg.get("last") == "ok"
              and dg.get("reads") == 1 and dg.get("polls", 0) >= 5, str(dg))
        root.tag(None)
        check("lift -> gone", d.wait(lambda e: e.get("ev") == "gone"))
        d.pump(0.3)
        check("gone exactly once", len(d.evs("gone")) == 1)
        root.tag("example")
        check("re-tap -> a new tag event", d.wait(lambda e: len(d.evs("tag")) == 2))
        check("re-tap -> a real arrival, not marked resting", "rest" not in d.evs("tag")[1], str(d.evs("tag")[1:]))
        d.pump(0.3)
        n = len(d.evs("tag"))
        d.send("poll off")
        d.pump(0.3)
        root.log.write_text("")
        d.pump(0.4)
        check("poll off -> no bus access at all", not root.loglines(), str(root.loglines()[:5]))
        d.send("poll on")
        d.pump(0.6)
        check("poll off -> on with the same tag resting -> no new event", len(d.evs("tag")) == n and not d.evs("gone")[1:])
        rc = d.close()
        check("quit -> exit 0", rc == 0)
        check("every event line is JSON and <= 1 KiB", all(len(l) <= 1024 and "_bad" not in d.ev(i) for i, l in enumerate(d.events)))
    finally:
        root.cleanup()


def t_daemon_first_tap():
    """hw bug: after a (re)start the FIRST tap of a tag must be an arrival — only a tag on the reader at the first poll rests"""
    root = Root()
    try:
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.pump(0.5)
        check("first tap after start: empty polls, no event", not d.evs("tag"), str(d.evs()))
        root.tag("example")
        check("first tap after start -> one tag event", d.wait(lambda e: e.get("ev") == "tag"))
        tg = d.evs("tag")
        check("first tap after start -> NOT marked resting (the UI shows the card even for the stored recipe)",
              len(tg) == 1 and "rest" not in tg[0] and tg[0].get("kind") == "cs", str(tg))
        d.close()
    finally:
        root.cleanup()


def t_daemon_tags():
    root = Root()
    try:
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        root.tag("example", uid="04A1B2C3D4E580")
        ok = d.wait(lambda e: e.get("ev") == "tag")
        t = d.evs("tag")
        check("7-byte UID (CL2) -> read, uid with 14 hex digits", ok and t[-1].get("uid") == "04A1B2C3D4E580" and t[-1].get("kind") == "cs", str(t))
        root.tag(None)
        d.wait(lambda e: e.get("ev") == "gone")
        root.tag("example", sak="00", uid="11223344")
        d.wait(lambda e: e.get("ev") == "tag" and e.get("kind") == "other")
        t = d.evs("tag")
        check("SAK 00 (not MIFARE Classic) -> kind other, no authentication", t[-1] == {"ev": "tag", "kind": "other", "uid": "11223344", "sak": "00"}, str(t[-1]))
        root.tag(None)
        d.wait(lambda e: len(d.evs("gone")) >= 2)
        root.log.write_text("")
        root.tag("example", keya="A0A1A2A3A4A5", uid="55667788")
        d.wait(lambda e: e.get("ev") == "tag" and e.get("err") == "auth")
        t = d.evs("tag")
        check("wrong sector key A -> classic err auth (once, after one retry)", t[-1] == {"ev": "tag", "kind": "classic", "uid": "55667788", "err": "auth"}, str(t[-1]))
        ss = sessions(root.loglines())
        check("wrong key A: no READ was sent", not any(l.startswith("read") for s in ss for l in s))
        check("wrong key A: sessions still end cleanly", all(clean_end(s) for s in ss))
        root.tag(None)
        d.wait(lambda e: len(d.evs("gone")) >= 3)
        n = len(d.evs("tag"))
        root.log.write_text("")
        root.tag("example", remove_after="5", uid="99887766")
        d.pump(0.8)
        ss = sessions(root.loglines())
        check("tag pulled away mid-read -> no event", len(d.evs("tag")) == n, str(d.evs("tag")[n:]))
        check("pulled away: it did start reading", any(l.startswith("read") for s in ss for l in s))
        check("pulled away: every session ended cleanly", ss and all(clean_end(s) for s in ss))
        root.tag("example", uid="99887766")
        check("... and the next tap is an arrival", d.wait(lambda e: len(d.evs("tag")) == n + 1))
        root.tag("blank", uid="12345678")
        d.wait(lambda e: e.get("ev") == "tag" and e.get("uid") == "12345678")
        check("a blank MIFARE Classic -> classic err decode", d.evs("tag")[-1].get("err") == "decode")
        rc = d.close()
        check("daemon exit 0, never the write trap", rc == 0 and "WRITE-CLASS" not in "\n".join(root.loglines()))
    finally:
        root.cleanup()


EPOCH = 18262                      # 2020-01-01 as days since 1970-01-01


def rec(pid, day, ver=1, flags=0):
    """Meraki+'s block 1 record, built independently of the helper"""
    b = b"MK+" + bytes([ver]) + struct.pack("<IH", int(pid, 16), day - EPOCH if day else 0) + bytes([flags, 0, 0, 0])
    c = 0x6363
    for x in b:
        x ^= c & 0xFF
        x = (x ^ (x << 4)) & 0xFF
        c = ((c >> 8) ^ (x << 8) ^ (x << 3) ^ (x >> 4)) & 0xFFFF
    return b + struct.pack("<H", c)


def t_roast():
    """docs/nfc-plan.md §14: the roast date record in block 1"""
    root = Root()
    day = 20789
    pid = json.loads((FIX / "cases.json").read_text())["example"]["expect"]["pid"]
    uid = "3B9C11F0"

    def mct(name, b1=None, b2=None):
        ls = (FIX / "example.mct").read_text().splitlines()
        for k, b in ((2, b1), (3, b2)):
            if b:
                ls[k] = b.hex().upper()
        f = root.d / name
        f.write_text("\n".join(ls) + "\n")
        return f

    def writes():
        return [l for l in root.loglines() if l.startswith("write ")]

    def start(path=None, **kw):
        root.log.write_text("")
        if path is None:
            root.tag("example", **kw)
        else:
            root.slot.write_text(" ".join([str(path)] + [f"{k}={v}" for k, v in kw.items()]) + "\n")
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.wait(lambda e: e.get("ev") == "tag")
        return d

    try:
        d = start()
        for bad in (f"{uid} {pid}", f"{uid} {pid} -1", f"{uid} {pid} 5", f"{uid} {pid} {day}x", f"{uid[:6]} {pid} {day}", f"{uid} {pid[:6]} {day}", "x"):
            d.send("roast " + bad)
        d.pump(0.4)
        check("malformed roast commands write nothing", not writes() and not d.evs("wr"), str(writes()))
        d.send(f"roast {uid} {pid} {day}")
        check("roast, tag resting -> ok", d.wait(lambda e: e.get("ev") == "wr") and d.evs("wr")[-1] == {"ev": "wr", "ok": 1, "rd": day}, str(d.evs("wr")))
        check("... exactly one write, block 1, the documented record", writes() == ["write 1 " + rec(pid, day).hex()], str(writes()))
        d.pump(0.4)
        check("... and nothing more while it rests; no second tag event", len(writes()) == 1 and len(d.evs("tag")) == 1 and len(d.evs("wr")) == 1)
        root.tag(None)
        d.wait(lambda e: e.get("ev") == "gone")
        root.tag("example")
        d.wait(lambda e: len(d.evs("tag")) == 2)
        t = d.evs("tag")[-1]
        check("the next tap carries the roast date", t.get("ext") == "ours" and t.get("rd") == day, str(t))
        root.tag(None)
        d.wait(lambda e: len(d.evs("gone")) == 2)
        d.send(f"roast {uid} {pid} {day + 3}")
        d.pump(0.3)
        check("roast without the tag: waits", len(writes()) == 1 and len(d.evs("wr")) == 1)
        root.tag("out_of_range", uid="11223344")
        d.wait(lambda e: e.get("uid") == "11223344")
        d.pump(0.2)
        check("roast: another tag is read, never written", len(writes()) == 1 and len(d.evs("wr")) == 1)
        root.tag("example")
        d.wait(lambda e: len(d.evs("wr")) == 2)
        check("roast: written when its tag arrives (our own record is replaced)", writes()[1:] == ["write 1 " + rec(pid, day + 3).hex()], str(writes()))
        ss = sessions(root.loglines())
        check("every session with a write ends cleanly", all(clean_end(s) for s in ss))
        d.send(f"roast {uid} {pid} 0")
        d.wait(lambda e: len(d.evs("wr")) == 3)
        check("day 0 clears the date", writes()[-1] == "write 1 " + rec(pid, 0).hex())
        d.send("roast 3B9C11F0 00000000 " + str(day))
        d.wait(lambda e: len(d.evs("wr")) == 4)
        check("another payload on that tag -> err pid, no write", d.evs("wr")[-1].get("err") == "pid" and len(writes()) == 3, str(d.evs("wr")))
        rc = d.close()
        check("daemon exit 0, never the write trap", rc == 0 and "WRITE-CLASS" not in "\n".join(root.loglines()))

        for name, b1, b2, kw, want_ext, want_err in (
                ("mad", bytes.fromhex("14010003E103E103E103E103E103E103"), None, {}, "other", "other"),
                ("block2", None, b"\x01" + bytes(15), {}, "other", "other"),
                ("wprot", None, None, {"ro": "1"}, "blank", "ro")):
            d = start(mct(name + ".mct", b1, b2), **kw)
            t = d.evs("tag")[-1]
            d.send(f"roast {uid} {pid} {day}")
            d.wait(lambda e: e.get("ev") == "wr")
            check(f"{name}: ext {want_ext}, refused with err {want_err}, nothing written",
                  t.get("ext") == want_ext and d.evs("wr")[-1] == {"ev": "wr", "ok": 0, "err": want_err} and not writes(), f"{t} {d.evs('wr')}")
            d.close()
        d = start(drop_write="1")
        d.send(f"roast {uid} {pid} {day}")
        d.pump(0.4)
        check("tag pulled away during the write: no outcome yet, no write", not d.evs("wr") and not writes())
        root.tag("example")
        d.wait(lambda e: e.get("ev") == "wr")
        check("... written when it comes back", d.evs("wr")[-1].get("ok") == 1 and len(writes()) == 1, str(d.evs("wr")))
        d.send(f"roast {uid} {pid} {day}")
        d.send("roast off")
        d.close()
        for name, b1, want in (("same payload", rec(pid, day), day), ("another payload (rewritten tag)", rec("12345678", day), None),
                               ("damaged record", rec(pid, day)[:-1] + b"\x00", None), ("newer version", rec(pid, day, 2), None)):
            d = start(mct("r.mct", b1))
            t = d.evs("tag")[-1]
            check(f"record with {name}: rd {want}", t.get("ext") == "ours" and t.get("rd") == want, str(t))
            d.close()
    finally:
        root.cleanup()


def ui_json(**over):
    """a recipe as the UI's lib_json() and the CoffeeSense writer build it: sorted names, compact, "00" for empty"""
    d = {"bgn": "9.1.3", "bt": 93, "bw": 36, "ct": "1", "el": "1750", "f1": "Caramel", "f2": "00", "f3": "00", "gs": 16,
         "n1": "Written Here", "n2": "Test Roaster", "o1": "Colombia", "o2": "00", "o3": "00", "pr": "3", "pw": 18.5, "rl": "3"}
    d.update(over)
    return json.dumps(d, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode()


def payload_of(j):
    b = base64.b64encode(gf.cbc_encrypt(gf.TEST_KEY, j))
    return b + bytes(max(0, 320 - len(b)))


def crc(b):
    return f"{zlib.crc32(b[:320]):08x}"


def t_write():
    """docs/presets-spec.md §6: writing a recipe"""
    root = Root()
    uid = "3B9C11F0"
    zero = crc(bytes(320))
    expid = json.loads((FIX / "cases.json").read_text())["example"]["expect"]["pid"]
    win = gf.WINDOW

    def tagfile(name, src=None, payload=None, trailers=None):
        text = (FIX / f"{src}.mct").read_text() if src else gf.mct(payload).decode()
        ls = text.splitlines()
        for sec, hx in (trailers or {}).items():
            ls[sec * 5 + 4] = hx
        f = root.d / f"{name}.mct"
        f.write_text("\n".join(ls) + "\n")
        return f

    def put(f, **kw):
        root.slot.write_text("" if f is None else " ".join([str(f)] + [f"{k}={v}" for k, v in kw.items()]) + "\n")

    def writes():
        return [(int(l.split()[1]), bytes.fromhex(l.split()[2])) for l in root.loglines() if l.startswith("write ")]

    def final(d, n):
        d.wait(lambda e: len([x for x in d.evs("wr") if "ok" in x]) >= n, 5)
        w = [x for x in d.evs("wr") if "ok" in x]
        return w[n - 1] if len(w) >= n else None

    def reads_of_last_session():
        ss = [s for s in sessions(root.loglines()) if any(l.startswith("read") for l in s)]
        return [int(l.split()[1]) for l in ss[-1] if l.startswith("read ")] if ss else []

    def tap_read(d, f):
        """the tag as a normal tap reads it (write mode off)"""
        n = len(d.evs("tag"))
        d.send("wscan off")
        put(None)
        d.wait(lambda e: e.get("ev") == "gone" and len(d.evs("gone")) > tap_read.gone)
        tap_read.gone = len(d.evs("gone"))
        put(f)
        d.wait(lambda e: len(d.evs("tag")) > n)
        return d.evs("tag")[-1] if len(d.evs("tag")) > n else {}
    tap_read.gone = 0

    def lift(d):
        n = len(d.evs("gone"))
        put(None)
        d.wait(lambda e: len(d.evs("gone")) > n)
        tap_read.gone = len(d.evs("gone"))

    try:
        # ---- a blank tag: target, write, read back, undo
        blank = tagfile("w_blank", src="blank")
        root.log.write_text("")
        d = Daemon(root, MERAKIPLUS_NFC_WQ_MS="1500")
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send(f"write {uid} {zero} 0 {ui_json().hex()}")
        check("write outside write mode -> err mode", final(d, 1) == {"ev": "wr", "op": "recipe", "ok": 0, "err": "mode"}, str(d.evs("wr")))
        d.send("wscan")
        d.pump(0.15)
        put(blank)
        d.wait(lambda e: e.get("ev") == "target")
        t = d.evs("target")
        check("write mode: a blank tag -> target blank, the CRC of 320 zero bytes, sector 0 blank",
              t and t[0] == {"ev": "target", "kind": "blank", "uid": uid, "pid": zero, "ext": "blank"}, str(t))
        check("write mode: a target is never applied (no tag event)", not d.evs("tag"), str(d.evs("tag")))
        want = [b for s in range(1, 7) for b in range(s * 4, s * 4 + 4)] + [28, 29, 31, 30, 1, 2]
        check("write mode reads the window, the trailers of sectors 1..7 (access bits), block 30 and sector 0; writes nothing",
              reads_of_last_session() == want and not writes(), str(reads_of_last_session()))
        d.pump(0.3)
        check("write mode: a resting target is reported once", len(d.evs("target")) == 1)
        j = ui_json()
        pl = payload_of(j)
        new = crc(pl)
        root.log.write_text("")
        d.send(f"write {uid} {zero} 0 {j.hex()}")
        w = final(d, 2)
        check("write onto a blank tag -> ok, the new payload CRC, block 1 record written", w == {"ev": "wr", "op": "recipe", "ok": 1, "uid": uid, "pid": new, "rec": 1}, str(w))
        prog = [e["n"] for e in d.evs("wr") if e.get("stage") == "write"]
        check("progress after every one of the 20 window blocks", prog == list(range(1, 21)), str(prog))
        ws = writes()
        diff = [b for i, b in enumerate(win) if pl[16 * i:16 * i + 16] != bytes(16)]
        check("written: exactly the window blocks that change, in order, with the payload; then block 1",
              [b for b, _ in ws] == diff + [1] and all(x == pl[16 * win.index(b):16 * win.index(b) + 16] for b, x in ws[:-1]), str([b for b, _ in ws]))
        check("block 1: version 1 record of the new payload, flag 'written by Meraki+'", ws and ws[-1][1] == rec(new, 0, flags=1), ws[-1][1].hex() if ws else "")
        rb = [l for s in sessions(root.loglines()) for l in s]
        last_w = max(i for i, l in enumerate(rb) if l.startswith("write ") and not l.startswith("write 1 "))
        check("every written block is read back after the writes", sorted({int(l.split()[1]) for l in rb[last_w:] if l.startswith("read ")} & set(diff)) == sorted(diff))
        check("write sessions end cleanly", all(clean_end(s) for s in sessions(root.loglines())))
        d.pump(0.3)
        check("after the write the tag rests: no new target, no second write", len(d.evs("target")) == 1 and len(writes()) == len(ws))
        t = tap_read(d, blank)
        check("the written tag reads like any tag: the recipe, the new CRC, our record", t.get("kind") == "cs" and t.get("pid") == new
              and t["cs"].get("n1") == "Written Here" and t["cs"].get("pw") == 185 and t["cs"].get("n2") == "Test Roaster" and t["cs"].get("f2") == ""
              and t.get("ext") == "ours", str(t))
        d.send("wscan")
        d.wait(lambda e: len(d.evs("target")) == 2)
        t = d.evs("target")[-1]
        check("wscan with the tag resting -> reported at once as a target, with mk (written by Meraki+)", t.get("kind") == "cs" and t.get("pid") == new and t.get("mk") == 1, str(t))
        uf = root.d / "new_customer/merakiplus/nfc-undo"
        check("undo store: written before the tag, mode 0600", uf.exists() and (uf.stat().st_mode & 0o777) == 0o600)
        OUTPUTS.append(uf.read_bytes() if uf.exists() else b"")
        root.log.write_text("")
        d.send(f"undo {uid} {new}")
        w = final(d, 3)
        check("undo -> ok, back to the CRC of the blank tag", w == {"ev": "wr", "op": "undo", "ok": 1, "uid": uid, "pid": zero, "rec": 1}, str(w))
        ws = writes()
        check("undo writes back zeros to exactly those blocks, then block 1 as it was (blank)", [b for b, _ in ws] == diff + [1] and all(x == bytes(16) for _, x in ws), str([b for b, _ in ws]))
        d.send(f"undo {uid} {new}")
        check("a second undo -> err noundo (one undo per write)", final(d, 4) == {"ev": "wr", "op": "undo", "ok": 0, "err": "noundo"}, str(d.evs("wr")[-1:]))
        # ---- another recipe on the tag: bound to the content shown
        lift(d)
        ex = tagfile("w_example", src="example")
        d.send("wscan")
        n = len(d.evs("target"))
        put(ex)
        d.wait(lambda e: len(d.evs("target")) > n)
        t = d.evs("target")[-1]
        check("another recipe -> target cs with its fields and CRC, no mk", t.get("kind") == "cs" and t.get("pid") == expid and "mk" not in t and t["cs"].get("n1") == "Example Coffee", str(t))
        root.log.write_text("")
        n = len(d.evs("target"))
        d.send(f"write {uid} {zero} 0 {j.hex()}")
        w = final(d, 5)
        check("a write whose expected CRC is not the tag's -> err changed, nothing written, the tag reported again",
              w == {"ev": "wr", "op": "recipe", "ok": 0, "err": "changed"} and not writes() and len(d.evs("target")) == n + 1, str(w))
        d.send(f"write {uid} {expid} 20789 {j.hex()}")
        w = final(d, 6)
        check("... with the CRC shown -> ok", w and w.get("ok") == 1 and w.get("pid") == new, str(w))
        check("... block 1 record carries the entry's roast date", writes() and writes()[-1] == (1, rec(new, 20789, flags=1)))
        d.send(f"undo {uid} {new}")
        w = final(d, 7)
        check("undo -> the roaster's recipe again, byte for byte (CRC)", w and w.get("ok") == 1 and w.get("pid") == expid, str(w))
        t = tap_read(d, ex)
        check("... and a tap reads the original recipe and a blank sector 0", t.get("pid") == expid and t.get("ext") == "blank" and t["cs"].get("n1") == "Example Coffee", str(t))
        rc = d.close()
        check("daemon exit 0, never the write trap", rc == 0 and "WRITE-CLASS" not in "\n".join(root.loglines()))

        # ---- a write cut off part-way: moved, resumes on return; across a restart; undo restores the original
        tear = tagfile("w_tear", src="example")
        root.log.write_text("")
        d = Daemon(root, MERAKIPLUS_NFC_WQ_MS="3000")
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send("wscan")
        put(tear, tear_after="5")
        d.wait(lambda e: e.get("ev") == "target")
        d.send(f"write {uid} {expid} 0 {j.hex()}")
        d.wait(lambda e: e.get("stage") == "moved")
        d.pump(0.2)
        check("a write cut off after 5 blocks -> stage moved, no outcome yet", any(e.get("stage") == "moved" for e in d.evs("wr")) and not [x for x in d.evs("wr") if "ok" in x]
              and len(writes()) == 5,
              str(d.evs("wr")[-3:]))
        n = len(d.evs("target"))
        put(tear)
        w = final(d, 1)
        check("... the tag back -> the write resumes onto the half-written tag and completes", w and w.get("ok") == 1 and w.get("pid") == new, str(w))
        check("... reported as data (not a recipe) when it came back half-written", any(e.get("kind") == "data" for e in d.evs("target")[n:]), str(d.evs("target")[n:]))
        d.send(f"undo {uid} {new}")
        w = final(d, 2)
        check("... undo restores the original recipe, not the half-written state", w and w.get("pid") == expid, str(w))
        d.close()
        # restart: a write cut off, the helper (UI) restarts, the UI finishes it (expect = the half-written CRC)
        tear2 = tagfile("w_tear2", src="example")
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send("wscan")
        put(tear2, tear_after="7", persist="1")
        d.wait(lambda e: e.get("ev") == "target")
        d.send(f"write {uid} {expid} 0 {j.hex()}")
        d.wait(lambda e: e.get("stage") == "moved")
        d.close()
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send("wscan")
        put(tear2, persist="1")
        d.wait(lambda e: e.get("ev") == "target")
        t = d.evs("target")[-1]
        check("after a restart the half-written tag reads as data", t.get("kind") == "data", str(t))
        d.send(f"write {uid} {t.get('pid')} 0 {j.hex()}")
        w = final(d, 1)
        check("... finishing it -> ok", w and w.get("ok") == 1 and w.get("pid") == new, str(w))
        d.send(f"undo {uid} {new}")
        w = final(d, 2)
        check("... and undo still restores the roaster's original (the store kept it)", w and w.get("pid") == expid, str(w))
        d.close()

        # ---- refused tags
        d = Daemon(root, MERAKIPLUS_NFC_WQ_MS="1500")
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send("wscan")
        cases = (("w_lock", dict(trailers={3: "FFFFFFFFFFFFFE178069FFFFFFFFFFFF"}), {}, "locked", "locked", "access bits: a window block written with key B only"),
                 ("w_keya", {}, {"keya": "A0A1A2A3A4A5"}, "locked", "locked", "another key A"),
                 ("w_ro", {}, {"ro": "1"}, "cs", "ro", "write-protected"),
                 ("w_other", {}, {"sak": "00"}, "other", "type", "not MIFARE Classic"),
                 ("w_wrong", {"src": "wrong_key"}, {}, "data", None, "a payload under another key"))
        for name, mk, knobs, kind, err, what in cases:
            lift(d) if d.evs("target") else None
            f = tagfile(name, src=mk.get("src", "example"), trailers=mk.get("trailers"))
            n = len(d.evs("target"))
            root.log.write_text("")
            put(f, **knobs)
            d.wait(lambda e: len(d.evs("target")) > n)
            t = d.evs("target")[-1] if len(d.evs("target")) > n else {}
            check(f"target {what} -> kind {kind}", t.get("kind") == kind, str(t))
            if err:
                k = len([x for x in d.evs("wr") if "ok" in x])
                d.send(f"write {uid} {t.get('pid', expid)} 0 {j.hex()}")
                w = final(d, k + 1)
                check(f"write to a tag with {what} -> err {err}, nothing written", w == {"ev": "wr", "op": "recipe", "ok": 0, "err": err} and not writes(), f"{w} {writes()[:2]}")
        lift(d)
        # ---- commands
        k = len([x for x in d.evs("wr") if "ok" in x])
        bad = (f"write {uid} {zero} 0 {j.hex()}x", f"write {uid[:6]} {zero} 0 {j.hex()}", f"write {uid} {zero[:6]} 0 {j.hex()}", f"write {uid} {zero} -1 {j.hex()}",
               f"write {uid} {zero} 0 {j.hex()[:-1]}", f"write {uid} {zero} 0", "undo 3B9C11F0", "undo x 00000000")
        for c in bad:
            d.send(c)
        d.pump(0.3)
        ws = [x for x in d.evs("wr") if "ok" in x][k:]
        check("malformed write / undo commands -> err cmd each, nothing pending", len(ws) == len(bad) and all(x.get("err") == "cmd" for x in ws), str(ws))
        d.send(f"write {uid} {zero} 0 {json.dumps({'n1': 'x'}).encode().hex()}")
        check("a recipe without the 17 names -> err json", final(d, k + len(bad) + 1).get("err") == "json")
        big = ui_json(n1="X" * 200)
        d.send(f"write {uid} {zero} 0 {big.hex()}")
        check(f"a {len(big)}-byte recipe (> 239) -> err big", final(d, k + len(bad) + 2).get("err") == "big")
        d.send(f"write {uid} {zero} 0 {j.hex()}")
        t0 = time.time()
        w = final(d, k + len(bad) + 3)
        check("a write whose tag never comes -> err timeout (60 s; 1.5 s in this test)", w and w.get("err") == "timeout" and time.time() - t0 > 1.2, str(w))
        d.send(f"write {uid} {zero} 0 {j.hex()}")
        d.send("wscan off")
        d.send("wscan")
        root.log.write_text("")
        put(blank)
        d.wait(lambda e: len(d.evs("target")) > 0 and d.evs("target")[-1].get("kind") == "blank")
        d.pump(0.4)
        check("wscan off drops a pending write: the tag arriving later is not written", not writes() and len([x for x in d.evs("wr") if "ok" in x]) == k + len(bad) + 3)
        rc = d.close()
        check("daemon exit 0, never the write trap", rc == 0 and "WRITE-CLASS" not in "\n".join(root.loglines()))

        # ---- an over-long payload (344 Base64 bytes, a generator's): its continuation in blocks 30 and 32 is cleared, and restored by undo
        longp = base64.b64encode(gf.cbc_encrypt(gf.TEST_KEY, b"{" + b" " * 250 + b"}"))
        lp = tagfile("w_long", payload=longp)
        root.log.write_text("")
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.send("poll on")
        d.send("wscan")
        put(lp)
        d.wait(lambda e: e.get("ev") == "target")
        t = d.evs("target")[-1]
        d.send(f"write {uid} {t.get('pid')} 0 {j.hex()}")
        w = final(d, 1)
        ws = dict(writes())
        check(f"{len(longp)}-byte payload: written, blocks 30 and 32 cleared, nothing past them", w and w.get("ok") == 1 and ws.get(30) == bytes(16) and ws.get(32) == bytes(16)
              and not any(b > 32 for b in ws), f"{w} {sorted(ws)}")
        root.log.write_text("")
        d.send(f"undo {uid} {new}")
        w = final(d, 2)
        ws = dict(writes())
        check("... undo puts the continuation back", w and w.get("ok") == 1 and ws.get(30) == longp[320:336] and ws.get(32) == longp[336:344] + bytes(8), f"{w} {sorted(ws)}")
        rc = d.close()
        check("daemon exit 0, every session clean, never the write trap", rc == 0 and all(clean_end(s) for s in sessions(root.loglines())) and "WRITE-CLASS" not in "\n".join(root.loglines()))
    finally:
        root.cleanup()


def t_guard():
    root = Root()
    try:
        root.proc(4242, "/customer/demo_v9", "S")
        root.proc(77, "/new_customer/merakiplus/rel/6.25-0123abcd/demo_v9", "R")      # Meraki+ itself (also named demo_v9)
        root.tag("example")
        d = Daemon(root)
        check("stock running -> busy at start", d.wait(lambda e: e.get("ev") == "busy"), str(d.events))
        d.send("poll on")
        d.pump(0.5)
        check("stock running -> no bus access at all", "open" not in root.loglines(), str(root.loglines()[:4]))
        check("stock running -> no tag event, busy reported once", not d.evs("tag") and len(d.evs("busy")) == 1)
        d.send("diag")
        d.wait(lambda e: e.get("ev") == "diag")
        check("diag shows guard stock", d.evs("diag")[-1].get("guard") == "stock")
        root.proc(4242, "/customer/demo_v9", "T")
        check("stock stopped (T) -> ready again", d.wait(lambda e: e.get("ev") == "ready"))
        check("stock stopped -> the tag is read", d.wait(lambda e: e.get("ev") == "tag"))
        root.proc(4242, "/customer/demo_v9 (deleted)", "S")
        check("a running stock with a replaced binary ('(deleted)') -> busy", d.wait(lambda e: len(d.evs("busy")) == 2))
        d.close()
    finally:
        root.cleanup()
    root = Root(gpio="0")
    try:
        root.tag("example")
        d = Daemon(root)
        d.send("poll on")
        check("gpio0 = 0 -> absent gpio0", d.wait(lambda e: e == {"ev": "absent", "why": "gpio0"}), str(d.events))
        d.pump(0.3)
        check("gpio0 = 0 -> no bus access, no tag", "open" not in root.loglines() and not d.evs("tag"))
        check("gpio0 is never written", (root.d / "sys/class/gpio/gpio0/value").read_text() == "0\n")
        d.close()
    finally:
        root.cleanup()
    for chip, why in (("absent", "bus"), ("ver0", "ver")):
        root = Root()
        try:
            root.tag("example")
            d = Daemon(root, MERAKIPLUS_NFC_FAKE_CHIP=chip)
            d.send("poll on")
            check(f"reader {chip} -> absent {why}", d.wait(lambda e: e == {"ev": "absent", "why": why}), str(d.events))
            d.pump(0.3)
            check(f"reader {chip} -> no tag, absent once", not d.evs("tag") and len(d.evs("absent")) == 1)
            d.close()
        finally:
            root.cleanup()


def t_lifecycle():
    root = Root()
    try:
        root.tag("example")
        d = Daemon(root)
        d.wait(lambda e: e.get("ev") == "ready")
        d.p.stdin.close()
        try:
            rc = d.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            rc = None
        d.close()
        check("stdin EOF (the UI went away) -> exit 0", rc == 0)
        d = Daemon(root)
        d.send("poll on")
        d.wait(lambda e: e.get("ev") == "tag")
        d.p.terminate()
        try:
            d.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        d.close()
        ss = sessions(root.loglines())
        check("SIGTERM -> exits; every session it ran ended cleanly", d.p.returncode is not None and all(clean_end(s) for s in ss))
        # the model's write trap works (the shipped helper has no way to send such a byte; the TEST build's raw command does)
        for cmd in ("A0 04", "A0 01", "A0 02", "A2 04", "C0 04", "C1 04", "C2 04", "B0 04"):
            root.log.write_text("")
            d = Daemon(root)
            d.wait(lambda e: e.get("ev") == "ready")
            d.send("fake-raw " + cmd)
            try:
                rc = d.p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rc = None
            d.close()
            check(f"chip model aborts on write-class command {cmd.split()[0]} (exit 86)", rc == 86 and
                  any(l.startswith("WRITE-CLASS COMMAND 0x" + cmd.split()[0]) for l in root.loglines()), str(rc))
    finally:
        root.cleanup()


def t_static():
    import re
    src = (ROOT / "src/merakiplus_nfc.c").read_text()
    body = src[src.index("* bus. Register-addressed"):src.index("* exclusivity guard")]     # the reader driver
    hits = re.findall(r"0x(?:A0|A2|C0|C1|C2|B0)\b", body, re.I)
    check("helper source has exactly one write command byte: 0xA0, in blk_write, behind the block table",
          hits == ["0xA0"] and re.search(r"static int blk_write\(int blk,const uint8_t d\[16\]\)\{\n    if\(!wr_allowed\(blk\)\) return PC_ERR;\n    const uint8_t cmd\[2\]=\{0xA0,\(uint8_t\)blk\};", body)
          and len(re.findall(r"#define EXT_BLK +1\n", src)) == 1, str(hits))
    m = re.search(r"static const uint8_t WR_BLOCKS\[WR_N\]=\{([^}]*)\};", body)
    blocks = [1 if x.strip() == "EXT_BLK" else int(x) for x in m.group(1).split(",")] if m else []
    check("the block table: block 1, the 20 window blocks, 30 and 32..34 — no block 0, no trailer",
          blocks == [1] + gf.WINDOW + [30, 32, 33, 34] and "if(blk<=0||blk%4==3) return 0;" in body, str(blocks))
    check("blk_write has two callers: the block 1 record and the recipe writer", len(re.findall(r"\bblk_write\(", body)) == 3)
    check("the block 1 record has two callers: the roast date (UID + payload + blank-or-ours) and a recipe write", len(re.findall(r"\bext_put\(", body)) == 3)
    check("a recipe write happens only for the commanded tag (wq_match) and its shown CRC (expect)",
          "if(wq_match(t)) w_run(t,&r);" in body and "if(t->pid!=WQ.expect){ wq_end(\"changed\"); return; }" in body)
    check("no other write function (PcdWrite/mf_write/ntag_write)", not re.search(r"(?i)pcdwrite|mf_?write|ntag_?write|write_block", body))
    check("gpio is never opened for writing", not re.search(r"gpio[^\n]*O_(?:WR|RDWR)", src) and "GPIO0_VALUE),O_RDONLY" in src.replace(" ", ""))
    knobs = (b"MERAKIPLUS_NFC_ROOT", b"MERAKIPLUS_NFC_TAG", b"MERAKIPLUS_NFC_LOG", b"MERAKIPLUS_NFC_FAKE", b"MERAKIPLUS_NFC_TICK_MS",
             b"MERAKIPLUS_NFC_WQ_MS", b"fake-raw", b"WRITE-CLASS", b"persist=1")
    for b in (HOST, ARM):
        if b.exists():
            data = b.read_bytes()
            found = [k.decode() for k in knobs if k in data]
            check(f"{b.relative_to(ROOT)} carries none of the TEST build's knobs", not found, str(found))
        elif b == ARM:
            print("  [skip] build/merakiplus_nfc not built (./build.sh without 'host')")
    check("the TEST build does carry them (the check above can see them)", b"MERAKIPLUS_NFC_ROOT" in FAKE.read_bytes())


def t_secrecy():
    k = gf.TEST_KEY
    forms = [k, k.hex().encode(), k.hex().upper().encode()]
    for a in (0, 1, 2):                    # Base64 at the three byte alignments: the characters that encode key bytes only
        forms.append(base64.b64encode(b"\0" * a + k)[((a + 2) // 3) * 4:((a + 16) // 3) * 4])
    blob = b"".join(OUTPUTS)
    bad = [f for f in forms if f and f in blob]
    check(f"key secrecy: {len(OUTPUTS)} outputs/logs contain no form of the test key", not bad and len(blob) > 10000,
          f"{len(bad)} forms found")


def main():
    for b in (HOST, FAKE):
        if not b.exists():
            print(f"test_nfc.py: {b.relative_to(ROOT)} missing — run ./build.sh host first")
            return 2
    for t in (t_selftest, t_fixtures, t_keyprovider, t_daemon_basic, t_daemon_first_tap, t_daemon_tags, t_roast, t_write, t_guard, t_lifecycle, t_static, t_secrecy):
        if VERBOSE:
            print(f"== {t.__name__}")
        t()
    print(f"test_nfc: {n_ok}/{n_ok + n_fail} ok")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
