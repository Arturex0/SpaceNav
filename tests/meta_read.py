import struct

# Raw data as a single bytes object (replace with your actual data)
raw_data_hex = """
A7 A7 A7 A7 05 00 00 00 01 00 00 00 01 00 00 00 
FF FF FF FF FF FF FF FF FF FF FF FF 00 00 40 00 
00 00 41 00 00 00 78 0C 00 00 00 FF FF FF FF FF 
FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF 
FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF 
FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF 
"""

# Convert hex string to bytes
raw_data = bytes.fromhex(" ".join(raw_data_hex.split()))

# Metadata header offsets
magic, version, total_sessions, next_free_page = struct.unpack_from("<IIII", raw_data, 0)
print(f"Magic: 0x{magic:08X}")
print(f"Version: {version}")
print(f"Total sessions: {total_sessions}")
print(f"Next free page: {next_free_page}")

# Session struct: <HIII B 17x  -> uint16, 3x uint32, uint8, 17 bytes padding
session_struct = struct.Struct("<HIII B 17x")
session_data_offset = 0x1C
session_size = session_struct.size
max_sessions = (len(raw_data) - session_data_offset) // session_size

print("\nSessions:")
for i in range(max_sessions):
    offset = session_data_offset + i * session_size
    if offset + session_size > len(raw_data):
        break
    session = session_struct.unpack_from(raw_data, offset)
    session_id, start_page, end_page, size_bytes, valid = session
    if valid == 0xFF:  # unused
        continue
    print(f"Session {i}:")
    print(f"  ID: {session_id}")
    print(f"  Start page: {start_page}")
    print(f"  End page: {end_page}")
    print(f"  Size (bytes): {size_bytes}")
    print(f"  Valid: {valid}")
