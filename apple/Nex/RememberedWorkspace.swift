import Foundation
import Security

/// A workspace token is useful only with the signed-in device credential that obtained it.
enum RememberedWorkspace {
    private static func item(_ slot: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.ardaberktin.nex.remembered-workspace",
            kSecAttrAccount as String: slot
        ]
    }

    static func read(_ slot: String) throws -> String? {
        var query = item(slot)
        query[kSecReturnData as String] = true
        var value: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &value)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = value as? Data,
              let token = String(data: data, encoding: .utf8), !token.isEmpty else {
            throw NexError.connection("Could not read the saved workspace session from Keychain.")
        }
        return token
    }

    static func save(_ token: String, for slot: String) throws {
        let query = item(slot)
        var values: [String: Any] = [kSecValueData as String: Data(token.utf8)]
        #if os(iOS)
        values[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        #endif
        var status = SecItemUpdate(query as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query.merging(values) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw NexError.connection("Could not save the workspace session in Keychain.") }
    }

    static func remove(_ slot: String) throws {
        let status = SecItemDelete(item(slot) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw NexError.connection("Could not remove the saved workspace session from Keychain.")
        }
    }
}
