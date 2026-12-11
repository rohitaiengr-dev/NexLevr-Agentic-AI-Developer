"""
Multi-step content agent: planner -> researcher -> writer -> reviewer.

For one brand it produces a weekly content pack:
  1 blog draft, 3 social posts, 1 newsletter.

Roles:
  Planner    decides the theme and the 5 pieces, with a search query for each.
  Researcher searches the web (DuckDuckGo) and numbers the sources.
  Writer     drafts each piece using only those sources, citing them as [n].
  Reviewer   checks every factual sentence. Sentences with no source are sent
             back to the writer for a fix (up to MAX_REVIEW_ROUNDS times).

Every model call and every search is written to tool_log.jsonl.

Run:
    python content_pack_agent.py Spotify
"""

import datetime
import json
import os
import re
import sys
import time

from dotenv import load_dotenv
from docx import Document
from docx.shared import Pt, Inches
from google import genai

try:
    from ddgs import DDGS
except ImportError:
    from duckduckgo_search import DDGS

from research_agent import BASE_DIR, generate_with_retry, SEARCH_PAUSE_SECONDS

load_dotenv(os.path.join(BASE_DIR, ".env"))

OUTPUT_DIR = os.path.join(BASE_DIR, "packs")
LOG_FILE = os.path.join(BASE_DIR, "tool_log.jsonl")
MAX_MODEL_CALLS = 40         # guardrail: step limit (model calls per run)
TOKEN_BUDGET = 150_000       # guardrail: cost cap (tokens per run)
MAX_REVIEW_ROUNDS = 2        # reviewer sends a piece back at most this many times
RESULTS_PER_SEARCH = 4

PIECES_SPEC = (
    "one blog draft, three social posts (social1, social2, social3), "
    "and one newsletter"
)


class BudgetExceeded(Exception):
    """Raised when the call limit or token cap is reached."""


def format_hint(piece_id: str) -> str:
    if piece_id == "blog":
        return "a headline on the first line, then about 400 words in short paragraphs"
    if piece_id.startswith("social"):
        return "one post under 280 characters, with at most one hashtag"
    return "a subject line on the first line, then about 200 words"


def parse_json(text: str):
    """Read JSON from a model reply, even if it wrapped the JSON in ``` fences."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    starts = [i for i in (cleaned.find("{"), cleaned.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON found in the model reply")
    return json.loads(cleaned[min(starts):])


class Run:
    """Holds the client, the counters for the guardrails, and the log."""

    def __init__(self, brand: str):
        self.brand = brand
        self.client = genai.Client()
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.searches = 0
        self.log("system", "run started", {"brand": brand, "model": "gemini-3.5-flash-lite"})

    def log(self, role: str, action: str, detail=None) -> None:
        entry = {
            "time": datetime.datetime.now().isoformat(timespec="seconds"),
            "role": role,
            "action": action,
            "detail": detail or {},
        }
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(f"  [log] {role}: {action}")

    def check_limits(self) -> None:
        if self.calls >= MAX_MODEL_CALLS:
            raise BudgetExceeded(f"model call limit reached ({MAX_MODEL_CALLS})")
        if self.tokens_in + self.tokens_out >= TOKEN_BUDGET:
            raise BudgetExceeded(f"token budget reached ({TOKEN_BUDGET})")

    def ask(self, role: str, prompt: str) -> str:
        self.check_limits()
        response = generate_with_retry(self.client, contents=prompt)
        self.calls += 1
        usage = response.usage_metadata
        tin = (usage.prompt_token_count or 0) if usage else 0
        tout = ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)) if usage else 0
        self.tokens_in += tin
        self.tokens_out += tout
        self.log(role, "model call", {"input_tokens": tin, "output_tokens": tout})
        return (response.text or "").strip()

    def ask_json(self, role: str, prompt: str, attempts: int = 2):
        for attempt in range(1, attempts + 1):
            text = self.ask(role, prompt)
            try:
                return parse_json(text)
            except (ValueError, json.JSONDecodeError):
                if attempt == attempts:
                    raise
                self.log(role, "reply was not valid JSON, asking again")


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------
def plan(run: Run) -> dict:
    prompt = f"""You are the planner for a weekly content pack for the brand "{run.brand}".
