"""Records the CSD PoC walkthrough as one MP4 by following a script (see pocvideo_script). Runs inside the Studio container,
next to the ERPNext frontend.

Environment: POC_BASE (ERPNext frontend URL), POC_PWD (shared persona password), POC_ADMIN_PWD (Administrator, for cleanup only),
POC_OUT (work dir), POC_FINAL (output mp4), POC_SCRIPT (path of the script JSON). Each chapter signs in as its persona on a fresh
browser context (phone width for phone chapters), shows each step's page with annotations, and the clips are joined with ffmpeg.
Records that a step's snippet creates and lists in window.__created are removed at the end.
"""
from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from studio.pocvideo_script import validate

BASE = os.environ["POC_BASE"].rstrip("/")
PWD = os.environ["POC_PWD"]
ADMIN_PWD = os.environ.get("POC_ADMIN_PWD", "")
OUT = Path(os.environ["POC_OUT"])
FINAL = os.environ["POC_FINAL"]
SCRIPT = Path(os.environ["POC_SCRIPT"])
DOMAIN = "csd-poc.example"
OTP = os.environ.get("POC_OTP", "123456")  # the demo sites' fixed verification code; not a password
DESK = (1600, 900)
PHONE = (400, 860)
NAVY, SAFFRON = "#281868", "#ff6600"
created: list[tuple[str, str]] = []

# Annotations drawn over the live page: top-left strip, numbered tags on elements, lower-third line, next-queue badge.
OVERLAY = """([o,navy,saffron,phone])=>{
 for(const id of ['poc-strip','poc-cap','poc-badge']){const e=document.getElementById(id);if(e)e.remove()}
 document.querySelectorAll('.poc-tag,.poc-box').forEach(e=>e.remove());
 const fs=phone?13:22, mk=(id,css,text)=>{const d=document.createElement('div');d.id=id;d.style.cssText=css;d.textContent=text;document.body.appendChild(d);return d};
 if(o.strip)mk('poc-strip','position:fixed;left:0;top:0;z-index:99999;background:'+navy+';color:#fff;font:600 '+(phone?11:18)+'px system-ui,sans-serif;padding:'+(phone?'5px 10px':'8px 18px')+';border-bottom:3px solid '+saffron+';border-right:3px solid '+saffron+';border-bottom-right-radius:8px;max-width:92%',o.strip);
 if(o.caption)mk('poc-cap','position:fixed;left:0;right:0;bottom:0;z-index:99999;background:'+navy+'F2;color:#fff;font:600 '+fs+'px/1.35 system-ui,sans-serif;padding:'+(phone?'8px 12px':'14px 36px')+';border-top:4px solid '+saffron,o.caption);
 if(o.badge)mk('poc-badge','position:fixed;right:'+(phone?8:24)+'px;bottom:'+(phone?64:84)+'px;z-index:99999;background:'+saffron+';color:#fff;font:700 '+(phone?11:17)+'px system-ui,sans-serif;padding:'+(phone?'4px 9px':'7px 16px')+';border-radius:999px',o.badge);
 let n=0;const missing=[];
 for(const t of (o.tags||[])){const el=document.querySelector(t.selector);if(!el){missing.push(t.selector);continue}
  el.scrollIntoView({block:'center'});const r=el.getBoundingClientRect();if(r.width<4||r.height<4){missing.push(t.selector);continue}
  n++;const b=document.createElement('div');b.className='poc-box';b.style.cssText='position:fixed;z-index:99998;pointer-events:none;border:3px solid '+saffron+';border-radius:6px;left:'+r.left+'px;top:'+r.top+'px;width:'+r.width+'px;height:'+r.height+'px';document.body.appendChild(b);
  const g=document.createElement('div');g.className='poc-tag';g.style.cssText='position:fixed;z-index:99999;pointer-events:none;display:flex;align-items:center;gap:6px;left:'+Math.max(4,r.left)+'px;top:'+Math.max(48,r.top-(phone?18:26))+'px';
  g.innerHTML='<span style="background:'+saffron+';color:#fff;font:700 '+(phone?11:15)+'px system-ui;border-radius:50%;width:'+(phone?18:26)+'px;height:'+(phone?18:26)+'px;display:flex;align-items:center;justify-content:center">'+n+'</span><span style="background:#fff;color:'+navy+';font:600 '+(phone?11:15)+'px system-ui;padding:2px 8px;border-radius:5px;box-shadow:0 1px 4px rgba(0,0,0,.3)"></span>';
  g.lastChild.textContent=t.text;document.body.appendChild(g)}
 return missing}"""


