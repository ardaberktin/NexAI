"""Reconcile a proposed plan with the account source, write permissions, and requested reads."""

from ..mcp.tool import is_alias
from ..web_intent import permitted_private_query


class InvalidPublicQuery(ValueError):
    pass


class IncompleteConnectedPlan(ValueError):
    """A valid tool proposal covers only part of the requested connected workflow."""


async def check_connected_plan(turn, plan, generate, *, required_mcp, mixed, required_reads, retry):
    names = {tool["name"] for tool in plan.tools}
    if mixed and len(plan.tools) == 1:
        raise IncompleteConnectedPlan("The selected mixed workflow needs the other requested lookup or action as well.")
    if required_reads - names:
        raise IncompleteConnectedPlan("Include the user-requested source reads before proposing an external change.")
    if required_mcp and "web" in required_reads and any(
        tool["name"] == "web" and not permitted_private_query(turn.text, tool.get("query", "").strip())
        for tool in plan.tools
    ):
        raise InvalidPublicQuery("Copy the owner's exact public URL or explicitly requested search topic into query.")
    if not required_mcp or not plan.tools or any(is_alias(name) for name in names):
        return plan
    if retry and not mixed and not required_reads and len(plan.tools) == 1:
        from .agenda_planning import confirm_account_read

        # The advertised first-party action can share an account with its built-in private read.
        # Let an independent typed choice resolve that conflict before dropping the selected write.
        if read := await confirm_account_read(turn, plan.tools[0], generate):
            return read
    raise ValueError("Include a matching MCP tool to use the connected source.")