Plan one week of content: {PIECES_SPEC}.
Return ONLY JSON, with no other text, in this shape:
{{"theme": "one line", "pieces": [
  {{"id": "blog", "type": "blog draft", "topic": "...", "search_query": "3 to 6 words", "key_points": ["...", "..."]}},
  {{"id": "social1", "type": "social post", "topic": "...", "search_query": "...", "key_points": ["..."]}},
  {{"id": "social2", "type": "social post", "topic": "...", "search_query": "...", "key_points": ["..."]}},
  {{"id": "social3", "type": "social post", "topic": "...", "search_query": "...", "key_points": ["..."]}},
  {{"id": "newsletter", "type": "newsletter", "topic": "...", "search_query": "...", "key_points": ["..."]}}
]}}"""
    data = run.ask_json("planner", prompt)
    run.log("planner", "plan created", {
        "theme": data.get("theme", ""),
        "pieces": [p["id"] for p in data["pieces"]],
    })
    return data


# ---------------------------------------------------------------------------
# Researcher
# ---------------------------------------------------------------------------
def research(run: Run, piece: dict) -> list:
    query = piece["search_query"]
    hits = []
    try:
        with DDGS() as ddgs:
            hits = ddgs.text(query, max_results=RESULTS_PER_SEARCH) or []
    except Exception as error:
        run.log("researcher", "search failed", {"query": query, "error": str(error)})
    run.searches += 1
    time.sleep(SEARCH_PAUSE_SECONDS)

    sources = []
    for hit in hits:
        link = hit.get("href", "")
        if link and all(s["url"] != link for s in sources):
            sources.append({
                "title": hit.get("title", "").strip() or link,
                "url": link,
                "snippet": " ".join(hit.get("body", "").split()),
            })
    run.log("researcher", "search", {"piece": piece["id"], "query": query, "sources": len(sources)})
    return sources


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------
def write(run: Run, piece: dict, sources: list, feedback: str = None) -> str:
    source_text = "\n".join(
        f"[{i}] {s['title']} - {s['url']}\n    {s['snippet']}" for i, s in enumerate(sources, start=1)
    ) or "(no sources were found)"

    fix = ""
    if feedback:
        fix = (
            "\nThe reviewer found these sentences with no source or a wrong source number:\n"
            f"{feedback}\n"
            "Fix each one: remove the claim, or replace it with a fact that a source above supports. "
            "Do not invent sources.\n\nPREVIOUS DRAFT:\n" + piece["draft"] + "\n"
        )

    prompt = f"""You are the writer for the brand "{run.brand}".
Write one {piece['type']} about: {piece['topic']}.
Cover these points: {'; '.join(piece['key_points'])}.
Format: {format_hint(piece['id'])}.

Rules:
- Every factual claim must end with the number of the source that supports it, like [2].
- Use only the SOURCES below. If the sources do not support a point, leave that point out.
- Do not use facts from memory.
- Write only the content, with no notes or explanations.

SOURCES:
{source_text}
{fix}"""
    return run.ask("writer", prompt)


# ---------------------------------------------------------------------------
# Reviewer
# ---------------------------------------------------------------------------
def review(run: Run, piece: dict, sources: list) -> list:
    prompt = f"""You are a fact-checking reviewer. The draft below was written from {len(sources)} numbered sources.
Find every sentence that states a fact but has no source number such as [2],
or whose source number is not in the list 1 to {len(sources)}.
Ignore calls to action, questions and clearly labelled opinions.
Return ONLY JSON, with no other text, in this shape:
{{"problems": [{{"sentence": "the exact sentence", "reason": "no source" or "bad source number"}}]}}
If there are no problems, return {{"problems": []}}.

