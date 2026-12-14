import Foundation

@main
enum MicrophoneInputCheck {
    static func main() {
        let suite = "nex.microphone-check." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let builtIn = MicrophoneInput(id: "internal", name: "Device microphone")
        let usb = MicrophoneInput(id: "usb-1", name: "USB Mic")
        let other = MicrophoneInput(id: "usb-2", name: usb.name)

        precondition(MicrophoneInput.load(from: defaults) == nil)
        MicrophoneInput.save(usb, to: defaults)
        let saved = MicrophoneInput.load(from: defaults)
        precondition(saved == usb)

        let paused = MicrophoneChoices(inputs: [usb, other], preferred: saved, active: nil)
        precondition(!paused.usingAnotherInput && !paused.unavailable)
        precondition(paused.label(for: usb) != paused.label(for: other))

        // A same-name device must never take over the saved identity.
        let disconnected = MicrophoneChoices(inputs: [other, builtIn], preferred: saved, active: builtIn)
        precondition(disconnected.unavailable && disconnected.usingAnotherInput)
        precondition(disconnected.active == builtIn)
        precondition(MicrophoneInput.load(from: defaults) == usb)

        let renamed = MicrophoneInput(id: usb.id, name: "Desk mic")
        let reconnected = MicrophoneChoices(inputs: [renamed, builtIn], preferred: saved, active: builtIn)
        precondition(reconnected.availablePreference == renamed)
        precondition(!reconnected.unavailable && reconnected.usingAnotherInput)
        let switched = MicrophoneChoices(inputs: [renamed], preferred: saved, active: renamed)
        precondition(!switched.usingAnotherInput)

        MicrophoneInput.save(nil, to: defaults)
        let automatic = MicrophoneChoices(inputs: [other], preferred: MicrophoneInput.load(from: defaults), active: other)
        precondition(automatic.preferred == nil && !automatic.usingAnotherInput)
        precondition(automatic.active == other)
        print("Microphone preference, duplicate names, disconnected devices, active routes and Automatic passed.")
    }
}
