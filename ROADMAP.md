# Fork Roadmap

Roadmap for this personal fork. The goal is **hand-picked, ad-free podcast episodes, numbered and
copied to Shokz OpenSwim Pro headphones** from the Windows 10 laptop.

Upstream's roadmap is in [Documentation/ROADMAP.md](Documentation/ROADMAP.md). It is kept unchanged
so upstream merges stay clean. This file covers the fork only.

**Status key:** `[ ]` not started · `[~]` in progress · `[x]` done · `[?]` needs a decision or test
first. When an item ships, mark it `[x]`, add the date and commit, and record it in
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

- [ ] **Fix the failing Python security audit.** `pip-audit` flags Pillow 12.3.0 (fixed in 13.0.0,
  a major version) and setuptools 83.0.0 (fixed in 84.1.0). Bump them in `constraints.txt` and
  `requirements-build.txt`, run the artwork/badge tests, then `npm run verify:docker`. Until this is
  done, `npm run verify` and the fork's CI fail.
- [ ] **Make the timezone-dependent test pass anywhere.**
  `test_podcast_operations.py::test_retry_pause_restart_and_cancelled_failure` uses naive local
  `datetime.now()` against UTC scheduling, so it fails outside UTC. Small test-only fix. Then the
  `TZ=UTC` workaround can come out of `CLAUDE.md`.
- [?] **Find out how the OpenSwim Pro orders playback. This determines how P2 and P3 work.** Many
  headphone MP3 players play files in the order they were *written to the FAT32 drive*, not in
  filename order. If so, `001_`/`002_` prefixes alone are not enough: Explorer's drag-and-drop copies
  in an unpredictable order, so the files must be copied one at a time in sequence. Test this: copy
  `003_c.mp3`, `001_a.mp3`, `002_b.mp3` in that order and see which plays first. Also note whether
  the headphones keep their place across power cycles and how they handle subfolders.
- [ ] **Harden the laptop deployment.**
  - Bind the web UI to `127.0.0.1:8000` unless other devices need it. The current compose file
    exposes it to the whole LAN.
  - Turn on dashboard login (Settings) and use a strong `SESSION_SECRET_KEY`.
  - Add a `.gitattributes` rule (`* text=auto eol=lf`, `*.mp3 binary`) so Windows checkouts don't
    break files inside the container.
