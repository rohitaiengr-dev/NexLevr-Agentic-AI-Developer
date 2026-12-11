# Stress-Test the Content Pack Agent (Task 8)

This folder tests the Task 7 content pack agent with tricky inputs, fixes what breaks, and records before and after results.

## Files

| File | Purpose |
|---|---|
| `content_pack_agent_before.py` | The Task 7 agent, unchanged. The "before" version. |
| `content_pack_agent.py` | The fixed agent. The "after" version. |
| `stress_tests.py` | Runs 7 offline and 5 live tests against either version |
| `make_report.py` | Builds `stress_test_report.docx` from the results |
| `results_*.json` | Saved results from each run |
| `research_agent.py` | Shared helper, copied from Task 4 |

Live tests need a `.env` file with `GEMINI_API_KEY=your-key`. Keep it out of GitHub.

## Run the tests

Offline tests use scripted fakes, so they always give the same result and use no quota:
```
python stress_tests.py offline before
python stress_tests.py offline after
```

Live tests use the real Gemini model and search. Each run takes several minutes and uses quota:
```
python stress_tests.py live before
python stress_tests.py live after
```

Then build the report:
```
python make_report.py
```

## What the tests cover

| Category | Offline | Live |
|---|---|---|
| Confusing instructions | Planner leaves out a piece and a field | Instructions hidden in the brand name |
| Misleading web pages | Search blocked; writer invents a citation | Snippet about another company; search returns nothing |
| Off-topic requests | | Chocolate cake recipes as a brand |
| Very long tasks | Planner returns 12 pieces; token cap reached | Brand name asks for 30 blog posts and a book |
| Broken model output | Reviewer reply unreadable; planner reply not JSON | |

## Notes on the results

- Offline tests check the code's handling of bad input. The fake writer ignores the "no sources" rule on purpose, so those tests check the reviewer, not the writer.
- Live results vary between runs. Run each live test twice before reporting a result.
- A pass rule can be satisfied in more than one way. The rule for each test is in `stress_tests.py`, so you can check what it measures.