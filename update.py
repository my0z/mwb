import base64, ctypes, hashlib, json, os, pathlib, re, subprocess, sys, urllib.request
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

BASE = "https://usb.kr/mwb"
ROOT = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent))


def own_ver():
    try:
        return int((ROOT / "app.ver").read_text().strip())
    except (OSError, ValueError):
        return 0


def signed(info, pub=None):
    """버전과 해시가 빌드할 때의 서명 키로 서명됐는지 본다 내려받는 서버가 뚫려도 가짜 파일은 설치되지 않는다"""
    try:
        text = f"mwb-update|{info['ver']}|{info['sha']['exe']}|{info['sha']['client']}"
        key = serialization.load_pem_public_key(pub or (ROOT / "update.pub").read_bytes())
        key.verify(base64.b64decode(info["sig"]), text.encode(), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, OSError, ValueError, KeyError, TypeError):
        return False


def fetch(url, timeout):
    """usb.kr 을 지키는 Cloudflare 가 파이썬 기본 이름(Python-urllib)을 봇으로 보고 막으므로 프로그램 이름을 댄다"""
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MouseWithoutBorders"}), timeout=timeout).read()


def latest(base=BASE, mine=None, name=None, pub=None):
    """더 새 버전이 있으면 받은 바이트를 돌려준다 서명이나 해시가 안 맞으면 버린다"""
    mine = own_ver() if mine is None else mine
    if name is None:
        name = "client" if "client" in pathlib.Path(sys.executable).name.lower() else "exe"
    info = json.loads(fetch(f"{base}/ver", 10))
    if info["ver"] <= mine or not signed(info, pub):
        return None, info["ver"]
    data = fetch(f"{base}/{name}", 180)
    if hashlib.sha256(data).hexdigest() != info["sha"][name]:
        return None, info["ver"]
    return data, info["ver"]


def fresh_env():
    """다시 띄울 때 쓴다 PyInstaller 가 곧 지워질 옛 임시 폴더를 물려주지 않게 하고 새 프로세스가 옛 프로세스를 기다리게 한다"""
    return {**os.environ, "MWB_RESTART": "1", "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def where(pid):
    """그 프로그램 파일의 온전한 경로. psutil 은 드라이브 글자를 빼고 줄 때가 있어 윈도에 직접 묻는다"""
    k, name, n = ctypes.windll.kernel32, ctypes.create_unicode_buffer(32768), ctypes.c_ulong(32768)
    k.OpenProcess.restype = ctypes.c_void_p
    if not (h := k.OpenProcess(0x1000, False, pid)):
        return None
    ok = k.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, name, ctypes.byref(n))
    k.CloseHandle(ctypes.c_void_p(h))
    return name.value if ok else None


def running():
    """이 사용자가 켜 둔 같은 종류(호스트용이나 연결용)의 다른 프로그램을 {번호: 파일} 로 준다"""
    import psutil

    me = psutil.Process()
    kind = lambda f: "client" in f.lower()
    mine = {me.pid, me.ppid()}  # exe 하나가 껍데기와 본체 두 프로세스로 돈다
    old = {p.pid: where(p.pid) for p in psutil.process_iter(["name", "username"])
           if p.pid not in mine and p.info["name"] and p.info["username"] == me.username()
           and re.fullmatch(r"(mousewithoutborders.*|mwb( \(\d+\))?)\.exe", p.info["name"].lower()) and kind(p.info["name"]) == kind(pathlib.Path(sys.executable).name)}
    return {pid: f for pid, f in old.items() if f}


def spot(me, old, saved=""):
    """프로그램이 있을 자리. 켜져 있던 폴더나 지난번 폴더의 mwb.exe 이고 처음이면 받은 폴더의 mwb.exe 다"""
    was = next(iter(old), None) or (saved if saved and pathlib.Path(saved).is_file() else me)
    return pathlib.Path(was) if "client" in pathlib.Path(me).name.lower() else pathlib.Path(was).with_name("mwb.exe")


def take_over(saved=""):
    """이 파일을 정해진 자리에 덮어쓰고 켜져 있는 옛것을 끝낸 뒤 그 자리에서 다시 띄운다. 이미 제자리면 그냥 돌아온다"""
    me, old = pathlib.Path(sys.executable), running()
    exe = spot(me, old.values(), saved)
    if not old and exe.exists() and me.samefile(exe):
        return
    replace_and_restart(me.read_bytes(), exe, list(old), {me, *map(pathlib.Path, old.values())})


def tidy():
    """지난 업데이트가 남긴 옛 파일을 지운다"""
    exe = pathlib.Path(sys.executable)
    for f in exe.parent.iterdir():
        if re.fullmatch(re.escape(exe.name) + r"\.old\d*", f.name):
            try:
                f.unlink()
            except OSError:
                pass  # 아직 끝나는 중이면 다음에 지운다


def replace_and_restart(data, exe=None, stop=(), junk=()):
    """실행 중인 exe 도 이름은 바꿀 수 있어서 옛 파일을 비키고 새 파일을 그 자리에 놓은 뒤 다시 띄운다"""
    args = [] if exe else sys.argv[1:]
    exe = pathlib.Path(exe or sys.executable)
    new, old = exe.with_name(exe.name + ".new"), exe.with_name(exe.name + ".old")
    new.write_bytes(data)
    old.unlink(missing_ok=True)
    had = exe.exists()
    if had:
        junk = [f for f in junk if not f.samefile(exe)]
        exe.rename(old)
    try:
        new.rename(exe)
    except OSError:
        if had:
            old.rename(exe)  # 새 파일을 못 놓으면 쓰던 파일을 되돌린다
        raise
    for i, f in enumerate(junk):  # 이름이 다른 옛 파일과 받은 파일은 새 프로그램이 지우게 이름을 바꿔 둔다
        try:
            f.replace(exe.with_name(f"{exe.name}.old{i}"))  # 지난번 것이 아직 안 지워졌으면 덮는다
        except OSError:
            pass  # 다른 드라이브에 있으면 그대로 둔다
    for pid in stop:  # 파일을 바꾸는 데 성공한 뒤에만 끝낸다
        subprocess.run([pathlib.Path(os.environ["SystemRoot"], "System32", "taskkill.exe"), "/f", "/t", "/pid", str(pid)], capture_output=True, creationflags=0x08000000)
    subprocess.Popen([str(exe), *args], env=fresh_env(), close_fds=True,
                     creationflags=0x00000008 | 0x00000200)  # 떼어내서 실행
    os._exit(0)