- [ ] **Back up `.\data` on the laptop.** Document or script a scheduled copy (Task Scheduler +
  `robocopy`, or the app's online backup in `Documentation/RECOVERY.md`) before the schema changes in
  P2 and P3.
- [ ] **Tune processing for the laptop CPU.** Choose a Whisper model and worker count for the
  laptop's CPU and RAM. Check the Docker Desktop WSL2 memory limit, since `small` and `medium` models
  need several GB. Check whether the laptop has an NVIDIA GPU for the optional CUDA path. Record what
  works in `CLAUDE.md`.

## P1: Episode picker (iTunes-style list)

- [ ] **Full-history episode list per podcast, oldest to newest.** A table/list view showing title,
  runtime, release date and an expandable description, plus status (not downloaded / queued /
  processing / ready / failed).
  - Much of the data already exists. Discovery stores *every* feed entry in `episodes`; entries
    outside the latest-episode window are kept as `unprocessed`. `title`, `pub_date`, `duration` and
    `description` are already columns, and `POST /api/episodes/{id}/process` already processes a
    single episode (with `is_manual_download`). So this is mostly a new view and query, not a new
    pipeline.
  - Sort by `pub_date` ascending by default, with a toggle for newest first.
- [ ] **Hand-pick mode.** Set the latest-episode window to `0` (globally or per podcast) so nothing
  downloads automatically. Then use per-row **Download & clean** buttons and multi-select **Process
  selected**. Use bounded batch sizes so a large selection doesn't overload the queue.
- [ ] **Hide episodes older than the last one processed.** Per podcast, hide every episode whose
  `pub_date` is earlier than the newest episode that has been downloaded and cleaned, with a "Show
  all" toggle to reveal them. Derive this from existing status and `pub_date` if possible so no
  schema change is needed. Decide whether a failed or ignored episode counts as "processed" (probably
  not).
- [?] **Feeds with truncated history.** Some RSS feeds only publish the most recent N episodes, so
  older episodes cannot be listed. Show a note when this happens. (A paid back-catalog source such as
  Podcast Index is out of scope for now.)

## P2: Export folder and file naming

- [ ] **Export directory on the Windows machine.** Add an `EXPORT_DIR` env var (for example
  `/export`), bind-mounted in `docker-compose.yml` to a Windows folder of your choice (for example
  `C:\Users\<you>\OpenSwim`), defaulting to `data/openswim_ready/`. Validate it the way
  `MEDIA_DIR` is validated, never write outside it, and never delete anything in it that the app
  didn't create.
- [ ] **Post-processing export hook.** After an episode publishes successfully, copy its MP3 into
  the export folder. Track each exported file in a new table (`exports`: episode, part, position,
  filename, created/transferred timestamps) with a backward-compatible migration. Exporting must
  never block or fail publication. Failures go into a retryable state that the UI shows.
- [ ] **FAT32-safe sequential filenames.** Use the pattern `NNN_Show_-_Episode_Title.mp3` (with a
  `_PartN` suffix when split): zero-padded to 3 digits, special characters removed (`\/:*?"<>|`),
  ASCII-folded, length-capped (keep the full name well under 255 characters; ~80 is friendlier for
  the device). New exports get the next number in sequence; P3 can renumber everything.
- [ ] **Write ID3 tags on the export copy.** Set title, artist/album = show, track number = position,
  and optionally embedded artwork. Even if the headphones ignore tags, it helps when browsing the
  files on a PC.
- [ ] **Delete after transfer.** Add a **Mark transferred / clear** action that removes exported
  files (export copies only, never published audio) and records the transfer date.

## P3: Order interface ("Headphones" page)

- [ ] **Drag-to-reorder list of exported items.** Show show name, title, part, runtime and total
  duration/size, plus remaining OpenSwim Pro capacity (32 GB; make this configurable). Use native
  HTML5 drag-and-drop or a vendored SortableJS (no CDN, so it passes the frontend audit). Add
  keyboard up/down buttons and touch support for phones.
- [ ] **Apply order → renumber.** Clicking Apply renames the files to `001_…`, `002_…` to match the
  list. Rename in two phases (to temporary names first) so a crash midway can't leave colliding
  names, and make it safe to run twice.
- [?] **Copy to headphones in order.** Depends on the P0 playback-order test. If the device plays in
  write order, add a generated PowerShell script (or **Copy to drive** instructions) that copies the
  files to the OpenSwim drive one at a time in numbered order. Optionally offer to wipe the device's
  podcast folder first, with confirmation. Docker cannot reliably see a USB drive plugged in after
  startup, so this step runs on Windows, not in the container.
- [ ] **Order defaults.** New exports go to the end of the list. Add helper sorts: "by release date",
  "by show, then date", and "interleave shows".

## P4: Auto-splitting long episodes

- [ ] **Split long episodes into parts in the export copy.** If an episode is longer than a
  configurable threshold (default 50 minutes), split it into roughly equal parts of about 45 to 60
  minutes each: `…_Part1.mp3`, `…_Part2.mp3`. This happens after ad removal, on the export copy only,
  so the published feed audio stays whole.
- [ ] **Split at natural pauses.** Use the Complete Timeline gaps and transcript segment boundaries
  (`app/core/timeline.py`) to pick a quiet point near each target instead of cutting mid-sentence.
  Fall back to FFmpeg `silencedetect` and then a hard cut. Use stream copy (`-c copy`) where it lands
  cleanly on a frame boundary, otherwise re-encode only that part.
- [ ] **Optional short spoken or tone cue** at the start of Part 2+ ("Part two") using the existing
  cut-tone assets, since there's no screen to show which part is playing.

## P5: OpenSwim listening quality (suggested)

- [ ] **Pre-rendered playback speed.** The OpenSwim Pro has no speed control, so render the export
  copy at 1.1×/1.25×/1.5× with FFmpeg `atempo` (pitch-preserving). Make this per-show or global.
- [ ] **Loudness normalization.** Normalize exports to roughly −16 LUFS (`loudnorm`) so quiet and
  loud shows play at a similar volume underwater, and optionally add mild compression for
  intelligibility.
- [ ] **Mono / bitrate option.** Bone conduction gains little from stereo; mono 64–96 kbps fits
  more episodes and transfers faster. Keep the current `-q:a 2` as the default.
- [ ] **Intro/outro trimming.** Turn on the existing Complete Timeline intro/outro and promo
  categories per show and review the reports. This needs configuration only, no code.

## P6: Security, reliability and performance

**Security**
- [ ] P0 dependency fixes (Pillow, setuptools). Run `npm audit` and `pip-audit` again after every
  upstream merge.
- [ ] Review the exposure defaults for a single-user laptop: login on, LAN exposure off,
  `ALLOW_PRIVATE_FEEDS` set deliberately, and protected feed/audio URLs if the port is reachable.
- [ ] Keep provider keys only in `.env` (never in commits). Consider a spending cap on the provider
  account, since every processed episode costs an LLM call.
- [ ] New export, order and split code must enforce path containment inside `EXPORT_DIR`, apply
  owner/admin checks to all new routes, and keep CSRF/same-origin checks on reorder/apply POSTs.

**Reliability**
- [ ] P0 timezone test fix.
- [ ] Tests for the new P1–P4 features, following the repo style: isolated DB, synthetic audio via
  FFmpeg, and jsdom for drag/reorder JS.
- [ ] Make export and renumbering idempotent and crash-safe (two-phase rename; reconcile the
  `exports` table against the folder on startup).
- [ ] Keep a regular `git merge upstream/dev` cadence (for example monthly) so the fork doesn't
  drift. Keep fork code in new modules (`app/core/export.py`, `app/web/export.py`, …) to reduce
  conflicts.
- [ ] Check the Python 3.12 `sqlite3` default datetime adapter deprecation warnings. The container
  is 3.11, so this is not urgent, but upstream will meet it eventually.

**Performance**
- [ ] Choose the laptop Whisper model, workers and CPU threads (P0). Measure one hour of audio on the
  laptop and record the result.
- [ ] Limit concurrency for batch hand-picks: processing 20 episodes at once should queue cleanly,
  not saturate the laptop.
- [ ] Split and export work must run in the processor process (off the web request path) and use
  stream copy where possible to avoid a second full re-encode.

---

## Decisions log (fork)

| Date | Decision |
| --- | --- |
| 2026-12-11 | Fork roadmap lives in root `ROADMAP.md`; upstream `Documentation/ROADMAP.md` is left untouched. |
| 2026-12-11 | Splitting, naming and ordering apply to an export copy; published feed audio is unchanged. |
| 2026-12-11 | Recommended build order is P0 → P1 → P2 → P3 → P4. The split (P4) depends on the export pipeline (P2) existing. |
