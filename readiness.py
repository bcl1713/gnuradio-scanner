#!/usr/bin/env python3
"""Bounded address and USB presence checks; neither proves tuner ownership."""
import argparse
import pathlib
import socket
import time


def rtl_ready(root, serial):
    devices = []
    for path in pathlib.Path(root).iterdir():
        try:
            vendor = (path / 'idVendor').read_text().strip().lower()
            product = (path / 'idProduct').read_text().strip().lower()
            if (vendor, product) == ('0bda', '2838'):
                try:
                    devices.append((path / 'serial').read_text().strip())
                except (OSError, UnicodeError):
                    return False
        except (OSError, UnicodeError):
            continue
    return devices == [serial]


def address_ready(address):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((address, 0))
        return True
    except OSError:
        return False


def wait_for(check, timeout, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout
    while True:
        if check():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(1, remaining))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('kind', choices=['address', 'usb'])
    parser.add_argument('value', help='IPv4 address or expected USB serial')
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--sysfs', default='/sys/bus/usb/devices')
    args = parser.parse_args()
    if not 0 < args.timeout <= 3600:
        parser.error('timeout must be between 0 and 3600 seconds')
    def check():
        try:
            return address_ready(args.value) if args.kind == 'address' else rtl_ready(args.sysfs, args.value)
        except OSError:
            return False
    if not wait_for(check, args.timeout):
        parser.exit(1, f'{args.kind} readiness timed out\n')


if __name__ == '__main__':
    main()
