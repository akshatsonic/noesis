#!/usr/bin/env python3
"""Publish the reviewed local ticket drafts to GitHub in dependency order.

Requires `gh auth login` with issue write access to akshatsonic/noesis.
The progress file makes retries safe after an interrupted run.
"""

import json
import re
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPO = "akshatsonic/noesis"
TICKETS = ROOT / "docs" / "tickets"
PROGRESS = ROOT / ".scratch" / "noesis" / "published-issues.json"


def gh(*args: str) -> str:
    result = subprocess.run(
        ["gh", *args, "--repo", REPO],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def ensure_label() -> None:
    labels = json.loads(gh("label", "list", "--json", "name", "--limit", "1000"))
    if not any(label["name"] == "ready-for-agent" for label in labels):
        gh(
            "label",
            "create",
            "ready-for-agent",
            "--color",
            "0E8A16",
            "--description",
            "Fully specified and ready for an agent",
        )


def main() -> None:
    progress = json.loads(PROGRESS.read_text()) if PROGRESS.exists() else {}
    ensure_label()

    for path in sorted(TICKETS.glob("[0-9][0-9]-*.md")):
        number = path.name[:2]
        if number in progress:
            print(f"Skip {number}: {progress[number]['url']}")
            continue

        text = path.read_text()
        title = re.search(r"^# [0-9]{2}: (.+)$", text, re.MULTILINE).group(1)
        deliver = re.search(r"^\*\*What to build:\*\* (.+)$", text, re.MULTILINE).group(1)
        blockers = re.search(r"^\*\*Blocked by:\*\* (.+)$", text, re.MULTILINE).group(1)
        criteria = re.findall(r"^- \[ \] .+$", text, re.MULTILINE)

        if blockers.startswith("None"):
            blocker_lines = "None (can start immediately)."
        else:
            references = []
            for part in blockers.rstrip(".").split("; "):
                blocked_number = re.match(r"([0-9]{2}):", part).group(1)
                if blocked_number not in progress:
                    raise RuntimeError(f"{number} has unpublished blocker {blocked_number}")
                references.append(f"- #{progress[blocked_number]['number']}")
            blocker_lines = "\n".join(references)

        criterion_lines = "\n".join(criteria)
        body = (
            f"## What to build\n\n{deliver}\n\n"
            f"## Acceptance criteria\n\n{criterion_lines}\n\n"
            f"## Blocked by\n\n{blocker_lines}\n"
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=True) as temp:
            temp.write(body)
            temp.flush()
            url = gh(
                "issue",
                "create",
                "--title",
                f"[{number}] {title}",
                "--body-file",
                temp.name,
                "--label",
                "ready-for-agent",
            )
        issue_number = int(url.rstrip("/").rsplit("/", 1)[1])
        progress[number] = {"number": issue_number, "url": url}
        PROGRESS.parent.mkdir(parents=True, exist_ok=True)
        PROGRESS.write_text(json.dumps(progress, indent=2) + "\n")
        print(f"Created {number}: {url}")


if __name__ == "__main__":
    main()
