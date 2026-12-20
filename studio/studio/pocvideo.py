"""PoC walkthrough video: one button in the Studio records the live ERPNext as each persona, following a script, and returns an MP4.

The recorder (pocvideo_runner) runs as a child process so a browser crash never takes the Studio down. The shared password
of the PoC users is kept encrypted in the Studio vault; it is typed into the Studio UI by the person, never by an agent.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .pocvideo_script import ScriptError, load_default, validate

FINAL = "CSD_PoC_Walkthrough.mp4"


class PocVideoError(Exception):
    pass


class PocVideo:
    def __init__(self, data_dir: str | Path, vault, cmd: list[str] | None = None):
        self.dir = Path(data_dir) / "pocvideo"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.vault = vault
        self.cmd = cmd or [sys.executable, "-m", "studio.pocvideo_runner"]
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._state = self._read_state()
        if self._state.get("state") == "running":  # the Studio restarted mid-run: that run is gone
            self._state.update(state="failed", note="The Studio restarted while recording. Start again.")
            self._write_state()

    # --- password of the PoC personas (encrypted in the vault)
    def password_set(self) -> bool:
        return bool(self.vault.load().get("poc", {}).get("password"))

    def set_password(self, pw: str) -> None:
        d = self.vault.load()
        d["poc"] = {**d.get("poc", {}), "password": self.vault.enc(pw)}
        self.vault.save(d)

    def _password(self) -> str:
        enc = self.vault.load().get("poc", {}).get("password", "")
        return self.vault.dec(enc) if enc else ""

    # --- the script the video follows (the bundled one until the person uploads their own)
    def script_path(self) -> Path:
        return self.dir / "script.json"

    def get_script(self) -> dict:
        f = self.script_path()
        if f.exists():
            try:
                return validate(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        return load_default()

    def set_script(self, text: str) -> dict:
        try:
            clean = validate(json.loads(text))
        except ValueError as ex:  # JSONDecodeError and ScriptError are both ValueError
            raise PocVideoError(f"The script is not valid: {ex}")
        self.script_path().write_text(json.dumps(clean, indent=1, ensure_ascii=False), encoding="utf-8")
        return clean

    def reset_script(self) -> None:
        self.script_path().unlink(missing_ok=True)

    # --- state
    def _read_state(self) -> dict:
        f = self.dir / "state.json"
        try:
            return json.loads(f.read_text()) if f.exists() else {"state": "idle"}
        except (OSError, ValueError):
            return {"state": "idle"}

    def _write_state(self) -> None:
        (self.dir / "state.json").write_text(json.dumps(self._state))

    def video_path(self) -> Path | None:
        p = self.dir / FINAL
        return p if p.exists() and p.stat().st_size > 0 else None

    def status(self) -> dict:
        log = self.dir / "run.log"
        tail = log.read_text(errors="replace").splitlines()[-25:] if log.exists() else []
        v = self.video_path()
        sc = self.get_script()
        return {**self._state, "password_set": self.password_set(), "log": tail, "script_custom": self.script_path().exists(),
                "chapters": len(sc["chapters"]), "steps": sum(len(c["steps"]) for c in sc["chapters"]),
                "video_bytes": v.stat().st_size if v else 0, "video_ready": bool(v)}

    # --- run
    def start(self, base_url: str, erp_admin_password: str) -> None:
        pw = self._password()
        if not pw:
            raise PocVideoError("Save the shared PoC password first (it is stored encrypted).")
        with self._lock:
            if self._state.get("state") == "running":
                raise PocVideoError("A recording is already running.")
            out = self.dir / "work"
            out.mkdir(exist_ok=True)
            (self.dir / "script_run.json").write_text(json.dumps(self.get_script(), ensure_ascii=False), encoding="utf-8")
            (self.dir / "run.log").write_text("")
            self._state = {"state": "running", "started": time.time(), "note": "Recording the personas"}
            self._write_state()
        env = {**os.environ, "POC_BASE": base_url.rstrip("/"), "POC_PWD": pw, "POC_ADMIN_PWD": erp_admin_password,
               "POC_OUT": str(out), "POC_FINAL": str(self.dir / FINAL), "POC_SCRIPT": str(self.dir / "script_run.json")}
        threading.Thread(target=self._run, args=(env,), daemon=True).start()

    def _run(self, env: dict) -> None:
        try:
            with open(self.dir / "run.log", "a") as log:
                self._proc = subprocess.Popen(self.cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
                code = self._proc.wait()
            ok = code == 0 and self.video_path() is not None
            self._state.update(state="done" if ok else "failed", ended=time.time(),
                               note="The video is ready." if ok else f"The recorder stopped with exit code {code}. See the log.")
        except Exception as ex:  # noqa: BLE001 - report any launch failure to the UI
            self._state.update(state="failed", ended=time.time(), note=f"Could not start the recorder: {ex}")
        self._write_state()

    def cancel(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
