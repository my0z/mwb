"""완성된 exe 두 개를 진짜 윈도에서 띄워 연결과 클립보드와 트레이와 끌어다 놓기가 되는지 본다 (빌드할 때 돈다)"""
import argparse, asyncio, ctypes, hashlib, io, json, os, pathlib, re, subprocess, sys, tempfile, threading, time, urllib.request

import psutil, win32gui, win32process
from PIL import Image

import client, clipimg, server, update

sys.stdout.reconfigure(encoding="utf-8")
KEY = "K" * 16
getprop = ctypes.windll.user32.GetPropW
getprop.argtypes, getprop.restype = [ctypes.c_void_p, ctypes.c_wchar_p], ctypes.c_void_p
DIST = pathlib.Path("dist")
got_exe = "MouseWithoutBorders (1).exe"


def folder():
    """tempfile.mkdtemp 의 폴더는 일반 권한으로 켠 exe 가 열지 못할 수 있어 보통 폴더를 만든다"""
    p = pathlib.Path(tempfile.gettempdir(), "mwb-" + os.urandom(8).hex())
    p.mkdir()
    return p


def start(path, home):
    """빌드 기계는 모든 것을 관리자 권한으로 돌리므로 쓰는 사람처럼 일반 권한으로 켠다"""
    a, level, tok = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.c_void_p(), ctypes.c_void_p()
    if not a.SaferCreateLevel(2, 0x20000, 1, ctypes.byref(level), None) or not a.SaferComputeTokenFromLevel(level, None, ctypes.byref(tok), 0, None):
        raise ctypes.WinError(ctypes.get_last_error())
    _, thread, pid, _ = win32process.CreateProcessAsUser(tok.value, str(path), None, None, None, False, 0x400, {**os.environ, "USERPROFILE": str(home)}, None, win32process.STARTUPINFO())
    a.SaferCloseLevel(level)
    ctypes.windll.kernel32.CloseHandle(tok)
    return psutil.Process(pid)


def until(f, what, t=40):
    end = time.time() + t
    while not (r := f()):
        assert time.time() < end, what
        time.sleep(0.1)
    return r


def windows(name):
    """그 exe 가 띄운 창 전부와 그 안의 창"""
    pids = {int(l.split(",")[1].strip('"')) for l in subprocess.run(["tasklist", "/fo", "csv", "/nh", "/fi", f"imagename eq {name}"], capture_output=True, text=True).stdout.splitlines() if l.startswith('"')}
    out = []
    win32gui.EnumWindows(lambda h, _: out.append(h), None)  # 거짓을 돌려주면 거기서 멈추므로 다 모은 뒤 거른다
    out = [h for h in out if win32process.GetWindowThreadProcessId(h)[1] in pids]
    for h in list(out):
        try:
            win32gui.EnumChildWindows(h, lambda c, _: out.append(c), None)
        except win32gui.error:
            pass  # 안에 창이 없다
    return out


def look(home):
    """실패했을 때 켜져 있는 프로그램과 창의 글과 프로그램이 남긴 까닭을 보여 준다"""
    for p in psutil.process_iter(["pid", "exe", "username"]):
        if p.info["exe"] and re.search("mwb|mouse", p.info["exe"].lower()):
            print(p.info, flush=True)
    for name in {got_exe, "mwb.exe", "MouseWithoutBordersClient.exe"}:
        for h in windows(name):
            n = win32gui.SendMessage(h, 0x0E, 0, 0)
            b = ctypes.create_unicode_buffer(n + 1)
            win32gui.SendMessage(h, 0x0D, n + 1, ctypes.addressof(b))
            if b.value:
                print(name, win32gui.GetClassName(h), b.value, flush=True)
    f = pathlib.Path(home, ".mwb-error.txt")
    print(f.read_text(encoding="utf-8") if f.exists() else "남긴 까닭 없음", flush=True)


def launch(name, launcher, host=None, now=None):
    home = folder()
    pathlib.Path(home, ".mwb-launcher.json").write_text(json.dumps(launcher))
    if host:
        pathlib.Path(home, ".mwb.json").write_text(json.dumps(host))
    t = time.time()
    start(DIST / name, home)
    name = now or name
    try:
        until(lambda: any("SystemTrayIcon" in win32gui.GetClassName(h) for h in windows(name)), f"{name} 트레이", 30)
    except AssertionError:
        look(home)
        raise
    print(name, f"{(DIST / name).stat().st_size / 1e6:.1f}MB", f"켜지는 데 {time.time() - t:.1f}초")
    until(lambda: any(getprop(h, "OleDropTargetInterface") for h in windows(name)), f"{name} 끌어다 놓기", 10)
    return home


