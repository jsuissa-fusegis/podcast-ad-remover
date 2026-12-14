# CLAUDE.md

Context for Claude Code working in this **personal fork** of Podcast Ad Remover (PAR).

`AGENTS.md` is the upstream maintainer's agent guide. Read it as well: its project, data-safety and
verification rules still apply. Where it covers releases, Docker Hub publishing or branch promotion,
the fork rules below override it.

## Fork context

- **This repo:** `origin` = `github.com/jsuissa-fusegis/podcast-ad-remover` (my fork). Push here.
- **Upstream:** `upstream` = `github.com/jdcb4/podcast-ad-remover` (Joe's project). Read and pull
  only. Never push to it or open PRs against it unless explicitly asked.
- **Goal:** personal customizations, not upstream contributions. Prefer small, isolated changes so
  that later upstream merges stay easy.
- **Runtime target:** a separate **Windows 10 laptop running Docker Desktop**. It clones this fork,
  pulls changes and rebuilds locally. The processed MP3s end up on **Shokz OpenSwim Pro** headphones,
  which have onboard storage and appear as a USB drive. They play local files only: no RSS, no
  streaming. Features that make episodes easy to copy over (friendly filenames, ID3 tags, folder
  exports, file size and bitrate) matter more here than they do upstream.
- **Fork roadmap:** root `ROADMAP.md` tracks and prioritizes fork work. Update its status boxes
  when items ship. Upstream's `Documentation/ROADMAP.md` stays unchanged.
- **Development machine:** this WSL2 Ubuntu checkout. Commit and push from here. The laptop runs
  `git pull`.

## Fork rules (override AGENTS.md)

- **Never publish Docker images.** Skip `npm run docker:publish`, `docker:dev:publish` and
  `docker:experimental*`: they push to Joe's `jdcb4/*` Docker Hub repos. Local `docker build` is fine.
- No SemVer tags, GitHub releases, `latest` tags or configurator Pages publishing unless asked.
- References to "Joe's approval" in AGENTS.md and the docs are upstream process. In this fork, the
  user (repo owner) approves.
- **Branches:** `dev` is the working branch, and the laptop tracks `origin/dev`. Use a feature branch
  for larger or risky work, then merge it into `dev`. Pushing to `origin dev` and `origin` feature
  branches is fine once verification passes. Leave `main` alone (it mirrors upstream production)
  unless asked.
- **Syncing upstream:** `git fetch upstream && git merge upstream/dev` on `dev`, run verification and
  resolve conflicts with the fork's customizations in mind. Ask before rebasing or force-pushing.
- Commit after each coherent, verified change, as AGENTS.md describes. Record fork-specific behavior
  changes in `Documentation/CHANGELOG.md` under an "Unreleased (fork)" heading, and in other docs
  where relevant.

## Hard rules (inherited, still binding)

- Never delete, rewrite or reset `/data` content. Existing installs use `/data/db/podcasts.db`.
- Every schema change needs a backward-compatible migration in `app/infra/database.py` (with tests)
  and a rollback/backup note.
- Never commit secrets, `.env`, API keys, downloaded audio, transcripts, models or databases (`data/`
  is gitignored).
- Keep `package.json` and `package-lock.json` versions aligned.

## Architecture in brief

FastAPI + Jinja + SQLite app. `app/main.py` starts the web app and launches a separate **processor
process**. The processor polls feeds, downloads episodes, transcribes them locally with
faster-whisper (CPU by default, optional CUDA worker subprocess), sends a numbered transcript
timeline to one configured LLM (Gemini, OpenAI, Anthropic, OpenRouter or a custom OpenAI-compatible
endpoint) for **Complete Timeline** classification, cuts the categories the user chose to remove
with FFmpeg, then atomically publishes the MP3 and regenerates the RSS feeds.

| Area | Where |
| --- | --- |
| Pipeline orchestration | `app/core/processor.py` |
| FFmpeg cut/concat/encode (`libmp3lame -q:a 2`) | `app/core/audio.py` |
| LLM providers, transcription | `app/core/ai_services.py`, `provider_settings.py` |
| Timeline classification and cut decisions | `app/core/timeline.py`, `transcript_segments.py` |
| RSS output | `app/core/rss_gen.py`, `publication.py`, `unified_feed.py` |
| Sources (RSS, YouTube via yt-dlp) | `app/core/sources.py`, `feed.py`, `youtube.py` |
| Per-podcast and global setting inheritance | `app/core/subscription_settings.py` |
| Paths and env settings | `app/core/config.py` |
| Processed-audio storage / `MEDIA_DIR` | `app/core/media_storage.py`, `Documentation/STORAGE.md` |
| Schema and migrations / data access | `app/infra/database.py` / `app/infra/repository.py` |
| Web UI routes / templates / JS | `app/web/router.py`, `app/web/templates/`, `app/web/static/js/` |
| JSON + audio API, `/api/v1` | `app/api/` |
| Fork: episode picker (P1) | `app/core/episode_picker.py`, `app/web/episode_picker.py`, `_resume_point.html` |
| Fork: OpenSwim export (P2) | `app/core/openswim_export.py` (sync from processor loop), `app/web/openswim.py`, `openswim.html`, `static/js/openswim.js` |
| Fork: ordering + device copy (P3) | `openswim_export.reorder`/`_finish_reorder`, `static/js/openswim.js`, `scripts/windows/copy-to-openswim.ps1` |
| Fork: splitting long exports (P4) | `openswim_export.split_points_for`/`plan_split_points`/`split_audio`, `EXPORT_MAX_PART_MINUTES` |
| Fork: export audio + settings (P5) | `openswim_export.export_settings`/`process_audio`/`start_background_sync`, `fork_settings` table |
| Fork: uploads (own files, audiobooks) | `app/core/uploads.py` (`upload` source adapter via `sources.get_source_adapter`), `POST /api/openswim/uploads` |
| Fork: settings-only backup | `scripts/export_settings_backup.py` (in container), `scripts/windows/backup-settings.ps1` |
| Fork: migrations | `app/infra/fork_migrations.py` (appended to `FORMAL_MIGRATIONS`; ids contain `fork`) |

**Data layout:** `/data/db/podcasts.db`, `/data/podcasts/{slug}/episode-{id}/attempt-{token}/`
(processed audio, and transcripts/reports alongside), `/data/feeds/{slug}.xml`, `/data/artwork/`,
`/data/models/`. Published audio paths are tracked in SQLite, so do not guess them from the
directory layout. Feeds are served at `/feeds/{slug}.xml`.

Many runtime settings live in the **database**, edited through the UI, rather than in env vars. See
`Documentation/Environment_Variables.md`. Start with `Documentation/PROJECT_INDEX.md`, then
`Architecture.md`, `Data_Flow.md` and `COMPLETE_TIMELINE.md`.

## Verification

```bash
npm ci                                   # once
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # once (.venv is gitignored)
. .venv/bin/activate
DATA_DIR=/tmp/par-verify-data SESSION_SECRET_KEY=local-verify-secret npm run verify
```

- `npm run verify` runs compileall, pytest, the Tailwind build, the frontend audit and pip-audit.
- The env vars mirror CI. Without `DATA_DIR`, importing `app.core.config` tries to create `/data`
  and fails. The suite passes in this machine's local timezone (America/Chicago). Scheduling
  timestamps are naive UTC (`app.core.time_utils.now_utc()`), so never use `datetime.now()` for
  values compared with `CURRENT_TIMESTAMP`.
- `pip-audit` runs against the venv. After changing pins in `constraints.txt`, re-run
  `pip install -r requirements-dev.txt` first, and read the full audit table, not just its tail.
- CI (`.github/workflows/verify.yml`) uses Python **3.11**, Node 24 and FFmpeg. This WSL box has
  Python 3.12 and no FFmpeg, so the FFmpeg audio tests are skipped (`sudo apt install ffmpeg` enables
  them). If a failure looks specific to 3.12, say so instead of hiding it.
- When editing Tailwind classes in templates, rebuild with `npm run build:css` and commit
  `app/web/static/css/output.css`.
- When changing `configurator/`, rebuild `install.html` with `python scripts/build_configurator.py`.
- Run `npm run verify:docker` (local image build only) after changing the Dockerfile or dependencies.
- Pushing to the fork's `dev` triggers the `verify` workflow if Actions is enabled on the fork.

## Deploying to the Windows laptop

Full guide: `Documentation/WINDOWS_LAPTOP.md` (setup, LAN exposure and login, CPU tuning, backups
via `scripts/windows/backup-par.ps1`, and the OpenSwim playback-order test). This WSL box can run
Windows PowerShell 5.1 (`powershell.exe`) and the Windows Docker CLI, so `.ps1` scripts can be
parse-checked and exercised from here.

On first setup (PowerShell, with Docker Desktop running):

```powershell
git clone https://github.com/jsuissa-fusegis/podcast-ad-remover.git
cd podcast-ad-remover
copy env.example .env   # set SESSION_SECRET_KEY (long, random, stable), BASE_URL, provider key
docker compose up -d --build
```

To update:

```powershell
git pull
docker compose up -d --build --force-recreate   # always: restarts the app on new code and .env
```

- The fork's `docker-compose.yml` publishes port 8000 on `${PAR_BIND_ADDRESS:-127.0.0.1}`, so the
  UI is localhost-only unless `.env` sets `PAR_BIND_ADDRESS=0.0.0.0`. Dashboard login is off by
  default.
- `docker-compose.yml` bind-mounts the checkout (`.:/app`) and `./data:/data`. Code from `git pull`
  is live after a restart, and data persists in `.\data` beside the checkout. Uvicorn runs without
  `--reload`, so a restart is required. A plain `up -d` or `up -d --build` does **not** restart when the
  image is unchanged, leaving old Python serving new templates (500 errors). When telling the user how
  to update, always give `--force-recreate`.
- Do not use `docker-compose.prod.yml` for the fork: it pulls Joe's published image, not this code.
- Keep `SESSION_SECRET_KEY` the same across updates. Back up `.\data` before upgrades that migrate
  the schema (`Documentation/RECOVERY.md`).
- `.gitattributes` forces LF for text files (CRLF only for `*.ps1`), so `core.autocrlf` on Windows
  can't put CRLF line endings into the container.

## Working style

- Read the current implementation before trusting the docs. They are thorough but some are dated
  evidence; `Documentation/DECISIONS.md` is the active decision log.
- Use `rg` for search. Keep changes scoped and match the existing module layout and test style
  (`tests/test_*.py`; DOM tests run the real JS in jsdom).
- Write tests for behavior changes. Provider calls use fixtures: never make paid model calls in tests.
