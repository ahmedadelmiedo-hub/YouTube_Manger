# File 71 publisher (live)

Publishes one short Arabic video per day to the «الملف 71» (AlMalaf71) YouTube channel, each covering a closed, documented case.

## How it runs

- `.github/workflows/file71-publish.yml` runs daily at 18:00 UTC (20:00 Cairo). Scheduled runs publish only when the repo variable `FILE71_ENABLED` is `true`; they upload as `public` unless the repo variable `PRIVACY_STATUS` overrides it.
- Manual runs (`workflow_dispatch`) are dry runs by default (`dry_run=true`); set `dry_run=false` and pick `privacy` (unlisted / private / public) for a real manual upload.
- Pushes to the `file71-engine` branch that touch `f71/**` build three preview videos (topics 0-2) as dry runs and never upload.
- Every run keeps its preview files as workflow artifacts for 3 days.

## Files

- `topics.json`: playlists, the case queue, and content rules.
- `history.json`: published cases; a case is recorded only after a successful upload.
- `scripts/`: generator, renderer and uploader (engine ported from KIDS_FACTORY).

## Content rules (from `topics.json`)

Closed and documented cases only; never name unconvicted people; public sources in the description; no real photos of people; 60-90 seconds with the hook in the first 3 seconds; one real upload per day.

## Setup

Secrets: `GEMINI_API_KEY`, `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` (for the File 71 channel). Variable: `FILE71_ENABLED=true`.