def stop(name):
    subprocess.run(["taskkill", "/f", "/im", name], capture_output=True)
    until(lambda: not windows(name), "종료", 10)


def peer(name, **kw):
    a = argparse.Namespace(host="127.0.0.1", key=KEY, port=24800, name=name, tls=True, state={}, status=print, **kw)
    threading.Thread(target=lambda: asyncio.run(client.run(a)), daemon=True).start()
    return a


text, img, got = [], [], []
client.pyperclip.paste()  # pyperclip 은 처음 쓸 때 copy 와 paste 를 스스로 바꾸므로 먼저 한 번 쓴다
real_put, real_copy = clipimg.put, client.pyperclip.copy
client.pyperclip.copy, clipimg.put, client.paste, clipimg.get = text.append, img.append, lambda: "", lambda: None

# 자동 업데이트가 진짜 주소에서 새 버전을 받아 서명까지 확인한다
data, ver = update.latest(mine=0, name="client")
assert data, f"업데이트 받기 {ver}"

# 호스트 exe 에 소스 그대로의 클라이언트가 붙는다
built, DIST = DIST, folder()  # 배포할 파일은 건드리지 않는다
exe = "mwb.exe"  # 어떤 이름으로 받아 켜도 mwb.exe 로 바뀐다
data_exe = (built / "MouseWithoutBorders.exe").read_bytes()
(DIST / got_exe).write_bytes(data_exe)
(DIST / exe).write_bytes(b"old")
home = launch(got_exe, {"mode": "host"}, {"key": KEY}, exe)
assert (DIST / exe).read_bytes() == data_exe and not (DIST / got_exe).exists()
apk = urllib.request.urlopen("http://127.0.0.1:24800/app.apk").read()
assert hashlib.sha256(apk).digest() == hashlib.sha256(pathlib.Path("MouseWithoutBorders.apk").read_bytes()).digest()
a = peer("ci")
until(lambda: a.state.get("names"), "호스트 exe 연결")
assert a.tls and a.fp
main = lambda: [h for h in windows(exe) if win32gui.GetWindowText(h) == "Mouse Without Borders" and win32gui.IsWindowVisible(h)]
for h in until(main, "호스트 창"):
    win32gui.PostMessage(h, 0x10, 0, 0)  # 닫으면 트레이로 숨는다
until(lambda: not main(), "창 숨기기")
p = start(DIST / exe, home)  # 또 켜면 묻지 않고 숨은 창이 나온다
until(main, "켜져 있던 창 보이기")
assert p.wait(20) == 0 and not any(win32gui.GetClassName(h) == "#32770" for h in windows(exe)), "확인 창이 떴다"
real_copy("글 확인")
until(lambda: "글 확인" in text, "호스트 exe 글 복사")
b = io.BytesIO()
Image.new("RGB", (40, 30), "red").save(b, "PNG")
real_put(b.getvalue())
until(lambda: img, "호스트 exe 이미지 복사")
assert Image.open(io.BytesIO(img[0])).size == (40, 30)
stop(exe)

# 옛 버전이 켜져 있을 때 다른 폴더의 새 파일을 켜면 옛것이 있던 자리에서 새것으로 바뀌어 뜬다
home = launch(exe, {"mode": "host"}, {"key": KEY})
cfg = pathlib.Path(home, ".mwb-launcher.json")
until(lambda: server.read_json(cfg).get("exe"), "버전 저장", 10)  # 창이 뜬 뒤에 적으므로 먼저 고치면 덮인다
cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "ver": 1}))
procs = lambda: {p.pid: pathlib.Path(p.info["exe"]) for p in psutil.process_iter(["exe"]) if p.info["exe"] and p.info["exe"].endswith(exe)}
before = procs()
new = folder() / got_exe
new.write_bytes((DIST / exe).read_bytes() + b"new")
start(new, home)
try:
    until(lambda: (now := procs()) and not before.keys() & now.keys() and all(f.samefile(DIST / exe) for f in now.values()), "켜진 채 바꾸기", 40)
except AssertionError:
    print(before, procs(), [(f.name, f.stat().st_size) for d in (DIST, new.parent) for f in d.iterdir()], {k: server.read_json(cfg).get(k) for k in ("ver", "exe")}, flush=True)
    look(home)
    raise
assert (DIST / exe).read_bytes().endswith(b"new"), "새 파일이 아니다"
assert not new.exists(), [f.name for f in DIST.iterdir()]
until(lambda: any("SystemTrayIcon" in win32gui.GetClassName(h) for h in windows(exe)), "바꾼 뒤 트레이", 40)
until(lambda: server.read_json(cfg).get("ver", 0) > 1, "바뀐 버전 저장", 10)
print("켜진 채 바꾸기 됨", flush=True)
stop(exe)
DIST = built



