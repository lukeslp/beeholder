#!/usr/bin/env python3
"""Read this Mac's attached USB descriptors; omit serial numbers and addresses."""
import json
import plistlib
import subprocess


def main():
    result = subprocess.run(
        ["/usr/sbin/ioreg", "-r", "-c", "IOUSBHostDevice", "-a"],
        capture_output=True, check=True,
    )
    devices = []
    seen = set()

    def walk(rows):
        for row in rows:
            if "idVendor" in row and "idProduct" in row:
                item = {
                    "name": row.get("USB Product Name", row.get("IORegistryEntryName", "unknown")),
                    "manufacturer": row.get("USB Vendor Name"),
                    "vendor_id": f"0x{row['idVendor']:04x}",
                    "product_id": f"0x{row['idProduct']:04x}",
                }
                key = json.dumps(item, sort_keys=True)
                if key not in seen:
                    devices.append(item)
                    seen.add(key)
            walk(row.get("IORegistryEntryChildren", []))

    walk(plistlib.loads(result.stdout))
    print(json.dumps(devices, indent=2))


if __name__ == "__main__":
    main()
