import AVFoundation
import Foundation
import NexVoiceCapture
import Speech

@MainActor
final class OfflineRecognition {
    private var continuation: CheckedContinuation<String, any Error>?
    private var task: SFSpeechRecognitionTask?
    private var deadline: Task<Void, Never>?

    func transcribe(_ audio: URL, language: NexLanguage) async throws -> String {
        if let models = WhisperTranscriber.modelDirectory {
            let hint = language == .auto ? nil : language.rawValue
            let worker = Task.detached(priority: .utility) {
                try WhisperTranscriber.transcribe(audio, language: hint, models: models)
            }
            let text = await withTaskCancellationHandler {
                try? await worker.value
            } onCancel: { worker.cancel() }
            try Task.checkCancellation()
            if let text { return text }
        }
        guard AppleModelRecovery.isEnabled(), language != .auto,
              let recognizer = SFSpeechRecognizer(locale: Locale(identifier: language.locale)),
              recognizer.supportsOnDeviceRecognition else { throw NexError.offlineSpeech }
        let permission = await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
        }
        guard AppleModelRecovery.isEnabled(), permission == .authorized,
              recognizer.supportsOnDeviceRecognition, recognizer.isAvailable else { throw NexError.offlineSpeech }
        let request = SFSpeechURLRecognitionRequest(url: audio)
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = false
        return try await withCheckedThrowingContinuation { continuation in
            self.continuation = continuation
            task = recognizer.recognitionTask(with: request) { [weak self] result, error in
                let text = result?.isFinal == true ? result?.bestTranscription.formattedString : nil
                Task { @MainActor [weak self] in
                    if let text { self?.finish(.success(text)) }
                    else if let error { self?.finish(.failure(error)) }
                }
            }
            deadline = Task { [weak self] in
                try? await Task.sleep(for: .seconds(18))
                guard !Task.isCancelled else { return }
                self?.finish(.failure(NexError.offlineSpeech))
            }
        }
    }

    private func finish(_ result: Result<String, any Error>) {
        guard let continuation else { return }
        self.continuation = nil
        deadline?.cancel()
        deadline = nil
        task?.cancel()
        task = nil
        continuation.resume(with: result)
    }
}
