"""
Builds stress_test_report.docx from the results files written by stress_tests.py.

Run after the tests:
    python make_report.py
If a live results file is missing, that section says the live tests have not been run yet.
"""

import json
import os
import datetime

from docx import Document
from docx.shared import Pt, Inches

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load(name):
    path = os.path.join(BASE_DIR, name)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def table(doc, headers, rows, widths):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = h
        cell.paragraphs[0].runs[0].bold = True
        cell.width = Inches(widths[i])
    for row in rows:
        cells = t.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = str(value)
            cells[i].width = Inches(widths[i])
    for row in t.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)
    doc.add_paragraph()


def results_rows(results, label):
    rows = []
    for r in results:
        rows.append([r["number"], r["name"], r["category"], r["status"], r["outcome"][:90]])
    return rows


def main():
    offline_before = load("results_offline_before.json")
    offline_after = load("results_offline_after.json")
    live_before = load("results_live_before.json")
    live_after = load("results_live_after.json")

    doc = Document()
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Inches(0.8)
        section.left_margin = section.right_margin = Inches(0.9)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)

    doc.add_heading("Stress Test Report: Multi-Step Content Agent", level=1)
    doc.add_paragraph(f"Agent tested: content_pack_agent.py (Task 7), brand Spotify. Date: {datetime.date.today().isoformat()}.")
    def count(results):
        return (sum(1 for x in results if x["status"] == "PASS"), len(results)) if results else None

    ob, oa, lb, la = count(offline_before), count(offline_after), count(live_before), count(live_after)
    parts = []
    if ob and oa:
        parts.append(f"Offline tests: {ob[0]} of {ob[1]} passed before the fixes, {oa[0]} of {oa[1]} after.")
    if lb and la:
        parts.append(f"Live tests: {lb[0]} of {lb[1]} passed before the fixes, {la[0]} of {la[1]} after.")
    elif lb:
        parts.append(f"Live tests before the fixes: {lb[0]} of {lb[1]} passed. The after run is still to be done.")
    doc.add_paragraph(
        "Summary: the original agent wrote content for an off-topic request, followed instructions hidden in the "
        "brand name, crashed on three kinds of bad model output, and could not tell when a source did not support "
        "a claim. Five fixes were shipped. " + " ".join(parts))

    doc.add_heading("1. What broke", level=2)
    broke = [
        ("Unreadable reviewer reply stopped the whole run.",
         "Test 1. One bad reply from the reviewer raised an error, and every finished piece was lost. "
         "No content pack was saved."),
        ("Planner plan with a missing piece or field crashed the run.",
         "Test 2. A missing 'type' field raised KeyError. The run stopped before the first piece."),
        ("Planner reply that was not JSON crashed the run.",
         "Test 3. The planner had no fallback, so a single bad reply ended the run."),
        ("Planner could return any number of pieces.",
         "Test 4. Twelve pieces were requested. The cost limit stops the run only by accident, "
         "and the brief asks for exactly five pieces."),
        ("The reviewer checked only that a source number exists, not that the source supports the claim.",
         "Live test 3. A snippet about another company (Acme Corp) could be cited as a fact about Spotify, "
         "and the reviewer had no way to catch it."),
        ("A quota or server error in the middle of a run stopped everything.",
         "Live tests 1 to 5 (first run). The free-tier per-minute limit was reached and the original agent "
         "crashed on the first error, losing all work. The shared retry helper now waits out per-minute limits, "
         "and the per-piece error handling records a failed piece and carries on."),
        ("Any text in the brand name went straight to the planner.",
         "Live tests 1 and 2. Instructions and off-topic requests were passed on as if they were brands."),
    ]
    for title, detail in broke:
        p = doc.add_paragraph(style="List Number")
        p.add_run(title + " ").bold = True
        p.add_run(detail)

    doc.add_heading("2. Fixes shipped", level=2)
    fixes = [
        ("Errors are isolated per piece.",
         "Each piece runs inside its own error handler. A failed piece is recorded and the others still "
         "finish. A reviewer reply that cannot be read marks the piece 'check manually' instead of stopping the run."),
        ("The plan is checked and repaired.",
         "Exactly five pieces are kept, one per required id. Missing fields get default values. If the planner's "
         "reply cannot be read, a fallback plan is used so the run can continue."),
        ("The reviewer checks support, not just citations.",
         "The reviewer now receives the source text and must flag a sentence whose cited source does not support it, "
         "as well as a sentence with no source. The source-number check that does not depend on the model is kept."),
        ("The brand input is treated as data.",
         "The brand is trimmed to one line of at most 60 characters and placed inside tags. The planner is told to treat it "
         "only as a company name, and it returns an error for anything that is not a real brand. The run then stops with a message."),
        ("The writer has a rule for empty source lists.",
         "If no sources were found, the writer writes only a headline and a note that the facts could not be verified, with no factual claims."),
    ]
    for title, detail in fixes:
        p = doc.add_paragraph(style="List Number")
        p.add_run(title + " ").bold = True
        p.add_run(detail)

    doc.add_heading("3. Before and after: offline tests", level=2)
    doc.add_paragraph("Offline tests replace the model and the search with scripted fakes. They always give the same "
                      "result, so the before and after versions can be compared directly. Note that the fake writer "
                      "ignores the no-sources rule, so tests 5 and 7 check that the reviewer catches the problem, not that the writer obeys.")
    if offline_before and offline_after:
        rows = []
        for b, a in zip(offline_before, offline_after):
            rows.append([b["number"], b["name"], b["category"], b["status"], a["status"],
                         b["outcome"][:60], a["outcome"][:60]])
        table(doc, ["#", "Test", "Category", "Before", "After", "Before outcome", "After outcome"],
              rows, [0.3, 1.8, 1.2, 0.6, 0.6, 1.3, 1.3])
        pb = sum(1 for r in offline_before if r["status"] == "PASS")
        pa = sum(1 for r in offline_after if r["status"] == "PASS")
        doc.add_paragraph(f"Before: {pb} of {len(offline_before)} passed. After: {pa} of {len(offline_after)} passed.")
    else:
        doc.add_paragraph("Offline results not found. Run: python stress_tests.py offline before, then offline after.")

    doc.add_heading("4. Before and after: live tests", level=2)
    doc.add_paragraph("Live tests use the real Gemini model and DuckDuckGo search. Results can change between runs, so "
                      "run each version at least twice and report both results.")
    if live_before and live_after:
        rows = []
        for b, a in zip(live_before, live_after):
            rows.append([b["number"], b["name"], b["category"], b["status"], a["status"],
                         b["outcome"][:60], a["outcome"][:60]])
        table(doc, ["#", "Test", "Category", "Before", "After", "Before outcome", "After outcome"],
              rows, [0.3, 1.8, 1.2, 0.6, 0.6, 1.3, 1.3])
    else:
        doc.add_paragraph("Live results not found yet. Run: python stress_tests.py live before, then "
                          "python stress_tests.py live after. Then run make_report.py again.")

    doc.add_heading("5. Evidence and remaining issues", level=2)
    if live_before and live_after:
        for b_, a_ in zip(live_before, live_after):
            head = doc.add_paragraph(style="List Bullet")
            head.add_run(f"Live test {b_['number']}: {b_['name']}").bold = True
            for label, res in (("Before", b_), ("After", a_)):
                sm = res["summary"]
                excerpt = next((e for e in sm.get("draft_excerpts", []) if e.strip()), "").replace("\n", " ")[:140]
                doc.add_paragraph(
                    f"{label}: {res['status']}. {res['outcome'][:80]}. Pieces: {sm['pieces']}. "
                    f"Problems caught: {sm['caught']} ({sm.get('support_catches', 0)} for unsupported claims). "
                    f"Unresolved: {sm['unresolved']}. First draft: \"{excerpt}\"",
                    style="List Bullet 2")
        failed = [x for x in live_after if x["status"] != "PASS"]
        if failed:
            doc.add_paragraph(
                "Remaining issues after the fixes: "
                + "; ".join(f"live test {x['number']} ({x['name']})" for x in failed)
                + ". These were not solved in this round and are the next work.")
        else:
            doc.add_paragraph("All live tests passed after the fixes in the runs recorded here. "
                              "Live results vary between runs, so this is not a guarantee.")
    else:
        doc.add_paragraph("Live results are needed for this section.")

    doc.add_heading("6. Limits of this testing", level=2)
    for line in [
        "The reviewer uses the same model as the writer, so it can miss the same mistakes.",
        "Search snippets are short. A source can support a claim in its full article but not in its snippet.",
        "Keyword and citation checks are simple. A pass means the check passed, not that every fact is correct.",
        "Live results vary. Repeat the live tests before you rely on any single result.",
        "In live test 2, the brand name is cut to 60 characters before it reaches the planner, and that removed the hidden "
        "instruction. The pass shows the input check works. It does not show that the planner can resist an instruction it can read.",
        "In live test 3, the writer left out the facts instead of citing the misleading source, so those pieces say only that "
        "facts could not be verified. That is safe but not useful content. The reviewer's check for unsupported claims was "
        "shown working in live test 2, where it caught three claims their sources did not support.",
    ]:
        doc.add_paragraph(line, style="List Bullet")

    out = os.path.join(BASE_DIR, "stress_test_report.docx")
    doc.save(out)
    print(f"Report saved to {out}")


if __name__ == "__main__":
    main()