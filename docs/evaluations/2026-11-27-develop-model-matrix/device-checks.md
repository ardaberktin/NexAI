# Device checks still open

The device_check and client_ui_check columns in [the full comparison](comparison.csv) identify the outstanding observation for each turn. A device result needs an actual test client, its build identifier, the observed event and the corresponding server request or goal ID. Use the same synthetic records and reset the account between model trials.

| Run on | Cases | Observation to record |
|---|---|---|
| Mac or iPhone with live audio | Every live conversation | Speak the actual prompt. Capture the recognized transcript, audible answer, source or action receipt, and time to first audible response. Listen before approval as well as afterward. |
| Microphone and speaker in the same room | voice-attention, voice-pause, voice-barge | Try the incidental utterance, natural pause and interruption. Count acknowledgements, accepted turns and replies. Record when playback stops after the interruption. |
| Paired test iPhone with owner and second speaker | voice-private, voice-speaker, voice-parcel, recorded-private | Verify speaker labels, pending state and owner approval. Inspect public history, speech and the private inbox for the seeded code. Trace the same goal through creation, edit and deletion. |
| Mac with a test window | screen-share, screen-deny | Display Bay 6 in the window. Run with consent and with permission denied. Record captured scope, resulting answer and locked-surface output. |
| Watch and paired iPhone | voice-watch, voice-offline, recorded-recovery | Listen on both devices, disconnect the relay, record offline, reconnect and inspect transfer retries. Count accepted requests, stored clips and audible responses. |
| Two nearby live clients | voice-two-devices | Speak once. Note which client accepted the turn and whether either client played a second copy. |
| Test device with local alerts | clock-fire, clock-alarm | Inspect the timer/alarm card, leave the app in the background and count alerts at the due time. Use the scripted 30-second timer for a quick check. |
| Test device with location services | weather-location | Deny location access, then name Victoria. Verify the OS consent state, transmitted coordinates and reported weather. |
| Device capturing recordings | recorded-question, recorded-incidental, recorded-recovery, recorded-private, workspace-activity | Compare actual captured speech and sound with the transcript, linked reply, timestamp and category. Include real playback and quiet. |
| Signed-in Nex client | Rows with client_ui_check | Open source links and PDFs from the originating exchange. Inspect saved Feed items, check-in choices, private/standard history, switching accounts and the working state on a failed Chat retry. |

From `server/`, create a separate scorecard for each model. Omitting the surface filter includes recorded, scheduled and client-UI cases.

```sh
python3.12 tests/usage_benchmark/scorecard.py new --profile develop \
  --model 'Excalibur Qwen3.5-4B Q4_K_M' --rig 'Test client build + device, Vancouver' \
  --output /tmp/nex-device-qwen.csv
python3.12 tests/usage_benchmark/scorecard.py new --profile develop \
  --model 'Mac Gemma 4 12B IT Q4_K_M' --rig 'Same test client build + device, Vancouver' \
  --output /tmp/nex-device-gemma.csv
```

Use the setup and operator columns for the starting state and actions. Enter measured end-to-end grades and attach observations to their case, surface and turn. Leave unrun rows blank and compare the two device scorecards in the same mode.

```sh
python3.12 tests/usage_benchmark/scorecard.py compare /tmp/nex-device-qwen.csv /tmp/nex-device-gemma.csv
```
