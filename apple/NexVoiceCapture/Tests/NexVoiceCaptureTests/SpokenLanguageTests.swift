import NexVoiceCapture
import XCTest

final class SpokenLanguageTests: XCTestCase {
    @MainActor
    func testStoredLanguageAndExplicitPreference() {
        XCTAssertEqual(SpokenLanguage.forReadAloud("Meeting notes", replyLanguage: "tr", preference: "en"), "tr")
        XCTAssertEqual(SpokenLanguage.forReadAloud("Meeting notes", replyLanguage: nil, preference: "tr"), "tr")
    }

    @MainActor
    func testAutomaticLanguageForOlderMessages() {
        let samples = [
            ("The next train leaves at half past seven.", "en"),
            ("I moved the blue folder to the other shelf.", "en"),
            ("Please check the room number before you leave.", "en"),
            ("We can finish the drawings this evening.", "en"),
            ("Bir sonraki tren yedi buçukta kalkıyor.", "tr"),
            ("Mavi dosyayı diğer rafa taşıdım.", "tr"),
            ("Evden çıkmadan önce oda numarasını kontrol eder misin?", "tr"),
            ("Bu akşam çizimleri bitirebiliriz.", "tr"),
            ("Bugun bahcede domates topladik.", "tr"),
            ("14:05", "en"),
        ]
        for (text, expected) in samples {
            XCTAssertEqual(SpokenLanguage.forReadAloud(text, replyLanguage: nil, preference: "auto"), expected, text)
        }
    }
}
