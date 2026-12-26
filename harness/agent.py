"""The agent's side of a run, inside its sealed container: no network, only the manager's socket.

It drives the loop and nothing more. The manager holds the conversation, calls the model, and
reviews and runs each tool call, so nothing in here can change the record or reach a tool or
model by itself. Tools that run code would run in here later, which is why it's a container.
"""

from __future__ import annotations

import json
import socket
import sys


class Manager:
    def __init__(self, path: str):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.file = self.socket.makefile("rwb")

    def ask(self, op: str, **fields: object) -> dict:
        self.file.write((json.dumps({"op": op, **fields}) + "\n").encode())
        self.file.flush()
        line = self.file.readline()
        if not line:
            raise ConnectionError("The manager closed the connection.")
        return json.loads(line)


def run(path: str) -> None:
    manager = Manager(path)
    while True:
        if manager.ask("next").get("stop"):
            return
        while True:
            step = manager.ask("model")
            calls = step.get("tool_calls") or []
            if step.get("error") or not calls:
                break
            for call_id in calls:
                if manager.ask("tool", id=call_id).get("stop"):
                    return  # a review stopped the run: nothing more
        if manager.ask("reply").get("stop"):
            return


if __name__ == "__main__":
    run(sys.argv[1])
