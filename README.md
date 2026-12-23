# Meraki+

**A community UI for the round touch display of MerakiTech espresso machines.**

[![CI](https://github.com/thomasgrastein/merakitech-plus/actions/workflows/ci.yml/badge.svg)](https://github.com/thomasgrastein/merakitech-plus/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/thomasgrastein/merakitech-plus?label=Meraki%2B&color=c9955c)](https://github.com/thomasgrastein/merakitech-plus/releases/latest)
[![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![status](https://img.shields.io/badge/status-unofficial%20%C2%B7%20experimental-red)

<p align="center">
  <img src="screenshots/brew-demo.gif" width="360" alt="Meraki+ in the simulator: the start-up splash, the boilers heat up, the BREW page, tap START, pre-infusion, extraction with shot time, weight, pressure and flow, the shot result, then the illustrated back-flush cleaning cycle">
</p>
<p align="center"><sub>From the simulator (the same code as on the machine), sped up. Every page and setting: <a href="docs/ui-guide.md">docs/ui-guide.md</a></sub></p>

<details>
<summary>Screenshots</summary>

| | | |
|---|---|---|
| ![](screenshots/home-ready-en.png) | ![](screenshots/brew-extraction.png) | ![](screenshots/page-brew.png) |
| HOME, ready | Brewing | The BREW page |
| ![](screenshots/steam.png) | ![](screenshots/settings-system.png) | ![](screenshots/system-schedule.png) |
| Steam | SYSTEM | SYSTEM › SCHEDULE |
| ![](screenshots/setting-brew-temp.png) | ![](screenshots/diagnostics.png) | ![](screenshots/home-ready-da.png) |
| Brew temperature | DIAGNOSTICS | HOME in Danish |
| ![](screenshots/hotwater-stopped.png) | ![](screenshots/system-sound.png) | |
| Hot water stopped | SYSTEM › DISPLAY · SOUND | |
</details>

Meraki+ replaces the UI program on the display of the **MerakiTech Gen 1** and **Gen 2**. It speaks the same protocol as the stock UI and leaves the controller's firmware
alone. It installs into the display's spare slot B over your network, so the original UI in slot A
is never touched and `./revert.sh` brings it back.

## ⚠️ Disclaimer — read this before you do anything

**Unofficial and experimental. You install Meraki+ entirely at your own risk: no warranty, no
liability, no support obligation.** It may void your warranty, a bug could leave the display without
a working UI, and the machine runs on mains voltage. Not affiliated with MerakiTech, Sanbon or Cisco
Meraki. Read the [full disclaimer](DISCLAIMER.md) before you install.

## Meraki+ compared with the stock UI

**Better than stock:**

- **Presets and tags are the same thing.** Every CoffeeSense tag you tap is kept as a preset, and a preset works with or
  without its tag: APPLY it from the list, no tag needed. Make your own on the screen (name, roaster, origin, flavours,
  recipe; on-screen keyboard), write a preset to a tag in the stock format, update a tag's recipe or roast date — never
  over another recipe by accident (hold REPLACE, then UNDO if you change your mind). Stock only reads tags.
- **Brew by time:** the shot stops at a set time instead of a weight. Stock has no brew by time.
- **Dial-in** *(unreleased; checked on one Gen 2)*: every shot is judged against a target time. The result says
  what to change — *2 FINER* on the grinder, or a dose trim it makes itself — and asks SOUR · GOOD · BITTER; GOOD keeps
  that shot as the bean's target. Kept per preset ([how it decides](docs/dial-in.md)). Stock has nothing like it.
- Starts wait for a cold boiler; stock starts anyway.
- One ready tone per boiler; stock plays one sound once both are hot.
- A low or missing water tank is spelled out and blocks starts; stock shows an icon.
- Every command is range-checked before it is sent; stock's pickers are the only guard, and the
  controller checks nothing.
- Cleaning has a STOP button and a reminder; auto off is adjustable (stock: fixed 30 min).
- A CoffeeSense tag is applied once per tap; stock re-applies a tag left on the reader every 200 ms,
  overwriting your edits.
- Updates are signed and roll back by themselves; vendor updates are unsigned.
- The display's passwordless root telnet is closed while Meraki+ runs, and opened from the screen
  for 15 min when you need it; stock leaves it open.

**Still needs the stock UI:** more than one pre-heat time, Wi-Fi and time zone setup, languages other than English,
Danish and German, and service functions (calibration, draining, firmware updates — left out on purpose).

**Coming soon:** shot history and MQTT / Home Assistant ([design](docs/integrations.md)).

## Requirements

- A MerakiTech Gen 1 or Gen 2 with the round touch display, on your Wi-Fi. Confirmed on 230 V and
  120 V machines, stock display builds `1.1.1-69` and `1.1.1-70`, controller firmware `V5.1.4` and
  `V4.0.6`; who checked what, and what to report: [docs/compatibility.md](docs/compatibility.md). The
  installer checks the display and stops without changes if it does not match.
- A computer on the same network: macOS or Linux with `bash`, `python3` ≥ 3.8 and `git`; Windows needs
  only [Python](https://www.python.org/downloads/windows/) ≥ 3.8 ([below](#windows)).

## Quick install

```sh
git clone https://github.com/thomasgrastein/merakitech-plus.git
cd merakitech-plus
git checkout "$(git describe --tags --abbrev=0 origin/main)"   # the latest signed release

./install.sh --scan                      # find the display (or look in your router)
./install.sh --ip 192.168.1.50 --dry-run # see what will happen; changes nothing
./install.sh --ip 192.168.1.50           # install and start Meraki+ (no reboot)
```

Not sure about the options? `./install.sh` without any starts a guided mode with a menu. Keep the
machine idle while you install. Add `--persist` to start Meraki+ at every boot, and
`--gesture` to switch from the stock UI by holding a finger in the middle of the screen for 5 s.
Run the installer again to update; while Meraki+ runs, first open *SYSTEM › REMOTE ACCESS* (it
keeps telnet closed). Options, what each step does and troubleshooting:
[docs/install.md](docs/install.md).

<a id="windows"></a>**On Windows:** double-click `merakiplus-installer.pyz` from the
[latest release](https://github.com/thomasgrastein/merakitech-plus/releases/latest) (releases after
v6.27), or run the steps above in PowerShell with `.\install.cmd` and `.\revert.cmd`. Typing
`./install.sh` there only flashes a window ([details](docs/install.md#windows)).

## Usage

- **Start:** hold an icon for ~0.7 s, or tap it to open its page and tap START.
- **Stop:** tap the red STOP button.
- **Settings:** tap a row, `−` / `+`, SAVE. Pull down on HOME for SYSTEM.
- **Language:** *SYSTEM → DISPLAY · SOUND → UI LANGUAGE* offers English, Dansk and Deutsch.
- **Back to the stock UI:** *SYSTEM → STOCK UI → SWITCH TO ORIGINAL NOW*.
- **Something wrong:** tap the line under the error on HOME for DIAGNOSTICS.

The power button cuts the display's power after ~0.8 s, as with the stock UI, so switching on is a
cold boot ([why](docs/power.md)).

## Remove Meraki+ (revert)

```sh
./revert.sh --ip 192.168.1.50            # add --dry-run to preview, --purge to delete backups too
```

Or on the display, without a computer: *SYSTEM → STOCK UI → REMOVE MERAKI+*. It deletes its backups and presets too.

Settings you saved stay in effect in the stock UI; how to undo them: [docs/install.md](docs/install.md#remove-meraki-revert).

## Security and OTA

- **Isolate the machine.** The display ships with an open, passwordless root telnet on port 23.
  Meraki+ closes it while it runs (*SYSTEM › REMOTE ACCESS* opens it for 15 min), but the stock UI
  opens it again ([docs/remote-access.md](docs/remote-access.md)). Put the machine on a separate IoT
  network and block access from outside.
- **Stock updates can replace Meraki+.** Before you update the stock UI, set *SYSTEM › STOCK UI ›
  BOOT UI* to MERAKI+: the update then goes into the stock UI's own slot and leaves Meraki+ alone
  ([what happens otherwise](docs/compatibility.md#stock-updates)). To avoid updates altogether, block
  `oss.sanbontft.com` in your router or DNS. The installer and Meraki+ detect a vendor update and tell you.
- **Releases are signed** offline by the maintainer (Ed25519, key `26f673cde8584ba0`), and the
  installer and the on-display updater refuse anything unsigned, modified or older
  ([docs/signing.md](docs/signing.md)).
- **Meraki+ opens no new ports** (REMOTE ACCESS starts the display's own telnet) and contacts no servers except GitHub when you tap CHECK NOW
  (if the display's DNS servers do not answer, it asks your router for GitHub's address, and
  1.1.1.1 or 8.8.8.8 if the router has no DNS service).
- **The CoffeeSense key is not in this repository.** The NFC helper finds it in the stock program on
  your machine at run time and keeps it in memory only ([why](docs/nfc-plan.md#64-why-this-design-legal-and-hygiene-rationale)).
- Security bugs in Meraki+: [SECURITY.md](SECURITY.md), not a public issue.

## How it works

The machine has a controller (boilers, pump, grinder, scale) and a Linux display module that talks
to it over a serial link. Meraki+ replaces only the display's UI program. It sends only commands
the stock UI also sends ([docs/protocol.md](docs/protocol.md)), and runs from slot B behind a small
launcher that rolls a failing version back ([docs/boot.md](docs/boot.md)).

**Docs:** [UI guide](docs/ui-guide.md) · [Install](docs/install.md) · [Safety](docs/safety.md) ·
[Protocol](docs/protocol.md) · [Register map](docs/registermap.md) · [Boot](docs/boot.md) ·
[Compatibility](docs/compatibility.md) · [Remote access](docs/remote-access.md) ·
[Updates](docs/ota-plan.md) · [Signing](docs/signing.md) · [Releases](docs/release-process.md) ·
[NFC](docs/nfc-plan.md) · [Simulator](sim/README.md) · [all docs](docs/)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): build with `./build.sh`, test in the simulator, open a pull
request against `main`. Changes: [CHANGELOG.md](CHANGELOG.md).
[Code of conduct](CODE_OF_CONDUCT.md).

## License

[MIT](LICENSE) for this project's code and docs. The manufacturer's software is not included and
not covered. "MerakiTech" and other names are trademarks of their owners; this project has nothing
to do with Cisco Meraki. Rights holders: contact the maintainer via [SECURITY.md](SECURITY.md).
