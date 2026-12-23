# Disclaimer — read this before you do anything

**In short: if you install Meraki+, you do so 100 % at your own risk. No warranty, no liability, no
obligation to provide support.** Read all of it. Only continue if you understand and accept it.

1. **Your own risk, no warranty.** The software is provided "AS IS", without warranty of any kind,
   express or implied, including but not limited to warranties of merchantability, fitness for a
   particular purpose, safety or freedom from defects. See [LICENSE](LICENSE).
2. **No liability.** The author(s) and contributors shall **in no event** be liable for any damage —
   direct, indirect, incidental or consequential — to the machine, property, data, persons or
   anything else arising from the use of, or inability to use, this project, whether or not such
   damage was foreseeable. Where the law of your country does not allow such a limitation of
   liability, it applies to the greatest extent permitted.
3. **Warranty and consumer rights.** Modifying the machine's software **may void the
   manufacturer's warranty** and may affect your statutory consumer rights. Consider waiting until
   the warranty has expired. Before service or a return, restore the original software
   (`./revert.sh`) so the machine is in its original state, and answer truthfully if you are asked
   whether it has been modified.
4. **Risk of "bricking" and data loss.** Meraki+ is designed to be careful (backup before every
   change, md5 checks, atomic file replacement, no reboots, slot A is never touched) — but software
   has bugs, and hardware variants exist. In the worst case a bug could leave the display without a
   working UI, corrupt settings, or require electronic recovery (UART/flash). There is no guarantee
   that recovery will be possible.
5. **Electrical safety — danger to life.** The espresso machine runs on **mains voltage**
   (100–120 V or 220–240 V, depending on the model) and has pressurized boilers with boiling water
   and steam. **You do not need to open the machine** to use
   Meraki+ (installation happens over the network). If you open it anyway (e.g. for UART
   troubleshooting): **unplug it and wait until it has cooled down and discharged**, and only do so
   if you are qualified. Working on mains-powered equipment may be illegal for unlicensed persons in
   your country.
6. **No affiliation.** This project is **not** affiliated with, endorsed, sponsored or supported by
   **MerakiTech**, by the manufacturer of the display module (Sanbon) or by **Cisco Meraki** (a
   completely different company — the name "Meraki+" refers only to the coffee machine). All
   trademarks and product names belong to their respective owners and are used only to describe
   which product the software is made for.
7. **No manufacturer software in this repository.** The repository contains **only** original work
   (source code, our own builds, simulator, documentation). The manufacturer's firmware, binaries,
   libraries and scripts are **not** included, are not distributed and are **not** covered by this
   project's license.
8. **The manufacturer's updates (OTA) are unsigned and can overwrite Meraki+.** The machine's vendor
   OTA can install new firmware into slot B and/or change the boot flag — i.e. replace Meraki+ or
   switch to/from the stock UI without asking. If you want to keep Meraki+ permanently
   (`--persist`), it is recommended to **block the vendor's OTA domain** (`oss.sanbontft.com`) in
   your router/DNS. That also means you will not receive the manufacturer's fixes — your choice,
   your risk. See [Security and OTA](README.md#security-and-ota).
9. **The machine's network security is poor out of the box.** The display runs an **open root
   telnet server without a password** on port 23 (that is how Meraki+ is installed — Meraki+ does not
   open it, it is already there). Anyone on your network can therefore take full control of the
   display. **While Meraki+ runs, it keeps this server closed** and opens it only for 15 minutes when
   you tap *SYSTEM → REMOTE ACCESS → OPEN* (not yet verified on a machine). Whenever the **stock UI**
   runs, telnet is open as before: every boot without `--persist`, after a revert, after the
   automatic fallback to the stock UI. The firmware cannot be changed to close it for good. **Put the
   machine on a separate IoT network/VLAN and block access from outside** either way. See
   [docs/remote-access.md](docs/remote-access.md).
10. **Reverse engineering and legality.** The protocol documentation was produced by reverse
    engineering a machine owned by the author, for the purpose of interoperability. Whether — and to
    what extent — this is legal depends on the law of your country (e.g. Article 6 of the EU
    Software Directive vs. other jurisdictions). **It is your responsibility to comply with the law
    where you live** and with any license terms you have accepted.
11. **Readings are not measurements you can rely on for safety.** Meraki+ shows no pressure; the
    weight, flow and power figures come from the controller's own sensors and are not calibrated
    instruments. Do not use them for safety assessments. Meraki+ does not change the firmware of the machine's controller (MCU), which keeps
    its own fault handling. The controller does not check the range of the settings a display sends
    it, however, so Meraki+ enforces the stock UI's limits itself, and a bug in Meraki+ could send a
    value outside them. See [docs/safety.md](docs/safety.md).

By downloading, installing or using Meraki+ you confirm that you have read and accepted the above.