def lag(exe, what):
    """초당 750픽셀로 움직이며 진짜 포인터와 그려 놓은 큰 포인터의 거리를 잰다"""
    n = next(n for n in hub.peers if n != "ci")
    run = lambda c: asyncio.run_coroutine_threadsafe(c, loop).result(5)
    run(hub.switch(n))
    big = until(lambda: [h for h in windows(exe) if win32gui.IsWindowVisible(h) and win32gui.GetWindowLong(h, -20) & 0x80020 == 0x80020], "큰 포인터", 10)[0]
    time.sleep(1)
    gaps, going = [], [True]

    def move():
        i = 0
        while going[0]:
            asyncio.run_coroutine_threadsafe(hub.forward({"t": "move", "dx": 3 if i // 80 % 2 else -3, "dy": 0}), loop)
            i += 1
            time.sleep(0.004)

    ctypes.windll.winmm.timeBeginPeriod(1)
    threading.Thread(target=move).start()
    end, xs = time.time() + 4, set()
    while time.time() < end:
        x = win32gui.GetCursorPos()[0]
        gaps.append(abs(win32gui.GetWindowRect(big)[0] + 15 - x))
        xs.add(x)
        time.sleep(0.001)
    going[0] = False
    run(hub.switch(hub.host))
    gaps.sort()
    print(f"{what} 큰 포인터가 뒤처진 거리 평균 {sum(gaps) / len(gaps):.1f} 나쁜 5퍼센트 {gaps[len(gaps) * 95 // 100]} 픽셀 지나간 자리 {len(xs)}", flush=True)
    return sum(gaps) / len(gaps)


def hop(exe, what):
    """쉬던 기기로 넘어가 큰 포인터가 보일 때까지와 반대쪽 가장자리로 지나갈 때까지의 시간을 잰다"""
    n = next(n for n in hub.peers if n != "ci")
    run = lambda c: asyncio.run_coroutine_threadsafe(c, loop).result(5)
    see, out, real, hit = [], [], hub.edge, threading.Event()

    async def edge(src, side, p):
        if side == "right":
            hit.set()

    hub.edge = edge
    big = lambda: [h for h in windows(exe) if win32gui.IsWindowVisible(h) and win32gui.GetWindowLong(h, -20) & 0x80020 == 0x80020]
    for i in range(12):
        loop.call_soon_threadsafe(hub.near)
        time.sleep(0.4 + i * 0.037)
        hit.clear()
        t = time.perf_counter()
        run(hub.switch(n, "left", 0.5))
        if i % 2:
            while not big():
                assert time.perf_counter() - t < 5, "큰 포인터가 안 보인다"
                time.sleep(0.001)
            see.append(time.perf_counter() - t)
        else:
            while not hit.is_set():
                assert time.perf_counter() - t < 5, "지나가지 못한다"
                run(hub.forward({"t": "move", "dx": 200, "dy": 0}))
                time.sleep(0.004)
            out.append(time.perf_counter() - t)
        run(hub.switch(hub.host))
    hub.edge = real
    a, b = sum(see) / len(see) * 1000, sum(out) / len(out) * 1000
    print(f"{what} 전환 뒤 포인터가 보이기까지 {a:.0f} 지나가기까지 {b:.0f} 밀리초", flush=True)
    return a, b


# 클라이언트 exe 가 소스 그대로의 서버에 붙는다
exe = "MouseWithoutBordersClient.exe"
os.environ["USERPROFILE"] = str(folder())
hub, loop, _ = server.start(24800, "ci-host")
hub.key, hub.host_cb = KEY, got.append
DIST = folder()  # 지금 배포된 것과 비교한다
(DIST / exe).write_bytes(data)
launch(exe, {"mode": "join", "ip": "127.0.0.1", "key": KEY})
until(lambda: any(p.share for n, p in hub.peers.items() if n != "ci"), "배포된 클라이언트 연결")
lag(exe, "배포된 것")
hop(exe, "배포된 것")
stop(exe)
until(lambda: not [n for n in hub.peers if n != "ci"], "배포된 클라이언트 끊김", 20)
DIST = built
launch(exe, {"mode": "join", "ip": "127.0.0.1", "key": KEY})
until(lambda: any(p.share for n, p in hub.peers.items() if n != "ci"), "클라이언트 exe 연결")
time.sleep(1)  # 연결 직후 클립보드를 살피기 시작할 시간을 준다
lag(exe, "새")
assert max(hop(exe, "새")) < 200
real_copy("글 둘")
until(lambda: any(m.get("text") == "글 둘" for m in got), "클라이언트 exe 글 복사")
stop(exe)
print("exe ok")
os._exit(0)
