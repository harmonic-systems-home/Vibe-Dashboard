#!/usr/bin/env python3
"""Build portfolio_summary.json: a small, non-time-series overview of every repo.

It is meant for planning assistants (and people) who need to understand the
whole portfolio without reading the large time-series files. It merges:

  * portfolio_notes.json  - hand/Claude-curated: descriptions, area, deps,
                            docs, next steps, priority, status overrides
  * dashboard_data.json   - URLs, language, LOC, commit counts, last commit,
                            releases
  * issues_data.json      - open issue counts/titles, recently closed issues
  * apps_data.json        - App Store / TestFlight status for app repos
  * ./repos (optional)    - recent commit subjects, via --path, for PUBLIC
                            repos only (private repos get counts, not text)

Usage:
  python build_portfolio_summary.py                       # data files only
  python build_portfolio_summary.py --path ./repos        # + recent commits
  GITHUB_TOKEN=... python build_portfolio_summary.py --path ./repos
      (token is used only to look up which repos are public)
"""

import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

import requests

RECENT_DAYS = 30
MAX_COMMITS = 8
MAX_ISSUES = 5

STATUS_RULES = [  # (max days since last commit, status)
    (14, "active"),
    (60, "recent"),
    (365, "dormant"),
]

SKIP_SUBJECT = re.compile(
    r"^(Merge (pull request|branch|remote)|Update dashboard data|Update claude stats|"
    r"Bump |chore\(deps\)|wip$)",
    re.IGNORECASE,
)

AREA_LABELS = {
    "bridge-platform": "Bridge: online play platform and services",
    "bridge-bidding": "Bridge: bidding engines, conventions and convention cards",
    "bridge-teaching": "Bridge: lessons, classroom and teaching material",
    "bridge-tools": "Bridge: dealing, parsing, solving, formats and analysis",
    "bridge-web": "Bridge: club and business websites",
    "home": "Home automation and house projects",
    "astronomy": "Astronomy",
    "personal": "Personal and family",
    "apps": "Standalone apps",
    "dev-tools": "Developer tooling",
}


def load(path, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def parse_dt(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def days_since(dt, now):
    return None if dt is None else (now - dt).days


def derive_status(days):
    if days is None:
        return "unknown"
    for limit, status in STATUS_RULES:
        if days <= limit:
            return status
    return "inactive"


def fetch_visibility(owners, token):
    """{full_name: 'public'|'private'} from the GitHub API; {} without a token."""
    if not token:
        return {}
    out = {}
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}",
                      "Accept": "application/vnd.github+json"})
    for owner in owners:
        for kind in ("orgs", "users"):
            url = f"https://api.github.com/{kind}/{owner}/repos?per_page=100&type=all"
            r = s.get(url)
            if r.status_code == 404:
                continue
            while True:
                r.raise_for_status()
                for repo in r.json():
                    out[repo["full_name"]] = "private" if repo["private"] else "public"
                nxt = r.links.get("next", {}).get("url")
                if not nxt:
                    break
                r = s.get(nxt)
            break
    # Personal account: /users/X/repos omits private repos; /user/repos has them.
    r = s.get("https://api.github.com/user/repos?per_page=100&affiliation=owner")
    while r.ok:
        for repo in r.json():
            out[repo["full_name"]] = "private" if repo["private"] else "public"
        nxt = r.links.get("next", {}).get("url")
        if not nxt:
            break
        r = s.get(nxt)
    return out


def recent_commit_subjects(repo_dir, author, since_days):
    if not repo_dir or not os.path.isdir(os.path.join(repo_dir, ".git")):
        return None
    cmd = ["git", "-C", repo_dir, "log", f"--since={since_days}.days",
           "--no-merges", "--format=%as\t%s"]
    if author:
        cmd.append(f"--author={author}")
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    except subprocess.CalledProcessError:
        return None
    seen, rows = set(), []
    for line in out.splitlines():
        date, _, subject = line.partition("\t")
        subject = subject.strip()
        if not subject or SKIP_SUBJECT.search(subject) or subject in seen:
            continue
        seen.add(subject)
        rows.append({"date": date, "subject": subject})
    return rows


def find_repo_dir(base, name):
    if not base:
        return None
    direct = os.path.join(base, name)
    if os.path.isdir(direct):
        return direct
    lower = name.lower()
    for entry in os.listdir(base):
        if entry.lower() == lower:
            return os.path.join(base, entry)
    return None


