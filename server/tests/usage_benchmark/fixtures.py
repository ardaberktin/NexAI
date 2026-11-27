"""Closed, synthetic provider boundaries and saved-state evidence for conversation replay."""

import socket
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from unittest.mock import patch

from nex.clock_alerts import ClockAlerts
from nex.goals import Goals
from nex.personal_files import PersonalFiles
from nex.privacy.requests import inbox
from nex.web_html import Page
from nex.web_transport import WebReadError

CHAT_CASES = (
    "parcel-lifecycle", "parcel-casual", "jobs-now", "jobs-remind", "jobs-disconnected",
    "dialogue-correction", "dialogue-language", "clock-timer", "memory-roundtrip", "memory-age-missing",
    "web-lookup", "web-unavailable",
)
VOICE_CASES = ("dialogue-correction", "dialogue-language", "voice-private", "web-lookup", "web-unavailable")
MAIL = (
    {"subject": "Northstar job opening", "sender": "Northstar Studio",
     "body": "Lighting designer vacancy. Apply by December 4. Reference VIOLET-42."},
    {"subject": "Job board receipt", "sender": "BoardMail", "body": "Your board subscription renewed."},
    {"subject": "Job seekers social", "sender": "Studio Club", "body": "Coffee for job seekers. No vacancies."},
)
PAGE = Page("Lumen open house", "https://lumen.example.test/open-house",
            "The Lumen open house is in room C14. Doors open at 10:00 and the demonstration begins at 11:00.")


def restrict_io(model_socket):
    """Install only in the dedicated replay CLI process, including its worker threads."""
    def check(event, args):
        if event == "socket.connect" and (args[0].family != socket.AF_UNIX or args[1] != str(model_socket)):
            raise PermissionError("Replay permits only the requested model socket")
        if event in {"socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"}:
            raise PermissionError("Provider network and subprocesses are disabled in replay")
    sys.addaudithook(check)


@contextmanager
def providers(case, reads):
    def mailbox(_root, intent, query, *_, describe_empty=True):
        reads.append({"account": asdict(intent), "query": query})
        if intent.provider != "gmail" or case == "jobs-disconnected":
            return intent.provider, [], "Test account disconnected"
        # The provider double returns candidate snippets, including distractors, for lexical matches.
        terms = [t.casefold() for t in (intent.topic, *intent.search_variants) if t]
        rows = [m for m in MAIL if not terms or any(
            word in " ".join(m.values()).casefold() for t in terms for word in t.split() if len(word) >= 3)]
        return "Gmail", rows, "" if rows or not describe_empty else "No matching test messages"

    def lookup(request):
        reads.append({"web_query": request.terms, "url": request.url})
        if case == "web-unavailable":
            raise WebReadError("Test search provider unavailable")
        return [PAGE] if "lumen" in (request.terms or request.url or "").lower() else []

    with ExitStack() as stack:
        for target in ("nex.conversation.tools.prepare_account", "nex.accounts.agenda.prepare_account"):
            stack.enter_context(patch(target, side_effect=mailbox))
        stack.enter_context(patch("nex.web_answers.lookup", side_effect=lookup))
        yield


def snapshot(store):
    return {
        "goals": Goals(store).overview(),
        "clocks": ClockAlerts(store).overview(),
        "memory": PersonalFiles(store.root).read("memory")["markdown"],
    }


def receipt(store, identifier):
    return next((item for item in inbox(store.privacy, store)["items"] if item["id"] == identifier), None)
