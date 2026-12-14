# Fork Roadmap

Roadmap for this personal fork. The goal is **hand-picked, ad-free podcast episodes, numbered and
copied to Shokz OpenSwim Pro headphones** from the Windows 10 laptop.

Upstream's roadmap is in [Documentation/ROADMAP.md](Documentation/ROADMAP.md). It is kept unchanged
so upstream merges stay clean. This file covers the fork only.

**Status key:** `[ ]` not started · `[~]` in progress · `[x]` done · `[?]` needs a decision or test
first · `[-]` dropped. When an item ships, mark it `[x]`, add the date and commit, and record it in
`Documentation/CHANGELOG.md` under *Unreleased → Fork*.

---

## How the pieces fit

```
Episode picker (P1) ──► existing pipeline: download → transcribe → LLM classify → FFmpeg cut → publish MP3
                                                                                        │
                                                         export hook (P2) ◄─────────────┘
                                                               │  copies the finished MP3, splits it into parts if long (P4)
                                                               ▼
                                           export folder = Windows folder mounted into Docker
                                                               │  Order page (P3): drag to reorder → renumbered 001_, 002_ …
                                                               ▼
                                         copy to the OpenSwim Pro over USB (order verified in P0)
```

Design principle: **the existing pipeline and RSS feed stay untouched**. Splitting, naming and
ordering only apply to the export copy, so the web player, feeds and upstream merges keep working,
and the export can be rebuilt from published audio at any time.

---

## P0: Foundations (do first)

- [x] **Fix the failing Python security audit.** *(2026-12-11)* Pinned Pillow 13.0.0,
  setuptools 84.2.1, brotli 1.2.1, certifi 2026.10.18, msgpack 1.2.3 and oauthlib 4.0.1. Moved
  filelock to 4.3.0: the CVE has no 3.x fix, so the `requirements.txt` cap was raised from `<4` to
  `<5` after checking API compatibility, same- and cross-process exclusivity, and the lock tests.
  Also moved the yanked `av` 18.1.0 (double free) to 18.1.1. `pip-audit` is clean, and
  `npm run verify:docker` passes on Python 3.11 in the image.
- [x] **Make the timezone-dependent test pass anywhere.** *(2026-12-11)* The test now schedules
  retries with `now_utc()` like the processor does. Production code was already correct. The full
  suite passes in America/Chicago without `TZ=UTC`.
