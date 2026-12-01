"""Present the mailbox read and its scheduling receipt to the reply writer."""

from .reply_instructions import WRITE, WRITE_MAIL_WATCH


def mail_schedule_reply(data, goal, *, watch):
    tools = data["tools"]
    name = "goal" if "goal" in tools else "manage_goal"
    receipt = tools[name] | {"saved": bool(goal.goal_id)}
    if watch:
        context = {key: data[key] for key in ("question", "language", "local_time")}
        watch_receipt = {key: value for key, value in receipt.items() if key != "schedule_text"}
        return WRITE_MAIL_WATCH, context | {"history": [], "tools": tools | {name: watch_receipt}}

    if tools.keys() == {"gmail", "goal"} and not any(receipt.get(k) for k in ("frequency_minutes", "updated", "check_in")):
        instructions = (WRITE + "\nGive the mailbox finding and its source. The one_time_reminder receipt represents "
                        "the sole scheduling operation. If saved, describe that one record once with its committed "
                        "local time. Use its actual status if it could not be saved.")
        return instructions, data | {"tools": {"gmail": tools["gmail"], "one_time_reminder": receipt}}

    return WRITE, data | {"tools": tools | {name: receipt}}
