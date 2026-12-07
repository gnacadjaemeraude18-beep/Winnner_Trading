"""Crée une issue GitHub par user story de docs/user-stories.md.

Lancé par le workflow « Créer les issues » (jeton GITHUB_TOKEN fourni par Actions).
Idempotent : une story dont l'identifiant (US-x.y) existe déjà dans les issues est ignorée.
Option --dry-run : affiche ce qui serait créé, sans appeler l'API.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

DOC = "docs/user-stories.md"
PRIORITY = {"M": ("must", "b60205"), "S": ("should", "d93f0b"), "C": ("could", "0e8a16")}
PHASES = {
    "P0": "P0 · Fondations",
    "P1": "P1 · Backtest",
    "P2": "P2 · Paper trading",
    "P3": "P3 · Réel limité",
    "P4": "P4 · Amélioration continue",
}
EPIC_COLOR = "1d76db"

EPIC_RE = re.compile(r"^## Epic (\d+) : (.+)$")
STORY_RE = re.compile(r"^\*\*(US-\d+\.\d+) · (.+?)\*\* \((M|S|C) · (P\d)[^)]*\)\s*$")


def parse(path=DOC):
    stories, epic = [], None
    lines = open(path, encoding="utf-8").read().splitlines()
    i = 0
    while i < len(lines):
        m = EPIC_RE.match(lines[i])
        if m:
            epic = (m.group(1), m.group(2).strip())
        m = STORY_RE.match(lines[i])
        if m and epic:
            body = []
            i += 1
            while i < len(lines) and lines[i].strip():
                body.append(lines[i])
                i += 1
            stories.append(
                {
                    "id": m.group(1),
                    "title": m.group(2).strip(),
                    "priority": m.group(3),
                    "phase": m.group(4),
                    "epic": epic,
                    "body": "\n".join(body),
                }
            )
        i += 1
    return stories


def label_of_epic(epic):
    return f"epic {epic[0]} · {epic[1]}"[:50]


def api(method, url, token, data=None):
    req = urllib.request.Request(
        url,
        method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read() or b"null")


def paged(url, token):
    page, out = 1, []
    while True:
        sep = "&" if "?" in url else "?"
        chunk = api("GET", f"{url}{sep}per_page=100&page={page}", token)
        out += chunk
        if len(chunk) < 100:
            return out
        page += 1


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry-run" in sys.argv
    stories = parse()
    if not stories:
        sys.exit("Aucune user story trouvée : format du document modifié ?")

    if dry:
        for s in stories:
            print(f"{s['id']} [{PRIORITY[s['priority']][0]}] {PHASES[s['phase']]} | {label_of_epic(s['epic'])} | {s['title']}")
        print(f"\n{len(stories)} stories (dry-run, rien créé)")
        return

    token, repo = os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"]
    base = f"https://api.github.com/repos/{repo}"

    labels = {(label_of_epic(s["epic"]), EPIC_COLOR) for s in stories}
    labels |= set(PRIORITY.values())
    for name, color in sorted(labels):
        try:
            api("POST", f"{base}/labels", token, {"name": name, "color": color})
        except urllib.error.HTTPError as e:
            if e.code != 422:  # 422 = existe déjà
                raise

    milestones = {m["title"]: m["number"] for m in paged(f"{base}/milestones?state=all", token)}
    for title in PHASES.values():
        if title not in milestones:
            milestones[title] = api("POST", f"{base}/milestones", token, {"title": title})["number"]

    existing = " ".join(i["title"] for i in paged(f"{base}/issues?state=all", token) if "pull_request" not in i)
    created = skipped = 0
    for s in stories:
        if f"{s['id']} " in existing + " ":
            skipped += 1
            continue
        body = (
            f"{s['body']}\n\n---\n"
            f"Epic {s['epic'][0]} · {s['epic'][1]}  \n"
            f"Source : [`docs/user-stories.md`](../blob/main/docs/user-stories.md)"
        )
        api(
            "POST",
            f"{base}/issues",
            token,
            {
                "title": f"{s['id']} · {s['title']}",
                "body": body,
                "labels": [label_of_epic(s["epic"]), PRIORITY[s["priority"]][0]],
                "milestone": milestones[PHASES[s["phase"]]],
            },
        )
        created += 1
        time.sleep(1.2)  # évite la limite anti-abus de GitHub
    print(f"{created} issues créées, {skipped} déjà existantes")


if __name__ == "__main__":
    main()
