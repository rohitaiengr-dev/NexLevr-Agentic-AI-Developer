# Business Research Agent

An agent that takes a company name, searches public web sources, and writes a one-page brief with citations. Any point the agent cannot verify is marked as unverified.

## What the brief contains

1. What the company sells
2. Who its customers are
3. Its online presence
4. 3 growth ideas (labelled as suggestions, each based on a cited fact)
5. Unverified points

## Files

| File | Purpose |
|---|---|
| `research_agent.py` | The agent: search, write, check, and save |
| `requirements.txt` | Python packages needed (`ddgs` for search, `google-genai` for writing) |
| `briefs/` | Word files for each brief (created automatically) |

## Setup

1. Create a `.env` file in this folder with one line:
   ```
   GEMINI_API_KEY=your-key-here
   ```
2. Install the packages:
   ```
   pip install -r requirements.txt
   ```

## Run it

```
python research_agent.py Zomato
```

To use a different company, change the name. You can also run `python research_agent.py` with no name, and the script will ask you for one.

The brief prints in the terminal, and a Word file is saved to `briefs/`, named after the company and the date.

## How the agent works, step by step

1. **Search.** The script runs four DuckDuckGo searches about the company (products, customers, online presence, growth news). It needs no API key.
2. **Collect sources.** The script keeps a numbered list of the unique results, with each page's title, link, and snippet.
3. **Write the brief.** Gemini writes the five sections using only the search snippets. The Gemini key is used only for this step. Each claim ends with a source number, such as `[2]`. The model is told to mark anything it cannot support as `[UNVERIFIED]`.
4. **Check the brief.** The script looks for problems and lists them under "Verification checks":
   - a required section is missing
   - a citation number does not match any source
   - a line has no citation and is not marked unverified
   - the brief is longer than about one page
   - the agent marked points as unverified
5. **Save.** The brief, the source list, and the check results are saved to a Word file.

## Limits to know about

- **The checks are automatic and not a full fact-check.** The script confirms that citation numbers exist and that sections are present. It cannot confirm that a source actually says what the brief claims. You must check that yourself.
- **Snippets are short.** The brief is based on search-result snippets, not full articles, so some facts may be thin. The agent does not open each page.
- **Search may be blocked.** DuckDuckGo can limit repeated searches. If the script reports fewer sources, wait a few minutes and run it again.
- **Results change.** Running the agent again on the same company can produce different facts or sources.

## Test checklist

Run the agent on Zomato, then check the brief:

- Open 3 of the source links and confirm each claim it supports.
- Confirm that every growth idea is labelled "Suggestion" and has a citation.
- Check that the "Unverified points" section lists anything you could not confirm.
- Open the Word file and confirm it fits on about one page.

## Guardrails (Task 5)

The guarded version of the agent is in `guarded_agent.py`. Unlike the Task 4 script, it lets Gemini choose its own steps by calling tools. Four guardrails control it:

| Guardrail | What it does | Setting |
|---|---|---|
| Step limit | Stops the loop after a fixed number of model rounds | `MAX_STEPS = 10` |
| Allowed tools | Blocks any tool not on the list. Blocked requests are logged. | `ALLOWED_TOOLS` |
| Cost cap | Adds up the tokens used and stops when the total reaches the budget | `TOKEN_BUDGET = 60000` |
| Human approval | `publish_to_queue` waits for a person to type `y`. Otherwise nothing is added. | `ask_human()` |

The "publish" action only adds the brief to `publish_queue.json` (ignored by Git) and saves a Word file. Nothing is posted to any website or account.

### Run the agent
```
python guarded_agent.py Zomato
```

### Run the guardrail demo
```
python demo_guardrails.py Zomato
```
The demo runs four tests (step limit, blocked tool, cost cap, approval rejected and approved) and prints PASS or FAIL for each. Tests 2 to 4 call Gemini and search, so they use some quota.