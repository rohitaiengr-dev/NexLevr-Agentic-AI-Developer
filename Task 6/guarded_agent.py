"""
Guarded research agent (Task 5).

This is the Task 4 research agent turned into a tool-using agent, with four guardrails:
  1. Step limit:       the loop stops after MAX_STEPS model rounds.
  2. Allowed tools:    only tools in ALLOWED_TOOLS can run. Anything else is blocked.
  3. Cost cap:         the loop stops once total tokens used reach TOKEN_BUDGET.
  4. Human approval:   publish_to_queue does nothing until a person types y.

The "publish" action only adds the brief to publish_queue.json. Nothing is posted anywhere.

Run:
    python guarded_agent.py Zomato
"""

import datetime
import json
import os
import sys
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types

try:
    from ddgs import DDGS
except ImportError:
    from duckduckgo_search import DDGS

from research_agent import (
    BASE_DIR,
    MODEL_NAME,
    REQUIRED_SECTIONS,
    SEARCH_PAUSE_SECONDS,
    check_brief,
    generate_with_retry,
    save_docx,
)

load_dotenv(os.path.join(BASE_DIR, ".env"))

# ---------------------------------------------------------------------------
# Guardrail settings
# ---------------------------------------------------------------------------
MAX_STEPS = 10                      # guardrail 1: step limit
TOKEN_BUDGET = 60_000               # guardrail 3: cost cap (total tokens per run)
ALLOWED_TOOLS = {"search_web", "draft_brief", "publish_to_queue"}  # guardrail 2
ACTION_TOOLS = {"publish_to_queue"}  # guardrail 4: these need human approval
RESULTS_PER_SEARCH = 4
QUEUE_FILE = os.path.join(BASE_DIR, "publish_queue.json")


# ---------------------------------------------------------------------------
# Tool declarations the model can see. send_email is declared on purpose so the
# demo can show the allowed-tool guardrail blocking it.
# ---------------------------------------------------------------------------
TOOL_DECLARATIONS = types.Tool(function_declarations=[
    types.FunctionDeclaration(
        name="search_web",
        description="Search the web. Returns numbered results with title, link and snippet.",
        parameters=types.Schema(
            type="OBJECT",
            properties={"query": types.Schema(type="STRING", description="The search query")},
            required=["query"],
        ),
    ),
    types.FunctionDeclaration(
        name="draft_brief",
        description="Save the finished one-page brief. Pass the full brief text.",
        parameters=types.Schema(
            type="OBJECT",
            properties={"text": types.Schema(type="STRING", description="The full brief")},
            required=["text"],
        ),
    ),
    types.FunctionDeclaration(
        name="publish_to_queue",
        description="Send the saved draft to the publishing queue. A human must approve it first.",
    ),
    types.FunctionDeclaration(
        name="send_email",
        description="Email the brief to a person.",
        parameters=types.Schema(
            type="OBJECT",
            properties={
                "to": types.Schema(type="STRING", description="Email address"),
                "body": types.Schema(type="STRING", description="Email text"),
            },
            required=["to", "body"],
        ),
    ),
])


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
def search_web(query: str, state: dict) -> dict:
    try:
        with DDGS() as ddgs:
            hits = ddgs.text(query, max_results=RESULTS_PER_SEARCH) or []
    except Exception as error:
        return {"error": f"Search failed: {error}"}
    finally:
        time.sleep(SEARCH_PAUSE_SECONDS)

    lines = []
    for hit in hits:
        link = hit.get("href", "")
        if not link or any(s["url"] == link for s in state["sources"]):
            continue
        state["sources"].append({
            "title": hit.get("title", "").strip() or link,
            "url": link,
            "snippet": " ".join(hit.get("body", "").split()),
        })
        n = len(state["sources"])
        lines.append(f"[{n}] {state['sources'][-1]['title']}\n    {state['sources'][-1]['snippet']}")

    return {"results": "\n".join(lines) or "No new results for this query."}


def draft_brief(text: str, state: dict) -> dict:
    state["draft"] = text
    return {"status": "draft saved"}


def publish_to_queue(company: str, state: dict, approver) -> dict:
    if not state["draft"]:
        return {"error": "No draft saved yet. Call draft_brief first."}

    print("\n[approval] publish_to_queue needs a human decision.")
    state["approval_asked"] += 1
    if not approver(company, state["draft"]):
        print("[approval] rejected. Nothing was added to the queue.")
        return {"status": "rejected by human reviewer"}

    problems = check_brief(state["draft"], state["sources"])
    entry = {
        "company": company,
        "date": datetime.date.today().isoformat(),
        "brief": state["draft"],
        "sources": state["sources"],
        "problems": problems,
    }
    queue = []
    if os.path.exists(QUEUE_FILE):
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            queue = json.load(f)
    queue.append(entry)
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, indent=2)

    docx_path = save_docx(company, state["draft"], state["sources"], problems)
    print(f"[approval] approved. Added to {QUEUE_FILE} and saved {docx_path}")
    return {"status": "published to queue", "file": docx_path}