def log(msg: str) -> None:
    print(msg, flush=True)


class Persona:
    def __init__(self, pw, tag: str, login: str, size: tuple[int, int], phone: bool):
        self.tag, self.email, self.phone = tag, f"{login}@{DOMAIN}", phone
        self.browser = pw.chromium.launch(args=["--no-sandbox"])
        kw = {"is_mobile": True, "has_touch": True, "device_scale_factor": 2} if phone else {}
        self.ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, record_video_dir=str(OUT / f"raw_{tag}"),
                                            record_video_size={"width": size[0], "height": size[1]}, **kw)
        self.p = self.ctx.new_page()
        self.p.set_default_timeout(30000)

    def login(self) -> None:
        self.p.goto(f"{BASE}/login?fresh={int(time.time())}", wait_until="networkidle")
        self.p.fill("#login_email", self.email)
        self.p.fill("#login_password", PWD)
        self.p.click(".btn-login")
        # The site asks for a verification code after the password. The demo sites accept one fixed code (POC_OTP);
        # a site without the demo switch sends a real code by e-mail and the recording stops with a clear message.
        self.p.wait_for_function("!location.pathname.includes('/login') || (document.querySelector('#login_token') && document.querySelector('#login_token').offsetParent)", timeout=40000)
        if "/login" in self.p.url:
            self.p.fill("#login_token", OTP)
            self.p.click("#verify_token")
            try:
                self.p.wait_for_url(lambda u: "/login" not in u, timeout=40000)
            except Exception as ex:  # noqa: BLE001
                raise RuntimeError(f"{self.email}: sign-in did not complete after the verification code (wrong code, lockout or a real code is required)") from ex
        self.p.wait_for_timeout(1200)

    def show(self, st: dict) -> None:
        self.p.goto(BASE + st["path"], wait_until="networkidle")
        if "/app" in st["path"]:
            self.p.wait_for_function("window.frappe && frappe.boot && frappe.router")
        self.p.wait_for_timeout(2500)
        if st.get("js"):
            try:
                self.p.evaluate("window.__created=[];(async()=>{" + st["js"] + "})()")
                self.p.wait_for_timeout(3000)
                for dt, name in self.p.evaluate("window.__created||[]"):
                    created.append((dt, name))
            except Exception as ex:  # noqa: BLE001 - a failed snippet must not lose the chapter
                log(f"  [{self.tag}] snippet skipped ({str(ex)[:140]})")
        try:
            missing = self.p.evaluate(OVERLAY, [st, NAVY, SAFFRON, self.phone])
            for m in missing:
                log(f"  [{self.tag}] tag not found on {st['path']}: {m}")
        except Exception as ex:  # noqa: BLE001
            log(f"  [{self.tag}] annotations skipped ({str(ex)[:140]})")
        self.p.wait_for_timeout(int(st["hold"] * 1000))

    def finish(self) -> Path:
        v = self.p.video.path()
        self.ctx.close()
        self.browser.close()
        dst = OUT / f"{self.tag}.webm"
        shutil.move(v, dst)
        shutil.rmtree(OUT / f"raw_{self.tag}", ignore_errors=True)
        return dst


def card(pw, tag: str, title: str, sub: str, size: tuple[int, int] = DESK) -> Path:
    b = pw.chromium.launch(args=["--no-sandbox"])
    c = b.new_context(viewport={"width": size[0], "height": size[1]}, record_video_dir=str(OUT / f"raw_{tag}"), record_video_size={"width": size[0], "height": size[1]})
    p = c.new_page()
    p.set_content(f"<body style='margin:0;background:{NAVY};color:#fff;font-family:system-ui,sans-serif;display:flex;flex-direction:column;"
                  f"justify-content:center;padding:0 140px;height:100vh;border-left:14px solid {SAFFRON};box-sizing:border-box'>"
                  f"<div style='font-size:64px;font-weight:700;line-height:1.2'>{html.escape(title)}</div>"
                  f"<div style='font-size:32px;color:#d7d2f0;margin-top:28px'>{html.escape(sub)}</div></body>")
    p.wait_for_timeout(4500)
    v = p.video.path()
    c.close()
    b.close()
    dst = OUT / f"{tag}.webm"
    shutil.move(v, dst)
    shutil.rmtree(OUT / f"raw_{tag}", ignore_errors=True)
    return dst


