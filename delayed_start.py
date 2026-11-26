# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# name = "Delayed Start"
# description = "Start a print at a set time or after a delay. Adds an idle wait (heaters off) to the top of the G-code, with a countdown on the printer screen."
# author = "wayne_brummer"
# version = "0.2.0"
# license = "MIT"
# ///
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 wayne_brummer
"""Delayed Start for OrcaSlicer 2.5+.

How it works: an OrcaSlicer plugin cannot start a print by itself, so this
plugin edits the G-code when it is exported. It puts a wait at the very top
of the file, before the start G-code. You send the print as usual, the printer
sits idle with the heaters off, and when the wait is over the normal start
sequence runs. The printer's remaining-time display counts down during the
wait.

Two parts:
  * "Delayed Start" tab: choose Off, "Delay by" or "Start at", then click Save.
  * "Delayed Start Wait" slicing-pipeline step: add it once to your process preset
    (Process > Others > Slicing Pipeline > Add plugin > "Delayed Start Wait").
"""

import json
import os

import time
from datetime import datetime, timedelta

import orca

MARKER_BEGIN = "; ===== DELAYED START PLUGIN BEGIN ====="
MARKER_END = "; ===== DELAYED START PLUGIN END ====="
SETTINGS_FILE = "delayed_start_settings.json"
MAX_DELAY_S = 48 * 3600
CHUNK_S = 60  # one wait line per minute so the countdown updates

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#009688" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <circle cx="12" cy="13" r="8"/>
  <path d="M12 9v4l2.5 2.5"/>
  <path d="M9.5 2.5h5"/>
  <path d="M12 2.5V5"/>
  <path d="M18.5 5.5l1.5 1.5"/>
