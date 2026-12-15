# Activities and private check-ins

## Review your day

Open **Activities** on a signed-in, unlocked Mac or iPhone. Choose a date, then **Day** or **Last 7 days** for the period ending on that date. The comparison uses the preceding local calendar day or seven days, including daylight-saving changes. Totals cover all devices. The device filter narrows the selected day's timeline.

Nex estimates activity from short camera observations, available room sounds and speech, playback state, enrolled-speaker signals and brief Mac screen descriptions. Cameras and shared screens can contribute when the microphone is off. The server uses capture time to align evidence. Samples can miss an event, misattribute another person's activity or confuse playback with conversation. A gap in coverage carries no information about what you did during it.

- Coverage counts the union of observed time. Two cameras watching the same 15 minutes add 15 minutes. Studying and eating over that interval can each add 15 minutes to their separate totals.
- A camera observation covers at most 60 seconds since the preceding analyzed sample. The first sample covers at most one second. Unclear frames count toward coverage and supersede older detections on that camera.
- Open a period to see its source, confidence and evidence. **Review video for this time** searches retained recordings from any camera intersecting the interval. Observe-only sessions have no saved movie.
- **Correct or delete this activity** changes that source's observations, invalidates affected Daybook summaries and clears dependent cached data. Other independent observations, original audio and saved video have their own controls. Existing copies in answers or backups have separate lifetimes.
- New inferred activities and corrections expire after 90 days by default. Change that period under **Settings → Proactive Assistance**. Reducing retention removes older observations on the next maintenance pass. Existing audio classifications from before the upgrade, recordings and transcripts keep their prior policy.

## Ask about the current moment

Start a camera in **Observe** or **Record video** mode to provide visual observations. Start audio recording separately for room sounds. You can ask in Chat or by voice. When Nex chooses to check current activity, it uses the latest observations from the 90 seconds before you asked. It can wait up to three seconds for an earlier frame already under analysis. A saved video can exist without a finished observation.

In unlocked Chat, the answer appears privately in the thread. For an ordinary spoken request, Nex can announce that approval is needed. Open Nex and approve the request to see the private answer. The lookup stays tied to the moment you asked, even if you approve later. A separate **Private Conversation** pauses ambient recording and camera capture, so it can only refer to earlier observations.

## Confirm habits

Under **Confirmed habits**, choose **Add**, enter a common or custom habit name, time and optional details, then **Confirm and save**. A check-in can suggest an entry. Review the suggested name and supply any missing details before saving. Confirmed entries stay until deleted. The list shows the most recent 200 entries in the selected period.

Optional food estimates use a locally staged FoodData Central CSV download. The owner selects a food and supplies grams. The server reads energy per 100 grams and calculates an approximate value. Camera evidence alone cannot confirm food, amount or calories.

