# client.py
"""
Interactive MCP client for the CEA-Curie HPC Job Monitoring Agent.

This client connects an LLM to the MCP server that exposes tools for:
- job status lookup
- job runtime lookup
- outlier detection
- user-level monitoring
- cluster-level monitoring

Author: Saurav Kant Kumar
"""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from mcp_use import MCPAgent, MCPClient
from datetime import datetime, UTC


# -------------------------------------------------------------------
# Configuration
# -------------------------------------------------------------------

CONFIG_FILE = "cea_mcp_config.json"
MEMORY_DIR = Path("memory")
MEMORY_FILE = MEMORY_DIR / "conversation_history.jsonl"

SYSTEM_CONTEXT = """
You are an HPC operations monitoring assistant.

You have access to MCP tools connected to the CEA-Curie HPC job dataset stored in Elasticsearch.

Use the tools to answer questions about:
- job details
- job status
- job runtime
- user-level runtime outliers
- user failure rates
- user wait-time delays
- cluster/job health patterns

Important dataset context:
- status = 1 means completed
- status = 0 means failed
- status = 5 means cancelled
- run_time and wait_time are measured in seconds
- submit_time may be based on a synthetic timeline if converted during ingestion

When answering, explain results clearly and avoid inventing data.
If a tool returns an error or no result, say so clearly.
"""


# -------------------------------------------------------------------
# Persistent conversation logging
# -------------------------------------------------------------------

def ensure_memory_dir() -> None:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)


def save_turn(role: str, content: str) -> None:
    """
    Save each conversation turn to a JSONL file.
    This persists across client/server restarts.
    """
    ensure_memory_dir()

    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "role": role,
        "content": content,
    }

    with open(MEMORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_recent_memory(limit: int = 20) -> str:
    """
    Load recent conversation turns from disk and format them
    as context for the agent.
    """
    if not MEMORY_FILE.exists():
        return ""

    records = []

    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        for line in f:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    recent = records[-limit:]

    if not recent:
        return ""

    formatted = ["Recent conversation history:"]
    for item in recent:
        role = item.get("role", "unknown")
        content = item.get("content", "")
        formatted.append(f"{role}: {content}")

    return "\n".join(formatted)


def clear_memory_file() -> None:
    """
    Clear saved conversation history.
    """
    ensure_memory_dir()
    with open(MEMORY_FILE, "w", encoding="utf-8"):
        pass


# -------------------------------------------------------------------
# Main chat loop
# -------------------------------------------------------------------

async def run_hpc_monitoring_chat():
    """
    Run an interactive MCP chat session for CEA-Curie HPC monitoring.
    """
    load_dotenv()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "OPENAI_API_KEY not found. Please add it to your .env file."
        )

    os.environ["OPENAI_API_KEY"] = api_key

    print("Initializing CEA-Curie HPC MCP Monitoring Agent...")

    client = None

    try:
        client = MCPClient.from_config_file(CONFIG_FILE)

        llm = ChatOpenAI(
            model="gpt-4o",
            temperature=0
        )

        agent = MCPAgent(
            llm=llm,
            client=client,
            max_steps=15,
            memory_enabled=True
        )

        recent_memory = load_recent_memory(limit=20)

        startup_prompt = SYSTEM_CONTEXT
        if recent_memory:
            startup_prompt += "\n\n" + recent_memory

        await agent.run(startup_prompt)

        print("\n======= CEA-Curie HPC MCP Monitoring Chat =======")
        print("Type 'exit' or 'quit' to end the conversation.")
        print("Type 'clear' to clear in-memory and saved conversation history.")
        print("Type 'memory' to show the saved memory file location.")
        print("=================================================\n")

        while True:
            user_input = input("\nYou: ").strip()

            if not user_input:
                continue

            if user_input.lower() in {"exit", "quit"}:
                print("Ending conversation...")
                break

            if user_input.lower() == "clear":
                agent.clear_conversation_history()
                clear_memory_file()
                print("Conversation history cleared.")
                continue

            if user_input.lower() == "memory":
                print(f"Saved conversation file: {MEMORY_FILE.resolve()}")
                continue

            save_turn("user", user_input)

            print("\nAssistant: ", end="", flush=True)

            try:
                response = await agent.run(user_input)

                response_text = str(response)
                print(response_text)

                save_turn("assistant", response_text)

            except Exception as e:
                error_msg = f"Error while running agent: {e}"
                print(f"\n❌ {error_msg}")
                save_turn("error", error_msg)

    finally:
        if client and client.sessions:
            await client.close_all_sessions()


if __name__ == "__main__":
    asyncio.run(run_hpc_monitoring_chat())