def cleanup(pw) -> None:
    """Remove what the demo created, as Administrator (some personas cannot delete their own drafts)."""
    if not ADMIN_PWD or not created:
        return
    try:
        b = pw.chromium.launch(args=["--no-sandbox"])
        p = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
        p.goto(f"{BASE}/login?fresh={int(time.time())}", wait_until="networkidle")
        p.fill("#login_email", "Administrator")
        p.fill("#login_password", ADMIN_PWD)
        p.click(".btn-login")
        p.wait_for_url("**/app**", timeout=40000)
        n = p.evaluate("""async(items)=>{let n=0;const t=frappe.csrf_token;
          for(const [dt,name] of items.reverse()){
            const d=await (await fetch('/api/resource/'+encodeURIComponent(dt)+'/'+encodeURIComponent(name))).json();if(!d.data)continue;
            if(d.data.docstatus===1)await fetch('/api/method/frappe.client.cancel',{method:'POST',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':t},body:JSON.stringify({doctype:dt,name})});
            const r=await fetch('/api/resource/'+encodeURIComponent(dt)+'/'+encodeURIComponent(name),{method:'DELETE',headers:{'X-Frappe-CSRF-Token':t}});if(r.ok)n++}
          return n}""", [list(x) for x in created])
        b.close()
        log(f"cleaned up {n} of {len(created)} demo record(s)")
    except Exception as ex:  # noqa: BLE001 - cleanup must not fail the video
        log(f"cleanup skipped: {str(ex)[:140]}")


def join(clips: list[Path]) -> None:
    """One encoded file per clip at one size, joined with the concat demuxer."""
    norm: list[Path] = []
    for i, c in enumerate(clips):
        dst = OUT / f"n{i:03d}.mp4"
        tmp = OUT / f"n{i:03d}.tmp.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(c), "-vf", "scale=1600:900:force_original_aspect_ratio=decrease,pad=1600:900:(ow-iw)/2:(oh-ih)/2:color=0x281868,format=yuv420p",
                        "-r", "30", "-c:v", "libx264", "-crf", "22", "-preset", "veryfast", "-an", str(tmp)], check=True)
        os.replace(tmp, dst)
        norm.append(dst)
        c.unlink(missing_ok=True)
    lst = OUT / "list.txt"
    lst.write_text("\n".join(f"file '{c}'" for c in norm))
    tmp = FINAL + ".part.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", tmp], check=True)
    os.replace(tmp, FINAL)
    for c in norm:
        c.unlink(missing_ok=True)


def main() -> None:
    script = validate(json.loads(SCRIPT.read_text(encoding="utf-8")))
    OUT.mkdir(parents=True, exist_ok=True)
    clips: list[Path] = []
    with sync_playwright() as pw:
        clips.append(card(pw, "000_title", script["title"] or "CSD ERP Proof of Concept", script["subtitle"]))
        for i, ch in enumerate(script["chapters"], 1):
            log(f"recording chapter {i}: {ch['title']}")
            tag = f"{i:03d}"
            try:
                clips.append(card(pw, tag + "a", ch["title"], f"Signed in as {ch['persona']}"))
                r = Persona(pw, tag + "b", ch["persona"], PHONE if ch["phone"] else DESK, ch["phone"])
                try:
                    r.login()
                    for st in ch["steps"]:
                        try:
                            r.show(st)
                        except Exception as ex:  # noqa: BLE001 - one broken screen must not lose the chapter
                            log(f"  [{ch['persona']}] {st['path']}: skipped ({str(ex)[:140]})")
                finally:
                    clips.append(r.finish())
            except Exception as ex:  # noqa: BLE001 - keep the other chapters
                log(f"  chapter {i} failed: {str(ex)[:200]}")
        clips.append(card(pw, "999_end", script["closing"] or "Ready for the PoC", script["closing_sub"]))
        cleanup(pw)
    join(clips)
    log("done")


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        log(f"failed: {ex}")
        sys.exit(1)
