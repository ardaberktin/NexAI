"""Run feed and goal work independently of chat and recording jobs."""

import logging
import threading

from .active_memory import ActiveMemory
from .activities.coaching import evaluate
from .activities.screen_recognition import recognize_screen
from .clock_alerts import ClockAlerts
from .feed import Feed
from .goal_follow_up_jobs import GoalFollowUpJobs
from .goal_follow_up_notices import GoalFollowUpNotices
from .goal_follow_up_pdfs import deliver_pdfs
from .goal_update_pdfs import deliver_update_pdfs
from .goals import Goals
from .memory_encoder import model_folder
from .pages.refresh import PageRefresh
from .push_queue import PushQueue
from .workspace_ideas import WorkspaceIdeas

logger = logging.getLogger(__name__)


def run_until_stopped(job, label, interval, stop, enabled):
    while not stop.is_set():
        try:
            if enabled():
                job()
        except Exception as exc:  # noqa: BLE001 - keep scheduled jobs running after an individual failure.
            logger.warning("Nex %s failed (%s)", label, type(exc).__name__)
        stop.wait(interval)


def start_workspace_jobs(store, engines, settings, stop, *, enabled=lambda: True):
    if model_folder(store).is_dir():
        threading.Thread(target=ActiveMemory(store).backfill, args=(stop, enabled),
                         name="private-memory-index", daemon=True).start()
    feed = Feed(store)
    goals = Goals(store, engines.classify_background, generate=engines.generate_background)
    follow_ups = GoalFollowUpJobs(store, engines.generate_background)
    notices = GoalFollowUpNotices(store, engines.generate_background)
    ideas = WorkspaceIdeas(store)

    def curate(messages, tokens):
        # Curation is optional when chat/recording already owns the model.
        return engines.generate(messages, tokens, settings.read(), wait=False, thinking=False)

    def build_edition():
        feed.run(curate)

    jobs = (
        (lambda: recognize_screen(store, engines.generate_background), "screen observations", 15),
        # The live service writes observations in another process. Watch for new activity
        # across that boundary. Only an eligible change or a fresh follow-up runs inference.
        (lambda: evaluate(store, engines.generate_background), "activity check-ins", 3),
        (PageRefresh(store, engines.generate_page).run, "page refresh", 1),
        (build_edition, "daily feed", 5),
        (lambda: ideas.run(engines.generate_background), "workspace ideas", 2),
        (goals.run, "scheduled goals", 5),
        (ClockAlerts(store).run, "alarms and timers", 1),
        (follow_ups.decide, "goal follow-up decisions", 5),
        (follow_ups.deliver, "goal follow-up delivery", 5),
        (lambda: deliver_pdfs(store, engines.generate_background), "goal follow-up PDFs", 5),
        (lambda: deliver_update_pdfs(store, engines.generate_background), "goal update PDFs", 5),
        (notices.run, "goal follow-up confirmations", 5),
        (PushQueue(store).run, "iPhone push", 2),
    )
    for job, label, interval in jobs:
        threading.Thread(target=run_until_stopped, args=(job, label, interval, stop, enabled),
                         name=label.replace(" ", "-"), daemon=True).start()
