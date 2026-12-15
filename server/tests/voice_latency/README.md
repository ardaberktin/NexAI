# Voice latency benchmark

Run this opt-in benchmark from `server/` in a Linux Nex voice environment with the
speech assets installed, including room context and the offline EMA cache. Use a
test model runtime exposing `model.sock` and `hosted-model.sock` in the same directory.
The settings file supplies the relative FFmpeg, Whisper and English Piper asset paths
and the thread count. Use the same runtime, assets, host load and temporary storage
for both revisions.

```sh
PYTHONPATH=.:tests python3.12 -B -m voice_latency \
  --assets /path/to/assets --settings /path/to/models.json \
  --runtime /path/to/runtime --trials 5 > timings.jsonl
```

The runner creates fresh temporary workspaces, uses synthetic audio and the test
check-in fixture, and disables thinking. It uses local model sockets, blocks Python
network connections and needs no device credentials. No microphone is opened.

First it runs all **recorded** trials with “What is two plus two?”. Timing begins
when the worker claims a saved AAC clip, includes decoding and transcription,
and ends when Piper returns the first playable WAV. The benchmark renders directly
on the first speech event, excluding the HTTP subscription and queue wait.

Each subsequent round runs **live** and **proactive** with the same question,
then **accept** with “Yes.” in a separate unlocked proactive conversation.
The in-memory socket feeds 64 ms microphone frames in real time. Timing starts
after the last input frame and ends at the first nonempty reply PCM frame after
`turn_end`. This includes speech endpoint detection and excludes the pickup chime,
the invitation and its playback.

Each JSON line gives one trial or a summary with the median of successful trials
in seconds. A failed trial produces an error and a nonzero exit status. Compare
success counts alongside the medians. For live replies, `max_gap_s` estimates the
largest gap between frames after consuming queued audio at 24 kHz. These server
timings exclude device capture, network transit and speaker playback. Model output
can vary between runs. Check answer quality separately.
