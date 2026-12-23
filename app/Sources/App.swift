// Start here: the window, the menu bar icon and what happens at launch.

import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate {
    // Clicking the Dock icon brings the window back.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { NSApp.windows.first(where: { $0.canBecomeMain })?.makeKeyAndOrderFront(nil) }
        return true
    }

    private var timer: Timer?
    private var bag: [Any] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        say("launched (pid \(ProcessInfo.processInfo.processIdentifier))")
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        // One copy at a time: the newest one wins, older copies are closed.
        let me = ProcessInfo.processInfo.processIdentifier
        if let id = Bundle.main.bundleIdentifier {
            for other in NSRunningApplication.runningApplications(withBundleIdentifier: id) where other.processIdentifier != me {
                other.forceTerminate()
            }
        }
        TalkKey.register()
        // Say hello where it can't be missed (the menu-bar icon can hide behind the notch).
        let s = AppState.shared
        s.tell("Ready. Hold \(TalkKey.label) to talk, \(TalkKey.typeLabel) to type.")
        AppState.shared.refreshHealth()
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { _ in AppState.shared.refreshHealth() }
        // Keep the floating card's size in step with its content.
        bag.append(AppState.shared.objectWillChange.sink { _ in
            DispatchQueue.main.async {
                let s = AppState.shared
                if s.running || s.showsHearing || s.typing { HUD.shared.show() }
            }
        })
    }
}

struct MenuIcon: View {
    @ObservedObject var state: AppState
    var body: some View {
        if state.listening {
            Image(systemName: "waveform")
        } else {
            Image(nsImage: Flame.menuIcon(lit: state.running))
        }
    }
}

@main
struct HaloJumpApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate

    var body: some Scene {
        // A normal window (and Dock icon), so Halo Jump is always easy to find.
        Window("Halo Jump", id: "main") {
            MainView(state: AppState.shared)
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 500, height: 540)

        MenuBarExtra {
            MainView(state: AppState.shared).frame(width: 440, height: 460)
        } label: {
            MenuIcon(state: AppState.shared)
        }
        .menuBarExtraStyle(.window)
    }
}
