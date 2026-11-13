"""Planning, role negotiation and re-planning.

- Planner.plan:      goal -> Plan (sub-tasks, assignees, dependencies) with one JSON-mode LLM call.
- Planner.negotiate: every assigned agent reviews its sub-task and accepts or declines
                     (suggesting a better agent); declined sub-tasks are reassigned.
- Planner.replan:    after a failure, plan only the remaining work given what succeeded/failed.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..core.schemas import Plan, SubtaskPlan

PLAN_PROMPT = """You are the planner of a multi-agent team. Break the user's goal into a SMALL number
(1-6) of concrete sub-tasks and assign each to the best agent.

## Agents
{roster}

## Rules
- Each sub-task must be self-contained and verifiable; say which file(s) to produce if relevant.
- Use `depends_on` to list ids of sub-tasks whose results are needed first. Sub-tasks without
  dependencies run in parallel.
- Simple goals should have just 1 sub-task. Don't invent work.
- Output documents only as .md or .txt.
- Human-in-the-loop (decide this FIRST): does a good result depend on personal or specific details
  only the human knows (a person's name, their preferences, target audience, which repo/URL to use)?
  If yes, set "needs_clarification" to ONE short question. Example: "write a poem for my friend" ->
  "What is your friend's name and what do they like?". If the goal is clear or details are
  unimportant, use null.

Return a json object:
{{"needs_clarification": "<question or null>",
  "subtasks": [{{"id": "s1", "goal": "...", "assignee": "<agent id>", "depends_on": []}}]}}

## Goal
{goal}
{extra}"""

BID_PROMPT = """You are {agent_id} ({role}): {description}
Your tools: {tools}
The team is splitting up this goal: {goal}

Sub-tasks:
{subtasks}

Bid on every sub-task: how well does it fit YOUR skills and tools? 0 = not at all, 10 = perfect fit.
Be honest; another agent may be better suited.
Return a json object: {{"bids": [{{"id": "s1", "score": 0-10, "reason": "<max 12 words>"}}]}}"""

REPLAN_PROMPT = """You are the planner of a multi-agent team. The original goal was:
{goal}

Already completed:
{done}

Failed (with errors):
{failed}

Plan ONLY the remaining work needed to still reach the goal, avoiding the approach that failed.
Agents:
{roster}
Return a json object: {{"subtasks": [{{"id": "r1", "goal": "...", "assignee": "<agent id>", "depends_on": []}}]}}
Return an empty list if nothing useful can be done."""


class Planner:
    def __init__(self, llm: Any, roster_text: str, agent_ids: list[str], fallback_agent: str):
        self.llm = llm
        self.roster_text = roster_text
        self.agent_ids = agent_ids
        self.fallback_agent = fallback_agent

    # ------------------------------------------------------------------ plan
    def plan(self, goal: str, extra_context: str = "") -> Plan:
        extra = f"\n## Extra context\n{extra_context}" if extra_context else ""
        try:
            data = self.llm.chat_json([{"role": "user", "content": PLAN_PROMPT.format(
                roster=self.roster_text, goal=goal, extra=extra)}], temperature=0.0)
            subtasks = self._parse_subtasks(data, goal)
            if not subtasks:
                raise ValueError("empty plan")
            return Plan(goal=goal, subtasks=subtasks, needs_clarification=data.get("needs_clarification") or None)
        except Exception:
            return Plan(goal=goal, subtasks=[SubtaskPlan(id="s1", goal=goal, assignee=self.fallback_agent)])

    def _parse_subtasks(self, data: dict, goal: str, prefix: str = "s") -> list[SubtaskPlan]:
        subtasks = []
        for i, s in enumerate(data.get("subtasks") or []):
            assignee = s.get("assignee") if s.get("assignee") in self.agent_ids else self.fallback_agent
            subtasks.append(SubtaskPlan(
                id=str(s.get("id") or f"{prefix}{i + 1}"), goal=str(s.get("goal", goal)),
                assignee=assignee, depends_on=[str(d) for d in s.get("depends_on") or []],
            ))
        ids = {s.id for s in subtasks}
        for s in subtasks:  # drop unknown / self dependencies
            s.depends_on = [d for d in s.depends_on if d in ids and d != s.id]
        return subtasks

    # ------------------------------------------------------------------ negotiation (bidding)
    def negotiate(self, plan: Plan, specs: dict[str, Any],
                  post: Callable[[str, str], None] | None = None) -> Plan:
        """Role negotiation by bidding: every agent scores how well each sub-task fits it (0-10) and
        each sub-task goes to the highest bidder. The planner's original choice wins ties.
        `specs` maps agent id -> AgentSpec; `post(sender, text)` writes to the group chat."""
        if len(plan.subtasks) < 2:  # a single obvious task needs no auction
            return plan
        listing = "\n".join(f"- {s.id}: {s.goal}" for s in plan.subtasks)
        bids: dict[str, dict[str, tuple[float, str]]] = {s.id: {} for s in plan.subtasks}
        # the coordinator (fallback agent, usually "manager") runs the auction instead of bidding,
        # unless it is the only agent around
        bidders = {a: sp for a, sp in specs.items() if a != self.fallback_agent} or specs
        def ask_bid(item):
            agent_id, spec = item
            try:
                return agent_id, self.llm.chat_json([{"role": "user", "content": BID_PROMPT.format(
                    agent_id=spec.id, role=spec.role, description=spec.description, tools=", ".join(spec.tools),
                    goal=plan.goal, subtasks=listing)}], temperature=0.0, max_tokens=400)
            except Exception:
                return agent_id, None

        with ThreadPoolExecutor(max_workers=len(bidders)) as pool:
            replies = list(pool.map(ask_bid, bidders.items()))
        for agent_id, data in replies:
            if data is None:
                continue
            said = []
            for bid in data.get("bids") or []:
                sid = str(bid.get("id", ""))
                if sid not in bids:
                    continue
                try:
                    score = max(0.0, min(10.0, float(bid.get("score", 0))))
                except (TypeError, ValueError):
                    continue
                reason = str(bid.get("reason", ""))[:100]
                bids[sid][agent_id] = (score, reason)
                said.append(f"{sid}: {score:g}/10 ({reason})")
            if post and said:
                post(agent_id, "🙋 My bids: " + "; ".join(said))
        for s in plan.subtasks:
            offers = bids[s.id]
            if not offers:
                continue
            original = s.assignee
            # planner's pick gets +0.5 so it keeps the task unless someone is clearly better
            best = max(offers, key=lambda a: offers[a][0] + (0.5 if a == original else 0.0))
            s.assignee = best
            if post:
                note = "" if best == original else f" (planner suggested {original})"
                post("manager", f"🏁 {s.id} → @{best} with {offers[best][0]:g}/10{note}")
        return plan

    # ------------------------------------------------------------------ re-planning
    def replan(self, goal: str, done: list[str], failed: list[str]) -> list[SubtaskPlan]:
        try:
            data = self.llm.chat_json([{"role": "user", "content": REPLAN_PROMPT.format(
                goal=goal, done="\n".join(done) or "(nothing)", failed="\n".join(failed) or "(nothing)",
                roster=self.roster_text)}], temperature=0.0)
            return self._parse_subtasks(data, goal, prefix="r")[:3]
        except Exception:
            return []
