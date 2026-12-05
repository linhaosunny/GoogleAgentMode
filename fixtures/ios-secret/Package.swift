// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "GamFixture",
    platforms: [
        .iOS(.v15),
        .macOS(.v12)
    ],
    targets: [
        .target(name: "GamFixture"),
        .testTarget(
            name: "GamFixtureTests",
            dependencies: ["GamFixture"]
        )
    ]
)
