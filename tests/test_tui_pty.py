#!/usr/bin/env python3
"""Exercise the real whiptail screens with a Linux pseudoterminal."""

import fcntl
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import struct
import sys
import tempfile
import termios
import time

ROOT = Path(__file__).resolve().parents[1]
ENTER = b"\r"
BACK = b"\x1b"
DOWN = b"\x1bOB"


class Terminal:
    def __init__(self, env):
        self.child, self.fd = pty.fork()
        if self.child == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 120, 0, 0))
            executable = str(ROOT / "pseudoforge")
            os.execve(executable, [executable], env)
        self.output = b""
        self.transcript = b""

    def expect(self, label, timeout=45):
        until = time.monotonic() + timeout
        while label.encode() not in self.output:
            if not select.select([self.fd], [], [], max(0, until - time.monotonic()))[0]:
                raise TimeoutError(f"waiting for {label!r}. Terminal tail: {self.output[-400:]!r}")
            chunk = os.read(self.fd, 8192)
            if not chunk:
                raise RuntimeError(f"terminal closed while waiting for {label!r}")
            self.output += chunk
            self.transcript += chunk

    def send(self, keys):
        # Ignore further redraws of the screen we have just asserted.
        while select.select([self.fd], [], [], 0.1)[0]:
            if not os.read(self.fd, 8192):
                break
        self.output = b""
        os.write(self.fd, keys)

    def wait(self):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            finished, status = os.waitpid(self.child, os.WNOHANG)
            if finished:
                self.child = None
                if status:
                    raise RuntimeError(f"unexpected TUI exit status {status}")
                return
            time.sleep(0.05)
        raise TimeoutError("TUI did not exit after Back")

    def close(self):
        os.close(self.fd)
        if self.child is not None:
            try:
                os.killpg(self.child, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(self.child, 0)


def main():
    mock = ROOT / "tests" / "mock"
    path = os.pathsep.join(part for part in os.get_exec_path() if Path(part or ".").resolve() != mock)
    if shutil.which("whiptail", path=path) is None:
        print("0 passed, 0 failed, 1 skipped")
        print("Install whiptail for the real-terminal workflow check.")
        return 0
    with tempfile.TemporaryDirectory(prefix="pf-tui-pty-") as temp:
        local = Path(temp)
        config = local / "pseudoforgerc"
        config.touch()
        env = dict(os.environ, PATH=path, TERM="xterm", PF_RC=str(config), ENGINE_DIR=str(local),
                   XDG_CACHE_HOME=str(local / "cache"),
                   LD1_BIN=str(mock / "ld1.x"), ONCVPSP_BIN=str(mock / "oncvpsp.x"),
                   TUI_NO_AUTOSKIP="0", DEFAULT_PROFILE="pseudoforge-auto")
        env.pop("PF_FORCE_TEXT", None)
        terminal = Terminal(env)
        try:
            steps = (
                ("Generate -- guided", ENTER),
                ("Pseudopotential type", DOWN * 2 + ENTER),
                ("Functional family", DOWN + ENTER),
                ("Functional (GGA)", ENTER),
                ("Relativity", ENTER),
                ("Current selection:", BACK),
                ("Relativity", ENTER),
                ("Current selection:", DOWN * 3 + ENTER),
                ("Element selection", b"Invalidium" + ENTER),
                ("Current selection: Invalidium", DOWN * 5 + ENTER),
                ("No matching elements", ENTER),
                ("Current selection: Invalidium", DOWN * 3 + ENTER),
                ("Element selection", b"\x15Si" + ENTER),
                ("Current selection: Si", DOWN * 3 + ENTER),
                ("Element selection", BACK),
                ("Current selection: Si", DOWN * 5 + ENTER),
                ("Select the atomic code", BACK),
                ("Current selection: Si", DOWN * 5 + ENTER),
                ("Select the atomic code", ENTER),
                ("Output format", ENTER),
                ("Validation and execution", DOWN * 7 + ENTER),
                ("pseudoforge generate -e Si", BACK),
                ("Generate -- guided", BACK),
            )
            for label, keys in steps:
                terminal.expect(label)
                terminal.send(keys)
            terminal.wait()
        finally:
            terminal.close()

        # Guided Reference Design wizard: Fe, nc, pbesol, full -> auto-plan -> engines -> valence menu (16/8) -> review (NO JSON prompt!)
        fake_elk = local / "elk-lapw"
        fake_elk.write_text("#!/bin/sh\nexit 0\n")
        fake_elk.chmod(0o755)
        design_env = dict(env, ELK_BIN=str(fake_elk))
        terminal = Terminal(design_env)
        try:
            design_steps = (
                ("Generate -- guided", DOWN * 2 + ENTER),
                ("Guided search wizard", ENTER),
                ("Target element", b"\x15Fe" + ENTER),
                ("Formulations", ENTER),
                ("Exchange-correlation", DOWN + ENTER),
                ("Relativity", DOWN + ENTER),
                ("Auto-plan", ENTER),
                ("Compatible engines", ENTER),
                ("Valence partition", ENTER),
                ("Review generated plan", DOWN * 3 + ENTER),
                ("Compatible engines", BACK),
                ("Auto-plan", BACK),
                ("Generate -- guided", BACK),
            )
            for label, keys in design_steps:
                terminal.expect(label, timeout=90 if label == "Compatible engines" else 45)
                if label == "Valence partition":
                    vscreen = terminal.output.decode("utf-8", errors="replace")
                    if "3s2 3p6 3d6 4s2" not in vscreen or "3d6 4s2" not in vscreen:
                        raise RuntimeError(f"Valence menu missing Fe 16/8 partitions: {vscreen[-600:]!r}")
                if label == "Review generated plan":
                    screen = terminal.output.decode("utf-8", errors="replace")
                    if "tui-protocols/" not in screen or "protocol.json" not in screen:
                        raise RuntimeError(f"Review screen missing saved guided protocol path: {screen[-600:]!r}")
                    if "Z_val=16" not in screen:
                        raise RuntimeError(f"Review screen missing chosen valence 16: {screen[-600:]!r}")
                terminal.send(keys)
            terminal.wait()
            transcript = terminal.transcript.decode("utf-8", errors="replace")
            if "Path to your design protocol JSON" in transcript:
                raise RuntimeError("Guided design flow unexpectedly prompted for a manual protocol JSON path!")
            saved = list((local / "cache" / "pseudoforge" / "tui-protocols").glob("fe-nc-pbesol-full-*/protocol.json"))
            if not saved:
                raise RuntimeError("Expected auto-generated protocol.json under XDG_CACHE_HOME/pseudoforge/tui-protocols/")
            import json
            proto = json.loads(saved[0].read_text(encoding="utf-8"))
            if proto.get("target", {}).get("valence_electrons") != 16.0 or "--valence" not in proto.get("cli_command", []):
                raise RuntimeError(f"Generated protocol missing selected valence 16: {proto.get('target')} / {proto.get('cli_command')}")
        finally:
            terminal.close()
    print("2 passed, 0 failed, 0 skipped")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as error:
        print(f"FAIL: {error}")
        print("0 passed, 1 failed, 0 skipped")
        sys.exit(1)
