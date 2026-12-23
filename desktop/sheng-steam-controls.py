#!/usr/bin/python3
import ctypes as C
import glob
import os
import re
import subprocess as sp
import tempfile
import threading
import time
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from sheng_peripherals import PeripheralsPanel

BACKLIGHT = Path("/sys/class/backlight/ktz8866-backlight")
SDL = C.CDLL("libSDL2-2.0.so.0")
SDL.SDL_GameControllerOpen.restype = C.c_void_p
SDL.SDL_GameControllerClose.argtypes = [C.c_void_p]
SDL.SDL_GameControllerGetButton.argtypes = [C.c_void_p, C.c_int]
SDL.SDL_GameControllerGetAxis.argtypes = [C.c_void_p, C.c_int]
SDL.SDL_GameControllerGetAxis.restype = C.c_int16
SDL.SDL_GameControllerGetAttached.argtypes = [C.c_void_p]
SDL.SDL_GameControllerGetAttached.restype = C.c_int
SDL.SDL_InitSubSystem(0x2000)
SDL.SDL_GameControllerEventState(0)

def run(*args, seconds=12, stdin=None):
    p = sp.run(args, input=stdin, capture_output=True, text=True, timeout=seconds)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or "操作失败").strip()[-700:])
    return p.stdout

class Panel(PeripheralsPanel, Gtk.Window):
    __gtype_name__ = "ShengSteamControlPanel"
    def __init__(self):
        super().__init__(title="平板控制中心")
        self.set_default_size(1050, 730)
        self.fullscreen()
        self.connect("destroy", lambda *_: Gtk.main_quit())
        self.connect("key-press-event", self.key)
        self.pad = None
        self.pad_state = set()
        self.next_connect = 0
        self.blank = None
        self.dialog = None
        self.actions = []
        self.scan = False
        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.root.set_border_width(28)
        self.add(self.root)
        css = Gtk.CssProvider()
        css.load_from_data(b"* {font-size: 20px;} window {background: #101827; color: #eef3fc;} button {padding: 8px 18px;} button:focus, scale:focus {outline: 3px solid #69bcff; outline-offset: 2px;} .title {font-size: 30px;font-weight: bold;}")
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.home()
        GLib.timeout_add(45, self.poll_pad)

    def page(self, title):
        for child in self.root.get_children():
            self.root.remove(child)
        self.actions = []
        self.header = Gtk.Label(label=title, xalign=0)
        self.header.get_style_context().add_class("title")
        self.root.pack_start(self.header, False, False, 0)
        self.note = Gtk.Label(label="方向键选择 · A 确认 · B 返回", xalign=0)
        self.note.set_line_wrap(True)
        self.root.pack_end(self.note, False, False, 0)

    def ready(self):
        self.show_all()
        if self.actions:
            self.actions[0].grab_focus()

    def button(self, name, callback, parent=None):
        w = Gtk.Button(label=name)
        w.connect("clicked", lambda _: callback())
        (parent or self.root).pack_start(w, False, False, 0)
        self.actions.append(w)
        return w

    def slider(self, title, value, minimum, callback):
        row = Gtk.Box(spacing=18)
        label = Gtk.Label(label=title, xalign=0)
        row.pack_start(label, False, False, 0)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, minimum, 100, 1)
        scale.set_value(value)
        scale.set_digits(0)
        scale.connect("value-changed", lambda w: callback(round(w.get_value())))
        row.pack_start(scale, True, True, 0)
        self.root.pack_start(row, False, False, 0)
        self.actions.append(scale)

    def info(self, msg):
        self.note.set_text(msg)
        return False

    def background(self, fn, done=None):
        def worker():
            try:
                value = fn()
                if done:
                    GLib.idle_add(done, value)
            except (OSError, RuntimeError, sp.TimeoutExpired, ValueError) as e:
                GLib.idle_add(self.info, str(e)[-700:])
        threading.Thread(target=worker, daemon=True).start()

    def home(self):
        self.current = "home"
        self.page("平板控制中心")
        v = round(100 * int((BACKLIGHT / "brightness").read_text()) / int((BACKLIGHT / "max_brightness").read_text()))
        try:
            vol = round(float(run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@").split()[1]) * 100)
        except (RuntimeError, ValueError, IndexError):
            vol = 25
        self.slider("亮度", v, 3, lambda n: sp.Popen(["sudo", "-n", "brightnessctl", "-q", "-d", BACKLIGHT.name, "set", f"{n}%"]))
        self.slider("音量", min(vol, 100), 0, lambda n: sp.Popen(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{n}%"]))
        self.button("临时熄屏", self.screen_off)
        self.button("Wi-Fi", self.wifi)
        self.button("蓝牙设备", self.bluetooth)
        self.button("测试麦克风", self.mic_test)
        self.button("摄像头预览", self.cameras)
        row = Gtk.Box(spacing=14)
        self.root.pack_start(row, False, False, 0)
        self.button("重启", lambda: self.power("重启", "reboot"), row)
        self.button("关机", lambda: self.power("关机", "poweroff"), row)
        self.button("返回 Steam", self.close, row)
        self.ready()

    def power(self, label, cmd):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION, text=f"现在{label}平板？")
        d.add_button("取消", Gtk.ResponseType.CANCEL)
        d.add_button(label, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        self.dialog = d
        confirmed = d.run() == Gtk.ResponseType.OK
        self.dialog = None
        d.destroy()
        if confirmed:
            self.background(lambda: run("sudo", "-n", "systemctl", cmd))

    def screen_off(self):
        self.blank = sp.Popen(["sudo", "-n", "/usr/local/sbin/sheng-screen-off", "--wake-on-stdin"], stdin=sp.PIPE)
        self.set_accept_focus(True)

    def wake(self):
        if self.blank and self.blank.poll() is None and self.blank.stdin and not self.blank.stdin.closed:
            self.blank.stdin.close()
            return True
        self.blank = None
        return False

    def bluetooth(self):
        self.current = "bluetooth"
        self.page("蓝牙设备")
        self.button("搜索附近设备", lambda: self.refresh_devices(True))
        self.button("返回", self.home)
        self.device_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.device_list)
        self.root.pack_start(scroll, True, True, 0)
        self.ready()
        self.refresh_devices(False)

    def refresh_devices(self, discover):
        if self.scan or self.pairing:
            return
        self.scan = True
        if discover:
            self.info("正在搜索，请让耳机或手柄进入配对模式…")
        def worker():
            try:
                if discover:
                    run("bluetoothctl", "power", "on", seconds=5)
                    run("bluetoothctl", "--timeout", "9", "scan", "on", seconds=13)
                paired = run("bluetoothctl", "devices", "Paired")
                connected = run("bluetoothctl", "devices", "Connected")
                records = re.findall(r"^Device ([0-9A-F:]{17}) (.+)$", run("bluetoothctl", "devices"), re.M)
                GLib.idle_add(self.show_devices, records, paired, connected)
            except (RuntimeError, OSError, sp.TimeoutExpired) as e:
                GLib.idle_add(self.info, str(e))
            finally:
                self.scan = False
        threading.Thread(target=worker, daemon=True).start()

    def show_devices(self, records, paired, connected):
        if self.current != "bluetooth":
            return False
        self.actions = self.actions[:2]
        for child in self.device_list.get_children():
            self.device_list.remove(child)
        records.sort(key=lambda v: (v[0] not in connected, v[0] not in paired, v[1]))
        for address, name in records:
            action = "disconnect" if address in connected else "connect" if address in paired else "pair"
            hint = {"disconnect": "断开", "connect": "连接", "pair": "配对"}[action]
            self.button(f"{name} · {hint}", lambda a=address, op=action: self.bt_action(a, op), self.device_list)
        self.device_list.show_all()
        self.info("选择设备进行配对、连接或断开。" if records else "还没发现设备。请进入配对模式后再次搜索。")
        return False

    def bt_action(self, address, action):
        if action == "pair":
            return self.bt_pair(address)
        self.info("正在处理蓝牙连接…")
        def worker():
            run("bluetoothctl", "--timeout", "8", action, address)
        self.background(worker, lambda _: self.refresh_devices(False))

    def cameras(self):
        self.current = "camera"
        self.page("摄像头预览")
        row = Gtk.Box(spacing=14)
        self.root.pack_start(row, False, False, 0)
        for i, label in enumerate(("前置", "后置副摄", "后置主摄"), 1):
            self.button(label, lambda n=i: self.camera(n), row)
        self.button("返回", self.home, row)
        self.image = Gtk.Image()
        self.root.pack_start(self.image, True, True, 0)
        self.ready()

    def camera(self, index):
        self.info("正在读取一帧…")
        self.background(lambda: self.capture(index), self.preview)

    @staticmethod
    def capture(index):
        with tempfile.TemporaryDirectory(prefix="sheng-camera-") as tmp:
            p = sp.run(["cam", "-c", str(index), "--capture=1", "--stream", "role=raw", "--file="+tmp+"/frame-#.raw"], capture_output=True, text=True, timeout=10)
            files = list(Path(tmp).glob("frame-*.raw"))
            match = re.search(r"\b(\d+)x(\d+)-(S?(?:BGGR|GRBG|RGGB|GBRG|R)10)_CSI2P", p.stdout+p.stderr)
            if p.returncode or not files or not match:
                raise RuntimeError("该摄像头没有返回可预览的原始帧。")
            w, h = map(int, match.groups()[:2])
            fmt = match[3]
            data = files[0].read_bytes()
        stride = len(data) // h
        if stride < w * 5 // 4 or len(data) % h:
            raise RuntimeError("摄像头返回了不支持的 RAW 帧布局。")
        step = max(2, ((w + 1279) // 1280) * 2)
        outw, outh = w // step, h // step
        rgb = bytearray()
        def sample(x, y):
            return data[y * stride + (x // 4) * 5 + x % 4]
        for y in range(0, outh * step, step):
            for x in range(0, outw * step, step):
                a = sample(x, y)
                if fmt == "R10":
                    rgb.extend((a, a, a))
                    continue
                b, c, d = sample(x+1,y), sample(x,y+1), sample(x+1,y+1)
                if fmt == "SBGGR10": rgb.extend((d, (b+c)//2, a))
                elif fmt == "SGRBG10": rgb.extend((b, (a+d)//2, c))
                elif fmt == "SRGGB10": rgb.extend((a, (b+c)//2, d))
                else: rgb.extend((c, (a+d)//2, b))
        return bytes(rgb), outw, outh

    def preview(self, result):
        if self.current == "camera":
            raw, w, h = result
            image = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(raw), GdkPixbuf.Colorspace.RGB, False, 8, w, h, 3*w)
            self.image.set_from_pixbuf(image)
            self.image.show()
            self.info("已读取一帧。画面只在此页预览。")
        return False

    def move(self, step):
        if self.dialog:
            ids = [Gtk.ResponseType.CANCEL, Gtk.ResponseType.OK]
            widgets = [self.dialog.get_widget_for_response(i) for i in ids]
        else:
            widgets = [w for w in self.actions if w.get_visible() and w.get_sensitive()]
        if not widgets:
            return
        focused = self.dialog.get_focus() if self.dialog else self.get_focus()
        index = widgets.index(focused) if focused in widgets else (-1 if step > 0 else 0)
        widgets[(index+step)%len(widgets)].grab_focus()

    def dispatch(self, action):
        if self.wake():
            return
        focus = self.dialog.get_focus() if self.dialog else self.get_focus()
        if action == "back":
            if self.dialog: self.dialog.response(Gtk.ResponseType.CANCEL)
            elif self.current != "home": self.home()
            else: self.close()
        elif action == "select":
            if isinstance(focus, Gtk.Button): focus.clicked()
        elif action in ("left","right") and isinstance(focus,Gtk.Scale):
            focus.set_value(focus.get_value() + (5 if action=="right" else -5))
        else:
            self.move(1 if action in ("down","right") else -1)

    def key(self, _, event):
        actions = {Gdk.KEY_Up:"up",Gdk.KEY_Down:"down",Gdk.KEY_Left:"left",Gdk.KEY_Right:"right",Gdk.KEY_Escape:"back",Gdk.KEY_Return:"select"}
        if event.keyval in actions:
            self.dispatch(actions[event.keyval])
            return True
        return False

    def poll_pad(self):
        SDL.SDL_PumpEvents()
        SDL.SDL_GameControllerUpdate()
        if self.pad and not SDL.SDL_GameControllerGetAttached(self.pad):
            SDL.SDL_GameControllerClose(self.pad)
            self.pad = None
            self.pad_state.clear()
        if not self.pad and time.monotonic() >= self.next_connect:
            self.next_connect = time.monotonic()+1
            for i in range(SDL.SDL_NumJoysticks()):
                if SDL.SDL_IsGameController(i):
                    self.pad = SDL.SDL_GameControllerOpen(i)
                    if self.pad: break
        if not self.pad:
            return True
        controls = {0:"select",1:"back",11:"up",12:"down",13:"left",14:"right"}
        keys = {v for k,v in controls.items() if SDL.SDL_GameControllerGetButton(self.pad,k)}
        x = SDL.SDL_GameControllerGetAxis(self.pad,0)
        y = SDL.SDL_GameControllerGetAxis(self.pad,1)
        if abs(x)>18000: keys.add("right" if x>0 else "left")
        if abs(y)>18000: keys.add("down" if y>0 else "up")
        new = keys-self.pad_state
        self.pad_state = keys
        if new:
            self.dispatch(next(k for k in ("back","select","up","down","left","right") if k in new))
        return True

if __name__ == "__main__":
    panel = Panel()
    Gtk.main()
