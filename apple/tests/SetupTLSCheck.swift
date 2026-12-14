import Foundation

/// Run with setup_tls_check.py so the request uses real URLSession authentication challenges.
@main
struct SetupTLSCheck {
    static func main() async throws {
        let base = URL(string: CommandLine.arguments[1])!
        let pin = CommandLine.arguments[2]
        let status = base.appending(path: "v2/auth/setup-status")
        let response = try await NexServerSetup.request(status, pin: pin)
        precondition(response == Data(repeating: 0x78, count: 4096), "Expected the full 4 KiB response")

        let wrongPin = Data(repeating: 0, count: 32).base64EncodedString()
        for invalidPin in [wrongPin, nil] {
            do {
                _ = try await NexServerSetup.request(status, pin: invalidPin)
                preconditionFailure("The self-signed certificate requires its exact pin")
            } catch let error as URLError where [
                .cancelled, .userCancelledAuthentication, .serverCertificateUntrusted, .secureConnectionFailed
            ].contains(error.code) { }
        }
        do {
            _ = try await NexServerSetup.request(base.appending(path: "oversize"), pin: pin)
            preconditionFailure("Accepted more than 4 KiB")
        } catch URLError.dataLengthExceedsMaximum { }
        do {
            _ = try await NexServerSetup.request(base.appending(path: "redirect"), pin: pin)
            preconditionFailure("Followed a setup redirect")
        } catch NexError.api(302, _) { }
    }
}
