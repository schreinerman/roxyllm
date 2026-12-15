"""llmproxy - a proxy in front of heterogeneous LLM providers.

llmproxy authenticates clients with its own keys, maps each key to an
account with a selected provider/model set, forwards requests with the
registered provider credentials, and exports openconfig.json client
configurations. See project/agent-memory/MISSION.md.
"""

__version__ = "0.1.0"
