import ctypes, sys, threading, time

from pynput.keyboard import Controller as KC, Key, KeyCode
from pynput.mouse import Button, Controller as MC

_fine, _wlan, _near, _drag, _wlock = [False], [None], [None], [False], threading.Lock()
_up = [None, False]  # 마지막으로 본 맨 앞 창과 관리자 권한 창을 알렸는지
_trap = [None, 0.0, 0.0]  # 포인터를 가둔 네모와 처음 본 시각과 마지막으로 알린 시각


def fine_timer(on):
    """윈도우 기본 타이머는 15밀리초 단위라 이동 전송이 끊겨 보인다. 전기를 더 쓰므로 공유 중에만 1밀리초로 올린다"""
    if sys.platform == "win32" and on != _fine[0]:
        _fine[0] = on
        (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
        k, me = ctypes.windll.kernel32, ctypes.c_void_p(-1)
        k.SetPriorityClass(me, 0x8000 if on else 0x20)
        for bit in 1, 4:  # 창이 가려진 프로그램을 느리게 돌리는 절전과 1밀리초 타이머를 무시하는 절전을 끈다 (4는 윈도 11만 안다)
            k.SetProcessInformation(me, 4, (ctypes.c_ulong * 3)(1, bit if on else 0, 0), 12)
        t = threading.Timer(0 if on else 60, lambda: _fine[0] == on and wifi_fast(on))  # 잠깐 나갔다 오는 동안에는 와이파이 설정을 그대로 둔다
        t.daemon = True
        t.start()


def near():
    """곧 넘어올 수 있어 와이파이를 미리 깨워 둔다. 1분 동안 소식이 없으면 되돌린다"""
    if sys.platform != "win32" or _fine[0]:
        return
    if _near[0]:
        _near[0].cancel()
    else:
        threading.Thread(target=wifi_fast, args=(True,), daemon=True).start()

    def calm():
        _near[0] = None
        if not _fine[0]:
            wifi_fast(False)

    _near[0] = threading.Timer(60, calm)
    _near[0].daemon = True
    _near[0].start()


def wifi_fast(on):
    """조종하는 동안 와이파이의 절전과 주변 검색을 막는다. 이 둘 때문에 노트북에서 포인터가 주기적으로 멈칫한다. 손잡이를 닫으면 윈도가 원래대로 되돌린다"""
    with _wlock:
        try:
            w = ctypes.windll.wlanapi
            if not on:
                if _wlan[0]:
                    w.WlanCloseHandle(_wlan[0], None)
                    _wlan[0] = None
                return
            if _wlan[0]:
                return
            h, ver, lst = ctypes.c_void_p(), ctypes.c_ulong(), ctypes.c_void_p()
            if w.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(h)):
                return
            _wlan[0] = h
            if w.WlanEnumInterfaces(h, None, ctypes.byref(lst)):
                return
            for i in range(ctypes.c_ulong.from_address(lst.value).value):
                guid = ctypes.c_void_p(lst.value + 8 + i * 532)  # 목록 머리 8바이트 뒤에 532바이트짜리 어댑터 정보가 이어진다
                for op, v in (2, 0), (3, 1):  # 주변 검색 끄기 와 스트리밍 모드 켜기
                    w.WlanSetInterface(h, guid, op, 4, ctypes.byref(ctypes.c_int(v)), None)
            w.WlanFreeMemory(lst)
        except (OSError, AttributeError):  # 와이파이가 없는 컴퓨터
            pass


BTN = {1: Button.left, 2: Button.middle, 3: Button.right}

def unclip():
    """게임이나 원격 화면이 포인터를 자기 창 안에 가둬 두었으면 푼다"""
    if sys.platform == "win32":
        ctypes.windll.user32.ClipCursor(None)


def screen():
    """윈도 주 화면의 지금 (가로 세로). 화면을 돌리거나 해상도를 바꾸면 바로 달라진다"""
    u = ctypes.windll.user32
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def long_mm():
    """주 화면 긴 쪽의 길이 (밀리미터). 모르면 0 이다"""
    if sys.platform != "win32":
        return 0
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    u.GetDC.restype = ctypes.c_void_p
    dc = ctypes.c_void_p(u.GetDC(None))
    mm = max(g.GetDeviceCaps(dc, 4), g.GetDeviceCaps(dc, 6))  # HORZSIZE 와 VERTSIZE
    u.ReleaseDC(None, dc)
    return mm


def admin():
    return sys.platform == "win32" and bool(ctypes.windll.shell32.IsUserAnAdmin())


def blocked():
    """관리자 권한 창이 처음 맨 앞에 왔을 때 그 이름을 한 번 준다. 윈도는 일반 권한 프로그램이 그런 창에 글쇠와 단추를 넣거나 엿듣는 것을 막는다"""
    if sys.platform != "win32" or _up[1] or (h := ctypes.windll.user32.GetForegroundWindow()) == _up[0]:
        return None
    _up[0] = h
    u, k, a, P = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.advapi32, ctypes.c_void_p
    name, pid, tok, up, n = ctypes.create_unicode_buffer(60), ctypes.c_ulong(), P(), ctypes.c_ulong(), ctypes.c_ulong()
    u.GetWindowTextW(P(h), name, 60)
    u.GetWindowThreadProcessId(P(h), ctypes.byref(pid))
    if not name.value or admin() or not (p := k.OpenProcess(0x1000, False, pid.value)):
        return None
    if a.OpenProcessToken(P(p), 8, ctypes.byref(tok)):
        a.GetTokenInformation(tok, 20, ctypes.byref(up), 4, ctypes.byref(n))  # 20 은 관리자 권한인지
        k.CloseHandle(tok)
    else:
        up.value = 1  # 권한이 더 높은 프로그램은 들여다볼 수도 없다
    k.CloseHandle(P(p))
    _up[1] = bool(up.value)
    return name.value if up.value else None


