# Compatibility

Three things decide whether Meraki+ works on your machine: the **machine generation**, the **stock display build**
(the manufacturer's display software, e.g. `1.1.1-69`) and the **controller (MCU) firmware** (e.g. `V5.1.4`).
Meraki+ replaces neither of the last two: it runs next to the stock display software and talks to the controller.

## Confirmed working

| Machine | Stock display build | Controller firmware | Confirmed by | What was checked |
|---|---|---|---|---|
| **Gen 1**, 230 V (display module Sanbon SAT62091M, Linux 4.9) | `1.1.1-69` | `V5.1.4` (`MEM03_V514_260923`) | Maintainer — the reference machine | Everything. Meraki+ is developed and hardware-verified on this machine; every frame it sends was reverse-engineered from and verified against these two versions. |
| **Gen 1** | `1.1.1-69` | `V4.0.6` | Community report ([PR #27](https://github.com/thomasgrastein/merakitech-plus/pull/27)) | Installs and runs (a v6.26 development build); manual hot water with the weight display. Hot water by weight is not available on this controller (see below). V4.0.6 never reports the end of pre-infusion (WORK_STA bit 9), so up to v6.28 a brew showed PRE-INFUSION throughout ([issue #36](https://github.com/thomasgrastein/merakitech-plus/issues/36)); since then Meraki+ switches to EXTRACTION once the pre-infusion time has passed (not yet confirmed on a V4.0.6 machine). |
| **Gen 2** | not reported | not reported | Community report ([issue #1](https://github.com/thomasgrastein/merakitech-plus/issues/1)) | v6.23 installs and runs healthy. The register map, controller firmware and error bits have not been verified on Gen 2, so some messages may differ. |
| **120 V** US machine (generation not reported) | **`1.1.1-70`** | `V5.1.4` | Community report (an owner on Reddit, December 2026; full results to follow) | v6.26: install, grind, brew, steam and revert all work. One problem: a brew temperature that the stock UI shows as 88 °C was reported as *CONFIG OUT OF SPEC* and blocked every start until it was raised to 85.0 in Meraki+ (see the note below). |

Only the first row is a full hardware verification. A community report means that one owner installed Meraki+ and it
runs; it does not mean that every function was tested.

**Stock display build `1.1.1-70`** (offered by the manufacturer since December 2026): besides the report above, a
file-by-file comparison with `1.1.1-69` (2026-12-10) found no change in anything Meraki+ relies on — see
[issue #26](https://github.com/thomasgrastein/merakitech-plus/issues/26). Before you install it, read *Stock updates*
below.

**Brew temperature note (up to v6.27):** if the brew temperature in the stock UI is set below 90 °C, Meraki+ reports
*CONFIG OUT OF SPEC* and blocks starts until you set *BREW TEMP* to 85.0 or higher in Meraki+. This happens on every
stock display build, not only `1.1.1-70`: these versions show the stored value, where the stock UI shows it 5 °C higher.
Meraki+ v6.28 shows and accepts brew temperatures exactly like the stock UI ([CHANGELOG](../CHANGELOG.md)).

## Stock updates

A stock (manufacturer) update is applied from the stock UI's own software-update page. Where it goes depends on the
**boot flag** (`/customer/new`), not on which slot is running ([boot.md §7](boot.md#7-ota-interaction-important-risk),
[issue #43](https://github.com/thomasgrastein/merakitech-plus/issues/43)):

| Boot flag when you update | Set in Meraki+ as | The update | Afterwards |
|---|---|---|---|
| **set** | *SYSTEM › STOCK UI › BOOT UI* = MERAKI+ (or `--persist`) | goes into slot A (the stock UI's slot) and clears the flag | the machine starts the new stock UI. Meraki+ in slot B is kept. If the gesture no longer works, run `./install.sh` again; set BOOT UI again if you want Meraki+ at start-up |
| **not set** | BOOT UI = ORIGINAL (the default without `--persist`) | goes into slot B and **replaces Meraki+**, then sets the flag | the machine starts the new stock UI from slot B. The gesture does nothing. Meraki+'s files and backups are kept, but it no longer starts |

**Before a stock update, set BOOT UI to MERAKI+.** Meraki+ warns about this on *SWITCH TO ORIGINAL NOW* and in BOOT UI,
and `./install.sh` and `status` say where an update would go.

**If an update already went into slot B**, slot A still holds the older stock UI. You can stay on the new stock UI
without Meraki+, or:

1. Run `./install.sh` again. It puts Meraki+ back in slot B and keeps a backup of the new stock UI. Because the update set
   the flag, the machine now starts Meraki+.
2. Use *SWITCH TO ORIGINAL NOW*. It starts the older stock UI from slot A.
3. Apply the stock update again from there. With the flag set, it goes into slot A this time.

Not yet confirmed on a machine: whether the older stock UI offers the same update again.

## Not confirmed yet

| | Status |
|---|---|
| Other stock display builds (older than `1.1.1-69`) | Not tested. |
| Controller firmware other than `V5.1.4` and `V4.0.6` | Not tested. Hot water by weight is used only when the controller reports a version **> 5.1.2** (the stock UI's own rule); older or unreadable versions get manual hot water. On a controller that reports a version **below 5.0**, a brew switches from PRE-INFUSION to EXTRACTION after the pre-infusion time (words 112/113, else the config) instead of on WORK_STA bit 9 ([issue #36](https://github.com/thomasgrastein/merakitech-plus/issues/36)). |
| 100–120 V machines beyond the one report above | Nothing on the brew screen depends on the mains voltage (no pressure figure since issue #22, [docs/mains-voltage.md](mains-voltage.md)); only one 120 V machine has been reported so far. |

## Tell us what you run

If Meraki+ runs on a combination that is not in the table — or does not — please open an issue with:

- the machine (Gen 1 or Gen 2, and its mains voltage),
- the Meraki+ version (*DIAGNOSTICS → VERSION*),
- the controller firmware (*DIAGNOSTICS → CONTROLLER → FIRMWARE*),
- the stock display build (the stock UI shows it in its settings, for example `1.1.1-70`).

