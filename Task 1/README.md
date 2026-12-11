# AI Tool-Use: Product Price Lookup

A small Python script where a Gemini model calls one function (`get_product_price`) to look up a product's price in a local JSON file, then uses the result to answer the user.

## Files

| File | Purpose |
|---|---|
| `tool_use_price.py` | The script: tool function, tool schema, and the tool-use loop |
| `products.json` | Local price list the tool reads from |
| `requirements.txt` | Python dependency (`google-genai`) |

## Setup

1. Get a Gemini API key from Google AI Studio.
2. Install the dependency:
   ```bash
   pip install -r requirements.txt
   ```
3. Set your key as an environment variable (do not write it in the code):
   ```bash
   # macOS / Linux
   export GEMINI_API_KEY="your-key-here"

   # Windows PowerShell
   $env:GEMINI_API_KEY="your-key-here"
   ```
4. Run:
   ```bash
   python tool_use_price.py
   ```


Alternatively, You can store the key in a .env file as GEMINI_API_KEY=..., or set it in the terminal.


Example session:

```
You: How much is a wireless keyboard?
  [step 1] model requested get_product_price({'product_name': 'wireless keyboard'})
  [step 1] tool returned {'product': 'wireless keyboard', 'price_inr': 1499, 'found': True}
  [step 2] model gave a final answer
AI: A wireless keyboard costs ₹1499.

You: How much is a gaming monitor?
  [step 1] model requested get_product_price({'product_name': 'gaming monitor'})
  [step 1] tool returned {'product': 'gaming monitor', 'found': False, 'message': '...'}
  [step 2] model gave a final answer
AI: Sorry, I couldn't find a gaming monitor in the price list.
```

## The tool-use loop, step by step

The model never reads files or runs code itself. It only *asks* for a tool, and our program does the work. Each question goes through these steps:

1. **User asks a question.** For example, "How much is a wireless keyboard?" The script adds this to the conversation history and sends it to Gemini.

2. **The model is told what tools exist.** Along with the question, the script sends a *function declaration*: the tool's name (`get_product_price`), a description of when to use it, and the input it needs (`product_name`, a string). The model reads this to decide whether a tool is needed.

3. **The model decides to call the tool.** Instead of a text answer, Gemini returns a *function call* with the tool name and arguments, for example `get_product_price(product_name="wireless keyboard")`. The model is only requesting the call at this point.

4. **Our program checks for the request.** The script looks at the response. If it contains a function call, the loop continues. If it contains only text, that text is the final answer and the loop ends.

5. **Our program runs the tool locally.** The script finds the matching Python function in `TOOL_FUNCTIONS`, passes in the arguments, and the function opens `products.json`, finds the price, and returns a result dictionary. If the product is missing, it returns `found: False` with a message. The model never sees the file itself, only this result.

6. **The result goes back to the model.** The script wraps the result in a function response and adds it to the conversation history, then calls Gemini again. The model now has the question, its own tool request, and the tool's answer.

7. **The model answers.** Gemini reads the tool result and writes a normal text reply, such as "A wireless keyboard costs ₹1499." Since this reply has no function call, the loop stops and the answer is printed.

A `MAX_STEPS` limit stops the loop if the model keeps asking for tools without ever answering.

## Why this matters

Without tools, the model would have to guess prices. With tools, the model decides *when* to look something up, your code controls *what actually runs*, and the answer is based on real data from your file.

## Test cases

- A product in the list (`usb-c charger`): should return ₹799.
- A product in a different letter case (`Bluetooth Headphones`): should still match.
- A product not in the list (`gaming monitor`): should say it was not found, without making up a price.