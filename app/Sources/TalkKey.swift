// The shortcuts that work everywhere: hold to talk, press to type.

import AppKit
import Carbon.HIToolbox

enum TalkKey {
    static var ref: EventHotKeyRef?
    static var typeRef: EventHotKeyRef?
    static let label = "⌃⌥Space"
    static let typeLabel = "⌃⌥K"

    static func register() {
        var types = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        InstallEventHandler(GetApplicationEventTarget(), { (_: EventHandlerCallRef?, event: EventRef?, _: UnsafeMutableRawPointer?) -> OSStatus in
            let kind = GetEventKind(event)
            var hk = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                              nil, MemoryLayout<EventHotKeyID>.size, nil, &hk)
            let pressed = kind == UInt32(kEventHotKeyPressed)
            DispatchQueue.main.async {
                say("shortcut \(hk.id == 2 ? "⌃⌥K" : "⌃⌥Space") \(pressed ? "down" : "up")")
                if hk.id == 2 {
                    if pressed { HUD.shared.openTypeBox() }
                } else if pressed {
                    Listener.shared.keyDown()
                } else {
                    Listener.shared.keyUp()
                }
            }
            return noErr
        }, 2, &types, nil, nil)
        say("shortcut handler installed")
        let id = EventHotKeyID(signature: OSType(0x494E_4652), id: 1)  // "INFR"
        let a = RegisterEventHotKey(UInt32(kVK_Space), UInt32(controlKey | optionKey), id, GetApplicationEventTarget(), 0, &ref)
        say("⌃⌥Space registered: \(a == noErr ? "yes" : "NO (error \(a), another app may use it)")")
        let typeID = EventHotKeyID(signature: OSType(0x494E_4652), id: 2)
        let b = RegisterEventHotKey(UInt32(kVK_ANSI_K), UInt32(controlKey | optionKey), typeID, GetApplicationEventTarget(), 0,
                                    &typeRef)
        say("⌃⌥K registered: \(b == noErr ? "yes" : "NO (error \(b), another app may use it)")")
    }
}