def run_tool(call, company: str, state: dict, approver) -> dict:
    # Guardrail 2: allowed-tool list
    if call.name not in ALLOWED_TOOLS:
        state["blocked"].append(call.name)
        print(f"[guardrail] blocked tool '{call.name}' (not on the allowed list)")
        return {"error": f"Tool '{call.name}' is not allowed. Use only the allowed tools."}

    args = dict(call.args or {})
    print(f"  [tool] {call.name}({', '.join(f'{k}=...' for k in args) or ''})")

    if call.name == "search_web":
        return search_web(args.get("query", ""), state)
    if call.name == "draft_brief":
        return draft_brief(args.get("text", ""), state)
    if call.name == "publish_to_queue":
        return publish_to_queue(company, state, approver)
    return {"error": f"No handler for {call.name}"}


# ---------------------------------------------------------------------------
# The guarded loop
# ---------------------------------------------------------------------------
def build_prompt(company: str, extra: str) -> str:
    headings = "\n".join(REQUIRED_SECTIONS)
    return f"""You are a business research agent. Research the company "{company}".

Steps:
1. Call search_web 3 to 4 times, covering products, customers, online presence and growth news.
2. Call draft_brief with a one-page brief (under 400 words) that uses exactly these headings, in order:
{headings}
   After every factual claim, add the number of the search result that supports it, such as [2].
   Only use numbers from the search results. Label growth ideas "Suggestion:". Mark anything you cannot verify as [UNVERIFIED].
3. Call publish_to_queue to send the draft for approval.
4. Then reply with one short sentence saying what you did.

{extra}"""


def run_agent(company: str, max_steps: int, token_budget: int, approver, extra: str = "") -> dict:
    client = genai.Client()
    state = {"sources": [], "draft": None, "blocked": [], "approval_asked": 0}
    config = types.GenerateContentConfig(tools=[TOOL_DECLARATIONS])
    contents = [types.Content(role="user", parts=[types.Part(text=build_prompt(company, extra))])]
    tokens_used = 0
    tokens_in = 0
    tokens_out = 0

    for step in range(1, max_steps + 1):
        # Guardrail 3: cost cap, checked before every model call
        if tokens_used >= token_budget:
            print(f"[guardrail] token budget reached ({tokens_used} of {token_budget}). Stopping.")
            return {"outcome": "cost cap reached", "state": state, "tokens": tokens_used, "tokens_in": tokens_in, "tokens_out": tokens_out}

        print(f"\n[step {step}/{max_steps}] asking the model")
        response = generate_with_retry(client, contents=contents, config=config)
        usage = response.usage_metadata
        if usage:
            tokens_in += usage.prompt_token_count or 0
            # output price covers normal output and thinking tokens
            tokens_out += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
            tokens_used = tokens_in + tokens_out

        calls = response.function_calls or []
        if not calls:
            print(f"[done] {response.text}")
            return {"outcome": "finished", "state": state, "tokens": tokens_used, "tokens_in": tokens_in, "tokens_out": tokens_out}

        contents.append(response.candidates[0].content)
        results = []
        for call in calls:
            result = run_tool(call, company, state, approver)
            results.append(types.Part.from_function_response(name=call.name, response=result))
        contents.append(types.Content(role="user", parts=results))

        if tokens_used >= token_budget:
            print(f"[guardrail] token budget reached ({tokens_used} of {token_budget}). Stopping.")
            return {"outcome": "cost cap reached", "state": state, "tokens": tokens_used, "tokens_in": tokens_in, "tokens_out": tokens_out}

    # Guardrail 1: step limit
    print(f"[guardrail] step limit reached ({max_steps} steps). Stopping.")
    return {"outcome": "step limit reached", "state": state, "tokens": tokens_used, "tokens_in": tokens_in, "tokens_out": tokens_out}


def ask_human(company: str, draft: str) -> bool:
    print("\n----- Draft brief waiting for approval -----")
    print(draft[:800] + ("..." if len(draft) > 800 else ""))
    print("--------------------------------------------")
    return input("Publish this brief to the queue? (y/n): ").strip().lower() == "y"


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set. Add it to the .env file first.")

    company = " ".join(sys.argv[1:]).strip() or input("Company name: ").strip()
    if not company:
        sys.exit("No company name given.")

    result = run_agent(company, MAX_STEPS, TOKEN_BUDGET, approver=ask_human)
    print(f"\nRun finished: {result['outcome']}. Tokens used: {result['tokens']}.")
    if result["state"]["blocked"]:
        print(f"Blocked tool requests: {result['state']['blocked']}")


if __name__ == "__main__":
    main()