DRAFT:
{piece['draft']}"""
    data = run.ask_json("reviewer", prompt)
    problems = list(data.get("problems", []))

    # Backup check that does not depend on the model: source numbers must exist.
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", piece["draft"])}
    for n in sorted(cited):
        if n < 1 or n > len(sources):
            problems.append({"sentence": f"cites source [{n}]", "reason": "bad source number"})

    run.log("reviewer", "review", {"piece": piece["id"], "problems_found": len(problems)})
    return problems


# ---------------------------------------------------------------------------
# One piece: research, write, review, revise
# ---------------------------------------------------------------------------
def build_piece(run: Run, piece: dict) -> dict:
    print(f"\n--- {piece['id']}: {piece['topic']}")
    sources = research(run, piece)
    piece["draft"] = write(run, piece, sources)

    caught = []
    unresolved = []
    for round_no in range(MAX_REVIEW_ROUNDS + 1):
        problems = review(run, piece, sources)
        if not problems:
            break
        if round_no == MAX_REVIEW_ROUNDS:
            unresolved = problems
            break
        caught.extend(problems)
        for p in problems:
            run.log("reviewer", "claim caught", {"piece": piece["id"], "sentence": p["sentence"], "reason": p["reason"]})
        feedback = "\n".join(f"- {p['sentence']} ({p['reason']})" for p in problems)
        piece["draft"] = write(run, piece, sources, feedback)
        run.log("writer", "revised after review", {"piece": piece["id"], "round": round_no + 1})

    piece["sources"] = sources
    piece["caught"] = caught
    piece["unresolved"] = unresolved
    return piece


# ---------------------------------------------------------------------------
# Word file
# ---------------------------------------------------------------------------
def save_pack(brand: str, theme: str, pieces: list, stopped_early: str = None) -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    safe = re.sub(r"[^A-Za-z0-9]+", "_", brand).strip("_") or "brand"
    path = os.path.join(OUTPUT_DIR, f"{safe}_content_pack_{today}.docx")

    doc = Document()
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Inches(0.8)
        section.left_margin = section.right_margin = Inches(0.9)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)

    doc.add_heading(f"Weekly Content Pack: {brand}", level=1)
    doc.add_paragraph(f"Date: {today}")
    doc.add_paragraph(f"Theme: {theme}")
    if stopped_early:
        doc.add_paragraph(f"Note: the run stopped early ({stopped_early}). Some pieces may be missing.")

    for piece in pieces:
        doc.add_heading(f"{piece['type'].title()} ({piece['id']})", level=2)
        for line in piece["draft"].splitlines():
            text = line.strip().replace("**", "")
            if text:
                doc.add_paragraph(text)

        doc.add_paragraph().add_run("Sources used").bold = True
        for i, s in enumerate(piece["sources"], start=1):
            doc.add_paragraph(f"[{i}] {s['title']}: {s['url']}", style="List Bullet")

        doc.add_paragraph().add_run("Reviewer catches").bold = True
        if piece["caught"]:
            for c in piece["caught"]:
                doc.add_paragraph(f"\"{c['sentence']}\" ({c['reason']}). Fixed in revision.", style="List Bullet")
        else:
            doc.add_paragraph("No problems found on the first review.", style="List Bullet")
        if piece["unresolved"]:
            doc.add_paragraph().add_run("Still unresolved after review").bold = True
            for p in piece["unresolved"]:
                doc.add_paragraph(f"\"{p['sentence']}\" ({p['reason']}). Check manually.", style="List Bullet")

    doc.add_heading("Run summary", level=2)
    doc.add_paragraph(f"Tool call log: tool_log.jsonl (every model call, search and review decision, with a timestamp).")
    doc.save(path)
    return path


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set. Add it to the .env file first.")

    brand = " ".join(sys.argv[1:]).strip() or input("Brand name: ").strip()
    if not brand:
        sys.exit("No brand name given.")

    run = Run(brand)
    done = []
    theme = ""
    stopped_early = None
    try:
        plan_data = plan(run)
        theme = plan_data.get("theme", "")
        for piece in plan_data["pieces"]:
            done.append(build_piece(run, piece))
    except BudgetExceeded as limit:
        stopped_early = str(limit)
        run.log("system", "stopped early", {"reason": stopped_early})
        print(f"\n[guardrail] {stopped_early}. Saving the pieces finished so far.")

    if not done:
        sys.exit("No pieces were finished, so no content pack was saved. See tool_log.jsonl.")

    path = save_pack(brand, theme, done, stopped_early)
    print("\n" + "=" * 60)
    print(f"Pieces written: {len(done)}   Searches: {run.searches}   Model calls: {run.calls}")
    print(f"Tokens: {run.tokens_in} in, {run.tokens_out} out")
    print(f"Claims caught by reviewer: {sum(len(p['caught']) for p in done)}")
    print(f"Unresolved after review: {sum(len(p['unresolved']) for p in done)}")
    print(f"Content pack: {path}")
    print(f"Tool call log: {LOG_FILE}")


if __name__ == "__main__":
    main()