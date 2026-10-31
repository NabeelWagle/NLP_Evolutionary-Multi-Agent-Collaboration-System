#!/usr/bin/env bash

(
set -e

mkdir -p multi-agent-platform
cd multi-agent-platform

# Top-level files
touch README.md pyproject.toml .env.example .gitignore

# Configuration
mkdir -p configs
touch configs/{system,agents}.yaml

# Main package
mkdir -p src/mas_platform
touch src/mas_platform/{__init__,cli,app,settings}.py

# Package directories
mkdir -p src/mas_platform/{core,llm,agents,orchestration,tools,sandbox,memory,human,evaluation}
mkdir -p src/mas_platform/agents/prompts

# Core schemas and events
touch src/mas_platform/core/{__init__,schemas,events}.py

# LLM adapter
touch src/mas_platform/llm/{__init__,client}.py

# Agent runtime
touch src/mas_platform/agents/{__init__,agent,registry}.py

# Orchestration
touch src/mas_platform/orchestration/{__init__,controller,planner,router,task_store}.py

# Tools
touch src/mas_platform/tools/{__init__,gateway,search,files,python_exec,git}.py

# Sandboxing
touch src/mas_platform/sandbox/{__init__,manager,artifacts}.py

# Memory
touch src/mas_platform/memory/{__init__,store,retrieval,reflection}.py

# Human interaction
touch src/mas_platform/human/{__init__,approvals}.py

# Evaluation implementation
touch src/mas_platform/evaluation/{__init__,runner,checks,metrics}.py

# Tests
mkdir -p tests/{unit,integration,end_to_end}

# Evaluation datasets and results
mkdir -p evaluation/{dev_tasks,results}

# Sandbox image
mkdir -p docker
touch docker/Dockerfile.agent

# Documentation
mkdir -p docs
touch docs/{architecture,interfaces,evaluation_protocol,contribution_log}.md

# Local runtime data
mkdir -p runtime/{agents,checkpoints,logs}

# Placeholders for otherwise-empty directories
touch src/mas_platform/agents/prompts/.gitkeep
touch tests/{unit,integration,end_to_end}/.gitkeep
touch evaluation/{dev_tasks,results}/.gitkeep

printf 'Project scaffold created in: %s\n' "$PWD"
)