</svg>
"""

DEFAULTS = {
    "mode": "off",        # "off" | "delay" | "at"
    "delay_hours": 0,
    "delay_minutes": 30,
    "at_time": "02:00",   # HH:MM, local time; next occurrence
    "auto_off": True,     # switch back to Off after a print/send job finishes
    "last_export": None,  # info about the last G-code this plugin edited
}


# ----------------------------------------------------------------- settings
def _storage_dir():
    try:
        d = orca.host.plugin.storage()
        if d:
            return str(d)
    except Exception:
        pass
    return os.path.dirname(os.path.abspath(__file__))


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(os.path.join(_storage_dir(), SETTINGS_FILE), encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    path = os.path.join(_storage_dir(), SETTINGS_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, path)


def compute_wait(s, now=None):
    """Return (seconds, target_datetime) or (0, None) when off."""
    now = now or datetime.now()
    mode = s.get("mode", "off")
    if mode == "delay":
        secs = int(s.get("delay_hours", 0)) * 3600 + int(s.get("delay_minutes", 0)) * 60
    elif mode == "at":
        try:
            hh, mm = (int(x) for x in str(s.get("at_time", "")).split(":")[:2])
        except ValueError:
            return 0, None
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        secs = int((target - now).total_seconds() + 0.999)
        return (secs, target) if 0 < secs <= MAX_DELAY_S else (0, None)
    else:
        return 0, None
    secs = max(0, min(secs, MAX_DELAY_S))
    if secs <= 0:
        return 0, None
    return secs, now + timedelta(seconds=secs)


def describe(s):
    secs, target = compute_wait(s)
    if not secs:
        return "Off: prints start straight away."
    h, rem = divmod(secs, 3600)
    return (f"Armed: the next print you slice will wait {h}h {rem // 60:02d}m "
            f"and start at about {target:%H:%M} ({target:%a %d %b}).")


# ------------------------------------------------------------- G-code edit
def build_wait_block(secs, target):
    lines = [
        MARKER_BEGIN,
        f"; Waiting {secs} s before starting. Planned start: {target:%Y-%m-%d %H:%M} (time of slicing + delay)",
        "; Heaters are off during the wait. Cancel the print on the printer to abort.",
    ]
    remaining = secs
    while remaining > 0:
        lines.append(f"M73 P0 R{(remaining + 59) // 60}")
        step = min(CHUNK_S, remaining)
        lines.append(f"M400 S{step}")
        remaining -= step
    lines.append(MARKER_END)
    return "\n".join(lines) + "\n"


def insert_wait(gcode_path, block):
    """Stream the file, inserting block right after '; EXECUTABLE_BLOCK_START'
    (Bambu/Orca files), or before the first non-comment line otherwise.
    Returns False if the file already contains a wait block."""
    # Open everything by path: Orca's sandbox only allows file access it can
    # attribute to a path inside the G-code's folder (fd-based opens are blocked).
    tmp = os.path.abspath(gcode_path) + ".delayed_start.tmp"
    inserted = False
    try:
        with open(gcode_path, "r", encoding="utf-8", errors="surrogateescape", newline="") as src, \
             open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as dst:
            # First pass: is there an exec-block marker, and was this file
            # already edited (post-process can run twice: export + upload)?
            has_exec_marker = False
            for line in src:
                if line.startswith(MARKER_BEGIN):
                    raise FileExistsError
                if line.startswith("; EXECUTABLE_BLOCK_START"):
                    has_exec_marker = True
                elif has_exec_marker and line.strip() and not line.startswith(";"):
                    break  # past the insertion point; no marker can follow
            src.seek(0)
            for line in src:
                if not inserted:
                    if has_exec_marker and line.startswith("; EXECUTABLE_BLOCK_START"):
                        dst.write(line)
                        if not line.endswith("\n"):
                            dst.write("\n")
                        dst.write(block)
                        inserted = True
                        continue
                    stripped = line.strip()
                    if not has_exec_marker and stripped and not stripped.startswith(";"):
                        dst.write(block)
                        inserted = True
                dst.write(line)
            if not inserted:
                dst.write(block)
                inserted = True
        os.replace(tmp, gcode_path)
        return True
    except FileExistsError:
        os.unlink(tmp)
        return False
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ------------------------------------------------------------ capabilities
class DelayedStartStep(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self):
        return "Delayed Start Wait"

    def execute(self, ctx):
        if ctx.step != orca.slicing.Step.psGCodePostProcess:
            return orca.ExecutionResult.skipped("Not the G-code post-process step")
        s = load_settings()
        secs, target = compute_wait(s)
        if not secs:
            return orca.ExecutionResult.skipped("Delayed Start is off")
        try:
            changed = insert_wait(ctx.gcode_path, build_wait_block(secs, target))
        except Exception as e:  # never break the export silently
            return orca.ExecutionResult.failure(
                orca.PluginResult.RecoverableError, f"Delayed Start could not edit the G-code: {e}")
        if changed:
            s["last_export"] = {
                "at": time.time(),
                "wait_s": secs,
                "target": target.strftime("%Y-%m-%d %H:%M"),
                "file": os.path.basename(str(getattr(ctx, "output_name", "") or ctx.gcode_path)),
            }
            try:
                save_settings(s)
            except Exception:
                pass
        h, rem = divmod(secs, 3600)
        return orca.ExecutionResult.success(
            f"Delayed Start: print will wait {h}h {rem // 60:02d}m, starting about {target:%H:%M}")


PAGE_HTML = r"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
  body{font-family:var(--orca-font,sans-serif);background:var(--orca-bg,#1e1e1e);color:var(--orca-fg,#ddd);margin:0;padding:28px;}
  .card{max-width:560px;border:1px solid var(--orca-border,#444);border-radius:10px;padding:22px 24px;}
  h1{font-size:20px;margin:0 0 4px} p.sub{color:var(--orca-muted,#999);margin:0 0 18px;font-size:13px}
  label.opt{display:flex;align-items:center;gap:10px;padding:10px 0;font-size:14px;flex-wrap:wrap}
  input[type=number]{width:64px} input,button{font:inherit;color:inherit;background:transparent;border:1px solid var(--orca-border,#555);border-radius:6px;padding:5px 8px}
  input[type=radio],input[type=checkbox]{accent-color:var(--orca-accent,#009688)}
  button{background:var(--orca-accent,#009688);color:var(--orca-accent-fg,#fff);border:none;padding:8px 18px;cursor:pointer;margin-top:14px}
  #status{margin-top:18px;padding:12px;border-radius:8px;border:1px solid var(--orca-border,#444);font-size:14px}
  #last{margin-top:10px;color:var(--orca-muted,#999);font-size:12px}
  .note{color:var(--orca-muted,#999);font-size:12px;margin-top:16px;line-height:1.5}
</style></head><body>
<div class="card">
  <h1>Delayed Start</h1>
  <p class="sub">The printer waits with heaters off, then starts the print on its own.</p>
  <label class="opt"><input type="radio" name="mode" value="off"> Off: start straight away</label>
  <label class="opt"><input type="radio" name="mode" value="delay"> Delay by
    <input type="number" id="dh" min="0" max="48"> h <input type="number" id="dm" min="0" max="59"> min</label>
  <label class="opt"><input type="radio" name="mode" value="at"> Start at <input type="time" id="at"> (next time it's that time)</label>
  <label class="opt"><input type="checkbox" id="auto"> Switch back to Off after the print is sent</label>
  <button id="save">Save</button>
  <div id="status">Loading…</div>
  <div id="last"></div>
  <div class="note">Slice <b>after</b> saving, and send the print right away: the wait is measured from when you slice.<br>
  The <b>Delayed Start Wait</b> step must be in your process preset: Process → Others → Slicing Pipeline → Add plugin (Advanced mode).</div>
</div>
<script>
const $=id=>document.getElementById(id);
function fill(s){
  document.querySelectorAll('input[name=mode]').forEach(r=>r.checked=(r.value===s.mode));
  $('dh').value=s.delay_hours; $('dm').value=s.delay_minutes; $('at').value=s.at_time; $('auto').checked=!!s.auto_off;
}
function read(){
  const m=document.querySelector('input[name=mode]:checked');
  return {mode:m?m.value:'off', delay_hours:+$('dh').value||0, delay_minutes:+$('dm').value||0,
          at_time:$('at').value||'02:00', auto_off:$('auto').checked};
}
orca.onMessage(msg=>{
  if(msg.settings) fill(msg.settings);
  if(msg.status) $('status').textContent=msg.status;
  $('last').textContent=msg.last||'';
});
$('save').onclick=()=>orca.postMessage({type:'save', settings:read()});
orca.postMessage({type:'load'});
setInterval(()=>orca.postMessage({type:'status'}),30000);
</script></body></html>
"""