def commits_in_window(history, now, days):
    cutoff = (now - timedelta(days=days)).date().isoformat()
    return sum(d.get("commits", 0) for d in history or [] if d.get("date", "") >= cutoff)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dashboard-data", default="dashboard_data.json")
    ap.add_argument("--issues-data", default="issues_data.json")
    ap.add_argument("--apps-data", default="apps_data.json")
    ap.add_argument("--notes", default="portfolio_notes.json")
    ap.add_argument("--path", help="directory of cloned repos, for recent commit subjects")
    ap.add_argument("--author", default="Rick Wilson",
                    help="only count commit subjects by this author")
    ap.add_argument("--owners", nargs="+",
                    default=["Rick-Wilson", "bridge-craftwork", "harmonic-systems-home"])
    ap.add_argument("--output", default="portfolio_summary.json")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    dash = load(args.dashboard_data, {})
    issues = load(args.issues_data, {})
    apps = load(args.apps_data, {})
    notes = load(args.notes, {})
    repo_notes = notes.get("repos", {})

    visibility = fetch_visibility(args.owners, os.environ.get("GITHUB_TOKEN"))
    for full_name, n in repo_notes.items():  # notes can pin visibility offline
        if n.get("visibility") and full_name not in visibility:
            visibility[full_name] = n["visibility"]

    issues_by_repo = {}
    for i in issues.get("issues", []):
        issues_by_repo.setdefault(i["full_name"], []).append(i)

    apps_by_repo = {}
    for a in apps.get("apps", []):
        apps_by_repo.setdefault(a["full_name"], []).append({
            "name": a.get("name"),
            "platforms": a.get("platforms"),
            "version": a.get("version"),
            "status": (a.get("status") or {}).get("label"),
        })

    releases_by_repo = {}
    for r in dash.get("releases", []):
        releases_by_repo.setdefault(r["repo"], []).append(r)

    recent_cutoff = now - timedelta(days=RECENT_DAYS)
    repos = []
    for p in dash.get("projects", []):
        full = p["full_name"]
        n = repo_notes.get(full, {})
        last = parse_dt(p.get("last_commit"))
        age = days_since(last, now)
        vis = visibility.get(full, "unknown")
        is_public = vis == "public"

        loc_total = sum((p.get("loc") or {}).values())
        top_langs = sorted((p.get("loc") or {}).items(), key=lambda kv: -kv[1])[:3]

        rels = sorted(releases_by_repo.get(p["name"], []) or p.get("releases", []),
                      key=lambda r: r.get("date", ""), reverse=True)
        latest_release = ({"tag": rels[0]["tag"], "date": rels[0]["date"][:10]}
                          if rels else None)

        repo_issues = issues_by_repo.get(full, [])
        open_issues = sorted([i for i in repo_issues if i["state"] == "open"],
                             key=lambda i: i["created_at"], reverse=True)
        closed_recent = sorted(
            [i for i in repo_issues if i["state"] == "closed"
             and (parse_dt(i.get("closed_at")) or now) >= recent_cutoff],
            key=lambda i: i["closed_at"], reverse=True)

        accomplishments = {}
        if closed_recent:
            accomplishments["issues_closed"] = [
                {"date": i["closed_at"][:10], "title": i["title"], "url": i["url"]}
                for i in closed_recent[:MAX_ISSUES]]
        recent_rels = [r for r in rels if (parse_dt(r.get("date")) or now) >= recent_cutoff]
        if recent_rels:
            accomplishments["releases"] = [
                {"tag": r["tag"], "date": r["date"][:10]} for r in recent_rels[:5]]
        commits = recent_commit_subjects(find_repo_dir(args.path, p["name"]),
                                         args.author, RECENT_DAYS)
        if commits:
            if is_public:
                accomplishments["commits"] = commits[:MAX_COMMITS]
            else:  # private repo: don't publish commit text
                accomplishments["commit_count"] = len(commits)

        description = n.get("description")
        if description:
            source = "curated"
        elif vis == "public":
            description, source = p.get("description") or "", "github"
        else:  # private/unknown: publish nothing until a curated one is written
            description, source = "", "withheld"
        entry = {
            "name": p["name"],
            "full_name": full,
            "url": p.get("url"),
            "visibility": vis,
            "description": description,
            "description_source": source,
            "area": n.get("area"),
            "kind": n.get("kind"),
            "tech": n.get("tech") or p.get("language"),
            "status": n.get("status") or derive_status(age),
            "status_note": n.get("status_note"),
            "priority": n.get("priority"),
            "is_fork": p.get("is_fork", False),
            "activity": {
                "last_commit": p["last_commit"][:10] if p.get("last_commit") else None,
                "days_since_last_commit": age,
                "commits_last_30_days": commits_in_window(p.get("commit_history"), now, 30),
                "commits_total": p.get("commits"),
                "loc": loc_total,
                "top_languages": [lang for lang, _ in top_langs],
                "latest_release": latest_release,
            },
            "open_issues": {
                "count": len(open_issues),
                "newest": [{"number": i["number"], "title": i["title"], "url": i["url"]}
                           for i in open_issues[:MAX_ISSUES]],
            } if repo_issues else None,
            "apps": apps_by_repo.get(full),
            "depends_on": n.get("depends_on", []),
            "used_by": [],
            "recent_accomplishments": accomplishments or None,
            "next_steps": n.get("next_steps", []),
            "docs": [{"path": d, "url": f"{p['url']}/blob/HEAD/{d}"} if is_public
                     else {"path": d} for d in n.get("docs", [])],
        }
        if n.get("sensitive"):
            entry["sensitive"] = True
        repos.append({k: v for k, v in entry.items() if v not in (None, [], {})
                      or k in ("description", "depends_on", "next_steps")})

    # Reverse dependency edges.
    by_full = {r["full_name"]: r for r in repos}
    for r in repos:
        for dep in r.get("depends_on", []):
            if dep in by_full:
                by_full[dep].setdefault("used_by", []).append(r["full_name"])

    repos.sort(key=lambda r: (r.get("area") or "zz", r["name"].lower()))

    areas = {}
    for r in repos:
        areas.setdefault(r.get("area") or "uncategorized", []).append(r["name"])

    focus = sorted((r for r in repos if r["activity"]["commits_last_30_days"]),
                   key=lambda r: -r["activity"]["commits_last_30_days"])[:12]

    status_counts = {}
    for r in repos:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1

    summary = {
        "generated_at": now.isoformat(),
        "about": (
            "Lightweight overview of every repository in the portfolio: what each "
            "project is, how they relate, current status, recent work and planned "
            "next steps. No daily time series; see the files listed under "
            "'related_files' for those. Curated fields (description, area, kind, "
            "depends_on, docs, next_steps, priority, status overrides) come from "
            "portfolio_notes.json; everything else is regenerated daily."
        ),
        "field_guide": {
            "status": "active = commit in last 14 days; recent = last 60; dormant = "
                      "last year; inactive = older. A curated value overrides this.",
            "priority": "Owner-assigned (high/medium/low); absent when not set.",
            "description_source": "'curated' when written in portfolio_notes.json, "
                                  "'github' when it is just the GitHub repo description, "
                                  "'withheld' for a private repo not yet described.",
            "recent_accomplishments": f"Last {RECENT_DAYS} days: closed issues and "
                                      "releases; commit subjects for public repos only "
                                      "(private repos show a count).",
            "open_issues": "Public repos only (from issues_data.json).",
            "next_steps": "Plans written down in the repo itself or in "
                          "portfolio_notes.json; not inferred.",
        },
        "related_files": {
            "dashboard_data.json": "Per-repo commit/LOC time series, languages, releases",
            "issues_data.json": "Every open and closed issue in the public repos",
            "apps_data.json": "Xcode app inventory with App Store Connect status",
            "loc_history.json": "Daily lines-of-code history per repo",
            "claude_stats.json": "Claude Code usage statistics",
            "portfolio_notes.json": "Curated source for this file's descriptive fields",
        },
        "owners": args.owners,
        "overview": notes.get("portfolio", {}).get("overview"),
        "priorities": notes.get("portfolio", {}).get("priorities", []),
        "totals": {
            "repos": len(repos),
            "by_status": status_counts,
            "total_loc": dash.get("stats", {}).get("total_loc"),
            "open_issues_public": issues.get("stats", {}).get("open"),
        },
        "current_focus": [
            {"name": r["name"], "commits_last_30_days": r["activity"]["commits_last_30_days"]}
            for r in focus],
        "areas": {k: {"label": AREA_LABELS.get(k, k), "repos": v}
                  for k, v in sorted(areas.items())},
        "repos": repos,
    }

    with open(args.output, "w") as f:
        json.dump(summary, f, indent=1, ensure_ascii=False)
        f.write("\n")
    curated = sum(r["description_source"] == "curated" for r in repos)
    print(f"Wrote {args.output}: {len(repos)} repos ({curated} curated descriptions)")


if __name__ == "__main__":
    main()
