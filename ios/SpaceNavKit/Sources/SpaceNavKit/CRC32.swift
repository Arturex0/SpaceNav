// CRC-32 as used by both SpaceNav protocols: the zlib / IEEE 802.3 variant
// (reflected, polynomial 0xEDB88320, init and final XOR 0xFFFFFFFF) -
// the same as Python's zlib.crc32 and common/proto/crc32.c.

import Foundation

public enum CRC32 {
    private static let table: [UInt32] = (0 ..< 256).map { n in
        var c = UInt32(n)
        for _ in 0 ..< 8 { c = (c & 1) != 0 ? 0xEDB8_8320 ^ (c >> 1) : c >> 1 }
        return c
    }

    public static func checksum<S: Sequence>(_ bytes: S, seed: UInt32 = 0) -> UInt32 where S.Element == UInt8 {
        var c = ~seed
        for b in bytes { c = table[Int((c ^ UInt32(b)) & 0xFF)] ^ (c >> 8) }
        return ~c
    }
}
