"""Public product facts for the help tool, independent of current account or device state."""

from ..goal_schedule import FREQUENCIES
from ..live import CHECK_IN_FOLLOW_UP_SECONDS, CHECK_IN_REPLY_SECONDS
from ..privacy.chat_topics import TOPICS


def product_help():
    return {
        "check_ins": {
            "control": "Settings → Proactive Assistance",
            "public_notice": "Spoken invitations can announce a card without reading personal details",
            "personal_readout": "Requires Read personal details when authorized, an unlocked workspace, "
                                "continuous audio recording off and private voice authorization",
            "replies": "Live Conversation and microphone permission required. Video recording alone does not count.",
            "continuous_audio_on": "Brief hands-free reply window during ongoing recording",
            "continuous_audio_off": {
                "control": "Use the microphone when audio recording is off",
                "default": "Off for each account on each device. No check-in listening while off.",
                "on": "Microphone streams to Excalibur for the check-in. Continuous recording stays off.",
                "public_idle_seconds": {"first_reply": CHECK_IN_REPLY_SECONDS, "follow_up": CHECK_IN_FOLLOW_UP_SECONDS},
                "storage": "Idle audio discarded. Accepted public replies saved as voice clips. Private voice excluded.",
            },
        },
        "voice_approval": {
            "scope": "Protected requests in ordinary voice, independent of Private Chat and check-in settings",
            "review": "Main chat → Approve request in an unlocked workspace",
            "result": "On screen only. Read aloud is a separate action.",
        },
        "goals": {
            "create_or_edit_in": "Chat", "inputs": ["task", "timing"],
            "supports": ["one-time reminders", "recurring goals", "connected Gmail watches"],
            "supported_repeat_minutes": list(FREQUENCIES[1:]), "single_weekly_weekday": True,
            "weekday_subsets": False, "automatic_end_date": False,
        },
        "thinking": {"control": "Chat tools in the composer", "default": "Auto", "options": ["Auto", "On", "Off"]},
        "pages": {
            "location": "iPhone tray or Mac sidebar → Pages → New Page",
            "editing": "Ask Nex or edit HTML, CSS and JavaScript. Preview then Save.",
            "access": "Private to the account. Actions require native approval.",
            "data": "Existing authorized sources. Refresh on open, manually or on a schedule.",
        },
        "chat_tools": {
            "control": "sliders button in the Chat composer", "tools": ["Web search", "Image generation"],
            "Auto": "Nex decides", "On": "Run for the next message", "Off": "Disable in this chat until changed",
        },
        "private_chat": {
            "control": "Settings → Privacy & Security → Private Chat",
            "scope": "New typed messages across the account",
            "automatic": "Any selected chat, attached photo, history lookup, planned tool or text topic",
            "topics": list(TOPICS), "topic_detection": "Model assessment, may miss a match",
            "overrides": "Message options → Private or Chat history for one message",
            "protected": "Protected tools and private quotes always use the inbox",
            "storage": "Outside Chat history and search for up to seven days",
            "providers": "Permitted external tools still receive the data needed to run",
        },
        "app_lock": {
            "iPhone_and_Mac": "Settings → Privacy & Security → Require Biometrics → Don’t Lock",
            "Watch": "Settings → Don’t Lock", "scope": "this device",
        },
    }
