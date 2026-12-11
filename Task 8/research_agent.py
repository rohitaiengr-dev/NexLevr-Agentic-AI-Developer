"""
Business research agent.

Steps:
  1. Search the web about the company with DuckDuckGo (no API key needed).
  2. Keep the numbered search results (title, link, snippet) as sources.
  3. Ask Gemini to write a one-page brief using only those snippets, with a
     number after each claim that points to its source.
  4. Check the brief: cited numbers must exist, required sections must be
     present, and uncited lines are flagged for review.
  5. Save the brief as a Word file in the briefs folder.

Setup:
    pip install -r requirements.txt
    Put GEMINI_API_KEY=your-key in a .env file in this folder.
Run:
    python research_agent.py Zomato
    (or run it without a name and type one when asked)
"""

import datetime
import os
import re
import sys
import time

from docx import Document
from docx.shared import Pt, Inches
from dotenv import load_dotenv
from google import genai
from google.genai import errors

try:
    from ddgs import DDGS
except ImportError:  # older package name
    from duckduckgo_search import DDGS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))  # reads GEMINI_API_KEY from .env

MODEL_NAME = "gemini-3.5-flash-lite"
OUTPUT_DIR = os.path.join(BASE_DIR, "briefs")
MAX_RETRIES = 4
RESULTS_PER_QUERY = 4
SEARCH_PAUSE_SECONDS = 2  # short pause between searches to avoid being blocked
MIN_SOURCES = 3

REQUIRED_SECTIONS = [
    "## What they sell",
    "## Who their customers are",
    "## Online presence",
    "## 3 growth ideas",
    "## Unverified points",
]


def generate_with_retry(client: genai.Client, contents, config=None):
    """Call Gemini again when the server is busy (503) or a per-minute limit is hit (429).
    Daily limits are not retried, since waiting will not clear them."""
    server_tries = 0
    limit_tries = 0
    while True:
        try:
            return client.models.generate_content(
                model=MODEL_NAME, contents=contents, config=config
            )
        except errors.ServerError:
            server_tries += 1
            if server_tries >= MAX_RETRIES:
                raise
            wait = 15 * server_tries
            print(f"  [retry] Gemini is busy (attempt {server_tries}/{MAX_RETRIES}). "
                  f"Waiting {wait} seconds...")
            time.sleep(wait)
        except errors.ClientError as error:
            per_minute = "PerMinute" in str(error)
            if getattr(error, "code", None) != 429 or not per_minute or limit_tries >= 3:
                raise
            limit_tries += 1
            print(f"  [retry] per-minute limit reached ({limit_tries}/3). Waiting 65 seconds...")
            time.sleep(65)


# ---------------------------------------------------------------------------
# Step 1 and 2: Search the web and keep numbered sources
# ---------------------------------------------------------------------------
def build_queries(company: str) -> list:
    return [
        f"{company} products and services",
        f"{company} customers and market",
        f"{company} official website and apps",
        f"{company} growth expansion news",
    ]


def research(company: str):
    """Return (notes, sources). Sources are numbered from 1 in the notes."""
    sources = []
    seen = set()

    with DDGS() as ddgs:
        for query in build_queries(company):
            try:
                results = ddgs.text(query, max_results=RESULTS_PER_QUERY)
            except Exception as error:  # search blocked or failed for this query
                print(f"  [warning] search failed for '{query}': {error}")
                continue

            for result in results or []:
                link = result.get("href", "")
                if not link or link in seen:
                    continue
                seen.add(link)
                sources.append({
                    "title": result.get("title", "").strip() or link,
                    "url": link,
                    "snippet": re.sub(r"\s+", " ", result.get("body", "")).strip(),
                })
            time.sleep(SEARCH_PAUSE_SECONDS)

    notes_lines = []
    for i, src in enumerate(sources, start=1):
        notes_lines.append(f"[{i}] {src['title']}\n    {src['snippet']}")
    notes = "\n".join(notes_lines)
    return notes, sources


