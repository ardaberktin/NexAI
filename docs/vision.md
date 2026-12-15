# Private camera observations and activity

## Start with the Mac

With the encrypted archive online, open **Voice & Recording → Choose cameras**.
Choose a connected device and allow camera access on the first use. **Observe** uses
temporary frames and saves activity estimates. **Record video** additionally keeps
short silent movies. A camera is off until started. Select only the cameras needed
and use their individual stop controls or stop them all. The microphone and Mac screen
have independent controls. Screen captures and OCR stay on the Mac. The server uses
a brief description, the audio timeline, speaker and playback cues and recent history
when they are available. A camera can contribute without a microphone.

The Mac can use built-in, Continuity and external devices. iOS has a foreground-only
capture path and uses compatible MultiCam combinations where the hardware permits.
Mac recording across a lock requires an explicit switch for that sign-in. The host
owner can control local Linux cameras through either unlocked app. A Mac or iPhone
cannot remotely activate the other Apple device's camera. Start each at its source.
Server cameras require a heartbeat from the controller and stop after 45 seconds
without one. Stopping an Apple camera is immediate locally. A disconnected device may
still have encrypted, closed movies awaiting upload.

Check the live preview, status, model time and video storage. Server CPU and memory
are aggregates for the two service cgroups where available. CPU is normalized across
cores and requires a second sample. Open **Activities** to inspect each observation,
correct an estimate, compare time periods or review a matching clip. Multiple views
of the same activity overlap in the totals. Simultaneous activities may each earn time.
An estimate between samples can be wrong, especially when media is playing, people
move off camera, or the model is busy. Missing evidence never confirms a habit.
[Activity history and coaching](activity-tracking.md)

## Conversation privacy

Private voice uses a separate, temporary, read-only session. Choose **Private
Conversations** in Settings. The default uses a 30-minute biometric window with
bystander checks. A required detector that cannot run will pause or block playback.

For optional face matching, open **Settings → Voice & Recording → Face recognition**
below **Voice recognition** on a Mac or iPhone. Stop video recording and end private
voice, then choose **Enroll your face**. The temporary preview uses the iPhone front
camera or the default Mac camera. You can change cameras before choosing **Save
face profile** and approving the biometric prompt. You can leave Activities off.
Existing observations continue independently.

All devices on the same account use one profile. Replacing or deleting it from
either app changes matching on all enabled cameras. **Require recognized face**
in **Privacy & Security → Private Conversations → Conversation settings** separately
controls private voice. The server saves an encrypted owner template, discards
the enrollment frame and never creates identities for other people. A camera or voice
match cannot verify liveness or that the room is empty. A speaker change or a person
outside the camera's view can be missed.

With authentication off, a signed-in device may start a private conversation without
a biometric challenge. **Unrestricted** also removes presence requirements. Anyone
with access to the device may then hear personal information. Workspace sign-in,
unlock, connected accounts and changes to user data keep their own controls.
Lock private conversations to end the current grant. A policy set to never authenticate
can issue a new grant immediately.

Private voice pauses ambient recording and replayable capture on connected clients.
Overlapping video, audio, screen summaries and playback samples are dropped on the
server, including delayed uploads. Let other people know before recording. Pause
offline or older devices manually before discussing sensitive matters, since those
devices may still hold local queued media. Check the indicators and restart desired
recordings afterwards. Private speech is isolated from shared Chat, recorded retries
and automatic learning. Proactive engagement is a separate opt-in decision.

## Operator setup

1. Fresh installations use the server’s managed encrypted storage. Existing
   operators can migrate a stopped archive or use their own LUKS2 mounts.
   Follow `server/deploy/managed-storage.md` in the server package.
2. Use the existing archive and live Python environments. Fresh installations should
   include `requirements-camera.txt` for JPEG processing and authenticated video
   encryption. For presence, include the memory requirements, then install the
   hash-locked `requirements-face.txt` with `--no-deps --require-hashes` and run
   `bash deploy/stage-private-faces.sh "$NEX_DATA/assets"`. Stage dependencies
   separately from an immutable environment. The apps never fetch these assets.
3. On Excalibur, prefer the dedicated worker described below. On hosts that can
   share the interactive model without delaying speech, use the existing
   `NEX_DATA="$NEX_DATA" bash deploy/stage-qwen-3.5.sh` and select its Qwen model.
   After a controlled restart, use
   `python3.12 deploy/probe_vision.py "$XDG_RUNTIME_DIR/nex-live/model.sock"`
   for shared mode. It checks vision support and two synthetic images. A text-only
   runtime cannot interpret camera evidence. A paired, enabled Mac relay is a
   fallback only when it reports vision support. Other accounts never use it.