From the server source directory, use a verified [USDA FoodData Central download](https://fdc.nal.usda.gov/download-datasets/) that contains both `food.csv` and `food_nutrient.csv`. Record that edition and its SHA-256 in private deployment notes. Run this as the archive service user for each participating account, using an independently verified digest and the account's encrypted data directory.

```sh
python3.12 -m nex.activities.food "$USDA_CSV_ZIP" "$USDA_SHA256" "$ACCOUNT_DIRECTORY"
```

The importer checks the archive digest, builds a temporary SQLite index and replaces `fooddata.sqlite` after validation. It reads [USDA energy records 1008, 2047 or 2048](https://fdc.nal.usda.gov/Foundation_Foods_Documentation/). The first supported value per food is used. No food data or model weights ship in the source archive. Search and portion calculation run locally.

## Start check-ins

In **Settings → Proactive Assistance**, turn on **Proactive conversations** to let Nex initiate check-ins. This starts off. Enable **Spoken invitations** if Nex may also speak. Leave it off for silent private cards.

Choose the receiving device, timing, coaching interests, form of address and style. Select **Save preferences**. Quiet hours use the time zone of the device saving preferences. Matching start and end hours silence the whole day. The minimum interval between delivered check-ins defaults to 30 minutes. **Snooze** takes effect when saved.

Nex considers a check-in when it detects a new activity or a change in what you are doing. It looks at the latest evidence from each source, including simultaneous activities. At least one activity must have been observed in the last 95 seconds. An unclear frame or nearby speech alone cannot start a check-in. Nex also considers recent ordinary conversation, active goal titles, observed durations, confirmed habits, your preferences and the previous check-in.

Nex can stay silent, wait for a better moment, show a private card, or decide the benefit of speaking outweighs the interruption. You can still receive silent cards with speech enabled.

- A change can prompt a new decision within seconds. The server groups rapid changes and uses the latest evidence. Recognition and model latency also affect timing.
- **Revisit ongoing activity** defaults to five minutes. If Nex chose to wait, it can reconsider the same activity after 45 seconds. Both require a newer observation. Neither guarantees a check-in.
- A running Mac or iPhone checks for an offer about every five seconds. Offers expire 90 seconds after evaluation starts. Nex checks the activity again before delivery and immediately before playing an invitation. A change or loss of evidence cancels stale offers. Only one device can receive a check-in. A private card starts the minimum spacing when claimed and clears after one minute. A locked device starts that spacing when the server confirms its invitation for playback.
- Initiating a check-in cannot write a habit, change a goal, call a connected service or send a push notification. A suspended iPhone cannot poll.

## Answer a spoken invitation

With **Settings → Voice & Recording → Live Conversation** on, you can answer a general invitation naturally while recording. You can interrupt Nex or wait until it finishes. No wake word or button is needed, even when automatic listening for new questions is off. Nex listens for about 12 seconds after the invitation and about 20 seconds after a follow-up. If you stay silent, normal recording continues.

- **While recording**, Nex uses the same live audio path for speech and capture, filters speaker echo and keeps recording. A reply Nex accepts becomes one voice clip in the recording timeline. If live voice is disabled or unavailable, Nex leaves the recorder running and skips spoken playback.
- **When audio recording is off**, a check-in leaves the microphone off by default. Video recording is separate. For hands-free replies, enable **Use the microphone when audio recording is off** in **Proactive Assistance** and allow microphone access. The change applies immediately to this account on this device. Nex streams microphone audio to Excalibur during the check-in without starting continuous recording. It discards idle audio and saves accepted public replies as voice clips.
- Nex uses the invitation, recent conversation and available room cues to decide whether you are replying. It can ignore background conversation, playback and uncertain speech. A separate request goes through the usual live voice workflow and permission checks.
- Decline to end the exchange or ask Nex to wait. When unlocked, you can specify a delay of up to 24 hours. This sets a minimum pause. A future check-in still requires fresh evidence and a new decision.
- **Dismiss** closes the card and cancels a pending invitation or unanswered reply window. Once a conversation is underway, use **End conversation** to stop live voice while keeping ambient recording on.

## Keep personal details private

- The unlocked app presents a private check-in. **Talk privately** starts the separate private voice flow and its authorization checks. Nex receives the previous suggestion as temporary context for up to 12 hours. **Review entry** opens a form when a habit was suggested.
- Nex generates a brief notice without private evidence. Nearby people can hear it and the public exchange that follows. The notice does not ask for permission to read the card. Replying cannot authorize private speech.
- **Allow invitations while locked** permits only this general notice. Return to the unlocked workspace on the same device within one minute to see the card. You can do this without answering by voice. Accepting by voice restarts that minute. Declining, postponing or a change in activity or settings can withdraw the card sooner.
- **Read personal details when authorized** applies when the receiving device is unlocked and is not recording. Nex requires a valid private voice policy. The server denies unattended personal playback when fresh biometric, face, speaker or bystander checks are required. A change in authorization, headphones or workspace access stops playback.
- With listening enabled when recording is off, you can reply after personal playback finishes. The separate private voice session uses the spoken check-in as context, keeps audio out of the archive and ends after about 10 seconds of silence.
- A private check-in can pause recording on your other devices. A recorder resumes automatically when the same private check-in releases it, provided it can still record. Choose **Cancel recording restart** to keep it paused. Starting a separate private conversation or changing accounts cancels automatic restart.
- The private Activities tool can retrieve observations, durations and confirmed entries for Chat. Daybook uses these sources for private briefings. Coaching can consider active goals. The check-in workflow does not publish observations to scheduled goal notifications or turn them into shared Chat or learned memory.

New camera observations, habit writes and check-in settings require the archive's storage check to pass. Disabling Activities stops recognition and check-ins across the account and removes pending invitations. It preserves saved history under its retention policy.
