# Changelog

## Unreleased

### Fork (jsuissa-fusegis)

- Add `CLAUDE.md` with fork-specific agent guidance: no Docker Hub publishing, `dev` as the deploy branch, Windows Docker Desktop update steps and local verification environment.
- Add root `ROADMAP.md` for fork priorities: episode picker, OpenSwim export folder and ordering, long-episode splitting, and security/reliability work.
- `WINDOWS_LAPTOP.md` §2 gains **Shutting down and restarting the laptop**: no need to stop the app first, `restart: unless-stopped` brings it back with Docker Desktop, and interrupted episodes are requeued.
- OpenSwim page: a collapsible **Backup and restore** section (`_backup_help.html`) shows the settings-backup and full-backup commands and the restore steps.
- **Settings-only backup.** `scripts\windows\backup-settings.ps1` writes a small zip per run with a verified database snapshot (all settings, podcasts and their settings, episode state, picker start points and the OpenSwim order), the source feeds as OPML and a readable `summary.json` with secrets redacted. No audio, transcripts or models. It uses the new `scripts/export_settings_backup.py`. Restore steps are in `Documentation/WINDOWS_LAPTOP.md`.
- Fix: `copy-to-openswim.ps1` failed with "New-Item : The path is not of a legal form" when copying to the root of the headphones (no `-TargetFolder`). Windows PowerShell 5.1 rejects `New-Item` on a drive root, so the script now creates the target folder only when it is missing.
- OpenSwim page: **multi-select**. Tick rows to move them together (top/up/down/bottom, or drag the selection) or to **Remove selected**. Each row gains **Remove above**. Removals renumber the remaining files from 001 (`renumber` on `POST /api/openswim/clear`; `openswim_export.reorder(None)` compacts).
- OpenSwim page: each row gains **Move to top** and **Move to bottom** buttons beside ↑/↓.
- Branding: every page shows **OpenSwim Edition** under the app name (sidebar, phone app bar, login, browser tab). The README opens with a description of the fork.
- **Faster transcription option.** New `WHISPER_BEAM_SIZE` setting (default 5 as upstream; the fork's `env.example` sets 1). Greedy decoding measured 2.4× faster on CPU with 92% identical words on real podcast speech.
- **Hardening (roadmap P6).** `env.example` sets `ALLOW_PRIVATE_FEEDS=false`. Export sync removes leftovers from killed exports and stale incoming uploads. New tests prove every fork route needs login (admin for the OpenSwim APIs) and rejects cross-origin and unauthenticated writes. A scan of all fork commits found no secrets.
- Fix: very large feeds can be added (The Tim Ferriss Show's feed is 30.7 MB, over the old 10 MB default). `MAX_FEED_BYTES` now defaults to 64 MB, and existing `.env` files must be updated. The error states the size, the limit and the setting. Feeds are parsed without feedparser's HTML sanitizing and relative-URI resolution (53 s → 9 s for that feed); every display path still strips or escapes feed text, and a regression test covers this.
- **Upload your own files.** The OpenSwim page gains **Add your own files**: "remove ads" uploads are processed like episodes through a new `upload` source adapter, and "already clean" files (audiobooks) are stored as finished episodes and exported directly. Files are grouped under a show or book name (an upload show with `keep_whole_show`), kept in disc/track/natural-name order, and stored in the episode's folder, so deleting the episode deletes them. Adds `POST /api/openswim/uploads`.
- **Export audio settings (roadmap P5).** The OpenSwim page gains **Export settings**: maximum part length (now editable there), loudness (Running −14 LUFS with gentle compression by default, Standard −16 LUFS, Off) and format (mono 96 kbps by default, mono 64k, stereo 128k, Original). Exported copies are re-encoded accordingly: mono downmix, then an `ebur128`-measured gain, then compression and a measured correction for Running, then a limiter at about −2 dBFS. Published audio is unchanged. Saving offers to re-export existing files. Migration `20261212_fork_0003_settings` adds `fork_settings` (additive; roll back with `DROP TABLE fork_settings`). Export sync now runs as a background task at lower CPU priority, so it never delays processing.
- **Long episodes split into parts (roadmap P4).** Exports longer than `EXPORT_MAX_PART_MINUTES` (default 60; 0 = off) are split into equal parts, each cut at the longest pause near its ideal point (FFmpeg `silencedetect` within ±3 min, stream copy, no re-encoding). Parts are named `NNN_…_PartN.mp3` and tagged "Title (Part i of n)". The OpenSwim page shows part counts and gains **Re-export all** (`POST /api/openswim/reexport`). Published audio is unchanged.
- **Ordering and copying to the headphones (roadmap P3).** The OpenSwim page lets you drag (or ↑/↓) episodes into order, offers quick sorts (release date, show then date, interleave shows) and has **Save order**, which renumbers the files and their ID3 track numbers with a crash-safe two-phase rename (`POST /api/openswim/order`). New `scripts/windows/copy-to-openswim.ps1` replaces the podcasts it copied last time on the headphones, copying one file at a time as `001.MP3`… and verifying the on-disk order.
- Episode list: hovering a truncated description preview shows the full description.
- OpenSwim page: **Remove** and **Clear folder…** now also delete the episode from the app (normal episode deletion; processing history and resume points are kept). `POST /api/openswim/clear` gains `delete_source`.
- **OpenSwim export folder (roadmap P2).** Finished episodes are copied into a flat folder (`EXPORT_HOST_DIR`, default `.\data\openswim_ready`) as FAT32-safe `NNN_Show_-_Title.mp3` files with ID3 tags. A new **OpenSwim** page (admin sidebar) lists them with their total length and size and offers Export now, Retry failed, Remove and Clear folder. Episodes gain **Add to OpenSwim folder**. Migration `20261212_fork_0002_openswim_export` adds the `fork_exports` table (additive; roll back with `DROP TABLE fork_exports`). `mutagen` is now a declared dependency, and new settings `EXPORT_ENABLED`, `EXPORT_DIR` and `EXPORT_HOST_DIR` are added.
- **Episode picker (roadmap P1).** Podcast pages default to an iTunes-style list, oldest first, with absolute release dates, runtimes and description previews. An **Order** control and **Hide episodes before my resume point** are remembered per browser. The resume point is the newest-released episode ever processed (from the durable `processing_history`), or a later manual **Start list here** marker. **Download & clean** batch-queues the selected episodes oldest first. The episodes API gains `order` and `hide_older`, and new `POST`/`DELETE /api/subscriptions/{id}/resume-point` endpoints manage the marker.
- Migration `20261212_fork_0001_episode_picker` adds the `fork_episode_picker` table (additive; upstream code ignores it; roll back with `DROP TABLE fork_episode_picker`). Fork migrations now live in `app/infra/fork_migrations.py`.
- Record the OpenSwim Pro playback-order result (it plays in copy order) and make the in-order copy-to-device step a required part of roadmap P3.
- Fix: declare `PAR_BIND_ADDRESS` in `Settings`. The app reads the bind-mounted `.env` and rejects unknown keys, so a `.env` copied from the new `env.example` crashed startup with `extra_forbidden` (connection refused on port 8000). `tests/test_env_example.py` now checks that every `env.example` key loads.
- Document recommended CPU settings for the i7 U-series laptop and warn that hand-picked (manual) episodes are deleted after 14 days by default.
- Security: update Pillow 13.0.0, setuptools 84.2.1, brotli 1.2.1, certifi 2026.10.18, msgpack 1.2.3, oauthlib 4.0.1 and filelock 4.3.0 (the `requirements.txt` cap moves from `<4` to `<5`), clearing every `pip-audit` finding. Replace the yanked `av` 18.1.0 with 18.1.1.
- The source `docker-compose.yml` now publishes port 8000 on `127.0.0.1` by default. Set `PAR_BIND_ADDRESS=0.0.0.0` in `.env` for LAN access.
- Add `.gitattributes` so Windows checkouts keep LF line endings inside the bind-mounted container.
- Add `scripts/windows/backup-par.ps1` (online DB snapshot plus additive data copy) and `scripts/make_order_test_files.py` (OpenSwim playback-order test tones), documented in `Documentation/WINDOWS_LAPTOP.md`.
- Tests: a retry-scheduling test now uses UTC like the processor, so the suite passes in non-UTC timezones.
- Update the dev-only `undici` dependency (via jsdom) from 8.10.2 to 8.14.1 to clear new npm advisories.

## 2.1.1 - 2026-10-17

- Increase the default provider request timeout from two to five minutes. Keep existing explicit timeout overrides.
- Add one final automatic processing retry three hours after the existing 5/10/20/40/80-minute retries. Send the final failure notification only after that attempt also fails; permanent provider errors and request-budget limits still stop immediately.

## 2.1.0 - 2026-10-16

- Publish releases by promoting an explicitly selected qualified Dev image, requiring exact commit/version/CI agreement and unchanged image digests; never rebuild during publication.
- Show the current ingestion URL in owner/admin podcast management controls.
- Export selected PAR replacement feeds as OPML from My Podcasts or Library, including current-user feed authentication when enabled. Selection works across cards, mobile rows and tables without granting bulk-management permission.

- Identify RSS requests as `PAR/2.0 (+RSS reader)` to support publishers that reject
  default HTTP clients, preserving existing download and network protections.
- Show actual podcast source-feed/archive rejection messages and readable session or
  non-JSON response errors instead of JSON parsing failures.

- Open the stable installer directly, retire the Dev wizard, and restrict Pages
  publication to `main`. Dev Docker publishing no longer dispatches Pages.

## 2.0.0 - 2026-10-11

### Compatibility and significant behavior changes

V2 simplifies the app around one classification workflow, one selected analysis
model and optional API speech. See the separate [V2 release notes](V2_RELEASE_NOTES.md)
for the reasons and [upgrade guide](V2_UPGRADE.md) for backup and migration steps.

| Previous behavior | V2 behavior and upgrade impact |
| --- | --- |
| Bundled local Piper text-to-speech | Removed with its exclusive dependencies and `INSTALL_TTS` build option. Former Piper installations become unconfigured for speech: requested preferences remain saved, but new spoken titles/summaries require explicit Voice configuration. No paid replacement is selected. Existing audio and downloaded voices are retained; local faster-whisper transcription continues. Compatible self-hosted speech APIs are supported. |
| Text/speech model cascades and credential rotation | One model and credential per task; no model/key/provider fallback. Migration keeps the first configured model and saved Gemini credential; environment credentials take precedence. Review the retained selection. Quota exhaustion waits or reports an actionable state rather than selecting another model. Compatible external routers can manage routing outside PAR. |
| Legacy blacklist/whitelist processing | Complete Timeline is the sole workflow. Models classify content and category preferences select cuts. Queued/retryable Legacy jobs are converted; drain running jobs before upgrading. Published audio is not automatically reprocessed. |
| Schema-free analysis and compatibility retries | Native structured outputs are required. Valid complete JSON may be unwrapped; malformed output is not repaired and no schema-free retry occurs. Unsupported models/endpoints must be replaced. Invalid classification is never published as a successful no-ads result. |
| SponsorBlock | Removed, including `SPONSORBLOCK_ENABLED`. Public YouTube channels/playlists remain supported. |
| Global free-form instructions and instruction inclusion toggle | Retired. Category definitions remain editable; nonempty podcast-specific guidance is retained and always applied. Review old guidance for conflicts with the new classification system. |
| Direct removal of editorial non-speech | Disabled. Editorial material stays unless an independent qualifying short-island cut applies. |
| Configurable short retained-island threshold | Fixed at 10 seconds for new jobs: retained islands between cuts are removed when strictly shorter than 10 seconds. Old saved overrides are ignored; existing queued snapshots retain their frozen policy. |
| Three cut-tone position switches | One switch, enabled if any old beginning/middle/end switch was on. Mixed old choices now enable tones at all applicable cut positions. |
| Legacy summary umbrella | Converted into description/audio-summary preferences; requested intent is preserved. Review inherited feature settings and configure Voice if spoken output is wanted. |
| Editable Unified Feed description | Replaced by a fixed description. Name, episode-title prefix and external/uploaded artwork remain configurable. |
| Hard-coded individual feed suffix | Global title prefix/suffix settings replace it. Prefix defaults off; suffix defaults on with `(ad free)` instead of `(Ad-Free)`. Saving regenerates feeds without changing their identities. |
| YouTube's five-video initial cap | Replaced by the same effective latest-episode window used by RSS, including zero and later catch-up checks. Previously queued jobs are not cancelled. |
| Retired API settings | `/api/v1` remains, but removed settings/values and unknown PATCH fields are rejected. Update integrations against the installed OpenAPI schema. |
| Fresh-install defaults | Artwork badges and cut tones start on; other enhancements start off. Existing saved preferences are preserved except the documented conversions. Fresh installs use three Whisper CPU threads; existing thread counts are preserved. |

The migration preserves users, memberships, ownership, tokens, feed identities and
published media; subsequent processing and retention still change media. Keep a
matching prior-image/database/media recovery point: an image-only downgrade to 1.x
after V2 database writes is unsupported. Optional separate audio storage does not
move existing audio until explicitly requested.

### Additions and fixes

- Refresh the README with compact, linked phone-sized screenshots of the current
  library, inline playback/summaries and timestamped classification report, with
  a removed ad expanded to show its reason and transcript. Use disposable demo
  data and the real report renderer. Present them in one compact horizontal image
  with contrasting borders and feature headings so the README does not stack the
  phone views. Reconcile V2 release notes and promotion
  evidence with the tested player build.
- Put normal Docker installation and source-build instructions before the
  optional installation wizard in the README and V2 release notes.

- Provide a self-contained HTML setup wizard with embedded scripts/styles and hash-based CSP, available from the repository and generated channel downloads; no local server or build tools are needed by users. Keep offline ZIP/agent packages available.
- Refocus the README on current features, NVIDIA CUDA transcription and a concise explanation of the three principal V2 changes. Detailed conversion behavior is recorded above and in the separate release/upgrade guides.
- Expand the README and V2 release/upgrade notes with the maintainer's cascade-removal rationale, explicit local speech impacts and other significant configuration/behavior changes. Record measured 1.16.0 versus V2 Docker image sizes and refresh promotion readiness, including the October 8 seam fix and remaining installer publication gate.

- Add in-page episode Play/Pause controls with a seekable progress bar and elapsed/
  total time. Only one episode plays at a time; published episodes also have a
  separate Download audio action that requests an immediate file download.

- Serve playback audio with an inline disposition and explicit downloads as attachments;
  filenames, RSS audio URLs and byte-range seeking remain supported.

- Fix generated podcast artwork in the dashboard, public Subscribe page and podcast details when the browser address differs from the configured public URL, using same-origin UI paths while preserving absolute RSS URLs and the existing CSP.
- Document stale NVIDIA CDI specifications after host driver/library updates, including automatic refresh and manual regeneration.

- Simplify Stats into preloaded My Pods/Library and Week/Month/Year/All time selectors, compact metric components, dated history/resource sections and collection-scoped admin resource totals.
- Move the processing-paused sidebar notice above the color-mode control so expanded Settings navigation stays together.

- Add admin-only Pause feed controls in Manage and bulk Content Removal, plus Pause all processing in System. Paused queues wait, running episodes finish and automatic episode cleanup stops; UI indicators leave published RSS titles unchanged.
- Split Unified Feed subscription actions into My Pods collection feeds and the existing global Library feed. Personal feeds use collection membership and enforce user-bound credentials when feed authentication is enabled.
- Add Stats navigation with current holdings and durable unique-episode history, UTC week/month/year filters and admin transcription/provider usage. Personal history records collection membership at processing time. See [pause, feeds and statistics](PROCESSING_CONTROLS.md) for migration and historical-data limits.

- Pin the Tailwind 3 build's selector parser to 7.1.6 and source-map-js to 1.2.2 to resolve blocking dependency advisories without changing generated CSS or broadening the existing braces audit exception.

- Preserve speech crossing transcription chunk seams and combine overlapping alternatives into one timestamped item. Recover nested overlaps in cached transcripts without retranscription or changing the saved source; keep invalid timestamps rejected and version classification caches for the new normalization.

- Apply the same inherited or per-podcast latest-episode window to RSS and YouTube, including zero and catch-up checks; remove the YouTube-only five-video initial cap. Existing queued jobs are not cancelled.
- Add global Podcast titles controls under Podcast defaults: prefix off with `PAR - ` and suffix on with `(ad free)`. Each supports up to 40 characters of single-line plain text, with disabled fields when off and a live example. Changes affect individual RSS channel names only and regenerate feeds on save.

- Fix separate-audio migration and playback for legacy Linux episode folders containing colons (including BBC and SoundCloud GUIDs). Failed batches can resume without renaming files or changing published URLs.

- Prepare a shorter launch README with key features, breaking-change rationale and the web wizard link; document the Pages deployment blocker and reconcile stale short-island guidance with the fixed 10-second policy.

- Keep podcast Save settings visible and disabled when unchanged; clarify show-specific classification guidance and align replacement-feed controls. Verify guidance reaches the model’s system prompt and invalidates classification caches.

- Fresh installs use three Whisper CPU threads; existing values are preserved. Dev, release and experimental Docker builds support a verified native AMD64 fallback when Buildx is unavailable.
- Add reviewed RSS source replacement with stable publication identities and GUID aliases; add durable, low-priority whole-show batches with pause/resume/cancel and explicit keep-whole-show retention. See [podcast operations](PODCAST_OPERATIONS.md).
- Compact Podcast settings, move owner/deletion controls inside, and add touch/keyboard subscription actions to library views. Refine settings alignment, top Save actions, expanded GPU/retention/resource sections, draft voice previews, immediate credential removal, editable prompt definitions and readable historical upgrade reports.

- Update pinned oauthlib to 4.0.0 and urllib3 to 2.8.0 to resolve the dependency advisories reported during the October 2 Dev build.
- Reject cross-origin management writes even when dashboard login is disabled, protecting local/trusted-network installs from cross-site form submissions.
- Address the Antigravity review: reject opaque browser origins, mark audio revisions published only after commit, defer deletion during storage migration, share duplicate feed identity across add/import paths, and fix light-theme settings contrast. See [review disposition](V2_ADVERSARIAL_REVIEW.md) for accepted findings and deferred proposals.

V2 intentionally makes breaking changes to remove legacy features with limited long-term value and reduce configuration/maintenance complexity. Affordable capable models and dedicated external routers reduce the value of maintaining PAR's own cascade. Affected installations need to review [V2_UPGRADE.md](V2_UPGRADE.md). Local transcription remains; former Piper installs are not silently moved to paid speech. [Draft release notes](V2_RELEASE_NOTES.md) include Joe's expanded reasoning recorded on 11 October and were accepted with his 2.0 release authorization on 11 October 2026.

- Add optional separate processed-audio storage, identity-checked mounts, stable playback URLs and a resumable admin migration with verified-copy cleanup and recovery CLI.

- Rewrite the GitHub README and reconcile active configuration, architecture, deployment, recovery and verification guides with V2; label superseded records as historical evidence.

- Import Pocket Casts/other OPML exports or newline-delimited feed lists with duplicate previews, selective import, per-feed retry and an API dry-run mode.
- Audit the API guide for V2, expose enforced scopes in OpenAPI, and package a portable PAR agent skill with each configurator deployment.

- Refine V2 settings explanations, section headings, GPU status, navigation icons and the mobile settings drawer. Move Unified Feed beside podcast search.
- Add speech model/voice dropdowns and metadata refresh, with documented/manual fallbacks where providers do not expose voice discovery.
- Fresh installs enable artwork badging and cut tones; other enhancements start off. Disable spoken additions until Voice is configured, preserving requested preferences.

- V2: timeline-only analysis with mandatory schema output, minimal JSON unwrapping, one model and one credential per provider; environment credentials win.
- Remove local Piper speech and exclusive dependencies, legacy classification/whitelist, model cascades and SponsorBlock integration. YouTube sources remain supported.
- Add OpenAI, OpenRouter and custom API speech alongside Gemini. Former local-speech installs continue core processing and show configuration guidance.
- Compact desktop/sidebar and mobile podcast rows, consistent settings controls, consolidated Users & access, one cut tone switch, and uploaded unified-feed artwork.
- Add an optional rerunnable setup wizard and browser-only Docker/Compose configurator with stable/dev Pages publication hooks after successful authorized Docker pushes.
- Backed-up v2 migration preserves published media, ownership, tokens and requested speech features; reports queued-job and configuration conversions. Ownership changes and whisper.cpp are deferred. Released as 2.0.0 after verification and approved promotion.

The entries below record their version/date at the time. They do not establish the currently deployed production version; older feature descriptions are superseded by V2 where noted above.

## 1.16.0 - 2026-09-27

- Add capability-validated CPU transcription precision settings while preserving CPU/float32 defaults and existing saved settings.
- Add a pinned, checksum-verified optional CUDA runtime installer under persistent storage; ordinary CPU images contain no CUDA libraries.
- Add experimental GPU setup through `CUDA_SETUP=true` or Transcription settings, isolated GPU inference, capability validation and visible CPU fallback. Real NVIDIA qualification on Linux and Windows Docker Desktop/WSL2 is required before production support.
- Record Linux RTX A4000 and L4 qualification. CUDA remains opt-in and experimental; Windows/WSL2 and Unraid coverage is incomplete. The documented chunk-boundary omissions/repetitions affect the existing shared CPU/GPU merger and are not fixed by this release. Existing installs remain CPU/float32.

## 1.15.0 - 2026-09-24

- Add a light/dark toggle to the shared header. Dark remains the default; the choice is saved only in this browser and shared across its tabs. Theme-aware colors cover dashboard and episode views, admin pages, public pages, dialogs and live updates.

- Add a System Settings download redirect limit (0–50, default 8) for RSS, audio and artwork, following [PR #29](https://github.com/jdcb4/podcast-ad-remover/pull/29). Preserve zero, per-hop URL protection and loop detection, with a backup-aware migration that retains existing contributor-build settings.

## 1.14.0 - 2026-09-21

- Allow eight validated download redirects, rejecting loops and a ninth redirect cleanly.
- Mark episodes with no retained audio as skipped/non-episodes without FFmpeg concatenation or automatic retries; exclude them from individual and unified feeds, including previously published reprocessing results.
- Add the opt-in Gemini free-tier checkbox, shared durable per-model request/token accounting, Pacific daily resets, provider-aware cooldowns and usage display. Exhausted models leave the effective cascade temporarily; jobs wait for the earliest eligible model without editing saved choices. Retain Dev's existing removal of the exact `gemini-3-flash` default.
- Simplify removal-tone settings to three enable switches using fixed Wooden notes. Remove in-app sound selection and previews; ignore legacy style values without deleting stored settings.

- Select Wooden notes as the default beginning, ending and middle-removal sounds; migrate the former Soft chime defaults without changing enable switches or other selected styles.


- Update Gemini, OpenAI, Anthropic and OpenRouter default cascades to the requested model lists; share runtime/UI defaults and migrate recognized old defaults once without replacing custom selections. Gemini speech defaults stay unchanged.
- Add opt-in global removal tones with separate beginning, middle and ending switches and sound selections. Ship six previewable original sound sets as tiny WAV files; insert cues only at removed content, without runtime synthesis or TTS dependencies.


- Show the fixed global Complete Timeline prompt template as read only in AI Prompt Rules, with category definitions arranged vertically at full width.
- Add opt-in Complete Timeline processing with editable categories, contextual editorial/non-editorial gaps, a combined episode summary, and a configurable short-island rule (10 seconds; 0 disables). Preserve substantive openings and conclusions. Reports separate model classifications from extra cuts; schema support is detected through requests and provider fallback stays within the configured provider. Tidy AI Prompt Rules with separate Complete Timeline/Legacy controls and an effective-prompt preview. Add a backward-compatible migration that keeps existing podcasts/jobs on Legacy and preserves custom prompts, whitelist settings and published audio. See `Documentation/COMPLETE_TIMELINE.md` for opt-in, cache reuse, backup and rollback.
- Accept valid podcast artwork served with the generic `application/octet-stream` content type. Keep download limits and image decoding checks, and preserve cached artwork when the response is not a valid image.
- Reduce badged podcast artwork to JPEG at quality 82, with a maximum edge of 1400px, contributed by [Paul McManus (@pmacca) in PR #22](https://github.com/jdcb4/podcast-ad-remover/pull/22). Keep cached PNG feed URLs working and retain the old image until the replacement path commits successfully. Save global subscription settings once after upgrading to regenerate existing artwork and feeds.
- Add administrator-managed unified-feed preferences for its name, description, podcast-name episode-title prefix, and external artwork URL, contributed by [Paul McManus (@pmacca) in PR #20](https://github.com/jdcb4/podcast-ad-remover/pull/20). Preserve the existing address and defaults, validate RSS-safe metadata, include authentication in the settings-page feed address, and explain unavailable HTTP artwork previews.
- Make `dev` the GitHub default and rename production `master` to `main`; align CI, release guards and Unraid template URLs. Require verification on both long-lived branches, clean up merged branches, and retain the abandoned local-LLM experiment under an archive tag.
- Render dates with known timezones in the viewer's browser-local timezone, contributed by [Paul McManus (@pmacca) in PR #21](https://github.com/jdcb4/podcast-ad-remover/pull/21). Preserve localization after dashboard view switches, browser history navigation, and episode pagination.
- Normalize new timestamp writes to naive UTC and fix feed-date ingest during daylight saving. Preserve historical login and processing times exactly; an additive migration tracks new UTC writes while older ambiguous values display "timezone unknown". See `Documentation/RECOVERY.md` for backup and rollback.
- Fixed a subscription with no episodes at all (e.g. just created, before its first feed poll) wrongly appearing under the dashboard's "Recently updated" filter.
- **API wire-format change:** queue and system-status responses use Z-suffixed ISO timestamps for known UTC instants. Historical `processed_at` values remain raw with `processed_at_is_utc=0`; clients must not guess their timezone. See the endpoint-specific contract in `Documentation/API.md` before updating parsers that expect bare database strings.
- The admin log viewer is unchanged: its timestamps come from the logging formatter, not the database.

## 1.13.0 - 2026-09-06

- Keep published-episode counts, previews and listen totals stable while replacement processing is queued, running, cancelled or failed.

- Honor explicit RSS API initial-download counts, including zero, and reject negative counts before creating a subscription.

- Pin the Python dependency set and Python/Deno image stages, audit Python packages in the standard gate, and ship offline container/backup/publication recovery commands.
- Bound standalone speech fallback requests and stop speech retries on authentication failures.
- Replace obsolete active audit/setup/security claims with current behavior; preserve historical audit evidence and remove unused wrappers without deleting legacy data.

- Share episode card rendering between initial pages and pagination; fix keyboard description expansion, mobile list layout and native confirmation dialogs. Cancellation consistently retains published audio; Ignore remains the file-removal action.

- Bound provider calls across automatic retries, disable hidden SDK retries, honor Retry-After, stop retrying authentication/billing failures, record provider usage, reserve scratch capacity, and reuse verified stage outputs after failures.

- Expose real worker heartbeat/scheduler status, supervise child failures, add a Docker readiness check, report container memory and cache storage scans. Honor the initial Whisper environment setting and validate the selected AI provider including keyless custom endpoints.

- Fix episode deletion, make settings and action menus keyboard accessible, label episode selection, paginate filters/search on the server, preserve newer search results, report action failures and support direct RSS URLs. Extract episode JavaScript and correct stored-audio/count labels.

- Use stable database IDs for new episode storage, fence every worker write by its claim, retain cancellation leases until acknowledgement, and enforce the global claim limit in one transaction.
- Stage replacement audio independently, preserve previous published files and GUIDs during failed reprocessing, validate source fingerprints before transcript reuse, and publish measured output duration.
- Atomically replace serialized RSS snapshots and retain completed audio with a durable feed-publication retry flag when feed writing fails. Existing artifact paths remain readable.

- Validate every feed, artwork and RSS audio redirect before connecting; pin public IPs in restricted mode and recheck disk space during streaming.

- Reject invalid AI segmentation responses instead of publishing them as no-ads results, and encode non-MP3 sources correctly when no cuts are needed.

- Enforce owner/admin episode permissions, fix library membership responses, return deliberate 403 responses, and attribute audio listens by full path.

- Reject known session-secret placeholders and honor Compose environment values.

- Create integrity-checked SQLite snapshots before migrations and for dry runs, including committed WAL data; add a backup CLI and recovery runbook.
- Escape generated report text and sandbox legacy reports.

- Reject episode cleanup paths that resolve to storage roots, subscription roots or filesystem aliases.

## 1.12.0 - 2026-08-11

- Isolated deterministic AI-provider tests from workstation credential fallbacks so release verification cannot change retry behavior or expose configured keys in assertion output.
- Added administrator-only bulk subscription deletion with an explicit permanent-file-removal warning and the existing durable, retryable cleanup workflow; confirmed actions explicitly target the deletion endpoint instead of falling back to a no-op bulk-settings update, and content-derived static-asset URLs prevent Cloudflare from serving obsolete dashboard JavaScript after deployment.
- Fixed the My Podcasts/Library **Select all** checkbox after in-place view changes by binding it through the stable document and resolving the current results control dynamically.
- Added public YouTube channel and explicit-playlist subscriptions with bounded discovery, pinned audio-only yt-dlp/Deno extraction, native-format pipeline input, canonical deduplication, and discovery-based YouTube retention.
- Added read-only SponsorBlock timestamp merging with report provenance behind `SPONSORBLOCK_ENABLED=false`, including fail-open behavior and licence documentation.
- Made `dev` the primary integration branch, reserved `master` for explicitly approved production promotions, and added traceable Docker Dev builds tagged `dev` and `dev-<git-sha>`.
- Updated the frontend dependency lock to resolve the high-severity `nanoid` audit advisory.
- Added `PROCESSOR_ENABLED=false` for isolated Dev clones that need normal startup and migration checks without background polling or episode processing.

## 1.11.0 - 2026-07-28

- Made the mobile dashboard more compact, reduced feed subscription choices to Direct link and a generic “Use your favourite app” workflow, and deemphasized the unified feed.
- Limited the visible processing queue to roughly three items and replaced scheduled whole-page reloads with a queue-only JSON refresh plus an explicit full-refresh fallback.
- Made My Podcasts and Library switch in place while preserving dashboard search, filters, sorting, display mode, and scroll position; ordinary links remain as progressive-enhancement fallbacks.
- Fixed inherited podcast controls to display their current effective global values while preserving stored overrides for restoration, with regression coverage proving repository reads, feed discovery, and cleanup use updated global retention.

## 1.10.0 - 2026-07-25

- Added four explicit per-podcast inheritance groups for content removal, retention, default features, and custom instructions. New podcasts inherit all groups; migration preserves existing explicit values except blank or NULL custom instructions, which now inherit.
- Added an optional inherited or per-podcast ad-free artwork badge with validated source-image fetching, cached generated artwork, and RSS/dashboard integration.
- Added a compact subscription table with settings-source indicators and permission-checked, atomic bulk updates for processing settings, retention, instructions, and admin ownership.
- Preserved dashboard view, filters, sort order, and scroll position when adding or removing podcasts from a user's Library.

## 1.9.0 - 2026-07-24

- Added an opt-in custom OpenAI-compatible text-analysis provider with arbitrary API base URL/model slugs, keyed or keyless endpoint support, strict URL validation, separate credentials, and Docker networking guidance.
- Prevented saved AI credentials from being rendered back into admin forms and made AI settings updates section-specific so saving one page cannot reset another.
- Published the archived local-model transcript-chunking research report and exact interval comparisons; the unreliable chunking implementation remains experimental and is not included in the production application.
- Excluded local benchmark workspaces and agent attachments from Docker build contexts so development-only transcripts and artifacts cannot enter release images.

## 1.8.0 - 2026-07-22

- Fixed subscription deletion during active processing by atomically deactivating the podcast, cancelling queued work, waiting a bounded time for running workers to acknowledge cancellation, and deferring retryable file cleanup when a worker is still active.
- Moved subscription file and feed cleanup off the FastAPI event loop, prevented new episode claims after deletion starts, and regenerated the unified feed once after successful cleanup.
- Added durable subscription-deletion state and regression coverage for concurrent deletion, route responsiveness, bounded waits, cleanup failures, retries, and idempotent repeated deletion.

## 1.7.2 - 2026-07-18

- Fixed feed processing so malformed non-numeric podcast enclosure lengths are treated as unknown instead of aborting the feed, with regression coverage for feed parsing and episode discovery.

## 1.7.1 - 2026-07-13

- Fixed generated RSS episode descriptions so source HTML is emitted in genuine CDATA sections and formatting and links render correctly across podcast clients instead of appearing as literal tags.

## 1.7.0 - 2026-06-18

- Added direct admin user creation from User Management.
- Changed new AI API token creation to require selecting the dashboard user the token acts as, while allowing linked tokens to browse the global library and limiting non-admin management actions to podcasts owned by that user.
- Added `scripts/link_api_token_user.py` to list and link existing API tokens to users without recreating the token.

## 1.6.1 - 2026-06-17

- Fixed AI API subscription creation so valid HTTP/HTTPS feed URLs are accepted instead of treated as validation errors.
- Made the AI API OpenAPI endpoint generate its schema directly from the v1 router so `/api/v1/openapi.json` includes all v1 paths.
- Expanded the AI API documentation into a user guide with workflows, endpoint behavior, request bodies, and response examples.

## 1.6.0 - 2026-06-17

- Added an optional token-protected AI REST API under `/api/v1`, with scoped admin-managed tokens, SQLite-backed rate limits, OpenAPI discovery, and System Settings controls.

## 1.5.2 - 2026-06-14

- Fixed the feed instruction page copy button so it reports success only after a confirmed clipboard write and shows manual copy guidance when browsers block automatic copying.

## 1.5.1 - 2026-06-14

- Added a Direct link subscription option beside the podcast-client app links while keeping the existing RSS feed link.
- Centralized podcast-client subscription link generation, fixed URL encoding for tokenized feeds, and moved lower-confidence app schemes to local best-effort instruction pages.

## 1.5.0 - 2026-06-14

- Fixed GitHub Actions verification by installing the async pytest plugin in CI and updating the workflow to Node 24-compatible GitHub action versions.
- Added admin podcast owner reassignment from the podcast detail page.

## 1.4.1 - 2026-06-13

- Added queue self-repair, FFmpeg operation timeouts, and running-job heartbeats so missing job rows, stuck audio operations, or orphaned running jobs do not hold the processing queue indefinitely.

## 1.4.0 - 2026-06-12

- Split Admin AI Configuration into separate Transcription, Voice and TTS, and Text Analysis pages under a new AI Settings sidebar group.
- Reorganized admin navigation into AI Settings, Podcast Preferences, System, and User Management groups.
- Moved Whitelist Mode from System Settings to Global Settings.
- Fixed manual downloads so they create durable queue jobs immediately instead of only changing episode status to `pending`.
- Changed Processing Queue cancellation to remove queued/running work without deleting or ignoring the episode.
- Added optional Gemini TTS for spoken title intros and audio summaries, with selectable Piper/Gemini providers, Gemini voices, and a dedicated Gemini TTS fallback cascade.
- Tidied root maintenance files by removing obsolete alternate-agent pointers and legacy shell helpers, moving the Unraid template under `Documentation/unraid/`, and fixing the GitHub Actions verification trigger.
- Added optional Apprise-backed admin notifications for access requests, new podcasts, completed episodes, and breaking processing errors.
- Split the overloaded admin access page into User Management, Access Requests, and Feed Access pages, and fixed admin user deletion from the UI.
- Compact admin user/login timestamps and adjust user tables/cards to avoid default horizontal scrolling.
- Changed access requests so users choose a password during the request; the app stores only the hash and admins no longer need to send temporary passwords.
- Added a global podcast library plus per-user "My Podcasts" membership without duplicating podcast rows.
- Added podcast ownership rules: admins can change any podcast settings, owners can change settings for podcasts they added, and only admins can delete the global podcast/files.
- Added admin-visible per-podcast library-user counts alongside existing total play counts.
- Split Piper TTS into an optional Docker dependency layer while keeping it enabled for default builds.
- Added an experimental no-TTS `linux/arm64` Docker build command for Apple Silicon / ARM testing.
- Refreshed the README to match the current app state and added current UI screenshots.
- Updated agent-maintenance guidance to list relevant root and `Documentation/` guidance files, require documentation updates alongside changes, and prefer commits after significant verified changes.
- Updated the default Gemini and OpenRouter Gemini fallback cascades to the current Flash/Lite order.
- Documented current Gemini free-tier RPM, TPM, and RPD limits in the README and environment documentation.
- Added a shared in-app toast and confirmation dialog system and replaced browser-native alert, confirm, and prompt popups in the web UI.
- Added a toggleable public read-only subscription page at `/subscribe`.
- Added backup-aware formal migration scaffolding and a durable SQLite jobs table.
- Added a migration dry-run helper for validating startup migrations against a copied `podcasts.db`.
- Added hashed feed tokens for protected podcast feed/audio links, while keeping Basic Auth and legacy `auth` links compatible.
- Added UI warnings that protected feed URLs containing generated tokens are bearer secrets until revoked.
- URL-encoded injected feed access parameters in RSS enclosure URLs and shared the logic between individual and unified feeds.
- Added atomic job claiming for the processor queue.
- Added an operation dashboard to the admin queue with active job, disk, memory/load, feed check, and retry state.
- Added live queue status polling through `/api/queue/status`.
- Added feed fetch and episode download guardrails for timeouts, size limits, content type, private URL policy, and free disk space.
- Added direct regression coverage for episode download size, content-type, and free-space response validation.
- Added private-network validation for final feed and episode download URLs after redirects when hardened URL policy is enabled.
- Added initial pytest coverage for migrations, job claiming, feed tokens, and URL guardrails.
- Added a setup checklist to System Settings with admin-account creation, base URL, subscribe page, and unified feed checks.
- Added migration backup tests for fresh and existing database initialization.
- Added synthetic legacy database migration coverage for preserving existing subscriptions, settings, episodes, and queued work.
- Added feed parsing and feed-size guardrail tests using deterministic sample RSS and fake HTTP streams.
- Fixed API subscription creation to handle feed descriptions returned by `FeedManager.parse_feed()`.
- Aligned the `Episode` model with retry, manual-download, and listen-count columns already present in the SQLite schema.
- Reduced the production Docker image by removing unused PyTorch packages and excluding local development artifacts.
- Added a production Docker Compose file that uses the published image and only mounts `/data`.
- Added a resource audit with runtime measurement commands and follow-up recommendations.
- Added optional resource tuning for Whisper CPU threads, FFmpeg threads, and unloading Whisper after the queue empties.
- Fixed fresh Docker installs so the public app URL is not auto-set to the container's internal IP address.
- Updated default OpenRouter models to cheaper Gemini flash/lite options.
- Hardened ad-detection response parsing so malformed model rows are skipped instead of crashing processing.
- Hardened audio segment keep-window calculation so overlapping, unsorted, out-of-range, or malformed remove segments are normalized before FFmpeg filtering.
- Extracted and tested processor ad-segment post-processing, including whitelist inversion and close-gap merging.
- Added a non-release Docker helper for publishing experimental tags without touching `latest`.
- Refactored direct Gemini access onto the OpenAI-compatible provider path and removed the `google-genai` runtime dependency.
- Updated Pydantic model/settings configuration to the v2 style, removing class-based config deprecation warnings.
- Escaped markdown summary rendering before applying the supported formatting subset.
- Escaped dynamic podcast search results and lazy-loaded episode card fields before inserting client-rendered HTML.
- Escaped dynamic AI model names, log lines, and prompt alerts before client-side HTML insertion.
- Added `TRUST_PROXY_HEADERS` so reverse-proxy deployments can explicitly opt into forwarded client IP headers.
- Added CIDR support to the IP allowlist while preserving exact IP entries.
- Stopped storing dashboard plaintext passwords in signed session cookies; feed links use generated tokens instead.
- New standalone feed Basic Auth passwords are now stored as bcrypt hashes while legacy plain-text settings remain accepted.
- Added admin visibility and revocation for active feed tokens.
- Added route-level admin dependencies to sensitive management endpoints as defense in depth beyond middleware.
- Added same-origin Origin/Referer checks for authenticated mutating management requests.
- Restricted System Settings `redirect_to` targets to local app paths.
- Added route-level auth dependencies to podcast-management API endpoints as defense in depth beyond middleware.
- Added startup validation and regression coverage so dashboard or feed authentication cannot run with the default session secret.
- Added System Settings warnings and form guards so dashboard or feed authentication cannot be enabled from the UI while `SESSION_SECRET_KEY` is still the default.
- Added a setup checklist warning when authentication is enabled on an HTTPS base URL while `COOKIE_SECURE=false`.
- Added behavior coverage for the intended split between authenticated management pages, public subscribe pages, and optional feed/audio authentication.
- Added middleware coverage for protected feed tokens, revoked-token rejection, and hashed standalone feed Basic Auth.
- Moved template filters into a standalone module, removed the router-local duplicate, and added regression coverage for escaped AI summary markdown rendering.
- Moved completed-episode RSS queries into `EpisodeRepository` and added regression coverage for ordering and subscription metadata.
- Extracted RSS feed base-URL selection into a shared helper while preserving LAN fallback behavior.
- Fixed npm audit findings for frontend build dependencies.
- Added `npm audit --audit-level=moderate` to the standard verification gate.
- Changed `npm test` to run the standard verification gate.
- Added GitHub Actions verification for pull requests and pushes to `master`/`audit-work`.
- Added explicit pytest-asyncio loop-scope configuration and refreshed Browserslist metadata used by the CSS build.
- Removed redundant whole-file `app.log` cleanup; log size is handled by rotating log handlers.
- Applied the same WAL and busy-timeout SQLite connection settings during startup migrations and runtime access.
- Added recovery for stale running processor jobs so interrupted workers do not permanently consume queue capacity.
- Downloaded episodes now write to a partial file and atomically move into place after completion to avoid treating interrupted downloads as valid audio.
- Added stale temporary processor artifact cleanup for old `.part` and `.tmp.mp3` files.
- Added containment checks before removing episode artifact directories.
- Resolved audio request paths inside podcast storage before file existence checks to prevent outside-path probing.
- Added per-category storage reporting for podcast files, models, feeds, database, backups, and logs.
- Hardened RSS CDATA description serialization, including descriptions containing `]]>`.
- Made feed authentication fail closed when enabled without credentials.
- Added an explicit System Settings error when standalone feed authentication is enabled without a username and password.
- Applied the IP allowlist before public feed/audio/subscribe route bypasses.
- Clarified feed protection as an optional podcast subscription security mode.
- Clarified destructive episode and subscription action labels.
- Removed a duplicate unreachable `raise` from audio prepending error handling.

## 1.3.1 - 2026-06-09

- Fixed `TemplateResponse` compatibility with modern FastAPI and Starlette releases.
- Fixed the Admin Queue context regression so the recently processed section renders again.
- Fixed the AI test connection response shape to match the admin UI expectations.
- Fixed dashboard AI configuration detection for the plural `gemini_api_keys` setting.
- Fixed `get_app_base_url()` usage in admin access routes.
- Added project maintenance docs for versioning, verification, naming, roadmap, decisions, and agent guidance.
- Added repeatable verification and Docker build/publish helper scripts.
- Updated release metadata to use `jdcb4/podcast-ad-remover` and MIT licensing.

## 1.3.0 - 2026-03-06

- Normalized the previous `1.3` release label to SemVer `1.3.0`.
- Added whitelist processing mode.
- Improved subprocess handling for non-ASCII paths and output.

### Build verification exception — 2026-10-03
- Explicitly approved, visible exception for build-only braces advisory GHSA-vfj7-8cjw-p6xm; other advisories remain blocking. See SECURITY.md.

### Compact settings follow-up — 2026-10-03
- Four-column desktop podcast settings with responsive stacking, aligned GPU status label/value rows, and content-sized prompt editors with tighter heading spacing.

### Podcast settings navigation — 2026-10-03
- Replace the expanded settings grid with desktop tabs and mobile accordions, inherited-setting summaries, and a draft-only save bar. Preserve form submission, timing inheritance and separate management actions.

### Simplified podcast controls — 2026-10-03
- Desktop tabs expose all controls in three Processing/Manage columns; mobile retains only section-level accordions. Inheritance disables rather than hides controls. Archive processing moves to Manage.
- Retained-island timing is fixed at 10 seconds for new processing; remove its UI controls and reject alternate API/form values. Existing queued snapshots remain frozen.
