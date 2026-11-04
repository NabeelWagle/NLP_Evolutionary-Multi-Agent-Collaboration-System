"""Internet search tool.

Teammate extension. Do not register a placeholder in the gateway: the model
will call it and burn task steps.

Expected signature once a provider is chosen:

    def run(sandbox, arguments) -> str

arguments["query"] is the search string. Return a short plain-text list of
titles, URLs, and snippets. Keep the result under a few thousand characters.
Then add a Tool named "web_search" in build_tool_map and list it on the
researcher or analyst entry in configs/agents.yaml.
"""
