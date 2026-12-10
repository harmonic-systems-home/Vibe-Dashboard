# Vibe Dashboard

A development activity dashboard that visualizes commit history, lines of code, language distribution, and releases across GitHub repositories.

## Deployment

The dashboard is deployed via **GitHub Pages** with automated daily updates via **GitHub Actions**.

### GitHub Actions Workflow

The workflow (`.github/workflows/update-dashboard.yml`) runs:
- **On push to main branch**, which includes the nightly Claude stats push
  at ~02:00 Pacific (its commit has no `[skip ci]` on purpose). That push is
  what refreshes the dashboard overnight.
- **Daily cron at 7 AM UTC**, as a fallback for nights the Mac is off. GitHub
  defers scheduled runs heavily (10+ hours by late Nov 2026), so it only
  lands mid-morning Pacific.
- **Manually via workflow_dispatch**

The workflow:
1. Clones all non-archived repos across the personal account and the two orgs (Rick-Wilson, bridge-craftwork, harmonic-systems-home); forks are cloned but flagged so their LOC is excluded
2. Installs tokei for lines of code counting
3. Runs `fetch_github_data.py` to generate `dashboard_data.json`
4. Runs `fetch_issues.py` to generate `issues_data.json` (open/closed issues from public repos)
5. Runs `fetch_app_status.py` (Apps tab) and `build_portfolio_summary.py` to generate `portfolio_summary.json`
6. Commits and pushes the updated JSON files

### Live URL

The dashboard is served from the harmonic-systems-home org (the repo moved
there from Rick-Wilson):
`https://harmonic-systems-home.github.io/Vibe-Dashboard/`

## Running Locally

### Prerequisites

- Python 3.x
- tokei (for LOC counting): `brew install tokei` or `cargo install tokei`

### Quick Start

1. **Install dependencies:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install python-dateutil requests
   ```

2. **Generate dashboard data:**
   ```bash
   python fetch_github_data.py --local --path /path/to/your/repos --owner YourGitHubUsername --author "Your Name"
   ```

3. **Start local server:**
   ```bash
   python3 -m http.server 8000
   ```

4. **Open in browser:**
   http://localhost:8000

### Script Options

```bash
python fetch_github_data.py --local --path /path/to/repos    # Scan local repos
python fetch_github_data.py --user username                   # Fetch via GitHub API
python fetch_github_data.py --repos owner/repo1 owner/repo2   # Specific repos

# Filters (for local mode)
--author "Name"     # Filter commits by author
--owner username    # Only repos owned by this user
--output file.json  # Output file (default: dashboard_data.json)

# Keeping generated files out of the LOC count (both flags are per-repo and
# are also understood by accumulate_loc_history.py, which must get the same
# flags or the growth chart and the totals will disagree)
--exclude-dir  "repo:path"              # drop a whole directory
--exclude-glob "repo:probes/**/*.toml"  # drop only matching files, so other
                                        # source in that directory still counts
```

### Issues Data

The Issues tab needs `issues_data.json`, which comes from the GitHub API (git
clones carry no issue data):

```bash
export GITHUB_TOKEN=$(gh auth token)
python fetch_issues.py --owners Rick-Wilson bridge-craftwork harmonic-systems-home
```

Public, non-archived repos only. By default it is further restricted to the
repos already in `dashboard_data.json` so the tab matches the rest of the
dashboard; pass `--dashboard-data ''` to scan every public repo instead, or
`--include-private` / `--include-archived` to widen the net.

Repos named with `--repos` are always scanned, even outside that scope. When a
repo comes in that way it is marked `"external": true` in `issues_data.json` —
it is someone else's work, so the Issues tab shows an "Include others' repos"
checkbox that filters those out of every count, chart and row. The choice is
remembered in `localStorage`, defaulting to included.

## Data Sources

- **Issues**: GitHub REST API, public repos only, scoped to the repos in `dashboard_data.json`
- **Commits**: Extracted from git log
- **Lines of Code**: Counted by tokei (excludes HTML)
- **Releases**: Git tags with dates
- **Language Distribution**: From tokei analysis

## Key Files

- `index.html` - Dashboard UI (single-page app)
- `fetch_github_data.py` - Data collection script
- `dashboard_data.json` - Generated data file
- `fetch_issues.py` - Issues tab: pulls open/closed issues from the public repos of each owner (needs `GITHUB_TOKEN`)
- `issues_data.json` - Generated Issues tab data
- `fetch_app_status.py` - Apps tab: scans repos for Xcode projects + pulls live App Store Connect status (needs `ASC_*` secrets)
- `apps_data.json` - Generated Apps tab data
- `APP_MANIFEST.md` - `.dashboard-app.json` schema for per-app-repo planning breadcrumbs
- `portfolio_notes.json` - Curated per-repo notes (description, area, kind, depends_on, docs, next_steps, priority, status override) plus a portfolio overview/priorities
- `build_portfolio_summary.py` - Merges the notes with the generated data into `portfolio_summary.json`
- `portfolio_summary.json` - Small, non-time-series overview of every repo, for planning assistants (ChatGPT reads it)
- `.github/workflows/update-dashboard.yml` - Automation workflow

## Portfolio summary

`portfolio_summary.json` is the entry point for an outside planning assistant
that can't read the repos themselves. Only `portfolio_notes.json` is
hand-maintained; the summary is regenerated by the workflow every run.

- A repo with no entry in the notes falls back to its GitHub description and
  is marked `"description_source": "github"`. When a new repo shows up, add an
  entry (read its README/CLAUDE.md and write 2-4 concrete sentences).
- `status` is derived from the last commit unless the notes set one.
  `priority` and the top-level `priorities` are Rick's to set; don't invent them.
- `next_steps` must come from plans written in the repo or from Rick, never
  inferred.
- The site is public. Private repos carry only `area`, `kind`, `tech` and
  `depends_on` in the notes; their description, status note, docs and next
  steps are withheld (published as `""` / `"description_source": "withheld"`)
  until Rick decides what to say. Drafts for them are in
  `portfolio_notes_private_drafts.json`, which is gitignored and exists only
  on Rick's Mac. Don't move draft text into the notes without his say-so. The builder publishes commit subjects for public repos
  only, and needs `GITHUB_TOKEN` to know which those are (without it every
  repo counts as private).

Locally: `GITHUB_TOKEN=$(gh auth token) python build_portfolio_summary.py --path ..`

## Nightly Claude stats (launchd, `jobs/`)

`com.rick.update-claude-stats` runs `update_claude_stats.sh` at 02:00, which
regenerates `claude_stats.json` from `~/.claude` and commits and pushes it.

This repo lives on the Express (`/Volumes/Express2T`), and macOS won't let a
launchd job read an external volume without Full Disk Access. So the job runs
in **its own clone** on the internal SSD,
`~/Library/Application Support/launchd-jobs/Vibe-Dashboard/`, which pulls
`origin/main` every run. Consequences:

- Changes to `update_claude_stats.sh` / `parse_claude_stats.py` reach the job
  only once **pushed**.
- After changing `jobs/launchd/`, run [`jobs/deploy.sh`](jobs/deploy.sh). It
  also recreates the clone if it's missing.
- Pull here to see the job's commits; it pushes `claude_stats.json` nightly.
- Each run resets the clone to `origin/main` before regenerating, so a failed
  run can't wedge later ones. Avoid hand-editing `claude_stats.json` here
  unless the change should be carried forward (the parser treats the
  published copy as its history floor).
- Its push triggers the dashboard workflow, so a failed job also means a
  late dashboard. Log: `/tmp/update-claude-stats.log`.
