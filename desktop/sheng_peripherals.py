import re
import subprocess
import tempfile
import time
import wave
from array import array
from pathlib import Path

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

AGENT = "org.bluez.Agent1"
MANAGER = "org.bluez.AgentManager1"
DEVICE = "org.bluez.Device1"
NM = "org.freedesktop.NetworkManager"


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


class PairingAgent(dbus.service.Object):
    def __init__(self, bus, panel, target):
        self.path = "/org/sheng/PairingAgent"
        super().__init__(bus, self.path)
        self.panel = panel
        self.target = target
        self.prompt = None

    def check(self, device):
        if device != self.target:
            raise Rejected("设备与本次配对不符")

    def ask(self, device, message, pattern=None):
        self.check(device)
        return self.panel.input_dialog(message, pattern)

    @dbus.service.method(AGENT, in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        return self.ask(device, "输入设备提供的 PIN 码", r"[ -~]{1,16}")

    @dbus.service.method(AGENT, in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        return dbus.UInt32(int(self.ask(device, "输入设备上的六位配对码", r"[0-9]{6}")))

    @dbus.service.method(AGENT, in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, code, entered):
        self.check(device)
        self.panel.info(f"请在蓝牙设备上输入 {int(code):06d}，然后按回车（已输入 {entered} 位）")

    @dbus.service.method(AGENT, in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pin):
        self.check(device)
        self.panel.info(f"请在蓝牙设备上输入 {pin}，然后按回车")

    @dbus.service.method(AGENT, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, code):
        self.ask(device, f"请核对两端的配对码是否都是 {int(code):06d}")

    @dbus.service.method(AGENT, in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        self.ask(device, "允许连接这个蓝牙设备？")

    @dbus.service.method(AGENT, in_signature="os", out_signature="")
    def AuthorizeService(self, device, _uuid):
        self.ask(device, "允许这台蓝牙设备使用请求的服务？")

    @dbus.service.method(AGENT, in_signature="", out_signature="")
    def Cancel(self):
        if self.panel.dialog:
            self.panel.dialog.response(Gtk.ResponseType.CANCEL)
        self.panel.info("蓝牙设备取消了配对。")

    @dbus.service.method(AGENT, in_signature="", out_signature="")
    def Release(self):
        self.Cancel()


def escaped_fields(line):
    fields = [""]
    escaped = False
    for char in line:
        if escaped:
            fields[-1] += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("")
        else:
            fields[-1] += char
    return fields


class PeripheralsPanel:
    pairing = False

    def input_dialog(self, title, pattern=None, secret=False):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION, text=title)
        d.add_button("取消", Gtk.ResponseType.CANCEL)
        d.add_button("确认", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        entry = None
        if pattern:
            entry = Gtk.Entry()
            entry.set_visibility(not secret)
            entry.set_activates_default(True)
            d.get_message_area().pack_start(entry, False, False, 8)
            d.connect("show", lambda *_: entry.grab_focus())
        self.dialog = d
        try:
            d.show_all()
            if d.run() != Gtk.ResponseType.OK:
                raise Rejected("已取消")
            result = entry.get_text() if entry else ""
            if pattern and not re.fullmatch(pattern, result):
                raise Rejected("输入格式不正确")
            return result
        finally:
            self.dialog = None
            d.destroy()

    def bt_pair(self, address):
        if self.pairing:
            return
        try:
            self.pairing = True
            DBusGMainLoop(set_as_default=True)
            bus = dbus.SystemBus(private=True)
            objects = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
            path = next(p for p, attrs in objects.items() if attrs.get(DEVICE, {}).get("Address") == address)
            agent = PairingAgent(bus, self, path)
            manager = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), MANAGER)
            manager.RegisterAgent(agent.path, "KeyboardDisplay")
            device = dbus.Interface(bus.get_object("org.bluez", path), DEVICE)
            self.info("正在配对。若有配对码，会显示在这里。")
        except (dbus.DBusException, StopIteration, OSError) as error:
            self.pairing = False
            if "bus" in locals():
                bus.close()
            self.info(f"无法开始配对：{error}")
            return

        def finish(error=None):
            self.pairing = False
            try:
                manager.UnregisterAgent(agent.path)
            except dbus.DBusException:
                pass
            agent.remove_from_connection()
            bus.close()
            if self.current == "bluetooth":
                if error:
                    self.info(f"蓝牙连接未完成：{error}")
                else:
                    self.refresh_devices(False)

        def paired():
            try:
                attrs = dbus.Interface(bus.get_object("org.bluez", path), "org.freedesktop.DBus.Properties")
                if attrs.Get(DEVICE, "Connected"):
                    finish()
                else:
                    device.Connect(reply_handler=finish, error_handler=finish, timeout=20)
            except dbus.DBusException as error:
                finish(error)
        try:
            device.Pair(reply_handler=paired, error_handler=finish, timeout=90)
        except dbus.DBusException as error:
            finish(error)

    def wifi(self):
        self.current = "wifi"
        self.page("Wi-Fi")
        self.button("开启 Wi-Fi 并搜索", lambda: self.wifi_scan(True))
        self.button("返回", self.home)
        self.wifi_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.wifi_list)
        self.root.pack_start(scroll, True, True, 0)
        self.ready()
        self.wifi_scan()

    def wifi_scan(self, enable=False):
        if getattr(self, "wifi_scanning", False):
            return
        self.wifi_scanning = True
        self.info("正在扫描附近的 Wi-Fi…")
        def scan():
            try:
                if enable:
                    radio = subprocess.run(["nmcli","radio","wifi","on"], capture_output=True, text=True, timeout=5)
                    if radio.returncode:
                        return radio.returncode, "", radio.stderr
                found = subprocess.run(["nmcli","-w","12","-t","-f","IN-USE,SSID,SIGNAL,SECURITY",
                                        "device","wifi","list","--rescan","yes"], capture_output=True, text=True, timeout=14)
                return found.returncode, found.stdout, found.stderr
            except (OSError, subprocess.TimeoutExpired) as error:
                return 1, "", str(error)
        self.background(scan, self.show_wifi)

    def show_wifi(self, result):
        self.wifi_scanning = False
        if self.current != "wifi":
            return False
        status, text, error = result
        if status:
            return self.info("Wi-Fi 搜索失败：" + error.strip())
        self.actions = self.actions[:2]
        for child in self.wifi_list.get_children():
            self.wifi_list.remove(child)
        seen = set()
        for fields in map(escaped_fields, text.splitlines()):
            if len(fields) != 4:
                continue
            active, ssid, strength, security = fields
            if security == "--":
                security = ""
            if not ssid or ssid in seen:
                continue
            seen.add(ssid)
            button = self.button(f"{ssid} · {strength}% · {security or '开放'}" + (" · 已连接" if active == "*" else ""),
                                 lambda s=ssid, auth=security: self.wifi_connect(s, auth), self.wifi_list)
            if active == "*":
                button.set_sensitive(False)
        self.wifi_list.show_all()
        return self.info("选择网络连接。" if seen else "没有搜到附近网络。")

    def wifi_connect(self, ssid, security):
        try:
            if "802.1X" in security or "WEP" in security:
                return self.info("该网络需要企业认证或旧式 WEP 配置，请在桌面网络设置中连接。")
            password = self.input_dialog(f"连接到 {ssid}，请输入 Wi-Fi 密码", r".{8,63}|[0-9A-Fa-f]{64}", True) if security else ""
        except Rejected:
            return
        self.info(f"正在连接 {ssid}…")
        def connect():
            try:
                bus = dbus.SystemBus()
                manager = dbus.Interface(bus.get_object(NM, "/org/freedesktop/NetworkManager"), NM)
                for path in manager.GetDevices():
                    props = dbus.Interface(bus.get_object(NM, path), "org.freedesktop.DBus.Properties")
                    if props.Get(NM+".Device", "DeviceType") != 2:
                        continue
                    wireless = dbus.Interface(bus.get_object(NM, path), NM+".Device.Wireless")
                    for target in wireless.GetAllAccessPoints():
                        ap = dbus.Interface(bus.get_object(NM, target), "org.freedesktop.DBus.Properties")
                        if bytes(ap.Get(NM+".AccessPoint", "Ssid")).decode("utf-8", errors="replace") != ssid:
                            continue
                        settings = {
                            "connection": {"id": ssid, "type": "802-11-wireless", "autoconnect": True},
                            "802-11-wireless": {"ssid": dbus.ByteArray(ssid.encode()), "mode": "infrastructure"},
                        }
                        if password:
                            mode = "sae" if "WPA3" in security and "WPA2" not in security else "wpa-psk"
                            settings["802-11-wireless-security"] = {"key-mgmt": mode, "psk": password}
                        _, active = manager.AddAndActivateConnection(settings, path, target, timeout=20)
                        state = dbus.Interface(bus.get_object(NM, active), "org.freedesktop.DBus.Properties")
                        for _ in range(40):
                            state_id = int(state.Get(NM+".Connection.Active", "State"))
                            if state_id == 2:
                                return f"已连接 {ssid}"
                            if state_id >= 3:
                                break
                            time.sleep(0.5)
                        return "连接未完成，请检查密码或信号后重试。"
                return "没找到选中的热点，请重新搜索。"
            except dbus.DBusException as error:
                return "连接失败：" + error.get_dbus_name()
        self.background(connect, self.info)

    def mic_test(self):
        self.info("正在录制 3 秒，请对平板说话…")
        self.background(self.record_level, self.show_mic_level)

    @staticmethod
    def record_level():
        with tempfile.TemporaryDirectory(prefix="sheng-mic-") as temp:
            path = str(Path(temp) / "mic.wav")
            subprocess.run(["pactl","set-source-mute","@DEFAULT_SOURCE@","0"], check=False, timeout=3)
            child = subprocess.Popen(["pw-record","--rate","48000","--channels","1","--format","s16",path],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                child.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.communicate(timeout=3)
            try:
                with wave.open(path, "rb") as data:
                    samples = array("h")
                    samples.frombytes(data.readframes(data.getnframes()))
                    return max((abs(x) for x in samples), default=0)
            except (wave.Error, OSError, EOFError, subprocess.TimeoutExpired) as error:
                raise RuntimeError("无法从默认麦克风录音。") from error

    def show_mic_level(self, peak):
        return self.info(f"录音峰值 {peak/32767:.1%}。" + (" 已检测到声音。" if peak > 120 else " 声音很小或没有信号。"))
