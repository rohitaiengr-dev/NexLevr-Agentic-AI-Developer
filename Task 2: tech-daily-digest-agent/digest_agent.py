"""
Daily tech trends digest agent.

Steps:
  1. Read the 5 RSS feeds listed in feeds.json.
  2. Take the newest article from each feed (so all 5 sources are covered).
  3. Send those 5 articles to Gemini and ask for a 5-bullet digest with
     source links and post ideas.
  4. Print the digest and save it to digests/digest_YYYY-MM-DD.md.

Setup:
    pip install -r requirements.txt
    Put GEMINI_API_KEY=your-key in a .env file in this folder.
Run:
    python digest_agent.py
"""

import datetime
from http import client
import json
import os
import re
import sys
import time

import feedparser
from dotenv import load_dotenv
from google import genai
from google.genai import errors

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))  # reads GEMINI_API_KEY from .env

MODEL_NAME = "gemini-3.5-flash-lite"
FEEDS_FILE = os.path.join(BASE_DIR, "feeds.json")
OUTPUT_DIR = os.path.join(BASE_DIR, "digests")
MAX_SUMMARY_CHARS = 400


# ---------------------------------------------------------------------------
# Step 1: Read the feeds
# ---------------------------------------------------------------------------
def load_feeds() -> list:
    with open(FEEDS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def strip_html(text: str) -> str:
    """Remove HTML tags from a feed summary and trim its length."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_SUMMARY_CHARS]


# ---------------------------------------------------------------------------
# Step 2: Pick the newest article from each feed
# ---------------------------------------------------------------------------
def pick_newest_per_feed(feeds: list) -> list:
    items = []
    for feed in feeds:
        parsed = feedparser.parse(feed["url"])
        if not parsed.entries:
            print(f"  [warning] no articles from {feed['name']}, skipping it")
            continue

        entry = parsed.entries[0]  # feeds list the newest article first
        items.append({
            "source": feed["name"],
            "title": entry.get("title", "(no title)"),
            "link": entry.get("link", ""),
            "summary": strip_html(entry.get("summary", "")),
        })
        print(f"  [feed] {feed['name']}: {entry.get('title', '(no title)')}")
    return items


# ---------------------------------------------------------------------------
# Step 3: Ask Gemini to write the digest
# ---------------------------------------------------------------------------

def generate_with_retry(client: genai.Client, prompt: str, max_retries: int = 4):
    """Call Gemini again if the server is busy (503 error)."""
    for attempt in range(1, max_retries + 1):
        try:
            return client.models.generate_content(model=MODEL_NAME, contents=prompt)
        except errors.ServerError:
            if attempt == max_retries:
                raise  # give up after the last try
            wait = 15 * attempt  # wait 15s, then 30s, then 45s
            print(f"  [retry] Gemini is busy (attempt {attempt}/{max_retries}). "
                  f"Waiting {wait} seconds...")
            time.sleep(wait)

def write_digest(client: genai.Client, items: list) -> str:
    numbered = []
    for n, item in enumerate(items, start=1):
        numbered.append(
            f"{n}. Source: {item['source']}\n"
            f"   Title: {item['title']}\n"
            f"   Link: {item['link']}\n"
            f"   Summary: {item['summary']}"
        )

    prompt = f"""You are writing a daily tech news digest for a brand's social media team.

Below are {len(items)} news items, one from each source. Write exactly {len(items)} bullet points, one per item, in the same order.

Each bullet must use this format:
- **Headline:** one-sentence summary of the news. Source: <link>. Post idea: one short social media post idea a tech brand could use.

Rules:
- Use only the facts given in the items. Do not invent details.
- Copy each link exactly as given.
- Write nothing before or after the bullets.

ITEMS:
{chr(10).join(numbered)}
"""
    response = generate_with_retry(client, prompt)
    return response.text.strip()


# ---------------------------------------------------------------------------
# Step 4: Print and save the digest
# ---------------------------------------------------------------------------
def save_digest(text: str) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    path = os.path.join(OUTPUT_DIR, f"digest_{today}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# Tech Daily Digest - {today}\n\n{text}\n")
    return path


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set. Add it to the .env file first.")

    print("Reading feeds...")
    items = pick_newest_per_feed(load_feeds())
    if not items:
        sys.exit("No articles found. Check your internet connection and feeds.json.")

    print("\nWriting digest...")
    client = genai.Client()
    digest = write_digest(client, items)

    print("\n" + digest)
    path = save_digest(digest)
    print(f"\nSaved to: {path}")


if __name__ == "__main__":
    main()