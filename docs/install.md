# Installing, updating and removing Meraki+

The short version is in the [README](../README.md#quick-install). This page has the details: what the installer
does, its options, updating, removing Meraki+ again, and troubleshooting.

## Install from a release tag

The installer is **signed by default**: it installs only files that match the maintainer's signed
release manifest, so install from a release tag as the README shows. A checkout of `main` between
releases is a development build and is refused unless you pass `--allow-unsigned`
([Security and OTA](../README.md#security-and-ota)); its `bin/` still holds the last release's
binaries, so build and pin it yourself first ([CONTRIBUTING.md](../CONTRIBUTING.md), item 4).

Run `./install.sh` without options for the **guided mode**: it asks for the display's address (or searches your
network for it), shows what is installed, and offers install / update, check and remove in a menu, with the options as
plain questions and the command it runs shown. It returns to the menu after each action.

## Windows

**The easy way:** install [Python](https://www.python.org/downloads/windows/) (3.8 or newer), download
**`merakiplus-installer.pyz`** from the [latest release](https://github.com/thomasgrastein/merakitech-plus/releases/latest)
(releases after v6.27) and **double-click it**. It runs the guided mode in a window that stays open until you press
Enter. It is the same installer as `install.sh`, in one file: it installs the release it came with, and checks every
file against the pinned hashes and the release's signed manifest. (The same file works on macOS and Linux:
`python3 merakiplus-installer.pyz`, with or without options — `python3 merakiplus-installer.pyz install --ip 192.168.1.50`.)

**With git:** run the README's steps in **PowerShell**, with `.\install.cmd` instead of `./install.sh` (and
`.\revert.cmd` instead of `./revert.sh`) — same options, same installer; without options it is the guided mode:

```powershell
git clone https://github.com/thomasgrastein/merakitech-plus.git
cd merakitech-plus
git checkout (git describe --tags --abbrev=0 origin/main)   # the latest release tag (a signed release)

.\install.cmd --scan
.\install.cmd --ip 192.168.1.50 --dry-run
.\install.cmd --ip 192.168.1.50
```

Typing `./install.sh` in PowerShell or the Command Prompt does **not** work: Windows hands the file to another program
in a new window, which closes again at once — so you see a window flash and no output. (Inside WSL, `./install.sh`
works as on Linux.)

## What the installer does

1. **Checks the display (read-only)** — fingerprint (A/B layout, ARMv7, slot B mounted), what is
   running, which slot starts at boot, free space, and traces of a manufacturer update.
2. **Fetches and verifies the binary** — from your local `bin/` (git clone) or GitHub, always
   checked against the expected SHA-256 and md5. Anything else is rejected.
3. **Takes a backup once** — slot B's existing program and `/customer/demo.sh` are copied and
   md5-verified. Later runs never overwrite the backup.
4. **Installs into slot B** — the new version goes complete into its own release directory
   (`/new_customer/merakiplus/rel/<version>-<sha>/`). Every file is uploaded to a temp file,
   checksummed and synced to flash, and only then is the directory renamed into place in one step:
   a power cut leaves the complete old or the complete new version, never a mix. A small
   **launcher** becomes `/new_customer/demo_v9` and starts the version named by a state file.
5. **Optional** — `--gesture` adds **one** line to `demo.sh` and `--persist` sets the boot flag.
   Without these, neither `demo.sh` nor the flag is touched.
6. **Activates without a reboot** — never during a brew, steam, grind or hot water. If anything
   goes wrong, the original UI is resumed automatically.
7. **Verifies and health-checks** — the right version runs with the correct md5 and slot A is
   unchanged; then Meraki+ must report **healthy** (running 60 s, the controller answering) before
   the new version is committed. Until then it is a **trial**: if it does not become healthy within
   3 starts, the launcher goes back by itself to the previous Meraki+ version, and if that fails
   too, to the original UI (which brings Wi-Fi back, so you can always reach the display).

The mechanism in full: [boot.md](boot.md) and [ota-plan.md](ota-plan.md).

## Options

| | |
|---|---|
| `--ip ADDR` / `--scan` | the display's address / find it automatically (`--subnet 10.0.0.0/24` for another network). Only scan a network you own or administer. |
| `--dry-run` | show every step, change nothing |
| `--persist` | start Meraki+ at **every** boot (sets the boot flag `/customer/new`) |
| `--gesture` | install the center-hold gesture (stock → Meraki+ without a reboot) |
| `--no-activate` | install, but do not start Meraki+ now |
| `--yes` | do not ask (for scripts) |
| `--verbose` | show every command sent to the display |
| `--allow-unsigned` | developers: install files that are not a signed release (refused on a display that already has a signed release unless `--allow-downgrade` is added) |

The installer is **idempotent**: run it again to update to a new version, or to start Meraki+ again
after a reboot (without `--persist` the machine starts the original UI at boot). A log is saved in
`logs/`. Status without changing anything: `python3 tools/merakiplus.py status --ip ADDR`.

**Meraki+ keeps telnet closed while it runs.** To update, revert or check status while it is on the screen, first
open *SYSTEM › REMOTE ACCESS* and tap OPEN (15 minutes); the installer closes it again when it is done
([remote-access.md](remote-access.md)).

**Updating from an old release?** Running `./install.sh` (or `./revert.sh`) again migrates an install
from v6.16 or earlier to the current directory layout automatically, and an update from v6.20 or
older keeps the running version as the rollback target. Nothing is lost; `--dry-run` shows the steps.

<details>
<summary><b>Installing without git</b></summary>

**The one-file installer** (releases after v6.27): download `merakiplus-installer.pyz` from the
[latest release](https://github.com/thomasgrastein/merakitech-plus/releases/latest) and run it with Python 3.8+ —
double-click on Windows, `python3 merakiplus-installer.pyz` elsewhere (without options: the guided mode; `install`,
`revert`, `status` with the same options as above). It is a zip of `tools/merakiplus.py` at the release, listed in the
release's **signed manifest**: to check the file itself before you run it, download `manifest.json` and `manifest.sig`
next to it and run `python3 tools/merakiplus.py verify-release --partial DIR` from a clone (or compare its SHA-256 with
`SHA256SUMS`). Logs go to `merakiplus-logs/` next to it.

**curl — not recommended:**

```sh
curl -fsSL https://raw.githubusercontent.com/thomasgrastein/merakitech-plus/main/install.sh | bash -s -- --ip 192.168.1.50
```

The script installs the **latest published release**: it looks up that release tag on GitHub and fetches the
installer and the binaries from the tag, never from a branch; the binaries are then checked against the pinned
hashes and the release's signed manifest. The installer itself is not verified by anything but GitHub's TLS, and you
cannot read it before it runs. **Prefer `git clone`** of a release tag (or the one-file installer above), read the
script, and run `--dry-run` first. `MERAKIPLUS_REF` may name another release tag (`v6.23`) or a full commit SHA, nothing
else. `revert.sh` requires a clone of the repository; the one-file installer can revert too.
</details>

## Remove Meraki+ (revert)

```sh
./revert.sh --ip 192.168.1.50 --dry-run   # see what will happen
./revert.sh --ip 192.168.1.50             # remove Meraki+ and start the original UI (no reboot)
./revert.sh --ip 192.168.1.50 --purge     # ... and also delete backups, language file and settings backups
```

Revert immediately switches back to the original UI (stop-first), restores `demo.sh` (byte-identical
to the backup), removes the gesture switcher, restores slot B's original program (or leaves slot B
empty if it was empty), and resets the boot flag to what it was before Meraki+. It can be run as many
times as you like.

**Without a computer:** *SYSTEM › STOCK UI › REMOVE MERAKI+* on the display does the same as `--purge`, after asking twice
([ui-guide.md §34](ui-guide.md)). Installing Meraki+ again needs a computer.

**Settings:** changes you saved in Meraki+ are stored in `config.json` in the stock format and remain
in effect in the original UI — that is intended. Meraki+ takes a backup before every change in
`/new_customer/merakiplus/cfgbak/` (only deleted with `--purge`). `config.json.orig` is the file as it was before
Meraki+'s first save, `config.json.bak` the file before the latest save. To undo saved settings, copy one of them back over
`/customer/config.json` and restart the machine (the original UI reads the file only when it starts).

**Cannot reach the display over the network?** If Meraki+ is on the screen, open *SYSTEM › REMOTE
ACCESS* and tap OPEN: Meraki+ keeps telnet closed while it runs. Otherwise unplug the machine for 10 s
and plug it back in. Without `--persist` the machine starts the original UI. With `--persist`: see the manual procedure in
[boot.md §5.2](boot.md).

## Troubleshooting

<details><summary><b>"Cannot reach …:23"</b></summary>

The machine must be switched on and on the same network. If Meraki+ is running, telnet is closed: open
*SYSTEM › REMOTE ACCESS* and tap OPEN ([remote-access.md](remote-access.md)). Check the IP address in your
router, try `./install.sh --scan`, and check that your computer is not on a guest network that isolates devices.
</details>

<details><summary><b>Windows: <code>./install.sh</code> just flashes a window that closes again</b></summary>

Windows cannot run `.sh` files itself, so it opens them in a separate window that closes as soon as the script ends —
taking any output or error with it. Double-click **`merakiplus-installer.pyz`** from the latest release instead, or
use `.\install.cmd` (and `.\revert.cmd`) in PowerShell with the same options: see [Windows](#windows). Both need
Python 3.8 or newer from python.org; if Windows asks which app should open the `.pyz`, or `install.cmd` says Python is missing,
install Python and try again (for `install.cmd`: in a new PowerShell window).
</details>

<details><summary><b>"This does not look like a MerakiTech/Sanbon display"</b></summary>

The fingerprint does not match (different hardware/firmware). The installer has not changed
anything. Open an issue with the output of `python3 tools/merakiplus.py status --ip ADDR` (remove the
IP address yourself).
</details>

<details><summary><b>The display showed the original UI again after a power cut</b></summary>

Expected without `--persist`. Run `./install.sh --ip ADDR` again, use the gesture (`--gesture`), or
select *BOOT UI = Meraki+* on Meraki+'s SYSTEM page.
</details>

<details><summary><b>Meraki+ shows "OFFLINE" / no connection to the controller</b></summary>

The controller may be asleep. Briefly press the power button. If it stays offline, switch to the
original UI (*SWITCH TO ORIGINAL NOW*) and see whether it works there; otherwise open an issue with a
photo of the DIAGNOSTICS page.
</details>

<details><summary><b>An activity will not start</b></summary>

Hold the icon for ~0.7 s (a short tap opens the function's page instead). The line under the page's
title says why a start is blocked. If it says *OUT OF SPEC*, a setting is outside the stock UI's
allowed range — the row is marked red on that page; open it and pick a value.
</details>

<details><summary><b>Can I break the coffee machine?</b></summary>

Meraki+ does not change the controller's firmware and only sends the commands the original UI also
sends (with the same limits, CRC and acknowledgement). The risk lies mainly in the display module's
software — see the disclaimer. No guarantees are given.
</details>

<details><summary><b>Does it work on 120 V / 60 Hz (US/Canada)?</b></summary>

Meraki+ does not depend on the mains voltage; that is decided by the machine. A 100–120 V machine
(sold by the US/CA store) runs normally on 120 V / 60 Hz. A 220–240 V machine stops at power-on with
an E1 mains-voltage error. The machine is not dual-voltage. Details, firmware evidence and what to
check: [mains-voltage.md](mains-voltage.md).
</details>

<details><summary><b>Does it work on Gen 2?</b></summary>

Yes, according to a community report (v6.23, [issue #1](https://github.com/thomasgrastein/merakitech-plus/issues/1)).
Hardware verification is still Gen 1 only, so some messages may differ (for example the water-tank error bits,
awaiting Gen 2 values in issue #1). Run `--dry-run` first; the installer stops without changes if the display is not
recognized. Please share your result in an issue — what to include: [compatibility.md](compatibility.md).
</details>

## What goes where on the display

```
 /customer/          slot A — original UI (demo_v9), NEVER touched by Meraki+
 /new_customer/      slot B — Meraki+'s launcher is installed here as demo_v9
   merakiplus/rel/   one directory per version (UI, sound player, sounds, MANIFEST): current + previous
   merakiplus/ota/   the launcher's state (current / previous / trial) and its log
   merakiplus/boot/  backups (demo_v9.vendor, demo.sh.bak), install state, gesture switcher
   merakiplus/       own settings (lang, schedule, sound)
 /customer/new       boot flag: if present, slot B starts at boot (only with --persist)
 /customer/test.sh   the manufacturer's watchdog: restarts "demo_v9" if it disappears
```

The manufacturer's watchdog only checks that a process named `demo_v9` is running. Meraki+'s launcher
is therefore called `demo_v9` in slot B; it starts (exec, same process) the chosen version, which is
also called `demo_v9`, so a new version can be activated without a reboot and a failing one is rolled
back at the next start. The full description (including the gesture, the watchdog race and the OTA
table) is in [boot.md](boot.md).
