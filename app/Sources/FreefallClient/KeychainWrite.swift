import Foundation
import Security

public enum KeychainWrite {
    public static func save(update: () -> OSStatus, insert: () -> OSStatus) -> Bool {
        let status = update()
        if status == errSecItemNotFound { return insert() == errSecSuccess }
        return status == errSecSuccess
    }
}

/// Per-launch cache for Keychain reads, misses included. `read` calls `load`
/// once per key until `set` or `removeAll`; no globals, so tests can make one.
final class KeyReadCache {
    private enum Stored {
        case value(String)
        case absent
    }

    private let lock = NSLock()
    private var entries: [String: Stored] = [:]

    func read(_ key: String, load: () -> String?) -> String? {
        lock.lock()
        if let hit = entries[key] {
            lock.unlock()
            switch hit {
            case .value(let v): return v
            case .absent: return nil
            }
        }
        lock.unlock()
        let value = load()
        set(key, value)
        return value
    }

    func set(_ key: String, _ value: String?) {
        lock.lock()
        entries[key] = value.map { .value($0) } ?? .absent
        lock.unlock()
    }

    func removeAll() {
        lock.lock()
        entries.removeAll()
        lock.unlock()
    }
}

/// API keys live in the login Keychain as generic passwords (service
/// `ai.freefall.app`, account = the env var name). They are never read back
/// into the UI, only "Saved in Keychain", and never written to files.
/// `FREEFALL_KEYCHAIN_SERVICE` points tests at a throwaway service.
///
/// Reads are cached for the lifetime of the app process, misses included:
/// the Keychain pins an item to the binary's cdhash, so after a rebuild the
/// first read of each key asks the user once ("Always Allow" adds the new
/// build) and a brain restart later in the same launch reuses the cache
/// instead of asking again. Save and delete keep the cache current.
public enum KeychainStore {
    public static var service = ProcessInfo.processInfo.environment["FREEFALL_KEYCHAIN_SERVICE"] ?? "ai.freefall.app"

    /// Reads are cached for the lifetime of the app process (see KeychainStore's comment).
    static let readCache = KeyReadCache()

    private static func cacheKey(_ account: String) -> String { "\(service)\u{0}\(account)" }

    /// Drop everything cached this launch (tests).
    public static func forgetCachedKeys() { readCache.removeAll() }

    @discardableResult
    public static func save(_ value: String, account: String) -> Bool {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: service, kSecAttrAccount as String: account]
        let attributes: [String: Any] = [kSecValueData as String: Data(value.utf8),
                                         kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlocked]
        let ok = KeychainWrite.save(
            update: { SecItemUpdate(query as CFDictionary, attributes as CFDictionary) },
            insert: { SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil) }
        )
        if ok { readCache.set(cacheKey(account), value) }
        return ok
    }

    /// Only for handing the key to the brain process the app starts; never shown in the UI.
    /// Cached per launch: the Keychain pins an item to the binary's cdhash, so after a rebuild
    /// the first read asks the user once ("Always Allow" adds the new build) and a brain
    /// restart later in the same launch reuses the cache instead of asking again.
    public static func read(account: String) -> String? {
        readCache.read(cacheKey(account)) { keychainRead(account) }
    }

    private static func keychainRead(_ account: String) -> String? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return String(data: d, encoding: .utf8)
    }

    public static func has(account: String) -> Bool {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnAttributes as String: true]
        return SecItemCopyMatching(q as CFDictionary, nil) == errSecSuccess
    }

    @discardableResult
    public static func delete(account: String) -> Bool {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        let ok = SecItemDelete(q as CFDictionary) == errSecSuccess
        if ok { readCache.set(cacheKey(account), nil) }
        return ok
    }

    /// The keys for `accounts` that are saved, as env var name -> value.
    public static func keys(for accounts: [String], read: (String) -> String? = KeychainStore.read) -> [String: String] {
        var out: [String: String] = [:]
        for a in accounts { if let v = read(a), !v.isEmpty { out[a] = v } }
        return out
    }
}
