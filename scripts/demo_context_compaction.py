"""Run the context compactor against Ollama and print the input and output."""

import argparse
import os
from pathlib import Path

from pydantic import TypeAdapter

from harness.enums import RoleEnum
from harness.memory.context_compaction import ContextCompactor
from harness.providers import DEFAULT_HOST, OllamaModel
from harness.tools import ToolRegistry
from harness.types import Message


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:4b", help="Installed Ollama model to use.")
    parser.add_argument("--input", type=Path, help="Optional JSON file containing an array of messages.")
    args = parser.parse_args()

    if args.input is None:
        messages = [
            Message(role=RoleEnum.USER, content="Add a /health endpoint. Return HTTP 200 without querying the database."),
            Message(role=RoleEnum.ASSISTANT, content="I suggest checking the database connection in the endpoint."),
            Message(role=RoleEnum.USER, content="Keep /health as a liveness check. Put database readiness in /ready later."),
            Message(role=RoleEnum.ASSISTANT, content="The routes are still unimplemented. Next, add /health and test its status."),
        ]
    else:
        messages = TypeAdapter(list[Message]).validate_json(args.input.read_bytes())

    print(f"Model: {args.model}\n\nInput messages", flush=True)
    for index, message in enumerate(messages):
        print(f"[{index}] {message.model_dump_json(exclude={'created_at'}, exclude_defaults=True)}")
    print("\nStructured summary", flush=True)

    engine = OllamaModel(ToolRegistry(), host=os.environ.get("OLLAMA_HOST", DEFAULT_HOST))
    try:
        summary = ContextCompactor(engine, model=args.model).compact(messages)
        print(summary.model_dump_json(indent=2))
        print(f"\nCompaction message\n\n{summary.to_text()}")
    finally:
        engine.close()


if __name__ == "__main__":
    main()
