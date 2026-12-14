#if os(macOS)
import AVFoundation
import CoreAudio
import Foundation
import IOKit

enum MacMicrophoneRoute {
    private static let system = AudioObjectID(kAudioObjectSystemObject)

    private static var defaultDevice: AudioDeviceID? {
        property(kAudioHardwarePropertyDefaultInputDevice, of: system)
    }

    static var defaultInput: MicrophoneInput? { defaultDevice.flatMap(input) }

    static var available: [MicrophoneInput] {
        devices(kAudioHardwarePropertyDevices, of: system)
            .filter { hasInput($0) && property(kAudioDevicePropertyIsHidden, of: $0) != 1 }
            .compactMap(input)
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    // Apply to this engine only. Never write the user's system-wide default.
    static func apply(_ preferred: MicrophoneInput?, to node: AVAudioInputNode) throws {
        guard let preferred, let device = deviceID(for: preferred), hasInput(device) else { return }
        if #available(macOS 27, *) {
            try node.withAUAudioUnit { try $0.setDeviceID(device) }
        } else {
            try node.auAudioUnit.setDeviceID(device)
        }
    }

    static func current(_ node: AVAudioInputNode) -> MicrophoneInput? {
        let device: AudioDeviceID
        if #available(macOS 27, *) {
            device = node.withAUAudioUnit { $0.deviceID }
        } else {
            device = node.auAudioUnit.deviceID
        }
        // Voice processing can wrap the microphone and speaker in a private aggregate.
        if node.isVoiceProcessingEnabled {
            let sources = devices(kAudioAggregateDevicePropertyActiveSubDeviceList, of: device).filter(hasInput)
            if let source = sources.first(where: { $0 == defaultDevice }) ?? sources.first {
                return input(source)
            }
        }
        return input(device)
    }

    static func blockedByClosedLid(_ microphone: MicrophoneInput?) -> Bool {
        guard let device = microphone.flatMap(deviceID),
              property(kAudioDevicePropertyTransportType, of: device) == kAudioDeviceTransportTypeBuiltIn else {
            return false
        }
        let root = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOPMrootDomain"))
        guard root != IO_OBJECT_NULL else { return false }
        defer { IOObjectRelease(root) }
        let lid = IORegistryEntryCreateCFProperty(root, "AppleClamshellState" as CFString, kCFAllocatorDefault, 0)
        return lid?.takeRetainedValue() as? Bool == true
    }

    private static func deviceID(for microphone: MicrophoneInput) -> AudioDeviceID? {
        devices(kAudioHardwarePropertyDevices, of: system).first {
            string(kAudioDevicePropertyDeviceUID, of: $0) == microphone.id
        }
    }

    private static func input(_ device: AudioDeviceID) -> MicrophoneInput? {
        guard device != kAudioObjectUnknown,
              let id = string(kAudioDevicePropertyDeviceUID, of: device),
              let name = string(kAudioObjectPropertyName, of: device) else { return nil }
        return MicrophoneInput(id: id, name: name)
    }

    private static func hasInput(_ device: AudioDeviceID) -> Bool {
        var address = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams,
                                                 mScope: kAudioObjectPropertyScopeInput,
                                                 mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        return property(kAudioDevicePropertyDeviceIsAlive, of: device) == 1 &&
            AudioObjectGetPropertyDataSize(device, &address, 0, nil, &size) == noErr && size > 0
    }

    private static func devices(_ selector: AudioObjectPropertySelector, of device: AudioObjectID) -> [AudioDeviceID] {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(device, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        let stride = MemoryLayout<AudioDeviceID>.stride
        var result = [AudioDeviceID](repeating: 0, count: Int(size) / stride)
        guard Int(size).isMultiple(of: stride),
              AudioObjectGetPropertyData(device, &address, 0, nil, &size, &result) == noErr else { return [] }
        return Array(result.prefix(Int(size) / stride))
    }

    private static func string(_ selector: AudioObjectPropertySelector, of device: AudioObjectID) -> String? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout.size(ofValue: value))
        guard AudioObjectGetPropertyData(device, &address, 0, nil, &size, &value) == noErr else { return nil }
        return value?.takeRetainedValue() as String?
    }

    private static func property(_ selector: AudioObjectPropertySelector, of device: AudioObjectID) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(device, &address, 0, nil, &size, &value) == noErr ? value : nil
    }
}
#endif
