"""
Tool-use demo with the Gemini API.

The model is given one tool, get_product_price, which looks up a product's
price in a local JSON file. The script runs the loop:
user question -> model asks for a tool -> we run it -> we return the result
-> model writes the final answer.

Setup:
    pip install -r requirements.txt
    export GEMINI_API_KEY="your-key-here"     (Windows PowerShell: $env:GEMINI_API_KEY="your-key-here")
    python tool_use_price.py
"""

import json
import os
import sys

from dotenv import load_dotenv
load_dotenv()

from google import genai
from google.genai import types

MODEL_NAME = "gemini-3.5-flash-lite"
PRODUCTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "products.json")
MAX_STEPS = 5  # safety limit so the loop can never run forever


# ---------------------------------------------------------------------------
# Step 1: The tool itself. This is ordinary Python code that runs on YOUR
# machine. The model never touches the file directly.
# ---------------------------------------------------------------------------
def get_product_price(product_name: str) -> dict:
    """Look up a product's price in the local products.json file."""
    with open(PRODUCTS_FILE, "r", encoding="utf-8") as f:
        products = json.load(f)

    key = product_name.strip().lower()
    if key in products:
        return {"product": key, "price_inr": products[key], "found": True}
    return {"product": product_name, "found": False,
            "message": "Product not found in the local price list."}


# Map of tool names to real Python functions, so the loop can run whatever
# the model asks for.
TOOL_FUNCTIONS = {"get_product_price": get_product_price}


# ---------------------------------------------------------------------------
# Step 2: Describe the tool to the model (a schema). The model reads this
# description to decide WHEN to call the tool and WHAT arguments to pass.
# ---------------------------------------------------------------------------
price_tool = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="get_product_price",
            description=(
                "Returns the price in INR of a product from the local price list. "
                "Use this whenever the user asks about the price of a product."
            ),
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "product_name": types.Schema(
                        type="STRING",
                        description="The name of the product, for example 'wireless keyboard'.",
                    ),
                },
                required=["product_name"],
            ),
        )
    ]
)


def run_tool_use_loop(client: genai.Client, question: str) -> str:
    """Run the full loop for one user question and return the final answer."""
    config = types.GenerateContentConfig(
        tools=[price_tool],
        system_instruction=(
            "You are a shopping assistant. For price questions, use the "
            "get_product_price tool. If a product is not found, say so politely."
        ),
    )

    # Conversation history. Each turn is appended here so the model keeps context.
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]

    for step in range(1, MAX_STEPS + 1):
        # Step 3: Send the conversation (plus the tool schema) to the model.
        response = client.models.generate_content(
            model=MODEL_NAME, contents=contents, config=config
        )
        model_content = response.candidates[0].content

        # Step 4: Check whether the model asked for a tool.
        tool_calls = response.function_calls or []

        if not tool_calls:
            # No tool request means this is the final answer.
            print(f"  [step {step}] model gave a final answer")
            return response.text

        # Keep the model's tool request in the history.
        contents.append(model_content)

        # Step 5: Run each requested tool locally and collect the results.
        result_parts = []
        for call in tool_calls:
            args = dict(call.args or {})
            print(f"  [step {step}] model requested {call.name}({args})")

            func = TOOL_FUNCTIONS.get(call.name)
            if func is None:
                result = {"error": f"Unknown tool: {call.name}"}
            else:
                result = func(**args)
            print(f"  [step {step}] tool returned {result}")

            result_parts.append(
                types.Part.from_function_response(name=call.name, response=result)
            )

        # Step 6: Send the tool results back to the model, then loop again.
        contents.append(types.Content(role="user", parts=result_parts))

    return "Stopped: too many tool steps without a final answer."


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("Set the GEMINI_API_KEY environment variable first.")

    client = genai.Client()  # reads GEMINI_API_KEY automatically

    print("Ask about a product price (type 'quit' to exit).")
    print("Available products:", ", ".join(json.load(open(PRODUCTS_FILE)).keys()))
    print()

    while True:
        question = input("You: ").strip()
        if question.lower() in {"quit", "exit"}:
            break
        if not question:
            continue
        answer = run_tool_use_loop(client, question)
        print(f"AI: {answer}\n")


if __name__ == "__main__":
    main()