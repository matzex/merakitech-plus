# Presets — the bean library (specification)

Status: **specification, decided 2026-12-13; P1–P3 implemented (library, editor, keyboard, tag writing), not yet checked on hardware (§12).** Implemented before this spec: the *tag recipe*
layer of a tapped CoffeeSense tag (§4.6, the `[tag]` block of the own file, §5) and the roast date record (nfc-plan §14).
This spec replaces the earlier preset design (8 named slots with groups, tweaks, steam and water), which was never
built. The NFC side — reader, helper, key handling — is in [nfc-plan.md](nfc-plan.md); the tag format is in
[stock-coffeesense-nfc.md](stock-coffeesense-nfc.md). Addresses are virtual addresses in `demo_v9` (build 1.1.1-69,
symbols kept).

**A preset is a bean recipe**: exactly what a CoffeeSense tag holds — dose, brew temperature, yield, a grinder
recommendation and the bean card (name, roaster, origin, flavours, process, roast, picture) — plus what Meraki+ knows
about it (roast date, which tags carry it, where it came from). The PRESETS page is the library of these recipes. Every
tag that is scanned lands in it; the owner can make new ones, edit them, apply them without a tag, and **write them to a
tag in the stock format**, so that the tag works on any Meraki — the original UI included.

## 1. Goals and non-goals

| | |
|---|---|
| **Goal** | Every CoffeeSense tag that is read is kept in the library, once per distinct recipe. |
| **Goal** | Make, edit, duplicate and delete recipes on the machine, with an on-screen keyboard for the text. |
| **Goal** | Apply a recipe from the list with one tap: the same thing as tapping its tag (§4.2). |
| **Goal** | Write a recipe to a MIFARE Classic tag **in the stock CoffeeSense format**. It must be impossible to overwrite a different recipe by accident (§6). |
| **Goal** | `config.json` stays stock-owned: applying a recipe never writes it (the tag-layer rule, §4.6). Every controller write goes through `setting_mcu_push`, `word_ok` and `frame_policy`, single-word, with rollback. |
| **Goal** | EN/DA strings in `STR_TABLE`; the selftest and a sim scenario set cover every path. |
| Non-goal | Steam, hot water, grind mode or pre-infusion in a preset. A preset is what a tag can carry. (They can come later as Meraki+-only extras of an entry; nothing in the format blocks that.) |
| Non-goal | Any other tag format (NDEF, NTAG, a Meraki+ plaintext format). Only the stock format is written. |
| Non-goal | Writing stock's `presetStore` in `config.json`. Importing it read-only is a later option (§2). |
| Non-goal | A network editor. The machine never listens ([integrations.md](integrations.md) §1); all editing is on the screen. |

## 2. Stock already has presets (reversed)

The stock UI in this build has its own small preset system. On the reference machine `config.json` has
`"presetStore": {}`, so the feature exists but nobody has saved a preset yet.

| Item | Stock behaviour | Address |
|---|---|---|
| Storage | Inside `/customer/config.json`: `"presetStore": {"currentIndex": n, "items": [ … ]}` plus a top-level `"presetAppliedIndex"` (255 = none) | `getPresetStore` 0xD131C, `setPresetStore` 0xD16D8, `setPresetAppliedIndex` 0xD1A10 |
| Count | At most 8, clamped on load, on save and when the state is checked | 0xD146C, 0xD1708, `presetStoreValidateState` 0xD1244 |
| Item | `name` (20 UTF-8 characters, 81-byte buffer), `iconId` (0..7), `grind`, `dose`, `brewTemp`, `yield`, `steamLevel`, `milkTemp` | `pagePresetNameLimit` 0x127238, item stride 0x5E |
| Defaults for missing fields | grind 12, dose 180, brewTemp 920, yield 360, steamLevel 4, milkTemp 550 | 0xD1528–0xD15FC |
| Capture | dose = word 4, brewTemp = **word 11 + 50**, yield = word 23, steamLevel = word 14, milkTemp = word 25, grind = grind-dial value (0..40), advisory only | `pagePresetStoreCaptureCurrent` 0x127748 |
| Apply | Writes the 5 values into the register mirror and the config setters (brewTemp − 50), sends **one block frame, cmd6 sub 4 len 22 (words 4..25)**, sets the applied index, `data_save`. Toast: "Preset applied. Adjust grind dial to %s." | `pagePresetStoreApply` 0x127C84, frame at 0x127E0C |
| Clear | Changing dose, brew temp, yield, steam level or milk temp clears the applied index, toast "Coffee settings changed. Preset cleared." A grind change does not | `presetAppliedSettingsChanged` 0x11119C, `presetAppliedClearBySettingsChange` 0x111458 |

Meraki+ does not use stock presets. A later, optional import could turn each stock item into a library entry
(dose, brewTemp − 50, yield, grind; name folded to the font) without a bean card; stock's `presetStore` would never be
written.

> **Brew temperature (Q-P1, answered 2026-12-11).** Stock stores and shows brew temperatures as **word 11 + 5.0 °C**
> everywhere, and so does Meraki+ from v6.28 ([dev/PARITY.md](dev/PARITY.md), setting 4). A tag's `bt` is therefore the
> number BREW TEMP shows: tag `bt` 93 = config 880 = word 11 880.

## 3. Data model

### 3.1 A library entry

An entry holds the 17 CoffeeSense fields as the tag gave them (or as the owner set them), plus Meraki+'s own fields.

