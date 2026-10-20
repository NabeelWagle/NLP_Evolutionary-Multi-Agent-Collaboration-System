"""Two agents in one chat. Plain text goes to both. "@name text" goes to one."""
import json
import os
import urllib.request


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


class Agent:
    def __init__(self, name: str):
        self.name = name
        self.url = os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
        self.key = os.environ["LLM_API_KEY"]
        self.model = os.environ["LLM_MODEL"]
        self.history = []  # this agent's own conversation with the human

    def reply(self, text: str) -> str:
        self.history.append({"role": "user", "content": text})
        body = json.dumps({"model": self.model, "messages": self.history}).encode()
        req = urllib.request.Request(self.url, data=body, headers={
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        })
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        answer = data["choices"][0]["message"]["content"]
        self.history.append({"role": "assistant", "content": answer})
        return answer


if __name__ == "__main__":
    load_env()
    agents = [Agent("agent_a"), Agent("agent_b")]
    while True:
        text = input("you> ").strip()
        if text.lower() in ("quit", "exit"):
            break
        if not text:
            continue

        targets = agents
        if text.startswith("@"):
            name, _, text = text[1:].partition(" ")
            targets = [a for a in agents if a.name == name]
            if not targets:
                print(f"no agent named '{name}'")
                continue

        for agent in targets:
            print(f"{agent.name}: {agent.reply(text)}")