4. Linux capture requires a V4L2 camera with a primary video node, an operator-configured
   FFmpeg supporting V4L2, MJPEG and MPEG-4, and Bubblewrap. Give the service user
   access only to the desired nodes through host device permissions. Capture and
   encoding run without network access. No URL or arbitrary file is accepted as
   a camera source. Check video playback on the intended Apple devices.
5. Use disposable fixtures and the regression suite before activating. Verify the
   archive mount, device permissions, real lighting, orientation, compatible camera
   combinations, speaker enrollment, locking, interrupted uploads and interactive
   latency on the actual hardware before depending on continuous use.

## Runtime and retention

The visual path uses local llama.cpp Unix sockets. With the default shared model,
cancelling a pending response can still leave the interactive model waiting for
image encoding. For continuous use on Excalibur, use separate CPU inference.

1. Run `NEX_DATA="$NEX_DATA" bash deploy/stage-camera-model.sh 4b` after migration.
   This verifies existing assets or downloads pinned weights into `assets/vision`.
   It leaves the interactive projector and model catalog untouched.
2. Set `Environment=NEX_CAMERA_MODEL=4b` in the live service drop-in. To test the
   smaller model use `0.8b` in both places. Keep the same storage guards. Restart
   as part of the approved deployment. The first observation starts a two-thread,
   low-priority CPU process. It uses a local socket in the private runtime directory
   and stops after 150 seconds without a request. The worker is shared by the
   server's accounts. Only an eligible owner can fall back to their own Mac.
3. While the worker is active, check `deploy/probe_vision.py` against
   `$XDG_RUNTIME_DIR/nex-live/camera-model.sock` during an idle interval. Budget
   roughly 5 GiB for 4B or 1.3 GiB for 0.8B based on isolated CPU tests. These are
   sampled resident sizes, not total host requirements. Check RAM and interactive
   latency on the intended hardware. The smaller model can miss indirect cues.

A luminance grid detects scene changes. The clients sample up to 512 pixels on the
long edge, about every eight seconds after motion or 45 seconds while still. Presence
can run once per second.

During **Observe** or **Record**, the Mac and iPhone also use Apple Vision on the
device to measure hand movement over two seconds. A moving hand can trigger a
camera sample sooner, up to once per second. The device sends the frame and a
summary of fingertip movement, direction changes and how many fingers were above
the wrist. Individual landmarks stay on the device. Face enrollment previews and
private voice presence checks do not start motion tracking.

The private current-activity tool can use measurements from the eight seconds
before the question while scene analysis is still running. The server keeps
the summaries in memory for slow requests, with a limit of two model timeouts
plus the eight-second capture window. It checks the camera session again before
use. Stopping the camera clears its summaries. A delayed approval never moves
the capture window forward.
The local model interprets possible gestures. Poor lighting, a partly visible
hand or camera movement can make a gesture ambiguous. Activity estimates and
answers follow their existing retention settings.

Only the latest pending frame per source is kept in memory.
The activity model receives a 320-pixel preview, recent room evidence and a short
history. This limit leaves saved video and presence checks unchanged. Dedicated CPU
inference can finish during Chat or speech. On a shared model, foreground work can
still discard a visual job. A stopped session cannot commit a late result.
Capture frequency is an upper bound on analysis frequency.
No image, caption or biometric is sent to a cloud vision provider.

The v2 camera routes bind sessions to the authenticated device. Starting a session,
listing media, playback, deletion and retention require the unlocked workspace.
Recording leases allow continuation and delayed retry of closed video segments.
Replay uses account-local AES-GCM encryption in addition to the encrypted filesystem. The initial server
limit is 2 GiB and 24 hours, whichever comes first. Lowering a limit immediately
expires older media. Deleting a movie removes playback and preserves a content-free
retry marker. Activity evidence has separate deletion and retention controls. Inferred
activity defaults to 90 days, while confirmed entries and enrollment persist until
deleted. Audio and transcript retention remain unchanged. User-authored copies,
backups and exports have independent lifetimes.

Licenses and staging sources are listed in `THIRD_PARTY_NOTICES.md`. No third-party
model weights are in the source packages.
