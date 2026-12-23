#!/usr/bin/python3
import math
import re
import subprocess
import time
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GLib, Gtk, Pango, PangoCairo

ready, _ = Gtk.init_check([])
if not ready:
    raise SystemExit("Steam splash: X11 display unavailable")
started = time.monotonic()
window = Gtk.Window(title="启动 Steam")
window.set_accept_focus(False)
window.set_focus_on_map(False)
window.set_decorated(False)
window.fullscreen()
window.connect("destroy", lambda *_: Gtk.main_quit())
area = Gtk.DrawingArea()
window.add(area)


def draw(widget, cr):
    width = widget.get_allocated_width()
    height = widget.get_allocated_height()
    cr.set_source_rgb(.018, .024, .036)
    cr.paint()
    x, y = width / 2, height / 2 - 24
    phase = (time.monotonic() - started) * 2.7
    for i in range(12):
        a = phase - i * math.pi / 6
        cr.set_source_rgba(.34, .68, .98, (12 - i) / 12)
        cr.arc(x + math.cos(a) * 36, y + math.sin(a) * 36, 3.6, 0, 2 * math.pi)
        cr.fill()
    cr.set_source_rgb(.89, .94, 1)
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(Pango.FontDescription("Sans 17"))
    layout.set_text("正在启动 Steam", -1)
    text_width, _ = layout.get_pixel_size()
    cr.move_to(x - text_width / 2, y + 63)
    PangoCairo.show_layout(cr, layout)


def animate():
    area.queue_draw()
    return True


def steam_visible():
    if time.monotonic() - started > 80:
        print("Steam splash: closed after startup timeout", flush=True)
        Gtk.main_quit()
        return False
    try:
        tree = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, timeout=0.5).stdout
        for entry in tree.decode("utf-8", errors="replace").splitlines():
            if not re.search(r"Big Picture|大屏幕模式", entry, re.I):
                continue
            match = re.search(r"\b(0x[0-9a-f]+)\b", entry, re.I)
            if match and b"IsViewable" in subprocess.run(
                ["xwininfo", "-id", match[1]], capture_output=True, timeout=0.5
            ).stdout:
                print(f"Steam splash: Big Picture appeared after {time.monotonic()-started:.1f}s", flush=True)
                Gtk.main_quit()
                return False
    except (OSError, subprocess.TimeoutExpired):
        pass
    return True


area.connect("draw", draw)
GLib.timeout_add(55, animate)
GLib.timeout_add(900, steam_visible)
window.connect("map", lambda *_: print("Steam splash: window mapped", flush=True))
window.show_all()
Gtk.main()
