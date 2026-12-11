"""
Evaluate the guarded research agent on a 10-question test set.

For each question it measures:
  - accuracy: 1 if all expected keywords appear in the answer, 0.5 if some do, 0 if none do
  - time: seconds the agent took to answer
  - tokens: input and output tokens, from Gemini's usage data
  - cost: tokens multiplied by the price per 1M tokens (kept in the Rates sheet)

Output: evaluation_results.xlsx (with live formulas) and evaluation_results.json.

Run:
    python evaluate_agent.py
"""

import json
import os
import sys
import time

from google import genai
from google.genai import types
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from guarded_agent import TOOL_DECLARATIONS, search_web
from research_agent import BASE_DIR, MODEL_NAME, generate_with_retry

TEST_SET = os.path.join(BASE_DIR, "test_set.json")
RESULTS_XLSX = os.path.join(BASE_DIR, "evaluation_results.xlsx")
RESULTS_JSON = os.path.join(BASE_DIR, "evaluation_results.json")

# Gemini 3.5 Flash-Lite, paid tier, USD per 1M tokens (checked on Google's pricing page)
PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 2.50
PRICE_SOURCE = "Google AI pricing page, Gemini 3.5 Flash-Lite, paid tier (checked 2026-12-09)"

MAX_STEPS = 6          # step limit per question
TOKEN_BUDGET = 60_000  # cost cap per question

QA_PROMPT = (
    "Answer the question below. Use search_web to find facts. "
    "Search no more than twice, then reply with a short answer in one or two sentences.\n\n"
    "QUESTION: {question}"
)


def answer_question(client: genai.Client, question: str) -> dict:
    """Answer one question with search_web, under the same guardrails as the agent."""
    state = {"sources": [], "draft": None, "blocked": [], "approval_asked": 0}
    search_only = [d for d in TOOL_DECLARATIONS.function_declarations if d.name == "search_web"]
    config = types.GenerateContentConfig(tools=[types.Tool(function_declarations=search_only)])
    contents = [types.Content(role="user", parts=[types.Part(text=QA_PROMPT.format(question=question))])]
    tokens_in = tokens_out = 0
    outcome = "step limit reached"
    answer = ""

    for _ in range(MAX_STEPS):
        if tokens_in + tokens_out >= TOKEN_BUDGET:
            outcome = "cost cap reached"
            break

        response = generate_with_retry(client, contents=contents, config=config)
        usage = response.usage_metadata
        if usage:
            tokens_in += usage.prompt_token_count or 0
            tokens_out += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)

        calls = response.function_calls or []
        if not calls:
            answer = (response.text or "").strip()
            outcome = "finished"
            break

        contents.append(response.candidates[0].content)
        parts = []
        for call in calls:
            if call.name == "search_web":
                result = search_web(dict(call.args or {}).get("query", ""), state)
            else:
                result = {"error": f"Tool '{call.name}' is not allowed."}
            parts.append(types.Part.from_function_response(name=call.name, response=result))
        contents.append(types.Content(role="user", parts=parts))

    return {"answer": answer, "outcome": outcome,
            "tokens_in": tokens_in, "tokens_out": tokens_out}


def score(answer: str, keywords: list) -> tuple:
    """Return (score, keywords found). Full credit needs every keyword."""
    text = answer.lower()
    found = [k for k in keywords if k.lower() in text]
    if len(found) == len(keywords):
        return 1.0, found
    if found:
        return 0.5, found
    return 0.0, found


def cost_usd(tokens_in: int, tokens_out: int) -> float:
    return tokens_in / 1_000_000 * PRICE_INPUT_PER_M + tokens_out / 1_000_000 * PRICE_OUTPUT_PER_M


