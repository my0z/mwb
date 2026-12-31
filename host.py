"""호스트 화면 캡처. 다른 기기로 넘어가면 투명한 전체 화면 창이 입력을 가로채 전달한다."""
import asyncio, queue, secrets, sys, threading, time
import tkinter as tk
import pyperclip
import media
from pynput import keyboard
import client, clipimg, folder
from inputlib import Injector, blocked, edge_side, enter_xy, fine_timer, held, leaving, long_mm, screen, trapped, unclip


MODS = {"ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "alt_gr"}
# 태블릿과 안드로이드는 예전 이름으로 받는다
TK = {"enter": "Return", "backspace": "BackSpace", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
      "esc": "Escape", "tab": "Tab", "delete": "Delete", "home": "Home", "end": "End", "page_up": "Prior", "page_down": "Next"}


class Host:
    def __init__(self, hub, loop, root):
        self.hub, self.loop, self.q = hub, loop, queue.Queue()
        hub.host_cb = self.q.put
        self.inj = Injector()
        self.root = root
        self.ov = r = tk.Toplevel(root)
        self.W, self.H = r.winfo_screenwidth(), r.winfo_screenheight()
        self.c = (self.W // 2, self.H // 2)
        self.cw, self.last_clip, self.img, self.delay, self.mine = clipimg.Watch(), 0.0, None, 10, []
        self.told = None  # 배치에 알려 준 화면 크기
        self.side, self.was = None, (0, 0)  # 들어온 가장자리와 지난번 포인터 자리
        self.local, self.cool, self.clip = True, 0.0, client.paste()
        self.down, self.sure = set(), False  # 다른 기기에 누른 채로 있는 단추와 윈도도 눌렸다고 답한 적이 있는지
        self.odd = 0.0  # 가로채는 상태가 실제와 어긋나기 시작한 시각
        r.overrideredirect(True)  # 작업 표시줄에 두 번째 창으로 뜨지 않게 한다
        r.geometry(f"{self.W}x{self.H}+0+0")
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.01)
        r.configure(bg="black", cursor="none")
        r.withdraw()
        r.bind("<Motion>", self.motion)
        r.bind("<ButtonPress>", lambda e: self.btn(e, True))
        r.bind("<ButtonRelease>", lambda e: self.btn(e, False))
        r.bind("<MouseWheel>", self.wheel)
        self.kl, self.mods = None, set()
        self.acc, self.flushing, self.sent = [0, 0], False, 0.0
        self.last, self.warp, self.warp_at = self.c, False, 0.0
        keyboard.GlobalHotKeys({f"<ctrl>+<alt>+{i}": (lambda i=i: self.go(self.hub.switch_index(i))) for i in range(1, 10)}).start()

    def go(self, coro):
        asyncio.run_coroutine_threadsafe(coro, self.loop)

    def fwd(self, m):
        self.go(self.hub.forward(m))

    def center(self):
        self.inj.apply({"t": "abs", "x": self.c[0], "y": self.c[1]})
        self.warp, self.warp_at = True, time.perf_counter()

    def motion(self, e):
        if self.local:  # 돌아온 뒤에 늦게 온 이벤트로 포인터를 가운데로 끌어오지 않는다
            return
        x, y = e.x_root, e.y_root
        if self.warp:  # 포인터를 가운데로 옮긴 직후에는 그 전에 쌓인 옛 이동 이벤트가 섞여 들어오므로 버린다
            if abs(x - self.c[0]) <= 100 and abs(y - self.c[1]) <= 100:  # 손이 계속 움직이면 정확히 가운데로는 오지 않는다 그사이 움직인 만큼도 보낸다
                self.warp, self.last = False, self.c
            else:
                px, py = self.root.winfo_pointerxy()
                if time.perf_counter() - self.warp_at > 0.05 and max(abs(px - self.c[0]), abs(py - self.c[1])) > 100:  # 가운데로 가지 못했다 포인터가 이미 가운데면 늦게 온 옛 이벤트다
                    self.warp, self.last = False, (x, y)
                return
        dx, dy = x - self.last[0], y - self.last[1]  # 가운데가 아니라 직전 위치 기준이라 한 번 센 이동을 다시 세지 않는다
        self.last = (x, y)
        if dx or dy:
            self.acc[0] += dx
            self.acc[1] += dy
            if abs(x - self.c[0]) > 200 or abs(y - self.c[1]) > 200:  # 멀어졌을 때만 가운데로 되돌린다 옛 이벤트와 헷갈리지 않게 위의 100 보다 넉넉히 크다
                self.center()
            if time.perf_counter() - self.sent >= 0.004:  # 첫 이동은 기다리지 않고 바로 보낸다
                self.flush()
            elif not self.flushing:  # 이어지는 이동은 4밀리초마다 한 번으로 합친다
                self.flushing = True
                self.root.after(2, self.flush)

    def flush(self):
        self.flushing = False
        dx, dy = self.acc
        self.acc = [0, 0]
        if dx or dy:
            self.sent = time.perf_counter()
            self.fwd({"t": "move", "dx": dx, "dy": dy})

    def btn(self, e, down):
        self.flush()
        if e.num in (4, 5):
            if down:
                self.fwd({"t": "scroll", "dy": 1 if e.num == 4 else -1})
        elif down or e.num in self.down:
            (self.down.add if down else self.down.discard)(e.num)
            self.fwd({"t": "btn", "b": e.num, "down": down})

    def wheel(self, e):
        self.flush()
        self.fwd({"t": "scroll", "dy": e.delta / 120})

    def key(self, k, down):
        name = k.name if isinstance(k, keyboard.Key) else None
        c = getattr(k, "char", None) or ""
        if c and ord(c) < 32:
            c = chr(ord(c) + 96) if 1 <= ord(c) <= 26 else ""  # Ctrl+C 같은 조합은 글자로 되돌린다
        if name in MODS:
            (self.mods.add if down else self.mods.discard)(name.split("_")[0])
        vk = getattr(k, "vk", None)
        digit = c if c.isdigit() else chr(vk) if vk and 0x31 <= vk <= 0x39 else ""
        if down and digit and {"ctrl", "alt"} <= self.mods:
            self.go(self.hub.switch_index(int(digit)))  # 전환 단축키는 전달하지 않는다
            return
        if down and {"ctrl", "alt"} <= self.mods and (vk in (0xBB, 0x6B) or name == "page_up" or c in "=+" and c):
            self.loop.call_soon_threadsafe(self.hub.speed, True)  # 단축키 Ctrl+Alt+더하기 빠르게
            return
        if down and {"ctrl", "alt"} <= self.mods and (vk in (0xBD, 0x6D) or name == "page_down" or c in "-_" and c):
            self.loop.call_soon_threadsafe(self.hub.speed, False)  # Ctrl+Alt+빼기 느리게
            return
        self.fwd({"t": "key", "name": name, "c": c, "vk": vk, "k": TK.get(name, name) if name else c, "down": down})

    def capture(self, on):
        if self.local != on:  # 이미 그 상태다 두 번 켜면 키보드 감시가 하나 남아 글쇠가 먹지 않는다
            return
        self.local = not on
        fine_timer(on)
        if on:
            self.ov.deiconify()
            self.ov.focus_force()
            self.center()
            self.last = self.c  # 넘어오기 전 자리의 이벤트를 이동으로 세면 화면 절반을 튄다
            self.mods.clear()
            self.down.clear()
            self.kl = keyboard.Listener(on_press=lambda k: self.key(k, True), on_release=lambda k: self.key(k, False), suppress=True)
            self.kl.start()
        else:
            self.ov.withdraw()
            if self.kl:
                self.kl.stop()
                self.kl = None

    def toast(self, text, ms):
        w = tk.Toplevel(self.ov)  # 덮개 창에 딸린 창이라 런처가 최소화돼도 보인다
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=text, font=("Malgun Gothic", 16), bg="#222", fg="#fff", padx=16, pady=8).pack()
        w.geometry(f"+{self.W // 2 - 140}+40")
        w.after(ms, w.destroy)

    def handle(self, m):
        t = m["t"]
        if t == "leave":
            self.capture(True)
            self.toast(f"{self.hub.active} 조작 중", 1000)  # 포인터가 어느 기기로 갔는지 알린다
        elif t == "enter":
            self.capture(False)
            self.inj.m.position = tuple(int(v) for v in enter_xy(m["side"], m["p"], self.W, self.H))
            self.side, self.cool = m["side"], time.time() + 0.05
        elif t == "presence":
            threading.Thread(target=(media.resume if m["home"] else media.pause), daemon=True).start()
        elif t == "file":
            self.toast(f"받은 파일 {m['name']}", 3000)
        elif t == "note":
            self.toast(m["text"], 3000)
        elif t == "clipfiles":
            if self.hub.cf and self.hub.cf["id"] == m["id"]:  # 받는 사이 다른 것을 복사했으면 덮어쓰지 않는다
                try:
                    clipimg.put_files(m["paths"])
                    self.cw.mark()
                    self.toast("복사한 파일을 붙여넣을 수 있습니다", 2000)
                except Exception:
                    self.toast("클립보드에 파일을 넣지 못했습니다", 3000)
        elif t == "speed":
            self.toast(f"{m['n']} 포인터 속도 {m['v']}배", 1200)
        elif t == "low":
            self.toast(f"{m['n']} 배터리가 {m['v']}% 남았습니다 충전하세요", 5000)
        elif t == "upgraded":
            self.toast(f"{m['n']} 업그레이드 완료 (버전 {m['v']})", 3500)
        elif t == "clip":
            self.clip, self.img = m["text"], None
            pyperclip.copy(m["text"])
            self.cw.mark()
        elif t == "clipimg":
            try:
                png = clipimg.dec(m["png"])
                self.img, self.clip = hash(png), None
                clipimg.put(png)
                self.cw.mark()
            except Exception:
                pass  # 이미지를 못 쓴다고 호스트를 멈추지 않는다

    def copied(self, paths):
        """복사한 파일이 있다고만 알린다. 실제로 보내는 것은 마우스가 다른 PC 로 넘어갈 때다"""
        try:
            if folder.size(folder.many(paths, "clip"), client.LIMIT) > client.LIMIT:
                self.q.put({"t": "note", "text": "복사한 파일이 1GB 를 넘습니다\n창에 끌어다 놓아 보내세요"})
            elif self.mine is paths:
                self.go(self.hub.copied(self.hub.host, secrets.token_hex(8), paths))
        except OSError as e:
            self.q.put({"t": "note", "text": f"복사한 파일을 읽지 못했습니다\n{e.filename or ''}"})

    def tick(self):
        try:
            self.look()
        finally:  # 한 번의 오류로 감시가 멈추지 않게 한다
            self.root.after(self.delay, self.tick)

    def sized(self):
        """화면을 돌리거나 해상도를 바꾸면 따라간다"""
        w, h = screen() if sys.platform == "win32" else (self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        if (w, h) == self.told:
            return
        self.told = self.W, self.H = w, h
        self.c = self.last = (w // 2, h // 2)
        self.ov.geometry(f"{w}x{h}+0+0")
        self.go(self.hub.resized(self.hub.host, w, h, long_mm()))
        if not self.local:
            self.center()

    def look(self):
        self.sized()
        while not self.q.empty():
            self.handle(self.q.get())
        if self.local == (self.hub.active == self.hub.host):
            self.odd = 0.0
        elif not self.odd:
            self.odd = time.time()
        elif time.time() - self.odd > 0.5:  # 넘어가는 순간 기기가 끊기면 알림 순서가 바뀌어 포인터가 갇힌 채 남을 수 있다 실제 상태로 맞춘다
            self.odd = 0.0
            self.handle({"t": "enter", "side": "center", "p": 0.5} if self.hub.active == self.hub.host else {"t": "leave"})
        if self.local:
            if who := trapped():
                self.toast(f"포인터가 작은 네모에 갇혀서 풀었습니다\n그때 맨 앞에 있던 창: {who}", 6000)
            if who := blocked():
                self.toast(f"관리자 권한 창에서는 마우스와 키보드가 제대로 듣지 않습니다\n{who}\n설정에서 관리자 권한으로 켜기를 누르세요", 6000)
            x, y = self.root.winfo_pointerxy()
            side = edge_side(x, y, self.W, self.H)
            moved, self.was = (x, y) != self.was, (x, y)
            close = min(x, y, self.W - x, self.H - y) < 300
            if moved and close and time.time() - self.hub.nigh > 1:
                self.loop.call_soon_threadsafe(self.hub.near)
            # 가장자리에서 멀고 멈춰 있으면 천천히 살펴 자원을 아끼고 가까우면 촘촘히 살핀다
            self.delay = 8 if close or moved else 40
            if side and leaving(side, self.side, self.cool):
                self.cool = time.time() + 0.1
                self.go(self.hub.edge(self.hub.host, side, y / self.H if side in ("left", "right") else x / self.W))
                try:  # 넘어가는 답은 바로 온다 다음 차례까지 미루지 않는다
                    self.handle(self.q.get(timeout=0.02))
                except queue.Empty:
                    pass
        now = time.time()
        if now - self.last_clip > 0.25 and self.cw.changed():
            self.last_clip = now
            paths = clipimg.files()
            if self.mine and not paths:
                self.go(self.hub.uncopied(self.hub.host))
            self.mine = paths
            if paths:
                threading.Thread(target=self.copied, args=(paths,), daemon=True).start()
            c = "" if paths else client.paste()
            if not c:
                self.clip = None  # 사이에 다른 것을 복사했으면 같은 글도 다시 보낸다
            if c and c != self.clip:
                self.clip, self.img = c, None
                self.go(self.hub.clip(self.hub.host, c))
            elif not c and not paths and (png := clipimg.get()) and hash(png) != self.img:
                self.img = hash(png)
                self.go(self.hub.clip_image(self.hub.host, clipimg.enc(png)))
        if not self.local:
            self.delay = 10
            unclip()  # 조종하는 동안 다른 프로그램이 이 컴퓨터의 숨은 포인터를 다시 가두면 저쪽 포인터가 그만큼의 네모 안에 갇힌다
            if not self.down:
                self.sure = False
            elif held():
                self.sure = True
            elif self.sure:  # 관리자 권한 창이 맨 앞이면 윈도가 늘 안 눌렸다고 답할 수 있어 눌린 것을 본 뒤에만 믿는다 떼는 신호를 다른 창이 가져갔다 누른 채로 두면 저쪽에 선택 네모가 계속 그려진다
                for b in list(self.down):
                    self.fwd({"t": "btn", "b": b, "down": False})
                self.down.clear()

    def start(self):
        self.tick()
