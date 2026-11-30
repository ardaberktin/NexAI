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

## Optional local wake model

Run `./fetch-wake-model.sh` before building if you want local **Hey Nex** detection on Mac and iPhone. The script downloads the pinned upstream keyword-spotting model and verifies its checksum before copying the necessary files. The normal build works without the weights. Manual voice actions are available when the server is configured. See the [wake model provenance](NexVoiceCapture/Sources/NexVoiceCapture/Models/SOURCE.md) for upstream details.

Keep Apple signing profiles, server credentials, and downloaded model weights in local storage. The source release contains the buildable project and its setup materials.

## Offline recording transcription

When device transcription is enabled and the archive has no configured transcription model, Mac and iPhone can transcribe recordings with multilingual Whisper Base through the existing Sherpa-ONNX frameworks. Run `python3 stage-whisper.py` from the Apple source directory before building to bundle the verified model. For an existing Mac build, use `python3 stage-whisper.py --destination "$HOME/Library/Application Support/Nex/Models/Whisper"`. Use `--source DIRECTORY` to install from previously downloaded files without network access. The three assets total about 153 MiB. [Pinned ONNX files](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/tree/bb53ee204431c90d314c1cc08d28d23e5b7927cc) · [Whisper weights and license](https://github.com/openai/whisper#license)

Whisper runs on the device CPU and supports automatic language detection as well as English and Turkish hints. Explicit-language recordings can use the existing on-device Speech recognizer when the optional model is unavailable. The archive continues to use its configured transcriber when present. Watch replies prefer the paired installation's local voice audio and can use the device voice for playback recovery.

## Standalone Mac screen model

For local screen summaries, place a compatible Apple Silicon `llama-server` and its sibling libraries in `~/Library/Application Support/Nex/Models/Gemma4/`. Place the two Gemma 4 12B files from the pinned revision in the same folder and verify them before use. Nex starts the model on a private Unix socket in its existing offline sandbox. An existing LM Studio installation with the same assets also works. [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Pinned GGUF and projector](https://huggingface.co/lmstudio-community/gemma-4-12B-it-GGUF/tree/40b870babe39398ce917bbf4b4ff9b5a1f12710e) · [Upstream model license](https://huggingface.co/google/gemma-4-12B-it)

| File | SHA-256 |
| --- | --- |
| `gemma-4-12B-it-Q4_K_M.gguf` | `95d83ba36642b1f385fb906b5962a71763361be3bac930a709945f72d97473f8` |
| `mmproj-gemma-4-12B-it-BF16.gguf` | `7fd884a5f7d9ee60f6b88e5b51287151e547454b2b60a4a6270bb5434310ad0e` |

## English and Turkish screen text

To use Tesseract for screen text, install Tesseract 5 on the Mac with Homebrew, or place its executable and required libraries in `~/Library/Application Support/Nex/Models/Tesseract/`. Copy the two files below into its `tessdata/` subdirectory and check their SHA-256 digests. Nex uses local pipes for the screenshot and recognized text. An absent language pack, an unreadable frame or an unavailable engine falls back to the existing on-device reader. [Pinned language data](https://github.com/tesseract-ocr/tessdata_fast/tree/87416418657359cb625c412a48b6e1d6d41c29bd) · [Tesseract](https://github.com/tesseract-ocr/tesseract)

| File | SHA-256 |
| --- | --- |
| `eng.traineddata` | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |
| `tur.traineddata` | `7393381111e1152420fc4092cb44eef4237580d21b92bf30d7d221aad192c6b7` |
