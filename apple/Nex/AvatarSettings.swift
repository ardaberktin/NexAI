import SwiftUI

struct AvatarSettings: View {
    let model: Controller
    @EnvironmentObject private var picture: NexPicture
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var preview = AvatarActivity.idle

    var body: some View {
        Section {
            Picker("Avatar style", selection: $picture.style) {
                Text("Image").tag(AvatarStyle.image)
                Text("Animation").tag(AvatarStyle.animation)
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            if picture.style == .animation {
                NexAvatar(activity: preview, size: 124)
                    .padding(.vertical, 10)
                    .frame(maxWidth: .infinity)
                Picker("Preview", selection: $preview) {
                    Text("Idle").tag(AvatarActivity.idle)
                    Text("Listening").tag(AvatarActivity.listening)
                    Text("Thinking").tag(AvatarActivity.thinking)
                    Text("Speaking").tag(AvatarActivity.speaking)
                }
                .pickerStyle(.menu)
            } else {
                PictureButton(model: model, size: 84, title: "Change image")
                    .padding(.vertical, 10)
                    .frame(maxWidth: .infinity)
            }
        } header: {
            Text("Avatar style")
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                Text("Your choice applies to this account on this device. Switching styles keeps your saved image.")
                if picture.style == .animation {
                    Text("Nex reacts to Chat and voice activity on this device.")
                    if reduceMotion { Text("Reduce Motion is on. Nex will use still poses.") }
                } else {
                    Text("Images sync across devices signed in to this account.")
                }
            }
        }
    }
}
