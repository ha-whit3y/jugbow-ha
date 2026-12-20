#!/usr/bin/env python3
# =============================================================================
#  extract_and_test.py — jugbow-ha firmware v2.0.0
#  Tests the protocol C++ EXACTLY as it ships inside jugbow-transmitter.yaml.
#
#  1. Pulls the code between the "BEGIN JUGBOW ..." / "END JUGBOW ..." markers
#     out of the YAML lambdas.
#  2. Wraps it in a small C++ test program (test_main.cpp.in).
#  3. Compiles with g++ and runs it against cases.txt (104 packets from real
#     Flipper Zero captures, remote ID replaced and CRC recomputed): builds each one the way
#     the device transmits it, checks the 1056-bit preamble, finds the sync
#     word the way the radio does, parses it back, and flips every bit to
#     make sure the CRC catches it.
#
#  Usage:  python3 extract_and_test.py      (needs python3 + g++)
# =============================================================================
import re, subprocess, sys, pathlib, textwrap

here = pathlib.Path(__file__).resolve().parent
yaml_text = (here.parent / "jugbow-transmitter.yaml").read_text()

def block(name):
    """Return the C++ between BEGIN/END markers, de-indented (first occurrence)."""
    m = re.search(r"// ===== BEGIN JUGBOW " + name + r" =+\n(.*?)\n\s*// ===== END JUGBOW " + name, yaml_text, re.S)
    if not m:
        sys.exit(f"marker {name} not found in YAML")
    return textwrap.dedent(m.group(1))

src = (here / "test_main.cpp.in").read_text()
src = src.replace("@@DECODE@@", block("DECODE"))
src = src.replace("@@ENCODE@@", block("ENCODE"))
src = src.replace("@@PARSE_ID@@", block("PARSE ID"))
out = here / "build_test.cpp"
out.write_text(src)

exe = here / "jugbow_test"
subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", str(out), "-o", str(exe)], check=True)
sys.exit(subprocess.run([str(exe), str(here / "cases.txt")]).returncode)