# ---------------------------------------------------------------------------
# Step 3: Write the brief from the notes and numbered sources
# ---------------------------------------------------------------------------
def write_brief(client: genai.Client, company: str, notes: str, sources: list) -> str:
    source_list = "\n".join(
        f"[{i}] {s['title']} - {s['url']}" for i, s in enumerate(sources, start=1)
    )
    headings = "\n".join(REQUIRED_SECTIONS)

    prompt = f"""Write a one-page business brief about {company}.

Use exactly these headings, in this order:
{headings}

Rules:
- Use only facts from the RESEARCH NOTES. The notes are search-result snippets. Do not add outside knowledge.
- After every factual claim, add the number of the source that supports it, such as [2].
  Use only numbers that appear in the SOURCES list.
- The "3 growth ideas" are your suggestions, so label each one "Suggestion:" and cite the fact it is based on.
- If a section has no supported facts, write "[UNVERIFIED] No reliable source found" in that section.
- Under "Unverified points", list every point you could not verify, one per line, starting with "- ".
- Keep the whole brief under 400 words.

RESEARCH NOTES:
{notes}

SOURCES:
{source_list}
"""
    response = generate_with_retry(client, contents=prompt)
    return (response.text or "").strip()


# ---------------------------------------------------------------------------
# Step 4: Check the brief
# ---------------------------------------------------------------------------
def check_brief(brief: str, sources: list) -> list:
    problems = []

    for heading in REQUIRED_SECTIONS:
        if heading.lower() not in brief.lower():
            problems.append(f"Missing section: {heading[3:]}")

    cited = {int(n) for n in re.findall(r"\[(\d+)\]", brief)}
    bad = sorted(n for n in cited if n < 1 or n > len(sources))
    if bad:
        problems.append(f"Cites source numbers that do not exist: {bad}")

    if len(sources) < MIN_SOURCES:
        problems.append(f"Only {len(sources)} source(s) found. Results may be thin, so check manually.")

    for line in brief.splitlines():
        text = line.strip().lstrip("-* ").strip()
        if not text or text.startswith("#"):
            continue
        if "[" not in text and "[UNVERIFIED]" not in text:
            problems.append(f"Line may have no citation: \"{text[:70]}...\"")

    flagged = brief.count("[UNVERIFIED]")
    if flagged:
        problems.append(f"{flagged} point(s) marked [UNVERIFIED] by the agent.")

    words = len(brief.split())
    if words > 450:
        problems.append(f"Brief is {words} words; it may run past one page.")

    return problems


# ---------------------------------------------------------------------------
# Step 5: Save the brief as a Word file
# ---------------------------------------------------------------------------
def save_docx(company: str, brief: str, sources: list, problems: list) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    safe_name = re.sub(r"[^A-Za-z0-9]+", "_", company).strip("_") or "company"
    path = os.path.join(OUTPUT_DIR, f"{safe_name}_brief_{today}.docx")

    doc = Document()
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Inches(0.75)
        section.left_margin = section.right_margin = Inches(0.9)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    doc.add_heading(f"Business Brief: {company}", level=1)
    doc.add_paragraph(f"Date: {today}. Generated by the business research agent.")

    for line in brief.splitlines():
        text = line.strip().replace("**", "")
        if not text:
            continue
        if text.startswith("## "):
            doc.add_heading(text[3:], level=2)
        elif text.startswith(("- ", "* ")):
            doc.add_paragraph(text[2:], style="List Bullet")
        else:
            doc.add_paragraph(text)

    doc.add_heading("Sources", level=2)
    for i, src in enumerate(sources, start=1):
        doc.add_paragraph(f"[{i}] {src['title']}: {src['url']}")

    if problems:
        doc.add_heading("Verification checks", level=2)
        for p in problems:
            doc.add_paragraph(p, style="List Bullet")

    doc.save(path)
    return path


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set. Add it to the .env file first.")

    company = " ".join(sys.argv[1:]).strip() or input("Company name: ").strip()
    if not company:
        sys.exit("No company name given.")

    print(f"\nSearching the web for {company}...")
    notes, sources = research(company)
    if not sources:
        sys.exit("No search results were found. Wait a minute and try again, "
                 "or check your internet connection.")
    print(f"  Found {len(sources)} source(s).")

    client = genai.Client()
    print("\nWriting the brief...")
    brief = write_brief(client, company, notes, sources)

    problems = check_brief(brief, sources)

    print("\n" + brief)
    print("\nSources:")
    for i, src in enumerate(sources, start=1):
        print(f"  [{i}] {src['title']}: {src['url']}")

    print("\nVerification checks:")
    if problems:
        for p in problems:
            print(f"  - {p}")
    else:
        print("  - No problems found. Still spot-check a few citations.")

    path = save_docx(company, brief, sources, problems)
    print(f"\nSaved to: {path}")


if __name__ == "__main__":
    main()