- [x] **Find out how the OpenSwim Pro orders playback.** *(tested 2026-12-12)* **Result: it plays in
  copy (FAT32 write) order, not filename order.** The files were copied as 003, 001, 002 and played as
  3 beeps, 1, then 2. So `001_` prefixes alone can't control order, and dragging a whole folder in
  Explorer gives an unpredictable order. P3's sequential copy step is **required**. **Resume:** the
  headphones pick up where playback was paused (confirmed 2026-12-12). Still untested: whether resume
  survives adding, removing or replacing files (matters for P3's clear-and-recopy), and how subfolders
  are handled.
- [x] **Harden the laptop deployment.** *(2026-12-11)* The compose port binds to
  `${PAR_BIND_ADDRESS:-127.0.0.1}`, so it is localhost-only by default. `.gitattributes` keeps LF
  for text files. Login and LAN steps are in `Documentation/WINDOWS_LAPTOP.md` §3. Still to do on
  the laptop: turn on dashboard login if you ever set `PAR_BIND_ADDRESS=0.0.0.0`.
- [~] **Back up `.\data` on the laptop.** *(script 2026-12-11)* `scripts/windows/backup-par.ps1`
  takes an online DB snapshot, copies the data folder additively, can optionally copy `.env`, and
  prunes only its own snapshots. Still to do on the laptop: choose a destination disk and register
  the nightly task (the command is in the script header).
  *(2026-12-14)* `scripts/windows/backup-settings.ps1` adds a small settings-only zip (DB snapshot,
  OPML, readable summary; no audio) for frequent backups.
- [~] **Tune processing for the laptop CPU.** *(settings 2026-12-11)* Laptop: i7 10th-gen U-series
  (assumed i7-10710U, 6C/12T), 16 GB RAM and Intel UHD graphics, so **no CUDA**. Recommended
  settings are in `Documentation/WINDOWS_LAPTOP.md` §4: WSL 8 GB / 8 CPUs, `base` model, `int8`
  precision, 1 concurrent episode, 6 Whisper threads, unload when idle. Still to do: benchmark one
  ~60-minute episode on the laptop. **Result:** _not yet measured_.
- [x] **Fix startup crash from the `PAR_BIND_ADDRESS` key in `.env`.** *(2026-12-11)* Settings
  reads the bind-mounted `/app/.env` and forbids unknown keys, so the new compose-only variable
  crashed startup (connection refused on :8000). It is now declared in `Settings`, and
  `tests/test_env_example.py` checks that every `env.example` key loads.

## P1: Episode picker (iTunes-style list)

*Shipped 2026-12-12 on `fork/p1-episode-picker`.* Usage is in `Documentation/WINDOWS_LAPTOP.md` §7.

- [x] **Full-history episode list per podcast, oldest to newest.** The podcast page now defaults to
  list view, ordered oldest first (undated episodes last), with an **Order** control (Oldest/Newest
  first). Rows show the release date as an absolute date, the runtime, the title with a status badge,
  and a two-line description preview; clicking expands the full description. The order and hide
  choices are remembered per browser. The `/api/subscriptions/{id}/episodes` API gains
  `order=oldest|newest` (default `newest`, as upstream) and `hide_older`.
- [x] **Hand-pick mode.** Setting **Latest episodes = 0** stops automatic downloads (configuration
  only). The batch bar gains **Download & clean**, which queues the selected not-yet-downloaded
  episodes **oldest first** and skips ones already downloaded, queued or processing. The processor
  claims jobs in queue order, so they complete chronologically.
- [x] **Hide episodes older than the last one processed.** The resume point is the newest-released
  episode in `processing_history`. Retention never deletes that table, so the marker survives the
  14-day manual-download cleanup. An optional manual **Start list here** marker (stored in the new
  `fork_episode_picker` table, migration `20261212_fork_0001_episode_picker`) overrides it when
  later. **Hide episodes before my resume point** (on by default) toggles hiding.
- [x] **Keep hand-picked episodes.** Resolved by configuration, not code: raise **Days to keep
  manual downloads** (see guide §7). The resume point no longer depends on the files existing. P2's
  export copies will be independent of retention.
- [ ] **Feeds with truncated history.** *Deferred.* The guide notes that some feeds only publish
  recent episodes. A UI hint or a back-catalog source can come later if it turns out to matter.
- [ ] **Show date and runtime on phone-width list rows.** *Deferred, small.* Upstream's narrow list
  layout shows only the title, and this fork adds the description preview.

## P2: Export folder and file naming

*Shipped 2026-12-12 on `fork/p2-openswim-export`.* Usage is in `Documentation/WINDOWS_LAPTOP.md` §8.

- [x] **Export directory on the Windows machine.** `EXPORT_HOST_DIR` (`.env`, compose-only) is
  bind-mounted at `/export` (`EXPORT_DIR`), defaulting to `.\data\openswim_ready`. `EXPORT_ENABLED`
  turns exporting off. `check_export_dir` refuses folders that overlap the data folder, db, podcasts,
  feeds, artwork, models, backups, runtimes or `MEDIA_DIR`. Only filenames recorded by the app are
  deleted, and only directly inside the folder.
- [x] **Post-processing export hook.** The processor loop calls `openswim_export.sync()` every ~10 s:
  completed episodes with finished publication are copied, in completion order (a temporary file,
  then tags, fsync and an atomic rename). State is kept in `fork_exports` (migration
  `20261212_fork_0002_openswim_export`): `pending`/`exported`/`failed`/`cleared`. Reprocessing
  re-exports at the same number; cleared episodes are not re-exported unless processed again.
  Failures are retried 3 times automatically, then wait for **Retry failed**. Exporting never blocks
  or fails processing.
- [x] **FAT32-safe sequential filenames.** `NNN_Show_-_Episode_Title.mp3`, ASCII-folded, with
  `\/:*?"<>|` and control characters removed, capped at 100 characters, `_PartN` supported for P4.
  Numbers restart at 001 once the folder is cleared.
- [x] **Write ID3 tags on the export copy.** Uses `mutagen` (now declared in `requirements.txt`;
  it was already pinned as a yt-dlp dependency). Sets title, artist and album (the show), track
  number, year and genre. Embedded artwork is **deferred**.
- [x] **Delete after transfer.** The OpenSwim page offers **Remove** (one episode) and **Clear
  folder…** (all, with confirmation), recording `cleared_at`. **Add to OpenSwim folder** on an
  episode's ⋮ menu re-adds one.
- [ ] **Embedded artwork in tags.** *Deferred.* The headphones have no screen. Only useful when
  browsing files on a PC.
- [ ] **Orphaned copies after deleting a whole podcast.** *Deferred, minor.* Rows disappear from
  the page with the episode, but their files stay in the folder until removed by hand.

## P3: Order interface ("Headphones" page)

*Shipped 2026-12-12 on `fork/p3-ordering`.* Usage is in `Documentation/WINDOWS_LAPTOP.md` §9.

- [x] **Drag-to-reorder list of exported items** on the OpenSwim page: native HTML5 drag and drop,
  plus ↑/↓ buttons for keyboard and touch. The page shows the total length and size. Remaining
  device capacity is **deferred**: the copy script checks free space on the headphones instead.
- [x] **Apply order → renumber.** `POST /api/openswim/order` with the full list (a stale list is
  rejected with 409). It renames in two phases: files whose name changes move to
  `.reorder-<episode>-<n>.tmp`, the new numbering is committed, then the temporaries are renamed to
  their final names and ID3 track numbers updated. `sync()` completes an interrupted reorder.
  Re-saving the same order renames nothing.
- [x] **Copy to headphones in order** (`scripts/windows/copy-to-openswim.ps1`). It auto-detects the
  single removable drive (or `-Drive`) and refuses the system drive. It deletes only its own
  `NNN.MP3` files from the target folder, copies one file at a time as 8.3 names `001.MP3`… (one FAT
  directory entry each, so slot reuse after deletes can't reorder them), then verifies the raw
  on-disk directory order. Options: `-DryRun`, `-Yes`, `-TargetFolder`, `-Source`, `-TargetPath`.
  Tested on Windows PowerShell 5.1 with folder targets; **not yet tested on the real headphones**.
- [x] **Order defaults.** New exports go to the end. Helper sorts: by release date, by show then
  date, interleave shows (round-robin, shows ordered by their earliest episode).
- [ ] **Confirm on the real headphones** that a second copy run (old files deleted, new ones copied)
  plays in the new order, and whether resume survives it. Test subfolder playback (`-TargetFolder`).

## P4: Auto-splitting long episodes

*Shipped 2026-12-12 on `fork/p4-split`.* Usage is in `Documentation/WINDOWS_LAPTOP.md` §10.

- [x] **Split long episodes into parts in the export copy.** `EXPORT_MAX_PART_MINUTES` (default 60,
  0 = off) splits an export into the fewest equal parts no longer than the maximum, with a grace
  margin (2% of the maximum, at most 60 s) so an episode of exactly or just over 2 h stays at two
  parts. Only the export copy is split; published audio and feeds are unchanged. Parts are
  `NNN_…_PartN.mp3` (zero-padded at 10+), share one number and reorder together, and are tagged
  "Title (Part i of n)". **Re-export all** rebuilds the folder after a setting change.
- [x] **Split at natural pauses.** FFmpeg `silencedetect` (−35 dB, ≥0.4 s) runs only within
  ±min(3 min, 15% of a part) of each ideal cut, about 6.6 s for a 2-hour episode versus 48 s for a
  full scan. The longest pause wins, the closest breaks ties, and there's a hard cut at the ideal
  point if there's no pause. Cutting uses stream copy (`-c copy`, MP3 frame accuracy, no
  re-encode). The Complete Timeline's gaps were **not** used: their timestamps refer to the source
  audio before ad cuts. A file whose length mutagen can't read is exported whole.
- [-] ~~Optional short spoken or tone cue at the start of Part 2+.~~ *Dropped 2026-12-12 at the
  user's request.*

## P5: OpenSwim listening quality

*Shipped 2026-12-12 on `fork/p5-audio`.* Usage is in `Documentation/WINDOWS_LAPTOP.md` §10–§11. Settings
are stored in the new `fork_settings` table (migration `20261212_fork_0003_settings`) and edited on
the OpenSwim page (`POST /api/openswim/settings`).

- [-] ~~Pre-rendered playback speed.~~ *Dropped 2026-12-12: the user always listens at 1.0×.*
- [x] **Loudness normalization**, tuned for **running** (the user's main use, not swimming).
  The chain is channel layout (mono downmix) → measured gain to the target → for "Running" (default):
  `acompressor` (3:1 above −20 dB), then a second measured correction to −14 LUFS → `alimiter` at
  about −2 dBFS. "Standard" targets −16 LUFS with no compression. "Off" is also available. It's
  measured with `ebur128` (decode only) instead of `loudnorm`, which benchmarked 4× slower (84 s
  versus 20 s per 10 min here). Gain is capped at ±20 dB. Validated: running lands within about 1 LU
  of −14 LUFS, narrows the loudness range from 18 to 11 LU, and true peak is ≤ −2.4 dBFS. An earlier
  ordering (compressor before gain, −1 dBFS limit before downmix and encode) left quiet audio
  uncompressed and clipped at +0.45 dBFS; this is covered by a test.
- [x] **Mono / bitrate option.** Default "Mono 96 kbps (speech)" (transparent for speech and
  audiobooks, about 43 MB/h, CBR). Also mono 64k, stereo 128k and Original (no re-encode when
  loudness is off).
- [x] **Intro/outro trimming.** *Resolved by configuration:* the user wants intros and outros
  **kept**, and `remove_intros`/`remove_outros` default to off. The guide says where to check.
- [x] **Editable part length** (user request): the maximum part length is now on the OpenSwim page.
  `EXPORT_MAX_PART_MINUTES` only seeds the default.
- [x] **Export no longer blocks processing.** The processor loop starts `sync()` as a single
  background task (`start_background_sync`), and FFmpeg export work runs at `nice 10`.

## Extras (user requests, 2026-12-12)

- [x] **Fix: adding The Tim Ferriss Show failed.** Its feed is 30.7 MB, over the 10 MB
  `MAX_FEED_BYTES`. The default is now 64 MB (**existing `.env` files need updating**), with a clearer
  error and faster parsing (feedparser sanitizing off: 53 s → 9 s; output escaping unchanged and
  tested). Verified end to end: all 897 episodes listed.
- [x] **Upload your own files** (`app/core/uploads.py`): "remove ads" (processed through an `upload`
  source adapter) or "already clean" (audiobooks, exported directly). Verified end to end in the
  container: a clean upload exported as mono 96 kbps at −14.5 LUFS; an ads upload was queued, copied
  and started transcribing. Usage is in `Documentation/WINDOWS_LAPTOP.md` §12.

## P6: Security, reliability and performance

*Worked through 2026-12-12 on `fork/p6-hardening`.*

**Security**
- [x] P0 dependency fixes *(2026-12-11)*. Run `npm audit` and `pip-audit` again after every upstream
  merge. *(Clean as of 2026-12-12.)*
- [x] **Exposure defaults for a single-user laptop.** The UI is bound to localhost (P0), login steps
  are documented, and `env.example` now sets **`ALLOW_PRIVATE_FEEDS=false`**, so feed and audio URLs
  (and their redirects) can't reach home-network addresses. **Existing `.env` files need editing.**
  Feed/audio protection only matters if the port is exposed (guide §3).
- [x] **Provider keys only in `.env`.** A scan of every fork commit found no keys, tokens, `.env`,
  databases or personal audio. A spending cap on the provider account is the user's to set (guide
  §3).
- [x] **Fork routes are guarded.** `tests/test_fork_hardening.py` walks every fork route: all need
  login, the OpenSwim page and APIs need admin, and every fork write is rejected cross-origin (even
  with login off) and unauthenticated (with login on). Path containment is tested for the export
  folder, recorded filenames, reorder temporaries and upload storage.

**Reliability**
- [x] P0 timezone test fix *(2026-12-11)*.
- [x] Tests for the fork features: episode picker, export, ordering, splitting, audio, uploads, and
  hardening (isolated DBs, FFmpeg-generated audio that also runs in the Docker image, jsdom for the
  page JavaScript).
- [x] **Idempotent, crash-safe export.** Two-phase renames finish on the next sync. Sync now also
  removes leftovers from a killed export (`.*.partial`, `.episode-N.work.mp3`) and incoming uploads
  older than 6 h. Missing files show as "Missing", and **Re-export all** rebuilds them.
- [x] **Upstream sync cadence.** Checked 2026-12-12: upstream `dev` and `main` are still at the fork
  point `c90a97c`, so there's nothing to merge. Re-check monthly (`CLAUDE.md` has the procedure).
- [x] **Python 3.12 sqlite datetime warnings.** Fork code passes text timestamps (the uploads fix).
  The remaining warnings come from upstream code, and the container runs 3.11, so they're left
  for upstream.

**Performance**
- [x] **Laptop benchmark.** *Result, 2026-12-12, beam 1: 52:25 episode transcribed in **502.2 s
  (8.4 min, 6.3× faster than real time)**, against 1,952.9 s (1.7×) for ~54 min at beam 5. That's 3.8×
  overall: about 2.4× from `WHISPER_BEAM_SIZE=1`, the rest likely from Lenovo's performance mode.
  The CPU sustains 1.5–2.5 GHz under load (a 15 W power limit). The recommended settings are final.*
  History: *First run, 2026-12-12:* a ~54-min episode took **1,952.9 s (32.5 min)**
  to transcribe, about 1.7× faster than real time. That's slower than expected for `base`/`int8`/6
  threads on an i7-10710U (roughly 6–12 min). Suspects to check: precision still `float32`, a bigger
  model, the threads setting, WSL CPU allocation, or power plan throttling. Re-measure after checking
  (guide §4). The ad detection that followed hit a transient Gemini 503, and the built-in retry
  schedule reused the transcript.
  *Investigation, 2026-12-12:* the laptop used only about 150–250% CPU. The same settings used about
  525% on 6 desktop cores, so the container is probably not getting all its cores (check in guide
  §4). On 10 min of real podcast speech, beam 5 took 122 s against 51 s for beam 1 (**2.4× faster**,
  92% identical words); a silence filter and batching gained less and change segmentation. Added the
  `WHISPER_BEAM_SIZE` setting (code default 5; the fork's `env.example` sets 1).
  The container sees all 8 CPUs (`8 8`, confirmed 2026-12-12), so the low utilization comes from the laptop
  CPU itself (sustained power and thermal limits on a U-series chip), not the configuration. Next:
  re-measure with `WHISPER_BEAM_SIZE=1`.
- [x] **Batch hand-picks queue cleanly.** Verified in code: with the processor enabled the web
  process never processes (`process_queue` returns early), and the worker caps running jobs at
  **Concurrent downloads** (`count_running`/`claim_due(max_running=...)`). Twenty picked episodes
  just queue.
- [x] **Export work stays off the request path.** It runs as one background task in the processor
  at `nice 10`, splitting uses stream copy, and re-encoding happens only when loudness/format
  settings ask for it. Large feeds parse 5–6× faster (Tim Ferriss fix).

---

## Decisions log (fork)

| Date | Decision |
| --- | --- |
| 2026-12-11 | Fork roadmap lives in root `ROADMAP.md`; upstream `Documentation/ROADMAP.md` is left untouched. |
| 2026-12-11 | Splitting, naming and ordering apply to an export copy; published feed audio is unchanged. |
| 2026-12-11 | Raised upstream's `filelock<4` cap to `<5` to take the 4.3.0 security fix (no 3.x fix exists). Revisit if upstream merges change the cap. |
| 2026-12-12 | P5 defaults: Running loudness (−14 LUFS, gentle compression) and mono 96 kbps, for running with spoken word. Two-pass gain instead of `loudnorm` for speed. Settings live in a fork-only `fork_settings` table edited on the OpenSwim page. |
| 2026-12-12 | P4 finds split points by silence detection on the finished file around each ideal cut (timeline gaps use pre-cut timestamps). No spoken or tone part cues. |
| 2026-12-12 | P3 copies to the device under 8.3 names (`001.MP3`). FAT reuses deleted directory slots and long names need several, so long names could play out of order after a re-copy. Titles live in ID3 tags. |
| 2026-12-12 | P2 exports from the processor loop's sync step (one hook line in upstream code) instead of inside publication. Copies are independent of retention. Tags use `mutagen`, not FFmpeg, so they are testable without FFmpeg. |
| 2026-12-12 | P1 resume point comes from `processing_history` (durable, never cleaned) plus an optional manual marker in a fork-only table; fork migrations live in `app/infra/fork_migrations.py`. |
| 2026-12-12 | The OpenSwim Pro plays in copy order, so P3 includes a required in-order copy-to-device script. Filename numbers alone are not enough. |
| 2026-12-11 | Recommended build order is P0 → P1 → P2 → P3 → P4. The split (P4) depends on the export pipeline (P2) existing. |
