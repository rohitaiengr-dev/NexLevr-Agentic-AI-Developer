# Tech Daily Digest Agent

An agent that reads 5 tech news RSS feeds every day and writes a 5-bullet digest. Each bullet has a short summary, a source link, and a post idea a tech brand could use.

## Files

| File | Purpose |
|---|---|
| `digest_agent.py` | The agent: reads feeds, asks Gemini to write the digest, saves it |
| `feeds.json` | The 5 RSS feeds (change these to use other sources) |
| `run_digest.bat` | Batch file that Windows Task Scheduler runs each day (optional) |
| `requirements.txt` | Python packages needed |
| `digests/` | Folder where each day's digest is saved (created automatically) |

## Setup

1. Get a Gemini API key from Google AI Studio.
2. Create a file named `.env` in this folder with one line:
   ```
   GEMINI_API_KEY=your-key-here
   ```
3. Install the packages:
   ```
   pip install -r requirements.txt
   ```

## Run it

```
python digest_agent.py
```

The digest prints in the terminal and is saved to `digests/digest_YYYY-MM-DD.md`.

## How the agent works, step by step

1. **Read the feeds.** The script loads the 5 feed addresses from `feeds.json`.
2. **Pick the newest article from each feed.** An RSS feed is a list of the latest articles from a site. The first entry is the newest, so each feed gives one item. This gives 5 items, one per source.
3. **Clean the summaries.** Feed summaries often contain HTML tags. The script removes them and shortens the text.
4. **Ask Gemini to write the digest.** The script sends the 5 items to Gemini with instructions: write exactly 5 bullets, use only the given facts, copy the links exactly, and add one post idea per bullet.
5. **Print and save.** The digest is shown in the terminal and saved as a dated Markdown file.

If a feed fails or has no articles, the script prints a warning and continues with the others.

## Run it every day (optional)

Windows Task Scheduler can run the agent each morning without you starting it.

**Create the task (8:00 AM daily):** open Command Prompt in this folder and run:
```
schtasks /create /tn "TechDigestDaily" /tr "\"%CD%\run_digest.bat\"" /sc daily /st 08:00
```

To check it was created, open the Task Scheduler app and look for `TechDigestDaily` in the task list. You can also use the Run button there to test it right away.

The API key is read from `.env`, so the task does not need any extra setup for it. Output from scheduled runs is logged in `run_log.txt`.

**Turn the schedule off (keeps the task, pauses it):**
```
schtasks /change /tn "TechDigestDaily" /disable
```

**Turn it back on:**
```
schtasks /change /tn "TechDigestDaily" /enable
```

**Delete it completely:**
```
schtasks /delete /tn "TechDigestDaily" /f
```

Or, in the Task Scheduler app, right-click the task and choose **Disable** or **Delete**.

Turning the schedule off does not affect the script or your files. You can still run `python digest_agent.py` by hand at any time.

## Changing the feeds

Edit `feeds.json`. Each entry needs a `name` and a `url`, and the URL must be an RSS or Atom feed. Keep exactly 5 entries so the digest stays at 5 bullets.

## Test checklist

- Run `python digest_agent.py`. You should see 5 feed lines and a 5-bullet digest.
- Open a link from the digest and check that it matches the story.
- Check that a file appears in `digests/`.
- Run `python digest_agent.py` a second time to confirm it works on repeat runs.