def write_workbook(rows: list, path: str) -> None:
    wb = Workbook()

    results = wb.active
    results.title = "Results"
    headers = ["#", "Question", "Expected answer", "Agent answer", "Keywords found",
               "Accuracy (0, 0.5 or 1)", "Input tokens", "Output tokens",
               "Time (seconds)", "Cost (USD)", "Outcome"]
    results.append(headers)
    header_fill = PatternFill("solid", fgColor="D9E2F3")
    for cell in results[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(wrap_text=True, vertical="top")

    for i, r in enumerate(rows, start=1):
        row_no = i + 1  # first data row is row 2
        results.append([
            i, r["question"], r["expected"], r["answer"], ", ".join(r["found"]),
            r["accuracy"], r["tokens_in"], r["tokens_out"],
            round(r["seconds"], 2),
            f"=G{row_no}/1000000*Rates!$B$2+H{row_no}/1000000*Rates!$B$3",
            r["outcome"],
        ])
        for cell in results[row_no]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    last = len(rows) + 1
    summary = last + 2
    results.cell(row=summary, column=2, value="Summary").font = Font(bold=True)
    results.cell(row=summary + 1, column=2, value="Average accuracy")
    results.cell(row=summary + 1, column=6, value=f"=AVERAGE(F2:F{last})")
    results.cell(row=summary + 2, column=2, value="Total input tokens")
    results.cell(row=summary + 2, column=7, value=f"=SUM(G2:G{last})")
    results.cell(row=summary + 3, column=2, value="Total output tokens")
    results.cell(row=summary + 3, column=8, value=f"=SUM(H2:H{last})")
    results.cell(row=summary + 4, column=2, value="Average time (seconds)")
    results.cell(row=summary + 4, column=9, value=f"=AVERAGE(I2:I{last})")
    results.cell(row=summary + 5, column=2, value="Total cost (USD)")
    results.cell(row=summary + 5, column=10, value=f"=SUM(J2:J{last})")
    results.cell(row=summary + 6, column=2, value="Average cost per question (USD)")
    results.cell(row=summary + 6, column=10, value=f"=AVERAGE(J2:J{last})")

    widths = {"A": 5, "B": 40, "C": 28, "D": 55, "E": 22, "F": 14, "G": 13,
              "H": 13, "I": 13, "J": 13, "K": 18}
    for col, w in widths.items():
        results.column_dimensions[col].width = w
    results.freeze_panes = "A2"

    rates = wb.create_sheet("Rates")
    rates.append(["Item", "USD per 1M tokens"])
    rates.append(["Input tokens", PRICE_INPUT_PER_M])
    rates.append(["Output tokens (including thinking)", PRICE_OUTPUT_PER_M])
    rates.append([])
    rates.append(["Source", PRICE_SOURCE])
    rates.append(["Note", "Change the blue cells above to update every cost in the Results sheet."])
    for cell in rates[1]:
        cell.font = Font(bold=True)
    rates.column_dimensions["A"].width = 36
    rates.column_dimensions["B"].width = 70
    for coord in ("B2", "B3"):
        rates[coord].font = Font(color="0000FF")

    notes = wb.create_sheet("Method")
    method = [
        "How each measure was taken",
        "Accuracy: the answer is compared with the expected keywords in test_set.json. "
        "1 = all keywords found, 0.5 = some found, 0 = none found. Keyword matching is a simple check, "
        "so read the answers and override any score that is unfair.",
        "Time: wall-clock seconds from sending the question to receiving the final answer.",
        "Tokens: taken from Gemini's usage data for each question. Output includes thinking tokens.",
        "Cost: tokens multiplied by the rates in the Rates sheet.",
        "Guardrails applied: step limit of 4 and cost cap of 60,000 tokens per question.",
        "Test set: 10 questions about Zomato, from test_set.json.",
    ]
    for line in method:
        notes.append([line])
    notes["A1"].font = Font(bold=True)
    notes.column_dimensions["A"].width = 120
    for row in notes.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    wb.save(path)


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY is not set. Add it to the .env file first.")

    with open(TEST_SET, "r", encoding="utf-8") as f:
        tests = json.load(f)

    client = genai.Client()
    rows = []
    for i, test in enumerate(tests, start=1):
        print(f"\n[{i}/{len(tests)}] {test['question']}")
        start = time.perf_counter()
        result = answer_question(client, test["question"])
        seconds = time.perf_counter() - start

        accuracy, found = score(result["answer"], test["keywords"])
        print(f"  answer: {result['answer']}")
        print(f"  accuracy: {accuracy}  time: {seconds:.1f}s  "
              f"tokens in/out: {result['tokens_in']}/{result['tokens_out']}  "
              f"cost: ${cost_usd(result['tokens_in'], result['tokens_out']):.6f}")

        rows.append({
            "question": test["question"], "expected": test["expected"],
            "answer": result["answer"], "found": found, "accuracy": accuracy,
            "tokens_in": result["tokens_in"], "tokens_out": result["tokens_out"],
            "seconds": seconds, "outcome": result["outcome"],
        })

    write_workbook(rows, RESULTS_XLSX)
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)

    avg_acc = sum(r["accuracy"] for r in rows) / len(rows)
    total_cost = sum(cost_usd(r["tokens_in"], r["tokens_out"]) for r in rows)
    avg_time = sum(r["seconds"] for r in rows) / len(rows)
    print("\n" + "=" * 60)
    print(f"Average accuracy: {avg_acc:.2f}")
    print(f"Average time:     {avg_time:.1f} seconds per question")
    print(f"Total cost:       ${total_cost:.6f}")
    print(f"Saved to: {RESULTS_XLSX}")


if __name__ == "__main__":
    main()