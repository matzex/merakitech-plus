# Word 51, graph and weight conditioning (calibration note)

**In short:** Meraki+ shows **no pressure**. Word 51, which v6.10–v6.28 scaled to a *≈BAR* figure, is
the controller's metered **electrical power** in 0.1 W, not a pressure ([§16](#16-word-51-is-power-not-pressure-issue-22)).
A brew shows what the machine does measure: the cup's weight, the time to the first drops and the flow
in g/s. The graph and the weight are filtered in the *display* only; all control logic, auto-stop and all
safety guards use the raw values.

## 16. Word 51 is power, not pressure (issue #22)

**Then (v6.10–v6.28):** a linear estimate, labelled *≈BAR*: the pre-infusion plateau in a UART recording
(raw 358) was set equal to `preInfusionPressure` (4 bar), so k = 4/358 bar per raw unit, and the
extraction plateau (~1346) read ≈15 bar.

**Why it went:** the MCU's own debug output calls word 51 `power_p1`, read from the metering IC, in
0.1 W ([issue #22](https://github.com/thomasgrastein/merakitech-plus/issues/22), thanks to wilkinsm89). The evidence fits:

* it covers the **whole machine**: the heaters (~1600 W) and the grinder (~200 W) move it as well as the pump;
* at full pump drive it is **nearly constant** (~116–135 W) whatever the back pressure: free-flowing hot
  water (~1300) and a choked shot (~1346) read the same, so it says nothing about the puck;
* the controller regulates it to targets that depend on the voltage variant, which made the estimate read
  ~25 % high on 120 V machines ([mains-voltage.md](mains-voltage.md)).

No calibration can turn it into a pressure, so the figure is gone rather than recalibrated.

**Now:**

| Where | Shows |
|---|---|
| HOME during a brew | gauge = weight / target; stats **WEIGHT · DROPS · FLOW** (*VÆGT · DRÅBER · FLOW*). DROPS = brew start → the first 0.3 g that stays in the cup for 0.5 s (raw word 39, so the display filter's lag does not delay it); *--* until then |
| HOME chart (brew, water) | the **flow** area (the cup weight's slope over ≥ 1 s, g/s; full scale at least 3 g/s) + the weight line + a dashed tick where pre-infusion ended. Caption *FLOW* |
| SHOT RESULT | **WEIGHT · DROPS · BREW TEMP**; the frozen chart = flow + weight with the pre-infusion tick |
| DIAGNOSTICS → **POWER · WORD 51** | *NOW · THE WHOLE MACHINE* **134.6 W**, *RAW · 0.1 W PER STEP* **1346** |
| State JSON (SIM) | `power_w`, `w51`, `first_drops_ms`, `pre_end_ms`; the result has `first_drops_ms`, `pre_end_ms` |

The chart conditioning below (§14) still runs on word 51 in the ring buffer, but nothing on HOME draws it.

## 14. Display conditioning and stable weight (v6.9)

**The problem:** the graph and the numbers on HOME jumped around. There were three causes:
* **Word 51 (pressure/pump drive)** has ADC noise of ±9..±40. Outside an activity it has
  **maintenance pulses**: small heating cycles of 400–900 for 0.5–1.5 s and deadhead pulses of
  3000–16670 for 0.1–0.25 s. A chart that switched to "active" on a single sample ≥ 40 and scaled to the
  maximum turned every pulse at idle into a spike that flattened the rest of the curve.
* **The weight** (user complaint: *periodic weight spikes, even when the machine is not touched*).
  The graph chose the weight word per sample based on the phase
  (`phase_main()==GRIND ? word 38 : word 39`), and the hero number based on the displayed phase. One
  wrong work_sta sample, a link gap or a single bit-6 sample therefore put a different weight into
  the curve, e.g. the grinder weight 18.6 g in the middle of the cup's 36.7 g. On top of that there
  is cup noise of ±0.1–0.2 g at idle.
* **Words 38/39 are signed** (tare `0xFFFD` = −0.3 g). A filter on the unsigned words smears the tare
  towards 6553 g. The UI filters on int16.

**The principle:** only what is **drawn** changes. `reg[]`, the ring buffer (`g_p/g_w/g_m`), the
state JSON's `regs`/`regs_s`, all writes, the frame policy, auto-stop expectations, guards,
thresholds, the phase logic and the DIAGNOSTICS counters all still read the raw values. A build check
confirms it: 29 control/protocol fragments are token-identical to the build before conditioning (`sim_build_check.txt`, not in this repository).

### 14.1 What is drawn

| Element | Conditioning | Constant (`-D…` at build time · ctrl `cond` in the SIM) |
|---|---|---|
| Chart series (pressure, weight, milk) | per sample (10 Hz) median of the last 3 → EMA | `CD_A_CHART` 0.18 (time constant 0.5 s) · `CD_MED` 3 |
| Chart pressure: pulse gate | if median-3 jumps to > 2 × displayed + 400, the displayed value is held for up to 3 samples; if the jump lasts longer, it is followed | `CD_GATE` 3 (0 = off) |
| Chart on activity change | the next 2 samples follow median-3 directly (no EMA tail; a pulse sample right at the change does not get through) | `CD_FAST` 2 |
| Chart weight on source change and cup off/on | source change 38 ↔ 39: the weight filter restarts on the new word (no history from the other word — otherwise a flash of the old weight). A median jump > 2.0 g in one sample = cup off/on → snap (noise ±0.2 g; a brew rises about 0.2 g/sample) | `CD_W_JUMP` 20 |
| Chart scale | top = max(target/floor × 1.08, **p90 of the window's ACTIVE raw samples** × 1.15). Raw samples above the top are drawn as small ticks just below the ceiling | `CD_PCT` 90 · `CD_HEAD` 1.15 · `scale` = `pct` / `hold` / `max` |
| Pressure at idle | only drawn for samples during brew/pre-infusion/water (`g_a`). Outside the activity word 51 is maintenance, and the pulses are shown as small ticks on the baseline. The chart stays "active" at idle as long as the 40 s window contains a brew/water run | — |
| Hero (weight / milk / boiler) + gauge + BAR field | median-3 + EMA at 10 Hz; **snap to raw** on a phase change (incl. DONE), source change, setpoint/target change, a median jump > 15.0 and after > 0.5 s without an update | `CD_A_HERO` 0.25 |
| Weight (hero, chart, stat field) | **dead band**: \|weight\| < 0.25 g (\|word\| < 2.5) is shown as 0 | `CD_WDB` 2.5 |

**Why p90 only over the active samples:** a p90 over the whole 40 s window is 0 during the first
~4 s of an extraction, because the window is mostly idle. The curve would be squashed against the
ceiling. p90 tolerates up to 10 % of the active samples being pulses. If there are more, they are
part of the signal and are included in the scale.

### 14.2 Stable weight source (latch)

* The default is the **brew weight (word 39)**.
* The **grinder weight (word 38)** is only used while a grind *is* in progress (work_sta bit 6), and
  while its DONE screen is shown for 8 s. The latter only applies if the source was already latched
  to 38 by a real grind.
* A switch requires the wanted source to have been stable for **≥ 300 ms** (`WSRC_DEB_MS`).
  Maintenance bits (0x0400/0x0800/0x2000/0x0C00/0x2800), a link gap or a single deviating work_sta
  sample never switch it.
* **Exception:** if the UI itself started the activity (`act_request`, < 4 s ago) and the activity's
  bits are set, it switches immediately. The activity is real, and the hero then shows the tare of
  0.0 g instead of the cup's weight. If a grind starts *without* the UI (physically), the hero shows
  the latched source for the first 300–400 ms.
* The graph and the hero use the same source. State JSON: `weight:{src, switches, shown}`.

### 14.3 DIAGNOSTICS → GRAPH (smooth / raw)

DIAGNOSTICS has the row **GRAPH · TAP TO TOGGLE**. The default is **SMOOTH · MEDIAN 3 + EMA**; a
tap gives **RAW · UNFILTERED**. RAW is the unconditioned series with the max scale, without dead band and gate, and
the chart is labelled **RAW** in amber in the right corner. The choice only applies to the current
session: no config, no frames, and it is forgotten on restart.

### 14.4 Known trade-off

The hero lags behind a steady ramp: median-3 adds 1 sample, EMA 0.25 about 3 samples. During a
grind at about 2 g/s the hero shows about 0.8 g below the raw value (preview 03: 11.1 g vs. raw
12.0 g). At DONE it snaps to the raw final weight. The auto-stop belongs to the MCU and is not
affected. If the hero should follow faster, raise `CD_A_HERO` (e.g. 0.4 → about 0.35 g lag).

### 14.5 Tuning in the SIM

```sh
# ctrl socket (SIM build): all fields optional; no fields = read
{"cmd":"cond"}                                    # -> {"ok":true,"raw":false,"a_chart":0.180,"a_hero":0.250,"med":3,"scale":"pct","hold":6,"pct":90,"head":1.15,"gate":3}
{"cmd":"cond","a_chart":0.3,"gate":0}             # live — the filters restart
{"cmd":"cond","raw":1}                            # = DIAGNOSTICS → GRAPH = RAW
```
State JSON (addition, display only): `cond{…, wdb, gate, hero_snaps}`,
`chart{mode, active, full, top, raw_max, disp_max, ticks, base_ticks, clipped, n, n_active, buf, w_max, w_top, resets, reanchors, act_ms}` (the last four: §14.7),
`weight{src, switches, shown}`.

### 14.6 Before/after figures (graph + weight)

The before/after figures (the chart before and after conditioning, same SIM and seed) were produced by a
script and report files that are not in this repository. The raw and smoothed series can be compared live under DIAGNOSTICS → GRAPH.

### 14.7 The graph starts over when an activity starts (v6.15)

**The bug (user report):** starting a grind, brew or hot water tares the weight to 0 (the MCU does
this), but the graph's 40 s window still held the samples from before the start, for example a
200–300 g cup that had just been placed on the scale. The weight axis was scaled to that cup step,
so the 0 → 36 g curve of the actual brew was a nearly flat line at the bottom of the chart.

**What it does (display only):**

* **Reset on idle → active.** `graph_push()` clears the ring buffer (`g_n = g_head = 0`) and restarts
  the three chart filters when the main phase (`phase_main()`: grind, pre-infusion/extraction, hot
  water, or steam on its own) goes from idle to active. The first sample of the activity is the first
  sample in the ring. The y-autoscale is computed from the ring on every draw, so it follows at once:
  1 s into a brew the weight axis top is the 10 g floor × 1.08 (108) instead of 250 g × 1.08 (2700).
* **No reset for a concurrent activity.** A wand flush or steam that starts *during* a brew or grind
  is not an idle → active transition (the main phase stays BREW/GRIND), so the curve is kept. The same
  applies to a brew started while steam is running: the main phase changes from STEAM to BREW without
  passing through idle, so nothing is cleared.
* **Re-anchor right after the start.** Within 1.5 s of the start the ring is cleared once more if the
  weight source latches late (a grind started at the machine: the source switches to word 38 after
  the 300 ms debounce, §14.2) or the tare lands late (the weight drops by more than 2 g in one sample).
  The cup's pre-tare samples therefore never stay in the curve.
* **Link gaps are not idle.** OFFLINE samples do not count as idle, so a short link loss during a
  brew does not wipe the brew curve when the link comes back.
* **All series.** There is one ring buffer for pressure (word 51), weight (38/39) and milk temperature
  (48), so all three are relative to the activity. Flow (word 52) is a stat number without history.
* **Unchanged:** `reg[]`, the state JSON's `regs`/`regs_s`, writes, the frame policy, auto-stop,
  thresholds, guards and the phase logic. DIAGNOSTICS → GRAPH = RAW still shows the raw
  (unconditioned) values; after a start that is the raw series of the fresh ring.
* **State JSON (SIM build):** `chart` also has `buf` (samples in the ring), `w_max`/`w_top`
  (the weight line's maximum and axis top in brew/water mode, 0.1 g), `resets`, `reanchors` and
  `act_ms` (ms since the current curve started, −1 = none yet).

The x-axis stays a 40 s window, so early in an activity the curve starts part-way across the chart
and grows to the right.
