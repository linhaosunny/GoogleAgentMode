import XCTest
@testable import GamFixture

final class GamFixtureTests: XCTestCase {
    func testAdd() {
        XCTAssertEqual(GamFixture.add(1, 2), 3)
        XCTAssertEqual(GamFixture.add(-1, 1), 0)
        XCTAssertEqual(GamFixture.add(0, 0), 0)
    }
}