def _last_text(s):
    le = s.get("last_export")
    if not le:
        return ""
    when = datetime.fromtimestamp(le.get("at", 0)).strftime("%H:%M")
    return f"Last edited G-code: {le.get('file', '?')} at {when}, planned start {le.get('target', '?')}."


class DelayedStartPage(orca.pages.PagesPluginCapabilityBase):
    def get_name(self):
        return "Delayed Start"

    def get_ui(self):
        return PAGE_HTML

    def get_icon(self):
        # The icon is embedded so the plugin stays a single file; it is written
        # to the plugin's own data folder (always writable) on first use.
        try:
            path = os.path.join(_storage_dir(), "delayed_start_icon.svg")
            current = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    current = f.read()
            if current != ICON_SVG:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(ICON_SVG)
            return path
        except Exception:
            return ""

    def _push(self, s, include_settings=False):
        msg = {"status": describe(s), "last": _last_text(s)}
        if include_settings:
            msg["settings"] = {k: s[k] for k in ("mode", "delay_hours", "delay_minutes", "at_time", "auto_off")}
        self.post_message(msg)

    def on_message(self, data):
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return
        kind = (data or {}).get("type")
        s = load_settings()
        if kind == "save":
            new = data.get("settings") or {}
            if new.get("mode") in ("off", "delay", "at"):
                s["mode"] = new["mode"]
            s["delay_hours"] = max(0, min(48, int(new.get("delay_hours", 0) or 0)))
            s["delay_minutes"] = max(0, min(59, int(new.get("delay_minutes", 0) or 0)))
            s["at_time"] = str(new.get("at_time") or "02:00")[:5]
            s["auto_off"] = bool(new.get("auto_off", True))
            save_settings(s)
            self._push(s, include_settings=True)
        else:
            self._push(s, include_settings=(kind == "load"))

    def on_lifecycle_event(self, event, ctx):
        done = {orca.LifecycleEvent.PrintJobFinished, orca.LifecycleEvent.SendJobFinished,
                orca.LifecycleEvent.UploadFinished}
        if event not in done or getattr(ctx, "code", None) != orca.LifecycleEvtCode.Ok:
            return
        s = load_settings()
        if not s.get("auto_off") or s.get("mode") == "off":
            return
        s["mode"] = "off"
        try:
            save_settings(s)
            self._push(s, include_settings=True)
        except Exception:
            pass


@orca.plugin
class DelayedStartPlugin(orca.base):
    def register_capabilities(self):
        orca.register_capability(DelayedStartPage)
        orca.register_capability(DelayedStartStep)
