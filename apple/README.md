# Nex for Apple devices

Build the SwiftUI clients from this directory. The Apple source archive includes the Xcode project, the app targets, and the local Swift package. An independently installed Nex Linux server is needed to sign in and use the workspace.

## Build

Use Xcode 27 with the macOS, iOS, and watchOS SDKs installed. The target minimums are macOS 14, iOS 17, and watchOS 10. Some features require newer OS versions and supported hardware.

```bash
open Nex.xcodeproj
```

Select **Nex macOS** to run on your Mac or **Nex iOS** for an iPhone. Select **Nex Watch** to build or debug the companion on a paired Watch. The local Swift package downloads checksum-pinned Sherpa-ONNX and ONNX Runtime frameworks during resolution. An internet connection is needed for a clean build.

For a compile check without device signing, run:

```bash
xcodebuild -project Nex.xcodeproj -scheme 'Nex macOS' \
  -destination 'generic/platform=macOS' -derivedDataPath .build/mac CODE_SIGNING_ALLOWED=NO build
```

Run with **Nex iOS** and `generic/platform=iOS`, or **Nex Watch** and `generic/platform=watchOS`, to check those targets.

## Sign the apps and connect to a Nex server

1. In Xcode, set the project-level user-defined build setting `NEX_BUNDLE_ID` to your own identifier, such as `org.example.nex`, for both Debug and Release. The Watch target derives its identifier by appending `.watchkitapp` and automatically references the same iPhone identifier.
2. Select your team under **Signing & Capabilities** for **Nex iOS** and **Nex Watch** before running on physical devices. Configure push with a matching App ID if you use the entitlement. For development without push, clear the iOS target’s `NEX_IOS_ENTITLEMENTS` setting and remove the Push Notifications capability if Xcode asserts it for the selected profile.
3. If you run the server and are setting up the first account, follow [first-owner setup](../server/README.md#create-the-first-owner-account) in your browser. Connect your Mac and iPhone to the server’s tailnet. On each device, open Nex, paste the reusable server link, and sign in with your username and password. If someone else runs the server, get the link and your credentials from them. Finish Touch ID or Face ID registration. Nex pins the server’s TLS certificate to the fingerprint in the supplied link.
4. Install or open the companion on the paired Apple Watch. Enable Apple Watch access in Nex settings on iPhone. The Watch syncs with the account signed in on that iPhone.
5. Test a short Chat turn and recording from each device with a server-side language model configured.

**Settings → Nex Account** shows your profile, server link and signed-in devices. Use it to change your username or password and sign out another device. Owners and admins can open **Manage Users** here. Signing out pauses recording on that device. When you sign back in to the same account on the same server identity, Nex resumes syncing that account’s queued recordings. Before changing server certificates, finish syncing local queues.

Use **Reset My Data** in **Settings → Nex Account** to erase your workspace data from the server. Enter your current password and confirm **Erase My Data**. Nex signs this account out on every device and erases its pending recording queue on the Mac or iPhone where you confirm. Sign back in with the same account to start fresh.

## App lock and Chat thinking

After signing in, **Settings → Privacy & Security → Require Biometrics → Don’t Lock** lets Nex reopen on this iPhone or Mac without a biometric prompt. Enabling it requires biometric confirmation once. The app stores a device-bound workspace session in Keychain. **Lock Nex Now** clears that session and requires biometrics on the next open. Choosing another delay restores timed sessions.

On Apple Watch, **Settings → Don’t Lock** remembers wrist authentication for the current workspace. An open workspace on the paired iPhone is still required. Using **Lock workspace** requires wrist authentication the next time.

The brain icon in the Chat composer selects **Auto**, **On**, or **Off** for thinking. Auto lets Nex decide when a question needs a separate reasoning pass. The picker remembers the choice on each device, including Apple Watch.

## Private Chat

Open **Settings → Privacy & Security → Private Chat** on Mac or iPhone. Turn on **Enable Private Chat** and select the rules to apply in **Automatic** mode. Enable **Keep all new messages private** to cover every typed chat while retaining individual choices.

- **Messages & photos** includes every attached photo or screenshot, general messages without tools, Main chat, side chats and lookups of older chat history.
- **Web, Python & other tools** covers planned web searches, browsing, Python, weather and Nex help.
- **Code, images & projects** and **Personal topics** let Nex recognize topics in text. For example, **Code & debugging** covers programming discussions even if Nex never runs Python. Use **Attached photos & screenshots** for the image itself. Topic matching can miss sensitive text.

Choose **Private** in Message options for a sensitive message or **Chat history** to skip optional rules once. Protected requests still use the private inbox. Select the info icon on a new Private badge to see what matched when you sent the message.

Rules sync across your account and leave existing conversations unchanged. The private inbox keeps answers for up to seven days. Connected services still receive the information needed to run permitted tools.

## Choose a microphone

Open **Voice & recording → Microphone** on Mac or iPhone. **Automatic** follows the system input. Choose a named microphone to remember it on this device for recordings, voice questions, Live Conversation and voice enrollment. This leaves the Mac’s system default unchanged.

While recording, **Using** identifies the active microphone. Switching inputs briefly reopens the audio stream. If a saved device is absent when the stream opens, Nex uses the system input and keeps your preference. After reconnecting the microphone, use **Switch to** if the active input is still different.

## Optional local wake model

During recording, **Live Conversation**, **Respond without a wake word** and **Continuous listening
while recording** together enable early pickup. The wake detector can signal Excalibur while you are
still speaking. Excalibur coordinates the chime between the Mac and iPhone and can also recognize
speech without a wake word. A chime can precede the final decision to answer. If the local model is
absent, Excalibur still checks the streamed speech.

Run `./fetch-wake-model.sh` before building if you want local **Hey Nex** detection on Mac and iPhone. The script downloads the pinned upstream keyword-spotting model and verifies its checksum before copying the necessary files. The normal build works without the weights. Manual voice actions are available when the server is configured. See the [wake model provenance](NexVoiceCapture/Sources/NexVoiceCapture/Models/SOURCE.md) for upstream details.

Keep Apple signing profiles, server credentials, and downloaded model weights in local storage. The source release contains the buildable project and its setup materials.

## Offline recording transcription

When device transcription is enabled and the archive has no configured transcription model, Mac and iPhone can transcribe recordings with multilingual Whisper Base through the existing Sherpa-ONNX frameworks. Run `python3 stage-whisper.py` from the Apple source directory before building to bundle the verified model. For an existing Mac build, use `python3 stage-whisper.py --destination "$HOME/Library/Application Support/Nex/Models/Whisper"`. Use `--source DIRECTORY` to install from previously downloaded files without network access. The three assets total about 153 MiB. [Pinned ONNX files](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/tree/bb53ee204431c90d314c1cc08d28d23e5b7927cc) · [Whisper weights and license](https://github.com/openai/whisper#license)

Whisper runs on the device CPU with automatic language detection or an English or Turkish hint. Excalibur uses its configured transcriber when present and retains uploaded audio if device transcription is unavailable. Read-aloud uses the reply’s stored language. The bundled LanguageDetector identifies English and Turkish in older messages that lack language metadata when the speech language is Automatic. Mac and iPhone can use a configured archive voice or the Kokoro and EMA voices from the paired Excalibur Live service. The Watch requests audio for its saved reply through the paired iPhone. [LanguageDetector](https://github.com/Al00X/LanguageDetector/tree/043b819f803038f73e5542250f514a7a0d1a3dc9)

Apple model recovery is off by default on each device, including after an upgrade. In Nex’s speech settings on Mac or iPhone, turn on **Allow Apple on-device AI recovery** to permit the system voice for recorded replies and Apple’s offline recognizer for transcription when Nex’s engines are unavailable. Full Chat read-aloud uses the paired archive or Live voice. Apple speech recognition also requires an explicit English or Turkish selection. On Mac, the switch also permits Vision to recover missing screen text. On the Watch, **Settings → Allow Apple voice recovery** controls that Watch’s system voice. A saved text reply can be replayed when its paired voice becomes available.

## Standalone Mac screen model

For local screen summaries, place a compatible Apple Silicon `llama-server` and its sibling libraries in `~/Library/Application Support/Nex/Models/Gemma4/`. Place the two Gemma 4 12B files from the pinned revision in the same folder and verify them before use. Nex starts the model on a private Unix socket in its existing offline sandbox. An existing LM Studio installation with the same assets also works. [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Pinned GGUF and projector](https://huggingface.co/lmstudio-community/gemma-4-12B-it-GGUF/tree/40b870babe39398ce917bbf4b4ff9b5a1f12710e) · [Upstream model license](https://huggingface.co/google/gemma-4-12B-it)

| File | SHA-256 |
| --- | --- |
| `gemma-4-12B-it-Q4_K_M.gguf` | `95d83ba36642b1f385fb906b5962a71763361be3bac930a709945f72d97473f8` |
| `mmproj-gemma-4-12B-it-BF16.gguf` | `7fd884a5f7d9ee60f6b88e5b51287151e547454b2b60a4a6270bb5434310ad0e` |

## English and Turkish screen text

To use Tesseract for screen text, install Tesseract 5 on the Mac with Homebrew, or place its executable and required libraries in `~/Library/Application Support/Nex/Models/Tesseract/`. Copy the two files below into its `tessdata/` subdirectory and check their SHA-256 digests. Nex uses local pipes for the screenshot and recognized text. If OCR is unavailable, Nex can still track visual changes and pass the shared frame to the local vision model. [Pinned language data](https://github.com/tesseract-ocr/tessdata_fast/tree/87416418657359cb625c412a48b6e1d6d41c29bd) · [Tesseract](https://github.com/tesseract-ocr/tesseract)

| File | SHA-256 |
| --- | --- |
| `eng.traineddata` | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |
| `tur.traineddata` | `7393381111e1152420fc4092cb44eef4237580d21b92bf30d7d221aad192c6b7` |

## Chat and personalisation

Nex starts with the built-in animated teal cat on Mac and iPhone. It works offline without generating or downloading an avatar. In **Settings → Nex Avatar**, **Animation** comes first. Select **Image** to use a picture instead.

When a picture is showing, open the portrait menu and choose **Show animation** to switch to your saved animation or the built-in cat. When the animation is showing, the menu starts with **Create avatar** and includes **Show image** to switch back.

To customize the avatar, choose **Create avatar** in Settings or the animation’s menu and describe a character. Choose **Create previews** and compare the styles. **Use avatar** saves your selection. **Edit prompt** lets you revise the description. Canceling leaves your avatar unchanged.

- **Animation** uses Nex’s local model to choose from ten character forms, personalize the colors, outfit, badge and facial details, and preview Soft, Comic or Glow. You can try idle, listening, thinking and speaking. Reduce Motion keeps still poses.
- **Image** uses Excalibur’s installed Studio image model to make one portrait with Original, Ink, Pixel and Dusk previews. You can still choose and crop a picture from Photos or Files.

Nex keeps one image and one animation. Switching modes keeps both. Replacing or resetting either moves the previous custom avatar to **Previous avatars**, where you can restore it or confirm deletion across devices. Choose **Use original animation** to return to the built-in cat. Changes sync through the unlocked workspace on Mac and iPhone. Older pictures retain the device’s style preference until the first shared change.

Nex draws the animation on the device from Chat and playback state. It uses no extra requests, microphone access or model calls. Chat history uses still portraits. With Reduce Motion enabled, the active portrait changes pose without continuous movement.

- Ask Nex to draw an image in Chat. Open the result to inspect it, save a PNG, or choose **Use as Nex’s picture**. **Files → Images** also shows recent images while their private messages are available. Select the Nex portrait in the Chat header on Mac or iPhone to choose a picture from Photos or Files, or to reset it.
- In **Memory → About you → Import from another AI**, copy the export prompt, run it in your previous assistant, and paste the response into Nex. Remove sensitive details first. Choose **Review** to compare the export with About you. New facts start selected. Proposed replacements show both versions and start off. Turn on the changes you want and choose **Save**. If the file changes on another device, review again. Reopen About you to edit the notes, or ask a specific question in private Chat to check recall.
- For public searches, the activity panel distinguishes pages checked from pages opened. When Nex uses the interactive browser in Chat, tap a link or swipe the live page to take control. Use **Resume** to return control immediately. After 12 seconds without input Nex automatically continues from the page you left open. The browser is for public reading and closes at the end of the tool call.
