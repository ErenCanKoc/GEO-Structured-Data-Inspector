#!/usr/bin/env python3
"""Inspect structured data markup visibility per bot user-agent.

This CLI fetches pages with curl by spoofing different bot User-Agent strings,
then extracts visible structured data blocks and reports their markup type.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Tuple


DEFAULT_BOTS: Dict[str, str] = {
    "gptbot": "Mozilla/5.0 (compatible; GPTBot/1.1; +https://openai.com/gptbot)",
    "claudebot": "Mozilla/5.0 (compatible; ClaudeBot/1.0; +https://www.anthropic.com/claudebot)",
    "perplexitybot": "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://www.perplexity.ai/perplexitybot)",
    "googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
}


@dataclass
class MarkupItem:
    markup_format: str
    detail: str
    snippet: str


@dataclass
class FetchResult:
    url: str
    bot: str
    user_agent: str
    http_status: int
    error: str | None
    markups: List[MarkupItem]


class StructuredDataHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.markups: List[MarkupItem] = []

    @staticmethod
    def _attrs_to_dict(attrs: List[Tuple[str, str | None]]) -> Dict[str, str]:
        return {k.lower(): (v or "") for k, v in attrs}

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, str | None]]) -> None:
        attrs_dict = self._attrs_to_dict(attrs)
        tag_l = tag.lower()

        if tag_l == "script":
            script_type = attrs_dict.get("type", "").lower().strip()
            if "ld+json" in script_type:
                self.markups.append(
                    MarkupItem(
                        markup_format="JSON-LD",
                        detail="<script type='application/ld+json'>",
                        snippet="script tag detected",
                    )
                )

        # Microdata signals
        if "itemscope" in attrs_dict or "itemtype" in attrs_dict or "itemprop" in attrs_dict:
            detail_parts = []
            for key in ("itemtype", "itemprop", "itemid"):
                if attrs_dict.get(key):
                    detail_parts.append(f"{key}={attrs_dict[key]}")
            detail = ", ".join(detail_parts) if detail_parts else "microdata attributes present"
            self.markups.append(
                MarkupItem(
                    markup_format="Microdata",
                    detail=detail,
                    snippet=f"<{tag_l}>",
                )
            )

        # RDFa signals (loosely detected)
        rdfa_keys = ["typeof", "property", "vocab", "resource", "about", "prefix", "rel", "rev"]
        rdfa_hits = [key for key in rdfa_keys if attrs_dict.get(key)]
        if rdfa_hits:
            detail = ", ".join(f"{key}={attrs_dict[key]}" for key in rdfa_hits)
            self.markups.append(
                MarkupItem(
                    markup_format="RDFa",
                    detail=detail,
                    snippet=f"<{tag_l}>",
                )
            )


def deduplicate_markups(markups: List[MarkupItem]) -> List[MarkupItem]:
    seen = set()
    output: List[MarkupItem] = []
    for item in markups:
        key = (item.markup_format, item.detail, item.snippet)
        if key in seen:
            continue
        seen.add(key)
        output.append(item)
    return output


def detect_json_ld_types(html: str) -> List[MarkupItem]:
    items: List[MarkupItem] = []
    pattern = re.compile(
        r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.findall(html):
        raw = match.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            items.append(
                MarkupItem(
                    markup_format="JSON-LD",
                    detail="JSON parse failed",
                    snippet=raw[:220],
                )
            )
            continue

        objects = payload if isinstance(payload, list) else [payload]
        for obj in objects:
            if isinstance(obj, dict):
                schema_type = obj.get("@type", "unknown")
                context = obj.get("@context", "")
                items.append(
                    MarkupItem(
                        markup_format="JSON-LD",
                        detail=f"@type={schema_type}; @context={context}",
                        snippet=json.dumps(obj, ensure_ascii=False)[:220],
                    )
                )
            else:
                items.append(
                    MarkupItem(
                        markup_format="JSON-LD",
                        detail="non-object JSON-LD node",
                        snippet=json.dumps(obj, ensure_ascii=False)[:220],
                    )
                )
    return items


def fetch_with_curl(url: str, user_agent: str, timeout: int) -> Tuple[int, str, str | None]:
    cmd = [
        "curl",
        "--silent",
        "--show-error",
        "--location",
        "--max-time",
        str(timeout),
        "--user-agent",
        user_agent,
        "--write-out",
        "\\n__STATUS__:%{http_code}",
        url,
    ]

    try:
        completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return 0, "", "curl command not found"

    if completed.returncode != 0:
        return 0, completed.stdout + completed.stderr, completed.stderr.strip() or "curl failed"

    combined = completed.stdout
    marker = "\n__STATUS__:"
    status = 0
    body = combined
    if marker in combined:
        body, status_text = combined.rsplit(marker, 1)
        try:
            status = int(status_text.strip())
        except ValueError:
            status = 0

    return status, body, None


def inspect_url_for_bot(url: str, bot: str, user_agent: str, timeout: int) -> FetchResult:
    status, html, error = fetch_with_curl(url, user_agent, timeout)
    if error:
        return FetchResult(url=url, bot=bot, user_agent=user_agent, http_status=status, error=error, markups=[])

    parser = StructuredDataHTMLParser()
    parser.feed(html)

    markups = parser.markups + detect_json_ld_types(html)
    markups = deduplicate_markups(markups)

    return FetchResult(url=url, bot=bot, user_agent=user_agent, http_status=status, error=None, markups=markups)


def load_bots(bots_file: str | None) -> Dict[str, str]:
    if not bots_file:
        return DEFAULT_BOTS

    data = json.loads(Path(bots_file).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Bots file must be a JSON object: {\"bot_name\": \"user-agent\"}")

    normalized: Dict[str, str] = {}
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ValueError("All bot names and user-agent values must be strings")
        normalized[k.strip()] = v.strip()

    return normalized


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect how bot user-agents see structured data markups on web pages."
    )
    parser.add_argument("urls", nargs="+", help="Target URL(s)")
    parser.add_argument(
        "--bots-file",
        help="Path to JSON file mapping bot name -> user-agent. If omitted, built-in defaults are used.",
    )
    parser.add_argument(
        "--bots",
        nargs="*",
        help="Optional subset of bot names to run (e.g. --bots gptbot googlebot).",
    )
    parser.add_argument("--timeout", type=int, default=20, help="curl max-time in seconds (default: 20)")
    parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    return parser.parse_args()


def to_serializable(results: List[FetchResult]) -> List[dict]:
    serialized = []
    for result in results:
        row = asdict(result)
        serialized.append(row)
    return serialized


def print_text(results: List[FetchResult]) -> None:
    for result in results:
        print(f"\n=== URL: {result.url}")
        print(f"Bot: {result.bot}")
        print(f"HTTP status: {result.http_status}")

        if result.error:
            print(f"Error: {result.error}")
            continue

        if not result.markups:
            print("No structured data markup detected.")
            continue

        format_counts: Dict[str, int] = {}
        for item in result.markups:
            format_counts[item.markup_format] = format_counts.get(item.markup_format, 0) + 1

        print("Detected formats:")
        for fmt, count in sorted(format_counts.items()):
            print(f"- {fmt}: {count}")

        print("Details:")
        for idx, item in enumerate(result.markups, start=1):
            print(f"  {idx}. [{item.markup_format}] {item.detail}")


def main() -> int:
    args = parse_args()

    try:
        bots = load_bots(args.bots_file)
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        print(f"Failed to load bots: {exc}", file=sys.stderr)
        return 2

    if args.bots:
        missing = [name for name in args.bots if name not in bots]
        if missing:
            print(f"Unknown bot names: {', '.join(missing)}", file=sys.stderr)
            return 2
        bots = {name: bots[name] for name in args.bots}

    results: List[FetchResult] = []
    for url in args.urls:
        for bot, ua in bots.items():
            results.append(inspect_url_for_bot(url=url, bot=bot, user_agent=ua, timeout=args.timeout))

    if args.output == "json":
        print(json.dumps(to_serializable(results), ensure_ascii=False, indent=2))
    else:
        print_text(results)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
