"""stack.agent: the framework's side of the agent stacklet.

`commands` holds the one table of what the agent may run, and writes the
agent's list file. `refusals` holds what a line of the agent may never do.
The package imports nothing on its own, because the host API and
the agent's start hook load only what they use.
"""
