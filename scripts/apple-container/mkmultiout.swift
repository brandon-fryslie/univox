// Creates a macOS Multi-Output Device from named sub-devices, the same object
// Audio MIDI Setup's "+ > Create Multi-Output Device" produces. A multi-output is
// an aggregate device with the "stacked" flag set; everything else about the two is
// identical, which is why one API builds both.
//
// [LAW:one-source-of-truth] the device is keyed by a fixed UID, so re-running finds
// and reuses the existing device instead of stacking up duplicates named
// "Genie Monitor 2", "Genie Monitor 3".

import CoreAudio
import Foundation

let kUID  = "com.bmf.genie-monitor"
let kName = "Genie Monitor"

func die(_ msg: String) -> Never {
    FileHandle.standardError.write(("ERROR: " + msg + "\n").data(using: .utf8)!)
    exit(1)
}

func addr(_ sel: AudioObjectPropertySelector,
          _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal)
    -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: sel, mScope: scope,
                               mElement: kAudioObjectPropertyElementMain)
}

func allDeviceIDs() -> [AudioDeviceID] {
    var a = addr(kAudioHardwarePropertyDevices)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject),
                                         &a, 0, nil, &size) == noErr else {
        die("could not size the device list")
    }
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject),
                                     &a, 0, nil, &size, &ids) == noErr else {
        die("could not read the device list")
    }
    return ids
}

func stringProp(_ id: AudioDeviceID, _ sel: AudioObjectPropertySelector) -> String? {
    var a = addr(sel)
    var size = UInt32(MemoryLayout<CFString?>.size)
    var out: CFString? = nil
    let err = withUnsafeMutablePointer(to: &out) {
        AudioObjectGetPropertyData(id, &a, 0, nil, &size, $0)
    }
    guard err == noErr, let s = out else { return nil }
    return s as String
}

/// True when the device can actually play audio. Input-only devices carry a name and
/// a UID just like outputs do, so the name alone cannot tell them apart - only the
/// output stream configuration can, and a multi-output built from an input is silent.
func hasOutputChannels(_ id: AudioDeviceID) -> Bool {
    var a = addr(kAudioDevicePropertyStreamConfiguration, kAudioObjectPropertyScopeOutput)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &size) == noErr, size > 0 else { return false }
    let buf = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: 16)
    defer { buf.deallocate() }
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &size, buf) == noErr else { return false }
    let lists = buf.assumingMemoryBound(to: AudioBufferList.self)
    let bufs = UnsafeMutableAudioBufferListPointer(lists)
    return bufs.reduce(0) { $0 + Int($1.mNumberChannels) } > 0
}

// --- resolve the requested names to UIDs ------------------------------------
let wanted = Array(CommandLine.arguments.dropFirst())
guard wanted.count >= 2 else { die("usage: mkmultiout \"Device A\" \"Device B\" [...] (first is the clock master)") }

var uidByName: [String: String] = [:]
for id in allDeviceIDs() where hasOutputChannels(id) {
    if let n = stringProp(id, kAudioObjectPropertyName),
       let u = stringProp(id, kAudioDevicePropertyDeviceUID) {
        uidByName[n] = u
    }
}

let uids: [String] = wanted.map {
    guard let u = uidByName[$0] else {
        die("no output device named \"\($0)\". Output devices present: \(uidByName.keys.sorted().joined(separator: ", "))")
    }
    return u
}

// --- reuse the device if a previous run already made it ---------------------
for id in allDeviceIDs() where stringProp(id, kAudioDevicePropertyDeviceUID) == kUID {
    print("exists\t\(kName)")
    exit(0)
}

// --- create it --------------------------------------------------------------
// "stacked" is the single bit that makes this a Multi-Output Device rather than an
// Aggregate Device: every sub-device receives the same audio, instead of the
// sub-devices being concatenated into one wider channel layout.
let description: [String: Any] = [
    kAudioAggregateDeviceNameKey as String: kName,
    kAudioAggregateDeviceUIDKey as String: kUID,
    kAudioAggregateDeviceIsStackedKey as String: 1,
    kAudioAggregateDeviceIsPrivateKey as String: 0,
    kAudioAggregateDeviceMasterSubDeviceKey as String: uids[0],
    kAudioAggregateDeviceSubDeviceListKey as String: uids.map {
        [kAudioSubDeviceUIDKey as String: $0]
    },
]

var newID = AudioDeviceID(0)
let status = AudioHardwareCreateAggregateDevice(description as CFDictionary, &newID)
guard status == noErr, newID != 0 else { die("AudioHardwareCreateAggregateDevice failed (OSStatus \(status))") }
print("created\t\(kName)")
