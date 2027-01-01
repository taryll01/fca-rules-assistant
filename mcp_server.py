"""The FCA rules as tools, for any assistant that speaks MCP (Model Context Protocol).

  python mcp_server.py    started by the program that uses it, which passes a login token in FCA_TOKEN

The tools cover the public rules only. Case files are deliberately not offered here.
"""
import os
from datetime import date

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import notes
import search
import service
from auth import NotAllowed

server = MCPServer("fca-rules", log_level="WARNING")


@server.tool()
def ask_fca_rules(question: str) -> str:
    """Ask one question about the FCA's complaint handling rules (DISP 1). The answer cites each rule it uses.
    Ask about the rules in general. Never include anything about the client."""
    if not 3 <= len(question) <= 500:
        raise ToolError("The question must be between 3 and 500 characters.")
    try:
        return service.ask_rules(os.environ.get("FCA_TOKEN", ""), question)[0]
    except NotAllowed as error:
        raise ToolError(str(error))


@server.tool()
def get_fca_rule(number: str) -> str:
    """Fetch the full text of one rule by its number, such as 1.6.1R."""
    service.check_user(os.environ.get("FCA_TOKEN", ""))
    found = search.lookup(number)
    if not found:
        raise ToolError("No rule has that number. Use a number such as 1.6.1R, or ask a question instead.")
    return found[0]["content"]


@server.tool()
def work_out_deadline(kind: str, received: str) -> str:
    """The last day for the final response. kind is payment or other. received is a date such as 2027-01-04."""
    if kind not in ("payment", "other"):
        raise ToolError("kind must be payment or other.")
    try:
        due, rule = notes.deadline(kind, date.fromisoformat(received))
    except ValueError:
        raise ToolError("received must be a real date written as YYYY-MM-DD.")
    return f"{due.isoformat()} [{rule}]"


if __name__ == "__main__":
    server.run()
