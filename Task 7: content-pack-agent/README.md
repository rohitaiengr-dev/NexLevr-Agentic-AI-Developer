# Multi-Step Content Agent (Task 7)

For one brand, this agent produces a weekly content pack: one blog draft, three social posts, and one newsletter. Four roles work in order.

## The four roles

1. **Planner.** Gemini reads the brand name and writes a theme and five pieces, each with a topic, a search query, and key points.
2. **Researcher.** For each piece, the script runs a DuckDuckGo search and numbers the results as sources.
3. **Writer.** Gemini drafts each piece using only those sources, and puts a source number after each factual claim.
4. **Reviewer.** Gemini checks every sentence. A factual sentence with no source, or with a source number that doesn't exist, is "caught." The writer then revises the piece. This repeats up to 2 times. Any problem left after the last round is marked as unresolved.

## Files

| File | Purpose |
|---|---|
| `content_pack_agent.py` | The agent: all four roles, the log, and the Word file |
| `research_agent.py` | Shared helper (retry on busy server, model name), copied from Task 4 |
| `requirements.txt` | Python packages |
| `packs/` | Word content packs (created automatically) |
| `tool_log.jsonl` | The tool call log (created automatically) |

Create a `.env` file in this folder with `GEMINI_API_KEY=your-key`. Keep it out of GitHub.

## Run it

```
pip install -r requirements.txt
python content_pack_agent.py Spotify
```

Output: a Word file in `packs/`, named after the brand and the date.

## The tool call log

Every action goes into `tool_log.jsonl`, one line per action, with a timestamp:
- the start of the run and the brand
- the plan the planner made
- each search: the query and how many sources came back
- each model call: input and output tokens
- each claim the reviewer caught, with the sentence and the reason
- each revision the writer made after review
- any early stop

Open it in VS Code to see the full trail. For the submission, the Word file's "Reviewer catches" section shows the caught claims for each piece.

## Guardrails

- **Model call limit:** 40 model calls per run (`MAX_MODEL_CALLS`). The run stops if it reaches the limit.
- **Token cap:** 150,000 tokens per run (`TOKEN_BUDGET`).
- **Review rounds:** at most 2 revisions per piece (`MAX_REVIEW_ROUNDS`).
- **Search:** 4 results per search, with a short pause between searches.

If a guardrail stops the run, the pieces already finished are still saved, and the Word file notes that the run stopped early.

## Check before you submit

- **Read the pack.** The reviewer checks for missing source numbers, not whether the source says what the writer claims. Open a few source links and compare them with the text.
- **Check the reviewer catches.** The catches show what was fixed. A piece with no catches isn't automatically right.
- **Check the unresolved section.** Anything listed there still needs manual checking.
- **Results change.** Running the agent again gives a different pack.