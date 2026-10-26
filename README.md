# NLP_Evolutionary-Multi-Agent-Collaboration-System

## Overview
The Evolutionary Multi-Agent Collaboration System is a multi-agent platform designed to bridge human instructions and autonomous AI execution. It brings together heterogeneous agents that communicate, collaboratively decompose complex tasks, interact with humans, execute code, and improve their capabilities through experience.

The project focuses on backend AI engineering, including agent orchestration, tool integration, memory management, isolated execution, and human oversight. Development follows a collaborative workflow with a preferred team size of two to four members.
 
## Communication and Collaboration

### Direct and Group Communication
The platform supports private, one-to-one communication between humans and agents, as well as group conversations involving multiple agents and human participants. These communication channels enable task assignment, coordination, clarification, and progress reporting.

### Autonomous Task Delegation
When a human assigns a high-level task, the agent collective autonomously decomposes it into manageable subtasks, negotiates responsibilities, and delegates work according to agent specializations. Individual agents can also assign subtasks to other specialized agents.

### Human-in-the-Loop Interaction
Human oversight is integrated into the execution workflow. Agents pause and proactively request clarification when instructions are ambiguous or seek permission before performing critical actions.

## Agent Memory and Evolution
Each agent maintains an independent memory mechanism, such as a vector database or local JSON logs, to retain information from previous task executions.

The system uses these records to support experience-based improvement. Agents draw on prior successes and failures to refine their approach to future tasks.

## Workspace Isolation
Each agent operates within a private execution sandbox and maintains a dedicated file system. This separation is designed to prevent unintended data leakage between agents and support independent task execution.

## Tool Integration
Agents interact with external resources through tools that support:
- Internet search and data retrieval.
- File operations, including reading, generating, updating, and deleting files.
- Code writing, testing, and execution, including Python scripts.
- Version control operations, including committing and pushing code to GitHub.

## Document Formats
All document-related tasks and outputs use plain-text formats:
- Markdown (.md)
- Plain text (.txt)

Parsing and generation of complex document formats, including PDF, Word/DOCX, and PowerPoint/PPT, are outside the project scope.

## User Interface
The interface remains minimal and functional, with implementation options including:
- A command-line interface.
- Telegram or Slack bot integrations.
- A basic Gradio or Streamlit text interface.

The primary engineering focus is the AI orchestration backend rather than elaborate frontend design.

## Language Model Backend
The system uses the DeepSeek or HKGAI API as its language model backend to support standardized performance benchmarking across teams. OpenAI and Anthropic APIs are excluded from the project configuration.

Dedicated API keys are provided to each team later in the semester.

## Evaluation

An automated evaluation harness tracks and reports the following metrics:

| Metric | Description |
| --- | --- |
| Task Completion Rate | The percentage of subtasks and overall goals successfully completed without fatal crashes. |
| Execution Time | The total elapsed time from task assignment to final output generation. |

The final evaluation uses a standardized, previously undisclosed test set released to all teams three weeks before the final submission deadline. The system is evaluated against this dataset to produce its final performance metrics.

Performance analysis also examines failure modes and how agent memory evolves during testing.