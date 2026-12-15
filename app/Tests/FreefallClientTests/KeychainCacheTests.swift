import Foundation
import Testing
@testable import FreefallClient

/// One Keychain read per account per app launch: a rebuilt app's new cdhash
/// makes macOS prompt for a key on the first read; brain restarts within the
/// same launch reuse the cached value instead of prompting again.
@Suite struct KeychainCacheTests {
    @Test func readLoadsOnceAndCachesMissesAndUpdates() {
        let cache = KeyReadCache()
        var calls = 0
        func loader(_ value: String?) -> () -> String? {
            return {
                calls += 1
                return value
            }
        }
        #expect(cache.read("A", load: loader("value-a")) == "value-a")
        #expect(cache.read("A", load: loader("other")) == "value-a")  // cached
        #expect(cache.read("B", load: loader(nil)) == nil)
        #expect(cache.read("B", load: loader("later")) == nil)  // a miss is cached too
        #expect(calls == 2)
        // Saving updates the cache; deleting clears it, no new lookup either way.
        cache.set("A", "value-new")
        #expect(cache.read("A", load: loader("ignored")) == "value-new")
        cache.set("A", nil)
        #expect(cache.read("A", load: loader("ignored")) == nil)
        #expect(calls == 2)
        cache.removeAll()
        #expect(cache.read("A", load: loader("reloaded")) == "reloaded")
        #expect(calls == 3)
    }
}