| Key | Meaning | Rule |
|---|---|---|
| `id` | stable id | 8 hex digits, random at creation, unique in the file |
| `src` | where it came from | `scan` (read from a tag, unchanged), `edit` (read from a tag, then changed here), `own` (made here) |
| `keep` | never dropped automatically | `1` for every `edit`/`own` entry, and for a `scan` entry that was saved because a write replaced it (§6.3) |
| `k` | content key | CRC-32 of the canonical form (§3.3); recomputed on every change; used to find duplicates |
| `ko` | content key of the tag it was edited from | only on `edit` entries; lets a re-scan of the original tag find this entry (§4.1) |
| `used` | last applied or scanned | unix time; the list is sorted by it, newest first |
| `rd` | roast date | unix day, 0 = none ([nfc-plan.md §14](nfc-plan.md#14-the-bean-on-the-machine-background-grind-range-roast-date-v626)) |
| `tag` | a tag known to carry a version of it | `tag=<UID> <pid> <w|r|p> [<k>]`, at most 4 per entry (§3.4) |
| `c.gs`, `c.pw`, `c.bt`, `c.bw` | the recipe numbers | as on the tag: grinder (integer), dose (one decimal), brew temperature (°C as BREW TEMP shows it), yield (g) |
| `c.n1` … `c.bgn` | the 13 text fields | the tag's strings after `card_text` (single line, ≤ 64 bytes). Text the owner types is upper case from the font's glyphs |

The names of the 17 fields and their codes (`pr`, `ct`, `rl`, `bgn`) are those of the
[stock format](stock-coffeesense-nfc.md#json-fields-and-encoding). A tag's own text is kept byte for byte (not folded),
so a scanned recipe that is written back to a tag unchanged keeps the roaster's spelling; the screen folds it for
display only (`tag_fold`).

### 3.2 Effective settings

Applying a recipe uses the existing **tag recipe layer** (§4.6). There is no second layer:

```
effective(f) = tag[f]     if a recipe is active and f ∈ {d, bt, bw} and its value is inside the editor range
             = base[f]    otherwise (config.json)
```

Whether the recipe came from a tap or from the list makes no difference; the `[tag]` block names the library entry it
came from (`lib=`, §5). A SAVE of DOSE, BREW TEMP or YIELD while a recipe is active writes `config.json` as before and
takes that field out of the layer (today's rule, nfc-plan §13.2). The entry itself is not changed by that; the card
offers **UPDATE FROM MACHINE** (§4.3).

### 3.3 Canonical form and duplicates

Different writers encode the same recipe differently (field order, `""` versus `"00"`, `18` versus `18.0`), so the raw
payload CRC (`pid`) cannot find duplicates, and a UID cannot either (a roaster ships one recipe on many tags). The
content key is the CRC-32 of the 17 values in the fixed order `gs pw bt bw n1 n2 el pr ct rl bgn o1 o2 o3 f1 f2 f3`,
separated by `0x1F`, with: numbers as integers (`pw` in tenths, `bw` in tenths); text trimmed, `"00"` read as empty,
case kept. Two entries with the same `k` are the same recipe.

### 3.4 Tags of an entry

`tag=<UID> <pid> <flag> [<k>]` records what Meraki+ last saw on, or wrote to, a physical tag. `pid` is the helper's
CRC-32 of the tag's 320 payload bytes; `k` is the content key of the recipe the tag carries (absent while a write is
pending). Comparing it with the entry's own `k` is what the card's tag line says: *IN SYNC* or *DIFFERS* (§7.3).

| Flag | Meaning |
|---|---|
| `r` | read: the tag carried this recipe when it was scanned |
| `w` | written by this machine: the tag carries exactly this payload because Meraki+ wrote it and read it back |
| `p` | pending: a write of this entry to this tag was started and not yet verified (§6.4); `pid` is the payload the tag held when the write was sent (the `expect` of the command) |

A UID appears in at most one entry. When a tag is seen with a different recipe, its line moves to that recipe's entry.
These lines are a convenience and a safety input (§6.2). **A UID is not identity** — it can be cloned — and nothing
here is an authorization.

## 4. Behaviour

### 4.1 Collecting scanned tags

On every decoded CoffeeSense tag (`{"ev":"tag","kind":"cs",…}`) — applied, asked-first, busy-dropped or resting — the UI
updates the library before anything else:

1. Compute `k`. If an entry has this `k`: set `used`, record the tag (`r`, or keep `w` when the `pid` is the one this
   machine wrote).
2. Else, if an `edit` entry has `ko == k`: record the tag on it as `r` (the tag carries the original, the entry is the
   owner's version).
3. Else add an entry with `src=scan`.
4. When the library is full (32 entries), the least recently used entry without `keep` is dropped first. If every entry
   has `keep`, the scan is not added and the toast reads `PRESETS FULL`; the tag is still applied as usual.

The library write is a separate atomic file write from the presets file (§5): a failure to store the scan never blocks
applying the tag. Collecting is skipped while `NFC TAGS` is `OFF` (the helper does not run).

A tag still **applies what is on it** — stock parity (nfc-plan §5.5). The library changes nothing about tapping.

### 4.2 Applying from the list

Tapping a row's APPLY (or the card's APPLY) runs the existing tag-apply path with the entry's values: guard (link up,
idle, write queue idle; otherwise `BUSY — TRY AGAIN AFTER THE SHOT`), push the differing words of 4/11/23 single-word,
roll back on NACK (`PRESET NOT APPLIED`), then one atomic write of the `[tag]` block with `lib=<id>` and the entry's
card. HOME shows the bean pill, the background picture and the grinder ruler exactly as after a tap. `used` is set.
A recipe value outside the editor range is skipped, as for a tag.

### 4.3 Editing

The card is the editor (§7.3): every line and number is tapped to change it, and every change is saved to the library
at once (there is no edit mode and no separate save). An edit of a `scan` entry turns it into `edit` (with `ko` = its
old `k`, `keep=1`). Its tag lines stay and read as *TAG … DIFFERS* on the card. An edit never touches the machine: when
the entry is the active recipe, its APPLY button reads `APPLY EDIT` and pushes the new values like §4.2.

**UPDATE FROM MACHINE** (MORE menu) copies the machine's current dose, brew temperature and yield (and the grinder, when
the dial is read) into the entry — the values the owner dialled in after applying it. The texts are kept.

An edit that makes an entry identical (`k`) to another merges them: the edited entry stays, the other one's tag lines
move over, and it is deleted.

### 4.4 New recipes

**+ NEW** (the last row of the list) makes an `own` entry from the machine's current settings: dose, brew temperature
and yield as they are now, the grinder from the dial, single origin, every other text empty. Its name starts as
`MY BEAN n` (the first number no entry uses) and the keyboard opens on it with the name selected, so the first key
replaces it. **MAKE A COPY** (MORE menu) copies the open entry as `NAME 2` (`3`, …) and opens the keyboard on its name.
A new entry cannot be written until it has a flavour (§6.1); the card says so.

### 4.5 Deleting and limits

DELETE is in the card's MORE menu: the first tap turns the row red (*TAP AGAIN TO DELETE*, lapses after 4 s), the
second deletes and returns to the list. Deleting the active recipe leaves the layer
in place (the machine keeps its values) but drops `lib=`. Deleting never touches a tag. At most 32 entries; the library
file is at most 16 KiB.

### 4.6 Tag recipe layer (implemented)

A CoffeeSense tag carries a dose, a brew temperature and a yield, plus a grind recommendation and a bean description.
Stock writes the three values into `config.json`. Meraki+ keeps them in the **tag recipe** layer `T` instead (§3.2). The
reader, the decode and the bean card are in [nfc-plan.md §5](nfc-plan.md#5-coffeesense-read-path--design).

| Event | Effect |
|---|---|
| Tag tapped (decoded, values in range), or APPLY in the library | Guard. `T` = the valid ones of `d`, `bt`, `bw`. Push the differing words (at most 4, 11, 23), single-word, with rollback. Then one atomic file write (`[tag]` block, §5) |
| A value outside its `SET` range | Left out of `T` (not clamped); the card shows it as not set |
| SAVE of dose, temperature or yield while `T` is active | `config.json` as before; that field leaves `T` |
| CLEAR (bean card, HOME pill ✕) | `T` = none; the `config.json` values are pushed |
| Boot, controller restart, run.sh start | The boot push and re-push read `effective` |
| The same tag still resting on the reader | Nothing. A tag is applied once per arrival (nfc-plan §5.7) |

A tag never writes `config.json`, never sends a start word, and can only set values the editor rows could set.

## 5. File format — `/new_customer/merakiplus/presets`

The presets file holds the `NFC TAGS` mode and the active recipe layer. It is unchanged except for one new `[tag]` key,
`lib=<id>` (the library entry the layer came from, absent for a tag that is not in the library). Text, `key=value`,
unknown lines ignored, a bad value dropped, written atomically (tmp + read-back compare + rename + fsync of the
directory, as `sched_save`).

```
# merakiplus presets
v=1
nfc=tap
[tag]
src=9c1f02ab
lib=7f3a91c2
d=188
bw=360
c.gs=12
c.pw=18.8
c.bt=84
c.bw=36
c.n1=Example Coffee
c.uid=3B9C11F0
c.rd=20420
…
```

`d`, `bt`, `bw` are the layer in config units, validated like the editor values; a missing one means the value was not
usable. `src` is the payload CRC of the tag it came from (or the `pid` the entry was last written as). The `c.` lines are
the bean card; `c.uid` and `c.rd` are Meraki+'s own.

### 5.1 The library — `/new_customer/merakiplus/library`

A separate file, so that collecting a scan never rewrites the active layer and the two cannot corrupt each other. Same
text rules and atomic write; at most 16 KiB and 32 `[bean]` blocks; a block without a valid `id`, or without
any content (no `c.n1` and none of `c.pw` / `c.bt` / `c.bw`), is dropped, and so is a second block with the same `id` or
the same content key; `k` is always recomputed from the fields, never trusted from the file.

```
# merakiplus library
v=1
[bean]
id=7f3a91c2
src=edit
keep=1
k=1c0ffee5
ko=9a8b7c6d
used=1797160000
rd=20420
tag=3B9C11F0 2e4d6a10 w
c.gs=12
c.pw=18.0
c.bt=93
c.bw=36
c.n1=GUJI NATURAL
c.n2=TIM WENDELBOE
c.el=2100
c.pr=1
c.ct=1
c.rl=3
c.bgn=2.1.3
c.o1=ETHIOPIA
c.f1=BLUEBERRY
c.f2=JASMINE
c.f3=CACAO
[bean]
id=0c41d2e9
src=scan
k=77aa1203
used=1797073600
tag=04A1B2C3D4E580 9c1f02ab r
c.gs=15
…
```

Hostile `c.` text from a tag (control characters, `[bean]`, `=`, over-long lines) cannot inject a block or a key:
`card_text` drops control bytes, and a value is everything after the first `=` on its own line. Install creates nothing;
`revert` keeps the file; `--purge` removes it with the rest of `/new_customer/merakiplus/`.

## 6. Writing a tag

### 6.1 What is written

The payload is built exactly as the CoffeeSense writer application builds it, because those are the tags the stock UI
is known to accept (its `QJsonObject` serialises the keys in sorted order):

* compact JSON with the 17 keys **sorted**: `bgn bt bw ct el f1 f2 f3 gs n1 n2 o1 o2 o3 pr pw rl`; `gs`, `bt` and `bw`
  integers, `pw` a number (`18` or `18.5`); the 13 text fields as strings, `"00"` for every empty one; `"` and `\`
  escaped. Example: `{"bgn":"1.1.1","bt":93,"bw":36,"ct":"1","el":"1200","f1":"Cocoa","f2":"00",…,"pw":18.5,"rl":"3"}`.
  The UI builds it (`lib_json`); the helper encrypts it unchanged;
* AES-128-CBC with PKCS#7 under the stock key (looked up at runtime, nfc-plan §6; it never leaves the helper), Base64;
* **at most 239 bytes of JSON** (320 Base64 bytes, the stock read window). The editor's tag-space meter (§7.3) and the
  keyboard keep every entry under it; the helper refuses anything longer (`err big`).

**Ranges** a written recipe must satisfy — the intersection of what Meraki+ applies and what the writer application
offers, so that a written tag works the same on every UI:

| Field | Range | Step |
|---|---|---|
| `gs` grinder | 1–30 | 1 |
| `pw` dose | 10.0–30.0 g | 0.1 |
| `bt` brew temperature | 85–96 °C | 1 |
| `bw` yield | 10–99 g | 1 |
| `n1` name | 1–24 glyphs, required | |
| `n2` roaster | 0–24 glyphs | |
| `o1`–`o3`, `f1`–`f3` | 0–16 glyphs each; `f1` required (as in the writer application, which requires a name and the first flavour) | |
| `el` elevation | none, or 100–4000 m; single origin only | 50 |
| `ct` type | `1` single origin, `0` blend; required | |
| `pr` process | 1–7 except 6 (no agreed meaning, nfc-plan R7); single origin only | |
| `rl` roast | 1–7 | |
| `bgn` picture | a code of the writer application's catalogue, or a picture that exists on this machine | |

A scanned entry whose values fall outside these ranges can still be applied and kept, but WRITE TAG only says what to
add or change first (`lib_wcheck`; the card's footer shows it in amber, `TO WRITE A TAG: ADD FLAVOUR`).

**Blocks.** Only the 20 data blocks of the stock read window are written: 4–6, 8–10, 12–14, 16–18, 20–22, 24–26, 28–29,
the payload followed by zeros. Block 0, every sector trailer (keys and access bits) and value-block commands have no
write path; the block list is a compile-time table and the fake chip aborts on any other write (§10). One exception
keeps the official writer application able to read the tag: when the previous payload ran past block 29 (a 344-byte
Base64 payload from a generator), its continuation in block 30 and the following data blocks is zeroed — only blocks
that hold Base64 text contiguous with the old payload.

**Block 1 record.** When block 1 is blank or already a Meraki+ record (nfc-plan §14.2), it is rewritten after the payload
with the new `pid` and the entry's roast date (`rd`, 0 = none), and bit 0 of byte 10 set: *recipe written by Meraki+*.
The record stays version 1 (bytes 10–13 were reserved as 0, so older readers ignore the flag). Anything else in block 1
is left alone.

### 6.2 What may be overwritten

The helper reads the tag in the same session before anything is written and reports what it found (§6.4). The UI
decides with one rule: **Meraki+ writes without asking only onto a blank tag and onto a tag whose current content it
wrote itself.** Everything else that is a valid recipe needs the extra verification; everything else is refused.

| The tag holds | Decision |
|---|---|
| Nothing: the 20 window blocks are all zero | **Write** |
| A payload this machine wrote and verified (`tag=<UID> <pid> w` with the same `pid`), for any entry | **Write** (an update of the owner's own tag) |
| An unfinished write of ours: `tag=<UID> <pid> p` for this UID, and the tag's payload does not decode | **Write** (finish it) |
| A different valid CoffeeSense recipe (a roaster's tag, a tag written elsewhere, or a version this machine did not write) | **Stop and verify** (§6.3) |
| Non-zero data that does not decode; a payload under another key; a MAD or foreign data in sectors 1–7 | **Refused**, no override (`NOT A COFFEE TAG`) |
| Sector keys other than the transport key A, or access bits that do not let key A write the data blocks | **Refused** (`TAG IS LOCKED`) |
| Not a MIFARE Classic 1K tag | **Refused** (`THIS TAG TYPE CAN'T BE WRITTEN`) |

### 6.3 The extra verification

For a tag that holds another recipe the write screen stops and shows both: the recipe on the tag (name and numbers)
above the recipe that would replace it. Then:

1. **The tag's recipe is saved first**, as its own entry with `keep=1` — also when the open entry is an edit of exactly
   that recipe (a scan edited and written back to its own tag): the original then becomes a separate `scan` entry
   instead of living on only as the edit's `ko`. The screen says so: *HOUSE BLEND STAYS IN PRESETS*.
2. **KEEP TAG** is the primary button (it closes the view). **REPLACE** must be held for 1.5 s (the button fills red);
   a tap only shows *HOLD THE BUTTON TO REPLACE*, and the footer says *HOLD REPLACE TO WRITE*.
3. **The confirmation is bound to that tag and that content.** The UI sends the write with the UID and the `pid` it just
   showed. The helper re-reads the tag immediately before writing and refuses on any difference (`err changed`). A tag
   that is swapped, lifted and replaced by another, or rewritten in between, voids the confirmation; the screen decides
   again with what the tag holds now.
4. The confirmation is valid for one write only and lapses after 20 s (back to *PLACE A TAG ON THE MARK*).

### 6.4 Write protocol (helper)

The helper owns everything that touches the reader and the key. New commands (stdin) and events (stdout), in addition to
nfc-plan §4:

| Command | Meaning |
|---|---|
| `wscan` | Write mode: polling continues, and every arriving (or resting) tag is read and reported as a `target` event instead of a `tag` event. No apply |
| `write <UID> <expect> <day> <hex>` | Write the JSON `<hex>` (hex-encoded UTF-8, ≤ 239 bytes) to the tag `<UID>`, only if its current payload CRC is `<expect>` (8 lower-case hex digits); `<day>` = the entry's roast date (unix day, 0 = none) for the block 1 record. Waits for that tag up to 60 s |
| `undo <UID> <pid>` | Restore what the last write to `<UID>` replaced, only if the tag's current CRC is `<pid>` (the one that write produced) |
| `wscan off` | Back to normal read mode; a pending `write`/`undo` is dropped |

`write` and `undo` outside write mode are refused (`err mode`).

| Event | Meaning |
|---|---|
| `{"ev":"target","kind":"cs","uid":…,"pid":…,"ext":…,["rd":…,]["mk":1,]"cs":{…}}` | A tag in write mode: decoded fields as in a `tag` event; `ext` = what block 1 holds (`none`/`blank`/`ours`/`other`), `rd` our roast date, `mk` = Meraki+ wrote this payload |
| `{"ev":"target","kind":"blank","uid":…,"pid":…,"ext":…}` | The 20 window blocks are zero |
| `{"ev":"target","kind":"data"|"nokey","uid":…,"pid":…,"ext":…}` | Data that does not decode (a cut-off write, foreign data) / no tag key |
| `{"ev":"target","kind":"locked","uid":…}` / `{"ev":"target","kind":"other","uid":…,"sak":…}` | Keys or access bits forbid writing / not a Classic 1K |
| `{"ev":"wr","op":"recipe","stage":"write","n":7,"of":20}` | Progress, after every block |
| `{"ev":"wr","op":"recipe","stage":"moved"}` | The tag left during the write; it resumes when the same tag comes back (not an error) |
| `{"ev":"wr","op":"recipe","ok":1,"uid":…,"pid":…,"rec":…}` | Written, read back and identical; `pid` is the new payload CRC; `rec` = the block 1 record was written |
| `{"ev":"wr","op":"recipe","ok":0,"err":"…"}` | `cmd`, `big`, `json`, `nokey`, `mode` (refused at once); `changed` (content differs from `expect`), `locked`, `type`, `ro`, `verify` (read-back differs), `store` (the undo record could not be saved: nothing written), `timeout` (no such tag within 60 s) |
| `{"ev":"wr","op":"undo",…}` | The same for `undo`, plus `noundo` (no record for that UID and `pid`) |

Every write goes: select the tag with that UID → read the 20 blocks (+ block 30 and its continuation, §6.1) → CRC must
equal `<expect>` → store the undo record (fsynced) → write the blocks → read all of them back and compare → write the
block 1 record → event. The UI records `tag=<UID> <expect> p` on the entry before it sends `write`, turns it into
`w` (with the new `pid` and the entry's `k`) on `ok`, and puts the tag's previous line back when nothing reached the tag
(an error before the first block, `changed`, CANCEL before the write started).

**Undo store.** `/new_customer/merakiplus/nfc-undo`, owned by the helper: the last 8 writes as UID, payload CRC after the
write, and what the write replaced — the 320 encrypted payload bytes, block 1 and the continuation, never the key (binary,
`MKU1` header, mode 0600, tmp + fsync + rename; `revert` removes it). UNDO (§7.4) restores the exact previous bytes. The
UI never sees payload bytes; it only names UID and `pid`.

**Interrupted writes.** A write that is cut off leaves a payload whose AES-CBC/JSON decode fails, so a half-written tag
reads as *data*, never as a different valid recipe. The `p` line stays; while the write view is open and the same tag
comes back, it is finished at once (§6.2 row 3); later the card of the entry shows *NOT FINISHED · WRITE THE TAG AGAIN*.

**Timing.** A full write is 7 authentications, 20 block writes and 20 reads plus the read-back. The screen shows the
progress ring and *KEEP THE TAG STILL*; the measured duration is hardware check HW16 (§12).

## 7. UI

The Meraki+ IA conventions apply (HOME root, sheets close with the chevron or a swipe right/down, rows 50 px on a 58 px
pitch, no long-press except the deliberate hold of §6.3 and the ⌫ / ± repeat). Mock-ups of the key screens were reviewed with the plan
(2026-12-13).

### 7.1 Where it lives

* **HOME:** PRESETS is one tap away whenever HOME is at rest (ready or heating, no activity or result on screen). Without
  an active recipe a `PRESETS ›` pill sits in the bean pill's place (also with an empty library: + NEW is there). With an
  active recipe the bean pill (its card) keeps that place and a round list button left of it opens PRESETS; the same
  button sits beside the *CLEANING IS DUE* pill. The pair is centred in the chart field.
* **SYSTEM › COFFEESENSE › PRESETS · 6**, next to `NFC TAGS` and `BEAN CARD`.

### 7.2 PRESETS list (`PG_PRESETS`)

```
  ⌄
  PRESETS
  5 SAVED · 1 ON TAG
  (          + NEW          )
  [pic] HOUSE BLEND       ▯ ACTIVE
        EXAMPLE ROASTER  20.0 → 42 G
  [pic] KENYA NYERI AA      ON TAG
        EXAMPLE ROASTER  17.5 → 40 G
```

* `+ NEW` is the first row (§4.4); at 32 it is dim with `32 OF 32 — DELETE ONE FIRST`. The presets follow, newest use
  first.
* A row: a 36 px thumbnail of its picture (`bgn`; a disc in the flavour family's colour while it loads or when the
  picture is missing), the name with its state, the roaster (or where it came from) with a short recipe
  `20.0 → 42 G` (the temperature is on the card, so the roaster keeps its room).
* The state word appears only when it says something: `ACTIVE` (green, and the row gets a green edge), `ON TAG`,
  `EDITED`. An active preset that is also on a tag shows a small tag before `ACTIVE`. Long names end in `…` before it.
* Tapping a row opens the preset's card (§7.3). There is no apply-on-tap in the list.
* Empty library: the machine's NFC mark (§7.4), *NO PRESETS YET* / *PLACE A TAG ON THE MARK* / *OR MAKE YOUR OWN WITH + NEW*, below `+ NEW`.

### 7.3 The card is the editor

The preset has its own page (`PG_PCARD`, parent PRESETS), with the entry's picture behind a scrim. Every position is
fixed, so the buttons never move. Top to bottom:

* **Top line:** `ON TAG 04A1… · IN SYNC` (green), `TAG 04A1… DIFFERS` (amber), `NOT FINISHED · WRITE THE TAG AGAIN`
  (amber, a `p` line), `ON TAG …`, or, without a tag, where it came from: `FROM A TAG`, `EDITED`, `YOUR OWN`.
* **Name** (dotted underline) and **roaster** (dotted underline; `+ ROASTER` in grey when empty): tap → the keyboard
  (§7.5).
* **Details**, a list-style box with a chevron: origins · process / the flavours (the roast only when nothing else is
  set). Empty: `+ ORIGIN · + FLAVOUR`, the flavour part amber while flavour 1 is missing. Tap → **DETAILS**
  (`PG_PDET`), one row per field: TYPE, ORIGIN (1–3 for a blend), ELEVATION and PROCESS (single origin), ROAST,
  FLAVOUR 1–3, PICTURE. TYPE and FLAVOUR 1 show `NEEDED` (amber) while empty. A row opens a pick list (`PG_PICK`),
  ELEVATION the number view:
  * origins: 30 producing countries A–Z (EN/DA names), `TYPE YOUR OWN …` (keyboard), `NONE`;
  * flavours and picture: the writer application's 47 picture codes in the stock flavour-wheel order, each with its
    thumbnail and a bar in its family's colour at the row's edge; `TYPE YOUR OWN …`; `NONE` except for flavour 1
    (required). Choosing flavour 1 sets the picture to that flavour's image unless the picture was picked by hand;
  * type: SINGLE ORIGIN / BLEND (a blend drops elevation and process, a single origin drops origins 2–3, as in the
    writer application); process: the stock labels without 6; roast 1–7.
  The list opens scrolled to the current choice; a choice saves and goes back.
* **Four tiles** DOSE, YIELD, TEMP, GRIND, values in amber (red when the machine cannot do it): tap → the number view
  (`X_PNUM`): − / + (held: repeats, then ×10), the rim gauge shows the value in its range with a mark at the old value,
  *CHANGED · WAS …*, CANCEL / SAVE, footer *ONLY THE PRESET CHANGES*.
* **Tag space**, only from 80 %: `TAG SPACE 84 %` with a bar; from 90 % `TAG ALMOST FULL · 93 %` in amber; red over
  100 %.
* **WRITE TAG** | **APPLY** (`ACTIVE` when it is the active recipe, `APPLY EDIT` when the active recipe is this entry
  edited). When one thing a tag needs is missing, WRITE TAG shows it on a second line (`+ FLAVOUR`, `+ TYPE`, …) and a
  tap opens exactly that (the keyboard, the number view or the pick list). When it cannot be fixed in one tap (too much
  text), WRITE TAG is dim and the footer says why in amber.
* **••• MORE** (`X_PMORE`), three rows:
  * UPDATE FROM MACHINE, with *MACHINE: 20.0 → 42 G · GRIND 16*. Two taps: the armed row turns amber, *TAP AGAIN TO
    UPDATE · REPLACES …* (the preset's recipe). Grey, *SAME AS THE MACHINE*, when nothing would change;
  * MAKE A COPY (*A NEW PRESET TO CHANGE*);
  * DELETE (*YOUR TAGS STAY AS THEY ARE*). Two taps: red, *TAP AGAIN TO DELETE*.
  The second tap counts from 400 ms after the first (a bounce is ignored) until 4 s after it.
* **Footer:** *TAP ANY VALUE TO CHANGE IT* (or why it cannot be written), then the tag line.

### 7.4 Writing

The reader is under a printed NFC mark on the machine, not behind the display (Q-P6). The write view draws the same
mark (a bean in rings, the outer ring open at the bottom) and every placement text says *ON THE MARK*. Title
`WRITE TAG`, the preset's name below it.

1. `WRITE TAG` → **PLACE A TAG ON THE MARK** (`X_PWRITE`): the mark's rings light outwards while it listens; the recipe
   the tag will get (`18.5 G → 37 G · 93° · GRIND 12`); CANCEL; footer *IF IT HOLDS ANOTHER RECIPE, / YOU ARE ASKED
   FIRST*. The view sends `wscan` (and `wscan off` when it closes) and closes after 60 s without a tag. The entry gets
   `keep=1`.
2. A tag arrives → the `target` event decides (§6.2):
   * blank / ours (`w` line, same `pid`) / unfinished (`p` line, `data`) → **writing**: *DON'T MOVE THE TAG*,
     *WRITING 35 %*, the progress on the rim. No button and no chevron while blocks are being written;
   * already this recipe → *ALREADY ON THIS TAG*, nothing written;
   * another recipe → **REPLACE THIS RECIPE?** (§6.3): *ON THE TAG NOW* with its recipe, *↓ REPLACED BY ↓* this
     preset, *HOUSE BLEND STAYS IN PRESETS* (green), then `HOLD TO REPLACE` | `DON'T REPLACE` (the safe default).
     Holding 1.5 s fills the button red (*KEEP HOLDING*) and the rim with it; the footer says *LET GO TO STOP*.
     Otherwise *NO ANSWER: NOTHING WRITTEN* / *CLOSES IN 20 S* (paused while held);
   * non-coffee data / locked / another type → amber: *NOT A COFFEE TAG*, *THIS TAG IS LOCKED*, *THIS TAG TYPE CAN'T
     BE WRITTEN*, then *PLACE ANOTHER TAG ON THE MARK*, footer *NOTHING WAS WRITTEN*. The view keeps listening.
3. `ok` → **WRITTEN AND CHECKED**, *WORKS ON ANY MERAKI* (or *REPLACED HOUSE BLEND*), `DONE`; plus `UNDO` when
   something was replaced (footer *UNDO NEEDS THE TAG IN PLACE*). UNDO sends `undo` with the new `pid`; the helper only
   undoes while the tag still holds that write. UNDO → *TAG RESTORED*, and the replaced recipe's tag line comes back.
   Another tag can be written right after.
4. Errors are red, with the cause in the footer and what to do in the body:
   * cut off after some blocks → **NOT FINISHED**, *PLACE THE SAME TAG AGAIN TO FINISH*, `LATER`; footer *THE TAG LOST
     CONTACT* / *TAG WON'T LOAD UNTIL THEN* (amber). Placing the same tag again finishes the write;
   * `moved` → *THE TAG MOVED — PLACE IT AGAIN* (the write resumes on return); `changed` → decided again;
   * anything else → **NOT WRITTEN** with the cause (*THE CHECK AFTER WRITING FAILED*, *NO TAG CAME IN TIME*,
     *TAG ERROR (RO)*, …) and *LIFT THE TAG AND PLACE IT AGAIN* or *PLACE ANOTHER TAG ON THE MARK*.
5. A tag written this way, tapped later, is applied like any tag and found in the library by its `k`.

### 7.5 On-screen keyboard

A reusable view (`X_KBD`) for any text field: the field name and a `12 / 24` counter (amber from two before the limit),
the text with a caret, and a key grid laid out inside the circle:

```
  Q W E R T Y U I O P
   A S D F G H J K L Æ
    Z X C V B N M Ø Å   ⌫
    123    SPACE    DONE
```

* Æ, Ø and Å are keys only in Danish; in English the two lower letter rows are A–L and Z–M, centred. Text from a tag
  keeps its ÆØÅ in both languages.

* Keys are 48 px tall. The upper rows use the wide part of the circle (40 px keys); the lower rows are limited by its
  edge. ⌫ is wide and set apart. No empty rim gauge behind the keyboard.
* Key down lights the key and shows it enlarged (amber) above the finger; sliding moves to the key under the finger; a
  key fires on release; ⌫ repeats while held (after 450 ms, every 80 ms).
* `123` switches to `1 2 3 4 5 6 7 8 9 0` / `- . , / ' ( ) ! ?` / `+ % ° : * = _ $ ·` and back — only glyphs the
  stroke font has (the selftest checks every key). Text is upper case by design; the caret is always at the end (names
  are short: ⌫ and retype).
* Long text steps down one font size, then scrolls with its start faded.
* An existing text opens with the caret at its end; a new preset's name opens selected (amber; the first key replaces
  it, ⌫ clears it). No leading or double space.
* `DONE` saves the field (a name is required; an unchanged text keeps its original spelling and case); the chevron or a
  swipe down cancels. Names ≤ 24 glyphs, list texts ≤ 16; the tag-space limit applies live (*THE TAG IS FULL*).

### 7.6 Strings (EN / DA), new `STR_TABLE` entries (draft)

The strings are in `STR_TABLE` (`TX_PR_*` list and card, `TX_PF_*` details, `TX_PK_*` pick lists, `TX_KB_*` keyboard,
`TX_PN_*` numbers, `TX_PM_*` MORE, `TX_PW_*` writing), each with its pixel-budget class.
The selftest checks both languages, matching printf conversions, glyph coverage and pixel budget, as for every string.

## 8. Code touch points

* **UI (`src/merakiplus.c`):** the library (`lib_load`, `lib_save` on the `sched_save` pattern, `lib_key`, `lib_collect`
  from `nfc_tag`, `lib_set_card`, `lib_add_own`, `lib_drop_lru`); `lib=` in `pre_load`/`pre_save`; apply via
  `tag_apply_begin`; the payload builder `lib_json` and the writable check `lib_wcheck`; pages `PG_PRESETS`, `PG_PCARD`,
  `PG_PDET`, `PG_PICK`; views `X_KBD`, `X_PNUM`, `X_PMORE`, `X_PWRITE` (`wv_*`: `wv_target` decides, `wv_wr` follows the
  helper); the thumbnail cache; the dim HOME pill; SYSTEM row; `STR_TABLE` entries.
* **Helper (`src/merakiplus_nfc.c`):** AES-128 encryption (CBC, PKCS#7) next to the decryption; Base64 encoder;
  `wscan`/`write`/`undo`; the block write table; access-bit check; continuation clean-up; undo store; block 1 record
  flag. Still no value-block, trailer or key command.
* **Fake chip (`src/merakiplus_nfc_fake.h`):** a writable tag model with tearing, write-protect and drop variants; still
  aborts on any write outside the table.
* **SIM:** `MERAKIPLUS_LIBFILE`; ctrl `{"cmd":"lib","op":"open|apply|delete|write|new",…}`, `{"cmd":"kbd","text":…,
  "clear":…,"done":…}`, pages `presets`, `pcard`, `pdet`, `pick`; state `lib:{n,on_tags,file,pill,active,list,open}` and
  `shown.kbd` / `shown.number` / `shown.more` / `shown.write`. See the `sim/CONTRACT.md` addendum v6.29.

## 9. Security

* **A tag write needs the owner at the screen.** It happens only from the WRITE view, which only opens from a card and
  closes after 60 s; never from a tap, a schedule or a file.
* **Nothing is lost by accident.** Blank and own tags only are written without asking; another recipe is saved to the
  library before the hold-confirmed write, and UNDO restores the exact bytes; foreign and locked tags are never written.
* **The write surface is fixed.** 20 data blocks, the continuation clean-up and block 1; no trailer, key, access-bit or
  value-block command exists; the block table is compile-time and fuzzed by the fake chip.
* **Key handling is unchanged in kind** (nfc-plan §6): the key is found at runtime on the owner's machine, held in the
  helper's memory only, and used now for encryption as well. Nothing derived from it is in the repository, the binaries,
  CI, logs or the undo store's file names; the undo store holds encrypted payloads only.
* **Tag text is untrusted** (sanitised on read, folded on display, never a path).
* **A UID is not identity** (§3.4).

## 10. Tests

Selftests `st_lib` and `st_pe` (UI) and `tests/test_nfc.py` (helper, fake chip):

* **Library (`st_lib`):** parser (valid file, garbage, > 32 blocks, duplicate `id`, 16 KiB overflow, hostile `c.` text);
  round trip; `k` equal for the same recipe from two writers; collect adds, dedupes, moves a UID between entries; LRU
  drop skips `keep`; full → toast; list, card page, APPLY (the same frames as a tap, `config.json` unchanged), DELETE.
* **Editor (`st_pe`):** the payload byte for byte; every rule of §6.1 with its message; keyboard (selection, spaces,
  limits, tag space, DONE without a name, unchanged text, cancel, a glyph for every key); pick lists (type clears,
  flavour → picture unless picked by hand, no process 6, own text); numbers (steps, range, elevation NONE ↔ 100, cancel,
  default); + NEW / COPY / UPDATE FROM MACHINE / full library.
* **UI write decisions (`st_pe`, the test plays the helper on a socketpair):** blank → `write` with the exact payload and
  the `p` line first, progress, cannot leave mid-write, `w` line, IN SYNC; our own tag after an edit → DIFFERS, updated at
  once; the same recipe → not written; another recipe → saved first, a tap does nothing, the hold writes bound to UID and
  `pid`, `changed` asks again, moved, UNDO restores the old line; an edited scan back onto its own tag → the original
  saved as its own entry; locked / other / data / nokey; a torn write finished; the 20 s and 60 s timers; no reader.
* **Helper write (`test_nfc.py`):** blank → written and read back; 239 bytes accepted, 240 refused (`big`); `expect`
  mismatch → `changed` and no block written; tear after block *n* → never another valid recipe, and the resumed write
  completes; locked / non-Classic → refused with no write; continuation clean-up only on contiguous Base64; block 1
  flag; `undo` restores byte-identical and only with the right `pid`; any write outside the table aborts the fake chip.
* **Hygiene:** fixtures under the published test keys only; no key-like constant (nfc-plan §9.4).
* **Strings:** EN/DA, conversions, glyphs, pixel budgets; previews 185–204 (card, MORE, details, pick lists, keyboard,
  number, + NEW, every write state).

Sim scenarios: `presets_collect`, `presets_delete`, `presets_edit` (keyboard, number, pick list; nothing reaches the
machine) and `presets_write_chain` — the UI starts the real helper (fake-reader TEST build): collect, edit, WRITE TAG,
another recipe, tap vs. hold, written and read back, UNDO; no controller write and an unchanged `config.json`.

## 11. Open questions

* **Q-P1 — answered 2026-12-11.** Brew temp +5.0 °C (§2 box).
* **Q-P2 — answered 2026-12-13.** Names are typed on an on-screen keyboard (§7.5).
* **Q-P4** Stock's grind dial range 0..40 versus a tag's `gs` (generators up to 100, the writer application 1–30): written
  tags use 1–30 (§6.1); what stock shows for other values is nfc-plan R5.
* **Q-P5** Does the stock bean card draw upper-case text and ÆØÅ from a Meraki+-written tag correctly? (HW17)
* **Q-P6 — answered 2026-12-13.** The reader is not behind the display: it sits under a printed NFC mark on the machine (a
  coffee bean in concentric rings, the outer ring open at the bottom). The UI draws that mark and says *ON THE MARK* (§7.4).

## 12. Phases and hardware checks

| Phase | Scope | Estimate |
|---|---|---|
| P1 | Library file, collecting, list, card, apply from the list, delete, dim HOME pill, SYSTEM row, sim scenarios | done |
| P2 | Card editor, keyboard, pick lists, flavour → picture, tag-space meter, new / copy / update from machine | done |
| P3 | Helper encryption and write protocol, fake chip with tearing, write view, undo, tests of §10 | done |
| P4 | Hardware session (below), then docs ([ui-guide.md](ui-guide.md) §26) and release notes | 1 session |

Hardware checks, in addition to nfc-plan §13.3 and §14.6:

| # | Check | Pass when |
|---|---|---|
| HW14 | Write a recipe to a blank tag; phone dump before/after | Only blocks 4–29 (payload + zeros) and block 1 changed |
| HW15 | The written tag under the **stock UI** and in the **writer application** | Both read the recipe: dose, temperature, yield and card text as written (**release gate**) |
| HW16 | Duration of a full write; shortest hold that works | Measured; the UI's *KEEP THE TAG STILL* matches |
| HW17 | Upper-case text and ÆØÅ on the stock bean card | Drawn, or a documented limitation |
| HW18 | Pull the tag away during a write, at different moments, several times | The tag reads as not readable or as the old/new recipe; the resumed write completes |
| HW19 | A roaster tag: the hold-to-replace flow, then UNDO | The phone dump after UNDO equals the dump before |
| HW20 | A write-protected tag and a tag with other keys | Refused, unchanged |
