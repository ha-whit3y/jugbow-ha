#!/usr/bin/env python3
# =============================================================================
#  extract_and_test.py — dog-collar-remote firmware v3.5.0
#  Tests the protocol C++ EXACTLY as it ships in esphome/dog-collar-remote/core.yaml
#  (encode, decode, remote-ID parsing) and radio-cc1101.yaml (its frame).
#
#  1. Pulls the code between the "BEGIN COLLAR ..." / "END COLLAR ..." markers
#     out of the YAML lambdas (core.yaml and radio-cc1101.yaml).
#  2. Wraps it in a small C++ test program (test_main.cpp.in).
#  3. Compiles with g++ and runs it against cases.txt (104 packets from real
#     Flipper Zero captures, remote ID replaced and CRC recomputed): builds each one,
#     puts it on the "air" the way each radio family frames it (CC1101: chip
#     preamble + refilled preamble bytes; SX127x: 132-byte
#     preamble + 4-byte sync), checks the 1056-bit preamble, finds the sync
#     word the way the radio does, parses it back, flips every bit to make
#     sure the CRC catches it, and checks the noise filter.
#
#  Also the caixianlin and smartpet protocols: every command, channel and level is encoded,
#  turned into times the way the receiver sees them (uneven, off by up to
#  45 us), and decoded again; bad packets must be refused.
#
#  Usage:  python3 extract_and_test.py      (needs python3 + g++)
# =============================================================================
import re, subprocess, sys, pathlib, textwrap

here = pathlib.Path(__file__).resolve().parent
yaml_text = (here.parent / "dog-collar-remote" / "core.yaml").read_text() + "\n" + \
            (here.parent / "dog-collar-remote" / "radio-cc1101.yaml").read_text()

def block(name):
    """Return the C++ between BEGIN/END markers, de-indented (first occurrence)."""
    m = re.search(r"// ===== BEGIN COLLAR " + name + r" =+\n(.*?)\n\s*// ===== END COLLAR " + name, yaml_text, re.S)
    if not m:
        sys.exit(f"marker {name} not found in YAML")
    return textwrap.dedent(m.group(1))

src = (here / "test_main.cpp.in").read_text()
src = src.replace("@@DECODE@@", block("DECODE"))
src = src.replace("@@ENCODE@@", block("ENCODE"))
src = src.replace("@@SP_ENCODE@@", block("SP ENCODE"))
src = src.replace("@@SP_DECODE@@", block("SP DECODE"))
src = src.replace("@@CX_ENCODE@@", block("CX ENCODE"))
src = src.replace("@@CX_DECODE@@", block("CX DECODE"))
src = src.replace("@@PARSE_ID@@", block("PARSE ID"))
src = src.replace("@@CC1101_FRAME@@", block("CC1101 FRAME"))
out = here / "build_test.cpp"
out.write_text(src)

exe = here / "collar_test"
subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", str(out), "-o", str(exe)], check=True)
sys.exit(subprocess.run([str(exe), str(here / "cases.txt")]).returncode)
