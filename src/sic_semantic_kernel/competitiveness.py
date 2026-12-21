"""Competitiveness check against the other proposals on SIC issue #111.

Reads the public issue comments via the GitHub API using an OPTIONAL token
from the environment. Never prints or stores the token. Produces a grounded
comparison: comment count, chars, real tx hashes, repos, README PRs, updates.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass

ISSUE_API = "https://api.github.com/repos/siccfo/sic-escrow/issues/111/comments?per_page=100"
OUR_LOGIN = "lowjiahao727-star"
_TX = re.compile(r"0x[0-9a-fA-F]{64}")
_REPO = re.compile(r"github\.com/([\w-]+/[\w-]+)")
_PR = re.compile(r"pull/(\d+)")


@dataclass
class Contender:
    login: str
    comments: int = 0
    chars: int = 0
    tx_hashes: int = 0
    repos: int = 0
    readme_prs: int = 0
    updates: int = 0
    weight: int = 0

    @property
    def is_us(self) -> bool:
        return self.login == OUR_LOGIN


def fetch_comments(fetcher: Callable[[str], list[dict]] | None = None) -> list[dict]:
    """Fetch issue comments. Optional injected fetcher keeps tests offline."""
    if fetcher is not None:
        return fetcher(ISSUE_API)
    token = os.getenv("GITHUB_TOKEN", "").strip()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "sic-scorecard"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(ISSUE_API, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    return data if isinstance(data, list) else []


def analyze(comments: list[dict]) -> list[Contender]:
    agg: dict[str, Contender] = defaultdict(lambda: Contender(login=""))
    repos: dict[str, set[str]] = defaultdict(set)
    for c in comments:
        login = (c.get("user") or {}).get("login", "")
        if not login:
            continue
        body = c.get("body") or ""
        a = agg[login]
        a.login = login
        a.comments += 1
        a.chars += len(body)
        a.tx_hashes += len(_TX.findall(body))
        a.readme_prs += len(_PR.findall(body))
        if "update" in body[:60].lower():
            a.updates += 1
        for repo in _REPO.findall(body):
            repos[login].add(repo)
    for login, a in agg.items():
        a.repos = len(repos[login])
        a.weight = a.chars + a.tx_hashes * 200
    return sorted(agg.values(), key=lambda x: x.weight, reverse=True)


def report(contenders: list[Contender]) -> dict:
    us = next((c for c in contenders if c.is_us), None)
    rank = next((i + 1 for i, c in enumerate(contenders) if c.is_us), None)
    return {
        "total_proposers": len(contenders),
        "our_rank": rank,
        "our": asdict(us) if us else None,
        "top10": [asdict(c) for c in contenders[:10]],
        "notes": (
            "Weight = chars + tx_hashes*200 (a proxy for evidence density, "
            "not the maintainer's actual score). tx hashes are public on-chain "
            "evidence; README PRs are a stated acceptance criterion."
        ),
    }