def trapped():
    """다른 프로그램이 포인터를 화면의 작은 네모 안에 1초 넘게 가둬 두면 풀고 그때 맨 앞에 있던 창 이름을 준다. 같은 말을 되풀이하지 않게 이름은 30초에 한 번만 준다"""
    if sys.platform != "win32":
        return None
    u, r, now = ctypes.windll.user32, (ctypes.c_long * 4)(), time.time()
    u.GetClipCursor(r)
    w, h = r[2] - r[0], r[3] - r[1]
    # 게임처럼 창 전체에 가두거나 한 점에 묶는 것과 창을 끄는 동안 윈도가 가두는 것은 일부러 하는 것이라 둔다
    if held() or max(w, h) <= 8 or w > u.GetSystemMetrics(0) * 0.6 or h > u.GetSystemMetrics(1) * 0.6:
        _trap[0] = None
    elif _trap[0] != tuple(r):
        _trap[:2] = tuple(r), now
    elif now - _trap[1] > 1:
        _trap[0] = None
        unclip()
        if now - _trap[2] > 30:
            _trap[2] = now
            name = ctypes.create_unicode_buffer(60)
            u.GetWindowTextW(ctypes.c_void_p(u.GetForegroundWindow()), name, 60)
            return name.value or "이름 없는 창"
    return None


class Injector:
    def __init__(self):
        self.m, self.k = MC(), KC()
        self.held, self.btns = set(), set()
        self.at = self.seen = None  # 옮기려던 자리와 옮긴 뒤 실제로 읽힌 자리

    def _move(self, dx, dy):
        now = self.m.position
        x, y = self.at if now == self.seen else now  # 화면 배율 때문에 읽은 자리가 조금 달라도 1픽셀씩 움직인 것이 사라지지 않는다
        x, y = x + dx, y + dy
        if sys.platform == "win32":
            l, t, w, h = map(ctypes.windll.user32.GetSystemMetrics, (76, 77, 78, 79))  # 모든 모니터를 합친 자리와 크기
            x, y = min(max(x, l), l + w - 1), min(max(y, t), t + h - 1)
        far = lambda: max(abs(self.seen[0] - x), abs(self.seen[1] - y)) > 3
        self.m.position = (x, y)
        self.seen = self.m.position
        if far():  # 다른 프로그램이 포인터를 작은 네모 안에 가뒀다
            unclip()
            self.m.position = (x, y)
            self.seen = self.m.position
        self.at = self.seen if far() else (x, y)

    def apply(self, d):
        t = d["t"]
        if t == "move":
            self._move(d["dx"], d["dy"])
        elif t == "abs":
            unclip()
            self.m.position = (d["x"], d["y"])
        elif t == "btn":
            b = BTN.get(d["b"], Button.left)
            (self.m.press if d["down"] else self.m.release)(b)
            (self.btns.add if d["down"] else self.btns.discard)(b)
        elif t == "scroll":
            self.m.scroll(0, d["dy"])
        elif t == "key":
            c = d.get("c", "")
            k = getattr(Key, d["name"], None) if d.get("name") else None
            if k is None and d.get("vk") and sys.platform == "win32":
                k = KeyCode.from_vk(d["vk"])  # 글자로 넣으면 쉬프트를 누른 글자가 한글 입력기를 거치지 않아 ㄲ 이 R 로 찍힌다
            if k is None:
                k = c if len(c) == 1 and ord(c) >= 32 else KeyCode.from_vk(d["vk"]) if d.get("vk") else None
            if k is None:
                return
            if d["down"]:
                self.k.press(k)
                self.held.add(k)
            else:
                self.k.release(k)
                self.held.discard(k)

    def release_all(self):
        """눌린 채 남은 키와 버튼을 모두 뗀다 (호스트가 다른 기기로 넘어갈 때)"""
        for k in list(self.held):
            self.k.release(k)
        self.held.clear()
        for b in list(self.btns):
            self.m.release(b)
        self.btns.clear()


def held():
    """마우스 단추를 누르고 있는지"""
    return sys.platform == "win32" and any(ctypes.windll.user32.GetAsyncKeyState(b) & 0x8000 for b in (1, 2, 4))


def edge_side(x, y, w, h):
    """커서가 닿은 화면 가장자리 (없으면 None). 단추를 누른 채 끌고 온 것이면 한 번 떨어졌다 다시 닿을 때까지 없는 것으로 친다"""
    side = "right" if x >= w - 1 else "left" if x <= 0 else "down" if y >= h - 1 else "up" if y <= 0 else None
    if not side:
        _drag[0] = False
    elif held():  # 끄는 중에 넘어가면 창 옮기기나 영역 고르기가 끝나지 않은 채 포인터가 붙잡힌다
        _drag[0] = True
    return None if _drag[0] else side


def leaving(side, came, cool):
    """이 가장자리로 나가도 되는지. 방금 들어온 쪽으로만 잠깐 더 막아 튕겨 돌아가지 않게 하고 다른 쪽으로는 바로 지나간다"""
    return time.time() > cool + (0.15 if side == came else 0)


def enter_xy(side, p, w, h):
    """들어온 가장자리에서 2픽셀 안쪽 위치. p 는 그 가장자리를 따라간 비율이고 모서리에서도 옆 가장자리에 닿지 않게 한다"""
    px, py = min(max(p * w, 2), w - 3), min(max(p * h, 2), h - 3)
    return {"left": (2, py), "right": (w - 3, py), "up": (px, 2), "down": (px, h - 3)}.get(side, (w // 2, h // 2))
