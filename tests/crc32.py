#!/usr/bin/env python3

POLY = 0xEDB88320

def generate_table0():
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ POLY if crc & 1 else crc >> 1
        table.append(crc)
    return table

def generate_slicing8_tables():
    tables = []
    table0 = generate_table0()
    tables.append(table0)
    for t in range(1, 8):
        table = []
        for i in range(256):
            crc = tables[t-1][i]
            table.append((crc >> 8) ^ table0[crc & 0xFF])
        tables.append(table)
    return tables

def print_c_tables(tables):
    print("static const uint32_t crc32_table[8][256] = {")
    for t, table in enumerate(tables):
        print("  {")
        for i, val in enumerate(table):
            end = "," if i < 255 else ""
            print(f"    0x{val:08X}UL{end}", end="\n" if (i+1)%8==0 else " ")
        print("  }" + ("," if t < 7 else ""))
    print("};")

if __name__ == "__main__":
    tables = generate_slicing8_tables()
    print_c_tables(tables)
