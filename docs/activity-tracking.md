# Activities and private check-ins

## Review your day

Open **Activities** on a signed-in, unlocked Mac or iPhone. Choose a date, then **Day** or **Last 7 days** for the period ending on that date. The comparison uses the preceding local calendar day or seven days, including daylight-saving changes. Totals cover all devices. The device filter narrows the selected day's timeline.

Nex estimates activity from short camera observations, available room sounds and speech, playback state, enrolled-speaker signals and brief Mac screen descriptions. Cameras and shared screens can contribute when the microphone is off. The server uses capture time to align evidence. Samples can miss an event, misattribute another person's activity or confuse playback with conversation. A gap in coverage carries no information about what you did during it.

- Coverage counts the union of observed time. Two cameras watching the same 15 minutes add 15 minutes. Studying and eating over that interval can each add 15 minutes to their separate totals.
- A camera observation covers at most 60 seconds since the preceding analyzed sample. The first sample covers at most one second. Unclear frames count toward coverage and supersede older detections on that camera.
- Open a period to see its source, confidence and evidence. **Review video for this time** searches retained recordings from any camera intersecting the interval. Observe-only sessions have no saved movie.
- **Correct or delete this activity** changes that source's observations, invalidates affected Daybook summaries and clears dependent cached data. Other independent observations, original audio and saved video have their own controls. Existing copies in answers or backups have separate lifetimes.
- New inferred activities and corrections expire after 90 days by default. Change that period under **Settings → Proactive Assistance**. Reducing retention removes older observations on the next maintenance pass. Existing audio classifications from before the upgrade, recordings and transcripts keep their prior policy.

## Confirm habits

Under **Confirmed habits**, choose **Add**, enter a common or custom habit name, time and optional details, then **Confirm and save**. A check-in can suggest an entry. Review the suggested name and supply any missing details before saving. Confirmed entries stay until deleted. The list shows the most recent 200 entries in the selected period.

Optional food estimates use a locally staged FoodData Central CSV download. The owner selects a food and supplies grams. The server reads energy per 100 grams and calculates an approximate value. Camera evidence alone cannot confirm food, amount or calories.

From the server source directory, use a verified [USDA FoodData Central download](https://fdc.nal.usda.gov/download-datasets/) that contains both `food.csv` and `food_nutrient.csv`. Record that edition and its SHA-256 in private deployment notes. Run this as the archive service user for each participating account, using an independently verified digest and the account's encrypted data directory.

```sh
python3.12 -m nex.activities.food "$USDA_CSV_ZIP" "$USDA_SHA256" "$ACCOUNT_DIRECTORY"
```

The importer checks the archive digest, builds a temporary SQLite index and replaces `fooddata.sqlite` after validation. It reads [USDA energy records 1008, 2047 or 2048](https://fdc.nal.usda.gov/Foundation_Foods_Documentation/). The first supported value per food is used. No food data or model weights ship in the source archive. Search and portion calculation run locally.

## Start check-ins

**Settings → Proactive Assistance** starts off. Choose the receiving device, timing, coaching interests, form of address and style. Select **Save preferences**. Quiet hours use the time zone of the device saving preferences. Matching start and end hours silence the whole day. The minimum interval between delivered check-ins defaults to 30 minutes. **Snooze** takes effect when saved.

Nex considers a check-in when it detects a new activity or a change in what you are doing. It looks at the latest evidence from each source, including simultaneous activities. At least one activity must have been observed in the last 95 seconds. An unclear frame or nearby speech alone cannot start a check-in. Nex also considers recent ordinary conversation, active goal titles, observed durations, confirmed habits, your preferences and the previous check-in.

Nex can stay silent, wait for a better moment, show a private card, or decide the benefit of speaking outweighs the interruption. **Spoken invitations** gives Nex permission to choose speech. You can still receive silent cards with this setting on.

- A change can prompt a new decision within seconds. The server groups rapid changes and uses the latest evidence. Recognition and model latency also affect timing.
- **Revisit ongoing activity** defaults to five minutes. If Nex chose to wait, it can reconsider the same activity after 45 seconds. Both require a newer observation. Neither guarantees a check-in.
- A running Mac or iPhone checks for an offer about every five seconds. Offers expire 90 seconds after evaluation starts. Nex checks the activity again before delivery and immediately before playing an invitation. A change or loss of evidence cancels stale offers. Only one device can receive a check-in. A private card starts the minimum spacing when claimed and clears after one minute. A locked device starts that spacing when the server confirms its invitation for playback.
- This workflow cannot write a habit, change a goal, call a connected service or send a push notification. A suspended iPhone cannot poll.

- The unlocked app presents a private check-in. **Talk privately** starts the separate private voice flow and its authorization checks. Nex receives the previous suggestion as temporary context for up to 12 hours. **Review entry** opens a form when a habit was suggested.
- **Spoken invitations** uses a separate local generation with no private evidence. **Allow invitations while locked** permits this general invitation only. Nearby people can hear it.
- **Read personal details when authorized** also requires an unlocked workspace and a valid private voice policy. The server denies unattended personal playback when a fresh biometric check, face, speaker or bystander checks are required. Playback stops on loss of authorization, a reported headphone change, loss of workspace access or expiry. Personal playback creates a bounded private capture pause across participating devices. Restart recording after private use.
- The private Activities tool can retrieve observations, durations and confirmed entries for Chat. Daybook uses these sources for private briefings. Coaching can consider active goals. The check-in workflow does not publish observations to scheduled goal notifications or turn them into shared Chat or learned memory.

New camera observations, habit writes and check-in settings require the archive's storage check to pass. Disabling Activities stops recognition and check-ins across the account and removes pending invitations. It preserves saved history under its retention policy.
