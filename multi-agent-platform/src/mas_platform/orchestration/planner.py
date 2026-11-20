"""Planning, role negotiation and re-planning.

- Planner.plan:      goal -> Plan (sub-tasks, assignees, dependencies) with one JSON-mode LLM call.
- Planner.negotiate: every assigned agent reviews its sub-task and accepts or declines
                     (suggesting a better agent); declined sub-tasks are reassigned.
- Planner.replan:    after a failure, plan only the remaining work given what succeeded/failed.
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.schemas import Plan, SubtaskPlan
from ..llm import LLMError

PLAN_PROMPT = """You are the planner of a multi-agent team. Break the user's goal into a SMALL number
(1-6) of concrete sub-tasks and assign each to the best agent.

## Agents
{roster}

## Rules
- Each sub-task must be self-contained and verifiable; say which file(s) to produce if relevant.
- Use `depends_on` to list ids of sub-tasks whose results are needed first. Sub-tasks without
  dependencies run in parallel.
- Simple goals should have just 1 sub-task. Don't invent work.
- Documents are Markdown (.md) or plain text (.txt). Plan a self-contained .html file only if the human
  asked for it or the task can't be done in .md/.txt (e.g. browser slides, an interactive app). Never plan
  PDF, Word, PowerPoint or Excel outputs.
- Human-in-the-loop (decide this FIRST): set "needs_clarification" to ONE message with 1-3 short
  numbered questions when
    (a) the human invites questions or discussion ("you can ask me", "discuss ... with me"), or
    (b) a good result depends on details only the human knows (names, preferences, audience, goals,
        time horizon, risk tolerance, which repo/URL),
  and the recent conversation doesn't already answer them. Ask only about the decisions that matter
  most; leave technical choices to the team. Examples:
    "write a poem for my friend" -> "What is your friend's name and what do they like?"
    "invest my money, you can ask me about my goals" -> "1. What is the money for and when will you
    need it? 2. How would you feel about a 30% drop in a year? 3. Any stocks or sectors to avoid?"
  If the goal is clear or the details are unimportant, use null.
- If the human said they want to discuss a key choice the team will only be able to make after some
  research (e.g. which story to cover, which design to pick), add a sub-task for the coordinator to
  present 2-3 options with a recommendation and confirm the choice with the human (ask_human) before
  the work that depends on it.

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
            if not subtasks and data.get("needs_clarification"):   # asking first: keep the question
                return Plan(goal=goal, subtasks=[SubtaskPlan(id="s1", goal=goal, assignee=self.fallback_agent)],
                            needs_clarification=data["needs_clarification"])
            if not subtasks:
                raise ValueError("empty plan")
            return Plan(goal=goal, subtasks=subtasks, needs_clarification=data.get("needs_clarification") or None)
        except LLMError:   # the AI service is down: say so instead of hiding it behind a one-step plan
            raise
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
        bids: dict[str, dict[str, tuple[float, str]]] = {s.id: {} for s in plan.subtasks}
        # the coordinator runs the auction; it only bids on sub-tasks the planner gave it (e.g. a tech
        # lead's spec), so it keeps real work of its own but can't grab the specialists' work
        own = [s for s in plan.subtasks if s.assignee == self.fallback_agent]
        bidders = {a: sp for a, sp in specs.items() if a != self.fallback_agent or own} or specs
        for agent_id, spec in bidders.items():
            mine = own if agent_id == self.fallback_agent and len(bidders) > 1 else plan.subtasks
            allowed = {s.id for s in mine}
            try:
                data = self.llm.chat_json([{"role": "user", "content": BID_PROMPT.format(
                    agent_id=spec.id, role=spec.role, description=spec.description, tools=", ".join(spec.tools),
                    goal=plan.goal, subtasks="\n".join(f"- {s.id}: {s.goal}" for s in mine))}],
                    temperature=0.0, max_tokens=2000)
            except Exception:
                continue
            said = []
            for bid in data.get("bids") or []:
                sid = str(bid.get("id", ""))
                if sid not in bids or sid not in allowed:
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
                post(self.fallback_agent, f"🏁 {s.id} → @{best} with {offers[best][0]:g}/10{note}")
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
