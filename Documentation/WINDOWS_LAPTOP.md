# Windows laptop setup (fork)

How this fork runs on the Windows 10 laptop with Docker Desktop, and how its episodes get onto the
Shokz OpenSwim Pro. Commands are PowerShell and run from the checkout folder unless noted.

## 1. Install and first start

1. Install Docker Desktop (WSL 2 backend) and Git for Windows.
2. Clone and configure:

   ```powershell
   git clone https://github.com/jsuissa-fusegis/podcast-ad-remover.git
   cd podcast-ad-remover
   copy env.example .env
   notepad .env
   ```

   In `.env`, set:
   - `SESSION_SECRET_KEY`: a long random value that stays the same forever. Generate one with
     
     `$b = New-Object byte[] 48; [Security.Cryptography.RNGCryptoServiceProvider]::new().GetBytes($b); [Convert]::ToBase64String($b)`.
   - Your analysis provider key, for example `GEMINI_API_KEY`.
   - Leave `BASE_URL=http://localhost:8000` and `PAR_BIND_ADDRESS=127.0.0.1` unless you need
     access from other devices (see section 3).
3. Start: `docker compose up -d --build`, then open <http://localhost:8000>.

Use `docker-compose.yml` (builds this fork's code), **not** `docker-compose.prod.yml` (runs
upstream's published image).

## 2. Updating

```powershell
git pull
docker compose up -d --build --force-recreate
```

Always use this pair. `--force-recreate` restarts the app even when nothing about the container
changed. The code is bind-mounted, so a plain `docker compose up -d` (or `--build` alone) can leave
the **old code running** against new page templates, which shows up as a 500 error on the changed
pages. It also applies `.env` edits. Your data in `.\data` is untouched. Run a backup (section 5)
before pulling changes that mention a database migration in `Documentation/CHANGELOG.md`.

The repository's `.gitattributes` keeps files LF, so Git's `core.autocrlf` setting on Windows
can't put CRLF line endings into the Linux container.

### Shutting down and restarting the laptop

You don't need to stop the app first. Shut Windows down (or let it sleep) as usual.

- `docker-compose.yml` sets `restart: unless-stopped`, so the container starts again by itself when
  Docker Desktop starts. Turn on **Settings → General → Start Docker Desktop when you sign in to
  your computer** in Docker Desktop, and the app is back at <http://localhost:8000> after you log in.
- Podcasts, settings and the OpenSwim folder live in `.\data` on disk, so a shutdown loses nothing.
- An episode that was processing when the laptop went off is requeued on the next start and
  processed again from the beginning. Shutting down while the dashboard shows nothing processing
  avoids redoing that work.
- Sleep is fine: processing pauses and carries on when the laptop wakes.
- Don't shut down while `copy-to-openswim.ps1` is running. Let it finish and eject the headphones.
  If a copy was cut off, run the script again; it rewrites the numbered files from scratch.

To stop the app by hand instead, use the Stop and Start buttons on the container in Docker
Desktop, or run `docker compose stop` and later `docker compose start` from the checkout. A
container you stopped by hand **stays stopped** after a reboot (that is what `unless-stopped`
means) until you start it again. An ordinary restart doesn't need `--force-recreate`; that is only
for updates.

## 3. Network exposure and login

The fork's compose file publishes port 8000 on **127.0.0.1 only**, so other devices on your
network cannot reach the UI or feeds. Dashboard login is **off** by default upstream.

To use it from your phone or another PC:

1. Open **Settings** and turn on dashboard login. Create a strong admin password first.
2. Set `PAR_BIND_ADDRESS=0.0.0.0` and `BASE_URL=http://<laptop-ip>:8000` in `.env`.
3. Run `docker compose up -d --force-recreate`. Allow port 8000 through Windows Firewall on **Private** networks
   only.

**Private feeds:** keep `ALLOW_PRIVATE_FEEDS=false` in `.env` (the fork's default) unless you
subscribe to a feed hosted on your own network. It stops a feed or its redirects from making the app
contact devices on your home network. If your `.env` predates this, change `true` to `false` and run
`docker compose up -d --force-recreate`.

**API spending:** every processed episode makes paid calls to your analysis provider. Set a monthly
budget or spending cap in that provider's account.

Never forward port 8000 on your router. For remote access, see the reverse-proxy notes in
[Deployment.md](Deployment.md) and [SECURITY.md](../SECURITY.md).

## 4. Performance tuning for the laptop

Transcription runs on the CPU and is the slow step.

### Recommended settings for this laptop

The laptop is an Intel Core i7 10th-gen U-series at 1.1 GHz base (assumed to be the
**i7-10710U: 6 cores / 12 threads**), with 16 GB RAM and Intel UHD graphics.

| Where | Setting | Value | Why |
| --- | --- | --- | --- |
| `%UserProfile%\.wslconfig` | `memory` / `processors` | `8GB` / `8` | Leaves half the RAM and 4 threads for Windows. |
| Settings → Transcription | Model | `base` (default) | Ads are found from the transcript; `base` is usually accurate enough and much faster than `small` on a U-series CPU. |
| Settings → Transcription | CPU precision | `int8` | Faster and uses less RAM than the default `float32`, with a small accuracy cost. Switch back if transcripts look worse. |
| Settings → Transcription | Device | CPU | Intel UHD graphics can't run CUDA; GPU acceleration is NVIDIA-only. |
| Settings → System | Concurrent downloads | `1` | This is the number of episodes **processed** at once. Parallel jobs would just compete for 6 cores. |
| `.env` | `WHISPER_BEAM_SIZE` | `1` | Greedy decoding: measured 2.4× faster on podcast speech, with 92% of words identical to beam 5 (upstream's default), which is plenty for ad detection. Use `5` for slightly more accurate transcripts. |
| Settings → System | Transcription CPU threads | `6` | One per physical core. Hyperthreads add little for Whisper. |
| Settings → System | FFmpeg threads | `0` (auto) | FFmpeg work is short compared with transcription. |
| Settings → System | Unload transcription model when idle | On | Frees the model's memory when nothing is queued. |

`.wslconfig` (create it in your Windows user folder, then run `wsl --shutdown` and restart Docker
Desktop):

```ini
[wsl2]
# Half of the laptop's 16 GB
memory=8GB
# 8 of 12 threads; leaves room for Windows
processors=8
```

**Measured on this laptop (2026-12-12):** a 52-minute episode transcribes in about 8.4 minutes with
these settings and `WHISPER_BEAM_SIZE=1`, against 32.5 minutes with upstream's beam 5. Under
sustained load the CPU runs at 1.5–2.5 GHz (its 15 W power limit). On Lenovo, Vantage's Extreme
Performance mode (or Fn+Q) helps on mains power.

**If transcription seems slow,** watch the container's CPU while an episode transcribes. With 6
threads it should use about 500–550% (measured on 6 cores). If it stays around 150–250%, check how
many CPUs the container actually sees:

```powershell
docker compose exec app python -c "import os; print(os.cpu_count(), len(os.sched_getaffinity(0)))"
```

Both numbers should be `8` (from `processors=8`). Lower means `.wslconfig` isn't applied: run
`wsl --shutdown` and restart Docker Desktop. If they're 8 and usage is still low, the laptop's CPU is
being held back (power or thermal limits). Check Task Manager's CPU speed while it runs.

Other tips:

- U-series chips slow down under sustained load. Process episodes while the laptop is **plugged
  in**, with Windows power mode set to **Best performance**.
- **Benchmark:** process one ~60-minute episode and note the transcription time from the
  processing report. Record it in root `ROADMAP.md` (P0) so later decisions, such as trying
  `small`, use real numbers.

### Don't lose hand-picked episodes to retention

Episodes you process by hand count as **manual downloads**, and the app **deletes them 14 days
after processing** by default. Before processing anything you care about, either:

- Raise **Days to keep manual downloads** in the podcast defaults (Settings → podcast defaults →
  Retention) or per podcast (Downloads tab), or
- Turn on **Keep whole show** for that podcast to exempt it from automatic cleanup.

The OpenSwim export (roadmap P2) will keep its own copies, so this matters most until that ships.

## 5. Backups

`scripts\windows\backup-par.ps1` takes an online database snapshot through the running container,
then copies `data\` to a destination folder. The copy only adds files and never deletes anything
at the destination. Models and runtimes are skipped because they download again automatically.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\backup-par.ps1 -Destination D:\PAR-Backup
# add -IncludeEnv to also copy .env (contains secrets)
```

The script keeps the newest 14 `podcasts-scheduled-*.db` snapshots in `data\backups`
(`-KeepSnapshots`). Copies already sent to the destination stay there. The script's header shows
how to register a nightly Task Scheduler job. Use a destination on a different drive, or a synced
or external disk. To restore, follow [RECOVERY.md](RECOVERY.md).

### Settings-only backup

`scripts\windows\backup-settings.ps1` saves only what you set up, not the audio: all settings,
the podcast list with each podcast's settings, episode state and history, the episode picker's
start points and the OpenSwim list order. Each run writes one small zip, by default to
`Documents\PAR-Settings-Backups`, and keeps the newest 30 (`-Keep`). The container must be running.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\backup-settings.ps1
# options: -Destination E:\PAR-Settings  -IncludeEnv  -Keep 10
```

The zip holds `podcasts.db` (a verified database snapshot, used for restoring),
`subscriptions.opml` (the source feeds, importable into PAR or any podcast app) and
`summary.json` (a readable copy with secrets redacted). `-IncludeEnv` adds `.env` as `env.txt`.
The snapshot contains provider API keys and password hashes, so keep the zips private. The
script's header shows how to schedule it daily.

The **Backup and restore** section at the bottom of the app's OpenSwim page shows these commands
and the restore steps.

To restore the settings on a fresh or broken install:

1. `docker compose down`, then move the current `data\db` folder aside (do not delete it).
2. Create `data\db` again and copy `podcasts.db` from the zip into it. Do not reuse old
   `podcasts.db-wal` or `-shm` files.
3. `docker compose up -d --build --force-recreate`.

Episodes that were already processed show their old status, but their audio is not in the zip.
On a new machine, reprocess the ones you need, or restore `data\podcasts` from a full backup.

## 6. OpenSwim Pro playback-order test

Before relying on numbered filenames, find out whether the headphones play files in **filename
order** or in the **order they were copied**.

1. Generate three beeping test files (1, 2 and 3 beeps) with the container's FFmpeg:

   ```powershell
   docker compose exec app python scripts/make_order_test_files.py
   ```

   They appear in `data\openswim_order_test\`.
2. Connect the headphones over USB. In Explorer, copy the files **one at a time** in this order:
   `003_…`, wait for it to finish, then `001_…`, then `002_…`.
3. Eject safely, unplug and play from the start.

| You hear first | Meaning |
| --- | --- |
| 1 beep, then 2, then 3 | Plays in **filename order**. Numbered prefixes are enough, and drag-and-drop works. |
| 3 beeps, then 1, then 2 | Plays in **copy (write) order**. Files must be copied one by one in sequence, so the fork will provide a copy script. |

**Result (2026-12-12): the OpenSwim Pro plays in copy order** (3 beeps, then 1, then 2). Fill
the headphones with the fork's in-order copy step (roadmap P3), not Explorer drag-and-drop.

Also note whether it resumes where you left off after powering off, and how it handles subfolders.
Record the result in the root `ROADMAP.md` (P0) so the export design (P2/P3) can rely on it.
Delete the test files from the headphones afterwards.

## 7. Hand-picking episodes (episode picker)

Each podcast's page lists every episode the feed publishes, **oldest first**, in an iTunes-style list.
Each row shows the release date, runtime, title and a two-line description. Hover over the
description to see it in full, or click the row to expand it.

**One-time setup, so nothing downloads by itself:**

1. **Settings → Podcast defaults → Retention → Latest episodes = `0`.** New episodes are then listed
   but never downloaded automatically. Count-based cleanup also keeps **zero** automatically
   downloaded episodes, so any that are already processed will be deleted at the next cleanup. To keep
   those, turn on **Keep whole show** for that podcast first.
2. In the same section, raise **Days to keep manual downloads** from 14 to something long (for example
   `3650`). Hand-picked episodes count as manual downloads. Once the OpenSwim export (roadmap P2)
   exists, its copies won't depend on this.

**Picking:**

- Tick the episodes you want, then choose **Download & clean** in the bar at the bottom. They are
  queued **oldest first**, so they finish in release order. Episodes that are already downloaded,
  queued or processing are skipped. A single episode can also be queued with its download icon.
- **Resume point:** with **Hide episodes before my resume point** ticked (the default), the list starts
  at the newest-released episode you've processed. Everything older is hidden, and the point moves
  forward automatically as you process newer episodes. It is remembered even after cleanup deletes
  the audio.
- For a show you've partly heard elsewhere, open an episode's **⋮** menu and choose **Start list
  here**. If that marker is later than your last processed episode, it wins. **Clear marker** removes
  it.
- Untick **Hide episodes before my resume point**, or switch to **Newest first**, whenever you want the
  full history. Your browser remembers both choices.
- Some feeds only publish their most recent episodes, so older episodes can't be listed.

## 8. OpenSwim export folder

Every episode that finishes processing is **copied** into one flat folder, with numbered,
headphone-friendly names:

```
001_The_History_Hour_-_Ep_4_Magna_Carta.mp3
002_The_History_Hour_-_Ep_5_The_Black_Death.mp3
```

- **Where:** by default `.\data\openswim_ready` inside the checkout. To use another Windows folder,
  set it in `.env` and run `docker compose up -d --force-recreate`:

  ```
  EXPORT_HOST_DIR=C:\Users\<you>\OpenSwim
  ```

  Use a dedicated folder. The app refuses folders that overlap its data, and it only ever deletes files
  it created itself.
- **When:** within about 10 seconds of an episode finishing (the processor checks every loop). Numbers
  follow the order episodes finish. When you hand-pick with **Download & clean**, that is release
  order.
- **Names and tags:** names are ASCII, FAT32-safe and at most 100 characters. Each copy gets ID3 tags:
  title, show (artist and album), track number = its number, year and genre "Podcast".
- **Already-processed episodes:** open the podcast page, then choose **⋮ → Add to OpenSwim folder** on
  the episode.
- **The OpenSwim page** (sidebar) lists what's in the folder, with total length and size, and shows
  anything missing or failed. **Export now** runs an export immediately, and **Retry failed** retries
  failures (each failure is retried 3 times automatically).
- **Remove** (one episode) and **Clear folder…** (everything, after you've loaded the headphones)
  delete the exported copy **and the episode in the app**, the same as **Ignore episode and remove
  files**. Your resume point is kept, so the episode list still starts after it. To get an episode
  back, select it and choose **Download & clean**. Numbering restarts at 001 after the folder is
  cleared.
- Exporting itself never changes the app's audio, feeds or retention. If retention deletes an episode
  from the app first, its exported copy stays in the folder until you remove it. A removed episode is
  not exported again unless it is processed again or you add it back.
- Turn exporting off with `EXPORT_ENABLED=false` in `.env`.

## 9. Ordering and copying to the headphones

**Set the order** on the **OpenSwim** page:

- Drag rows by the ⠿ handle, use ↑/↓ to move one place, or use the top/bottom buttons (⤒/⤓) to
  send a row straight to either end. The buttons work with the keyboard and on touch screens.
- Quick sorts: **By release date**, **By show, then date**, or **Interleave shows** (one episode from
  each show in turn, each show in release order).
- Choose **Save order**. The files are renumbered `001_…`, `002_…` and their ID3 track numbers updated.
  Only files whose number changes are renamed. **Undo** reverts unsaved changes.
- **Several at once:** tick rows (or the header box for all). A bar appears with **Move to top**, **Move
  up**, **Move down**, **Move to bottom**, **Remove selected…** and **Clear selection**. Selected
  episodes move together and keep their order. Dragging a ticked row drags every ticked row.
- **Remove above:** each row (except the first) has **Remove above**, which removes every episode above
  it. It's handy after listening: click it on the first unheard episode.
- Every removal (Remove, Remove selected, Remove above) deletes the copies **and** the episodes in the
  app, keeps your resume points, and renumbers the rest from `001`. Save or undo an order change
  before removing.

**Keeping a few, adding more (example):** you loaded 20 and heard 18. Click **Remove above** on
episode 19, so 19 and 20 become 001 and 002. Download & clean 10 new episodes (they arrive at the end),
then run the copy script. The headphones get the 2 unheard episodes first, then the 10 new ones.

**Copy to the headphones:** plug them in by USB, then in PowerShell from the checkout folder run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\copy-to-openswim.ps1
```

The script:

1. Reads the export folder (`EXPORT_HOST_DIR` from `.env`) in number order and shows the plan.
2. Finds the headphones (the only removable drive; use `-Drive E:` if there are several) and refuses
   the system drive.
3. After you confirm, deletes the podcast files **it** copied last time (`001.MP3`, `002.MP3`, …).
   Your other files on the headphones are never touched.
4. Copies the new list **one file at a time**, as `001.MP3`, `002.MP3`, …
5. Reads the headphones' folder back in on-disk order and confirms it matches.

Why the short `001.MP3` names: the OpenSwim Pro plays in on-disk directory order. FAT32 reuses the
slots of deleted files, and long filenames need several slots, so a new long-named file can land in an
earlier gap and play out of order. Short names use exactly one slot, so each new file goes after the
previous one. Episode titles and shows are kept in the ID3 tags.

Options: `-DryRun` shows the plan without changing anything; `-Yes` skips the prompt;
`-TargetFolder Podcasts` copies into a folder on the headphones instead of the root (worth testing
whether the OpenSwim plays subfolders: the beep test in section 6 works for this too).

If the script reports **WARNING: the headphones' directory order doesn't match**, run it again with
`-TargetFolder Podcasts`, or move other files off the headphones first.

After loading the headphones, use **Clear folder…** on the OpenSwim page to delete those episodes
from the export folder and the app.

## 10. Long episodes are split into parts

The headphones' buttons can't skip within a track, so exported episodes longer than an hour are
split into equal parts at natural pauses. The app's own episode is not changed.

- **Maximum part length** is set on the OpenSwim page (**Export settings**; default 60 minutes, `0` =
  never split; `EXPORT_MAX_PART_MINUTES` in `.env` only sets the starting value). It is a target: a
  cut moves to the longest pause within up to 3 minutes of its ideal point, so a part can run a few
  minutes over. Lengths at or barely over a multiple (for example exactly 2 h) aren't given an extra
  part.
- Parts share the episode's number: `004_Show_-_Title_Part1.mp3`, `…_Part2.mp3` (`Part01` when
  there are ten or more). Their ID3 titles read "Title (Part 1 of 2)".
- On the OpenSwim page a split episode shows "2 parts" and moves as one row when reordering. The copy
  script copies the parts consecutively.
- Changing a setting only affects new exports. After saving, the page offers to re-export the files
  already in the folder (or choose **Re-export all** later). Their numbers stay the same.
- Splitting uses FFmpeg without re-encoding, so there's no quality loss. A 2-hour episode takes about
  15 seconds on a fast desktop, longer on the laptop. If an MP3's length can't be read, it's exported
  whole.

## 11. Export audio: loudness and format

**Export settings** on the OpenSwim page also control how each exported copy sounds. The app's own
episode and feeds are not changed.

| Setting | Options | Default |
| --- | --- | --- |
| Loudness | **Running: −14 LUFS, compressed**, Standard: −16 LUFS, Off | Running |
| Audio format | **Mono 96 kbps (speech)**, Mono 64 kbps (smaller), Stereo 128 kbps, Original | Mono 96 kbps |

- **Why Running:** outdoors, traffic and footsteps mask quiet speech, and bone conduction has less
  low-end. Every show comes out at the same level, so you don't reach for the volume buttons between
  episodes, and gentle compression (3:1 above −20 dB, applied after the level is set) narrows the gap
  between quiet and loud passages. In testing this cut the loudness range from 18 to about 11 LU. A
  limiter at about −2 dBFS, applied after the mono downmix, leaves headroom so MP3 encoding can't
  clip. Gain is capped at ±20 dB, so a very quiet recording may end up a little under the target.
- **Why mono 96 kbps:** spoken word sounds the same as at higher bitrates. Mono avoids voices panned to
  one side (the headphones sit on both cheekbones) and uses about 43 MB per hour, versus 90–140 MB
  for typical podcast files, so copying to the headphones is faster. Pick Stereo 128 kbps for music
  or audio dramas, or Original to keep the files untouched (with Loudness Off).
- **Cost:** one or two quick loudness measurements plus a re-encode, about 3 minutes per hour of
  audio on a fast desktop, so expect roughly 6–10 minutes per hour on the laptop. FFmpeg's own
  `loudnorm` filter was about 4× slower, so it isn't used. It runs in the background at low priority and never
  holds up episode processing. Split points are still found on the original audio, so parts break at
  real pauses.

**Intros and outros are kept.** The app only cuts the categories ticked under **Settings → Podcast
defaults → Remove content**, and intros and outros are off by default. Check that **Intros** and
**Outros** are unticked there, and on any podcast with its own settings.

## 12. Your own files: uploads and audiobooks

On the **OpenSwim** page, **Add your own files** takes MP3, M4A/M4B, AAC, OGG/Opus, WAV or FLAC files
(up to `MAX_DOWNLOAD_BYTES` each, 1.5 GB by default):

- **"have ads: remove them"**: for episodes you downloaded elsewhere. They go through the same
  pipeline as podcast episodes (transcription, ad removal), then into the OpenSwim folder.
- **"are already clean (audiobooks)"**: no processing. They go straight into the OpenSwim folder,
  still using your export loudness, format and part-length settings, so long chapters are split too.
- **Show or book name** names the files (`012_Book_Name_-_Chapter_3.mp3`). If you leave it empty,
  the files' album or artist tag is used. Files uploaded together keep their disc, track and
  chapter-number order (Chapter 2 before Chapter 10).
- Each name becomes a show in your Library (for example "Big Book"), so uploads can be browsed like
  podcasts. Upload shows never check for new episodes and are never cleaned up automatically.
- On the OpenSwim page, drag audiobook chapters between podcast episodes to set the order, then
  **Save order** and run the copy script as usual. **Remove** or **Clear folder…** deletes the
  uploaded file too.

## 13. Very large podcast feeds

Some long-running shows publish huge feeds. The Tim Ferriss Show's is about 30 MB (900 episodes),
which exceeded the original 10 MB limit, so adding it failed. The fork's default is now 64 MB.

**If you created `.env` before this change, edit it:** set `MAX_FEED_BYTES=67108864`, then run
`docker compose up -d --force-recreate`. Adding a feed this size takes about a minute, because the feed is downloaded
and read twice; please wait for it.
