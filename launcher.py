"""더블클릭용 창. 호스트로 시작하거나 호스트에 연결한다."""
import argparse, asyncio, ctypes, ctypes.wintypes, os, pathlib, queue, re, socket, subprocess, sys, threading, time, tkinter as tk, traceback, urllib.request
from tkinter import filedialog, messagebox, ttk

import client, server, update
from host import Host
from inputlib import admin, fine_timer

CFG = pathlib.Path.home() / ".mwb-launcher.json"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
cfg = server.read_json(CFG)
client_only = "client" in pathlib.Path(sys.executable).name.lower()
if "--restart" in sys.argv:  # 관리자 권한으로 다시 켤 때는 환경 변수가 넘어오지 않는다
    sys.argv.remove("--restart")
    os.environ["MWB_RESTART"] = "1"
SHOW = "Local\\MouseWithoutBordersShow"


def why():
    """파일을 바꾸지 못한 까닭을 홈 폴더의 .mwb-error.txt 에 남긴다"""
    try:
        CFG.with_name(".mwb-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:
        pass


direct = getattr(sys, "frozen", False) and "--minimized" not in sys.argv and not os.environ.get("MWB_RESTART")  # 사람이 직접 켰다
move = direct and not admin()  # 관리자 권한일 때는 누구나 고칠 수 있는 설정의 경로에 파일을 쓰거나 실행하지 않는다
if sys.platform == "win32":
    # 이미 실행 중이면 조용히 끝낸다 뮤텍스를 변수에 잡아 두어 프로그램이 끝날 때까지 유지한다
    for _try in range(40 if os.environ.get("MWB_RESTART") else 1):  # 업데이트 재시작이면 옛 프로세스가 끝나기를 기다린다
        _lock = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\MouseWithoutBordersSingle")
        if ctypes.windll.kernel32.GetLastError() not in (5, 183):  # 5 는 관리자 권한으로 켜진 것이 잡고 있다
            break
        ctypes.windll.kernel32.CloseHandle(_lock)
        time.sleep(0.25)
    else:
        ver = cfg.get("ver", 0)
        if move and ver and (ver < update.own_ver() or ver == update.own_ver() and not client_only and pathlib.Path(cfg.get("exe", "")).name != "mwb.exe"):
            try:
                update.take_over()  # 더 새 파일을 켰으면 켜져 있는 옛 프로그램을 바꾼다
            except Exception:
                why()  # 못 바꾸면 켜져 있는 것을 그대로 쓴다
        if direct:  # 묻지 않고 켜져 있는 프로그램의 창을 보여 준다
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
            ctypes.windll.kernel32.SetEvent(ctypes.windll.kernel32.OpenEventW(2, False, SHOW))
        sys.exit(0)
    _show = ctypes.windll.kernel32.CreateEventW(None, False, False, SHOW)
    if move and not client_only and cfg.get("ver", 0) <= update.own_ver():
        try:
            update.take_over(cfg.get("exe", ""))  # 어떤 이름으로 받아 켜도 늘 같은 자리의 mwb.exe 로 쓴다
        except Exception:
            why()  # 쓸 수 없는 폴더면 받은 파일 그대로 돈다
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES  # 파일 끌어다 놓기 없으면 버튼만 쓴다
    root = TkinterDnD.Tk()
except Exception:
    DND_FILES = None
    root = tk.Tk()
root.title("Mouse Without Borders")
root.resizable(False, False)
F, SF = ("Malgun Gothic", 10), ("Malgun Gothic", 9)
BG, LINE, BLUE, INK, DIM = "#f3f5f9", "#dfe4ec", "#0067c0", "#1f2937", "#6b7280"
root.config(bg=BG)
for k, v in {"*Background": "white", "*Foreground": INK, "*Font": F, "*Entry.relief": "flat", "*Entry.readonlyBackground": BG, "*Entry.background": BG,
             "*Entry.highlightThickness": 1, "*Entry.highlightBackground": LINE, "*Entry.highlightColor": BLUE,
             "*Button.relief": "flat", "*Button.background": "#e8eef7", "*Button.activeBackground": "#d3e1f3", "*Button.padX": 10, "*Button.padY": 3, "*Button.cursor": "hand2",
             "*Menubutton.background": "#e8eef7", "*Menubutton.activeBackground": "#d3e1f3", "*Menubutton.padX": 10, "*Menubutton.padY": 5, "*Menubutton.cursor": "hand2",
             "*Checkbutton.activeBackground": "white", "*Checkbutton.highlightThickness": 0, "*Scale.highlightThickness": 0, "*Scale.troughColor": BG}.items():
    root.option_add(k, v)  # 만드는 부품마다 색을 적지 않고 한 번에 입힌다
drop = [None]  # 현재 화면의 파일 받기 함수
busy = lambda: False  # 호스트나 접속 화면이 다른 기기를 조종 중이면 True 로 바꿔 업데이트를 미룬다
msgs = queue.Queue()

# 창 크기 조절: Ctrl+플러스 Ctrl+마이너스 Ctrl+0 또는 Ctrl+휠 5퍼센트 단위로 50에서 300퍼센트 저장해서 다음에도 적용
BASE = min(float(root.tk.call("tk", "scaling")), (root.winfo_screenheight() - 100) / 480)  # 호스트 화면(보통 배율에서 높이 640)이 넘치지 않는 만큼만 키운다


def ui_scale(pc=None):
    pc = int(cfg.get("ui", 100) if pc is None else min(300, max(50, pc)))
    root.tk.call("tk", "scaling", BASE * pc / 100)
    root.geometry("")  # 내용에 맞춰 창 크기를 다시 잡는다
    if pc != cfg.get("ui", 100):
        save_cfg(ui=pc)
    return pc


def ui_step(d):
    ui_scale(int(cfg.get("ui", 100)) + d)


for k, d in (("plus", 5), ("equal", 5), ("minus", -5)):
    root.bind(f"<Control-Key-{k}>", lambda e, d=d: ui_step(d))
root.bind("<Control-Key-KP_Add>", lambda e: ui_step(5))
root.bind("<Control-Key-KP_Subtract>", lambda e: ui_step(-5))
root.bind("<Control-Key-0>", lambda e: ui_scale(100))
root.bind("<Control-MouseWheel>", lambda e: ui_step(5 if e.delta > 0 else -5))
ui_scale()
CF = pathlib.Path.home() / ".mwb" / "cloudflared.exe"
CF_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
tun = {"p": None}


def start_tunnel(port, done):
    """외부 공유: cloudflared 빠른 터널로 공개 주소를 만든다 (스레드에서 실행). done(주소 또는 None 와 오류)"""
    if admin():  # 누구나 바꿔 놓을 수 있는 폴더의 파일을 관리자 권한으로 실행하지 않는다
        return done(None, "관리자 권한으로 켠 동안에는 외부 공유를 쓸 수 없습니다")
    try:
        if not CF.exists():
            CF.parent.mkdir(exist_ok=True)
            part = CF.with_suffix(".part")  # 받다가 끊긴 파일을 실행하지 않게 다 받은 뒤 이름을 바꾼다
            urllib.request.urlretrieve(CF_URL, part)
            os.replace(part, CF)
        tun["p"] = p = subprocess.Popen([str(CF), "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
                                        stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, creationflags=0x08000000)
        for line in p.stderr:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m:
                done(m.group(0), "")
                break
        for _ in p.stderr:  # 파이프가 막히지 않게 계속 읽는다
            pass
    except Exception as e:
        done(None, f"{type(e).__name__} {e}")


def stop_tunnel():
    if tun["p"]:
        tun["p"].terminate()
        tun["p"] = None


def quit_all():
    try:
        tray.stop()
    except Exception:
        pass
    stop_tunnel()
    sys_cursor(False)
    os._exit(0)


def save_cfg(**kw):
    cfg.update(kw)
    server.write_json(CFG, dict(cfg))


if cfg.get("csv") != 2:  # 포인터 크기를 절반으로 줄인 버전 이전에 저장된 값도 한 번만 절반으로 맞춘다
    save_cfg(cs=max(25, int(cfg.get("cs", 100) / 2)), csv=2)


def autostart(on=None):
    """윈도 로그인 때 자동 실행. on 이 없으면 현재 상태를 돌려준다"""
    if sys.platform != "win32":
        return False
    import winreg
    cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:  # 새 윈도에는 이 키가 없을 수 있다
        if on is None:
            try:
                winreg.QueryValueEx(k, "MouseWithoutBorders")
                return True
            except FileNotFoundError:
                return False
        if on:
            winreg.SetValueEx(k, "MouseWithoutBorders", 0, winreg.REG_SZ, cmd + " --minimized")
        else:
            try:
                winreg.DeleteValue(k, "MouseWithoutBorders")
            except FileNotFoundError:
                pass
    return on


now = threading.Event()  # 지금 업데이트를 눌렀거나 호스트가 업데이트를 시켰다


def card(parent, title):
    """제목이 있는 흰 상자"""
    f = tk.Frame(parent, highlightthickness=1, highlightbackground=LINE, padx=14, pady=8)
    f.pack(fill="x", pady=(0, 10))
    tk.Label(f, text=title, font=(*F, "bold")).pack(anchor="w", pady=(0, 4))
    return f


def header():
    """맨 위 줄. 제목과 버전과 어느 화면에서나 쓰는 단추"""
    f = tk.Frame(root, bg=BG)
    f.pack(fill="x", padx=16, pady=(12, 10))
    tk.Label(f, text="Mouse Without Borders", font=("Malgun Gothic", 14, "bold"), bg=BG).pack(side="left")
    tk.Label(f, text=f"버전 {update.own_ver()}", font=SF, fg=DIM, bg=BG).pack(side="left", padx=8, pady=(4, 0))
    if not client_only:
        tk.Button(f, text="모드 바꾸기", command=change_mode).pack(side="right")
    tk.Button(f, text="지금 업데이트", command=now.set).pack(side="right", padx=6)


def autostart_box(parent):
    v = tk.BooleanVar(value=autostart())
    tk.Checkbutton(parent, text="윈도 시작 시 자동 실행", variable=v, command=lambda: autostart(v.get())).pack(anchor="w")


def admin_box(parent):
    """영웅문처럼 관리자 권한으로 도는 프로그램 위에서도 조종되게 같은 권한으로 켠다"""
    def turn():
        save_cfg(admin=v.get())
        if v.get() and not admin():
            threading.Thread(target=elevate, daemon=True).start()

    v = tk.BooleanVar(value=cfg.get("admin", False))
    tk.Checkbutton(parent, text="관리자 권한으로 켜기 (영웅문용 · 파일 끌어다 놓기는 안 됨)", variable=v, command=turn).pack(anchor="w")


def elevate():
    """윈도의 허용 창을 띄운다. 허용하면 관리자 권한으로 다시 켜지고 거절하면 그대로 쓴다"""
    args = ([] if getattr(sys, "frozen", False) else [os.path.abspath(__file__)]) + sys.argv[1:] + ["--restart"]
    if ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, subprocess.list2cmdline(args), None, 1) > 32:
        stop_tunnel()
        sys_cursor(False)
        os._exit(0)
    says.put("허용하지 않아 일반 권한으로 계속합니다\n영웅문 위에서는 조종이 안 될 수 있습니다")


def restart():
    stop_tunnel()
    args = [sys.executable] + ([] if getattr(sys, "frozen", False) else [os.path.abspath(__file__)])
    subprocess.Popen(args, env=update.fresh_env())
    os._exit(0)


def change_mode():
    save_cfg(mode=None)
    restart()


def clear():
    for w in root.winfo_children():
        w.destroy()


def copy(text, btn):
    root.clipboard_clear()
    root.clipboard_append(text)
    btn.config(text="복사됨")
    root.after(1200, lambda: btn.config(text="복사"))


def row(parent, label, getter, r):
    tk.Label(parent, text=label, fg=DIM, width=9, anchor="w").grid(row=r, column=0, pady=3)
    v = tk.StringVar()
    tk.Entry(parent, textvariable=v, font=("Consolas", 10), width=32, state="readonly").grid(row=r, column=1, ipady=3)
    b = tk.Button(parent, text="복사")
    b.config(command=lambda: copy(getter(), b))
    b.grid(row=r, column=2, padx=(6, 0))
    return v, getter


def home():
    clear()
    root.geometry("")
    tk.Label(root, text="Mouse Without Borders", font=("Malgun Gothic", 16, "bold"), bg=BG).pack(pady=(24, 14))
    for t, f, c in (("이 컴퓨터가 호스트\n키보드와 마우스가 달린 컴퓨터", host_mode, BLUE), ("호스트에 연결\n다른 컴퓨터에서 누릅니다", join_mode, INK)):
        tk.Button(root, text=t, height=3, width=34, bg="white", fg=c, command=f).pack(fill="x", padx=30, pady=(0, 14))


ALL = "모든 기기"


def target_box(parent, names):
    """보낼 기기를 고르는 상자. 고른 값을 [이름] 이나 None(모두) 으로 돌려주는 함수를 준다"""
    f = tk.Frame(parent)
    tk.Label(f, text="보낼 곳", fg=DIM, width=9, anchor="w").pack(side="left")
    v = tk.StringVar(value=ALL)
    c = ttk.Combobox(f, textvariable=v, state="readonly", font=F, width=24, values=[ALL])
    c.config(postcommand=lambda: c.config(values=[ALL, *names()]))
    c.pack(side="left")
    f.pack(anchor="w", pady=2)
    return lambda: [v.get()] if c.current() > 0 or v.get() != ALL else None


def host_mode():
    clear()
    root.geometry("")
    save_cfg(mode="host")
    hub, loop, _ = server.start()  # 키와 배치와 옵션은 저장된 설정을 그대로 쓴다
    Host(hub, loop, root).start()
    global busy
    busy = lambda: hub.active != hub.host
    m = hub.meta
    root.after(1200, lambda: m.get("error") and messagebox.showerror("시작 실패", f"포트 {m['port']} 를 쓸 수 없습니다\n이미 실행 중인지 확인하세요\n{m['error']}"))
    run = lambda coro: asyncio.run_coroutine_threadsafe(coro, loop)
    if not os.environ.get("MWB_RESTART"):  # 업데이트로 다시 뜬 것은 컴퓨터가 켜진 것이 아니다
        loop.call_soon_threadsafe(hub.rouse)

    def share(paths):  # 끌어 놓은 파일을 고른 기기로 보낸다
        for f in paths:
            q = pathlib.Path(f)
            toast(f"보내는 중 {q.name}")
            run(hub.offer(q, to())).add_done_callback(
                lambda r, q=q: r.exception() and ui.put(lambda: toast(f"보내지 못했습니다 {q.name}\n{r.exception()}")))

    drop[0], ui = share, queue.Queue()
    view = {"M": 1, "x0": 0, "y0": 0, "drag": None, "prev": None}

    header()
    body = tk.Frame(root, bg=BG)
    body.pack(padx=16, pady=(0, 6))
    left, right = tk.Frame(body, bg=BG), tk.Frame(body, bg=BG)
    left.pack(side="left", anchor="n", padx=(0, 12))
    right.pack(side="left", anchor="n")
    lay = card(left, "기기 배치")
    px = root.winfo_fpixels("1p") * 0.75  # 글자와 같은 비율로 커진다
    CW, CH = int(600 * px), int(470 * px)
    cv = tk.Canvas(lay, bg="#fafbfd", highlightthickness=0, width=CW, height=CH)
    cv.pack()
    tk.Label(lay, text="끌어서 옮기기 · 가장자리를 끌어 크기 바꾸기 · 두 번 눌러 전환 · 꺼진 기기는 오른쪽 클릭으로 지우기", font=SF, fg=DIM).pack(pady=(6, 0))

    sn = lambda v: round(v * 4) / 4  # 0.25칸 단위로 맞춘다

    def rect_of(n):
        pv = view.get("prev")
        if pv and pv[0] == n:
            return pv[1]
        (x, y), (w, h) = hub.pos[n], hub.size.get(n, (1, 1))
        return (x, y, w, h)

    def hit(e):
        """눌린 기기와 잡은 가장자리 (왼 오른 위 아래) 를 돌려준다 위에 그려진 기기가 먼저"""
        U = view["U"]
        for n in reversed(list(hub.pos)):
            x, y, w, h = rect_of(n)
            l, t = (x - view["x0"]) * U, (y - view["y0"]) * U
            r, bt = l + w * U, t + h * U
            if l - 3 <= e.x <= r + 3 and t - 3 <= e.y <= bt + 3:
                g = min(8, w * U / 3, h * U / 3)  # 작은 기기는 잡는 폭도 줄인다
                return n, (e.x - l < g, r - e.x < g, e.y - t < g, bt - e.y < g)
        return None, (False,) * 4

    def ver_line(n):
        v = hub.vers.get(n, 0)
        if not hub.online(n):
            return "\n연결 안 됨" + (f" · {v}" if v else "")
        if n in hub.peers and not hub.peers[n].secure:
            return "\n암호화 안 됨\n업그레이드 필요"
        if not hub.latest or not v:
            return ""
        return f"\n버전 {v} ✓ 최신" if v >= hub.latest else f"\n버전 {v}\n업그레이드 필요"

    def can(n):
        """시키면 알아듣는 기기인지. 100 보다 옛 버전은 이 신호를 모른다"""
        p = hub.peers.get(n)
        return n == hub.host or bool(p and p.secure and p.ver >= 100)

    def upgrade(n):
        if n == hub.host:
            now.set()
        else:
            run(hub.send(n, {"t": "update"}))
            toast(f"{n} 에 업데이트를 시켰습니다")

    def on_btn(e):
        """기기 그림 안의 업데이트 단추를 눌렀으면 그 기기"""
        i = cv.find_withtag("btn && current")
        return cv.gettags(i[0])[1][2:] if i else None

    def draw():
        pv = view.get("prev")
        sig = (tuple(hub.pos.items()), tuple(hub.size.items()), tuple(hub.online(n) for n in hub.pos), tuple(hub.vers.items()), tuple(hub.bat.items()), tuple(p.secure for p in hub.peers.values()), hub.active, view["M"], pv)
        if sig == view.get("sig"):
            return  # 바뀐 게 없으면 다시 그리지 않는다
        view["sig"] = sig
        if not view["drag"]:  # 끄는 동안에는 그림의 배율과 위치를 그대로 둔다
            R, M = [rect_of(n) for n in hub.pos], view["M"]
            l, t = min(r[0] for r in R) - M, min(r[1] for r in R) - M
            w, h = max(r[0] + r[2] for r in R) + M - l, max(r[1] + r[3] for r in R) + M - t
            U = min(CW / w, CH / h, 130 * px)  # 기기가 늘어도 창은 그대로이고 그림이 줄어든다
            view.update(U=U, x0=l - (CW / U - w) / 2, y0=t - (CH / U - h) / 2)
        U, x0, y0 = view["U"], view["x0"], view["y0"]
        cv.delete("all")
        for i in range(int(x0) - 1, int(x0 + CW / U) + 2):
            cv.create_line((i - x0) * U, 0, (i - x0) * U, CH, fill="#edf0f5")
        for j in range(int(y0) - 1, int(y0 + CH / U) + 2):
            cv.create_line(0, (j - y0) * U, CW, (j - y0) * U, fill="#edf0f5")
        for k, n in enumerate(hub.pos):
            x, y, w, h = rect_of(n)
            l, t = (x - x0) * U + 2, (y - y0) * U + 2
            r, b = l + w * U - 4, t + h * U - 4
            on, act, note = hub.online(n), hub.active == n, ver_line(n).strip()
            cv.create_rectangle(l, t, r, b, fill=BLUE if act else "#e6f0fb" if on else "#f0f1f4", outline=BLUE if on else "#c5cad3")
            cv.create_oval(r - 14, t + 6, r - 6, t + 14, width=0, fill="#e58a00" if on and "필요" in note else "#22a35a" if on else "#b4bac5")
            name = f"{k + 1}  {n}" + ("\n이 컴퓨터" if n == hub.host else "") + (f"\n{w:g}×{h:g}" if pv and pv[0] == n else "")
            bat = hub.bat.get(n)
            if bat:  # 왼쪽 위에 배터리 그림과 퍼센트를 그린다
                c, bx, by = "white" if act else "#d13438" if bat[0] <= 15 and not bat[1] else "#22a35a" if bat[1] else INK, l + 6, t + 5
                if r - l > 70 * px:  # 세운 폰처럼 좁은 상자에는 퍼센트만 쓴다 충전 중인 것은 초록색으로 안다
                    cv.create_rectangle(bx, by, bx + 18, by + 10, outline=c)
                    cv.create_rectangle(bx + 18, by + 3, bx + 20, by + 7, outline=c, fill=c)
                    cv.create_rectangle(bx + 2, by + 2, bx + 2 + 14 * bat[0] / 100, by + 8, width=0, fill=c)
                    bx += 24
                else:
                    bx -= 4
                cv.create_text(bx, by + 5, anchor="w", font=("Malgun Gothic", 8), fill=c, text=f"{bat[0]}%" + ("⚡" if bat[1] and r - l > 70 * px else ""))
            t += (14 * px if bat else 0)  # 이름과 단추는 배터리 줄 아래에만 놓는다
            ids = [cv.create_text((l + r) / 2, 0, anchor="n", font=(*SF, "bold"), width=max(30, r - l - 16), justify="center", text=name,
                                  fill="white" if act else INK if on else DIM)]
            if note:
                ids.append(cv.create_text((l + r) / 2, cv.bbox(ids[0])[3] + 2, anchor="n", font=("Malgun Gothic", 8), width=max(30, r - l - 8), justify="center", text=note,
                                          fill="white" if act else "#b45f00" if on and "필요" in note else DIM))
            bw, bh = 62 * px, 20 * px if can(n) and r - l > 70 * px else 0
            if note and cv.bbox(*ids)[3] + (bh and bh + 4) > b - t:  # 작은 상자에서는 버전을 먼저 빼고 그래도 좁으면 단추도 뺀다
                cv.delete(ids.pop())
            y = cv.bbox(*ids)[3] + 4
            if bh and y + bh <= b - t:
                m, tags = (l + r) / 2, ("btn", f"n:{n}")
                old = "필요" in note
                ids += [cv.create_rectangle(m - bw / 2, y, m + bw / 2, y + bh, fill="#e58a00" if old else "white", outline="#e58a00" if old else BLUE, tags=tags),
                        cv.create_text(m, y + bh / 2, text="업데이트", font=("Malgun Gothic", 8, "bold"), fill="white" if old else BLUE, tags=tags)]
            dy = (t + b - cv.bbox(*ids)[3]) / 2
            for c in ids:
                cv.move(c, 0, dy)

    def tick():
        if root.winfo_viewable():  # 트레이로 숨어 있으면 그리지 않는다
            draw()
        root.after(500, tick)

    def press(e):
        if on_btn(e):
            return upgrade(on_btn(e))
        n, edges = hit(e)
        view["drag"] = (n, edges, e.x, e.y, rect_of(n)) if n else None

    def motion(e):
        d = view["drag"]
        if not d:
            n, ed = hit(e)
            cv.config(cursor="hand2" if on_btn(e) else "size_nw_se" if ed[0] and ed[2] or ed[1] and ed[3] else "size_ne_sw" if ed[0] and ed[3] or ed[1] and ed[2]
                      else "sb_h_double_arrow" if ed[0] or ed[1] else "sb_v_double_arrow" if ed[2] or ed[3] else "fleur" if n else "")
            return
        n, (el, er, et, eb), ex, ey, (x, y, w, h) = d
        dx, dy = sn((e.x - ex) / view["U"]), sn((e.y - ey) / view["U"])
        if not (el or er or et or eb):
            x, y = x + dx, y + dy
        else:
            if er:
                w = max(0.25, w + dx)
            if el:
                nw = max(0.25, w - dx)
                x, w = x + w - nw, nw
            if eb:
                h = max(0.25, h + dy)
            if et:
                nh = max(0.25, h - dy)
                y, h = y + h - nh, nh
        view["prev"] = (n, (x, y, w, h))
        draw()

    def release(e):
        d, view["drag"] = view["drag"], None
        pv, view["prev"] = view.get("prev"), None
        if d and pv:
            x, y, w, h = pv[1]
            run(hub.set_rect(pv[0], x, y, w, h))
        root.after(150, draw)

    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", motion)
    cv.bind("<Motion>", motion)
    cv.bind("<ButtonRelease-1>", release)

    def forget(e):
        n = hit(e)[0]
        if n and n != hub.host and not hub.online(n) and messagebox.askokcancel("기기 지우기", f"{n} 을 배치에서 지웁니다"):
            run(hub.forget(n))
            root.after(150, draw)

    cv.bind("<Button-3>", forget)
    cv.bind("<Double-Button-1>", lambda e: hit(e)[0] and not on_btn(e) and run(hub.switch(hit(e)[0])))

    def speeds():
        """기기마다 마우스 속도를 정하는 창. 막대를 놓는 순간 저장되고 바로 적용된다"""
        w = view["speed"] = view.get("speed") or tk.Toplevel(root, padx=16, pady=12)
        for c in w.winfo_children():
            c.destroy()
        w.title("마우스 속도")
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", lambda: (view.pop("speed"), w.destroy()))
        names = [n for n in hub.pos if n != hub.host]
        for c, t in enumerate(("포인터", "휠") if names else ()):
            tk.Label(w, text=t, font=(*F, "bold")).grid(row=0, column=1 + c * 2)
        for i, n in enumerate(names, 1):
            tk.Label(w, text=n).grid(row=i, column=0, sticky="w")
            both = []
            for wheel, saved in enumerate((hub.speeds, hub.wheels)):
                b = tk.Scale(w, from_=25, to=400, resolution=5, orient="horizontal", length=int(150 * px), showvalue=False)
                v = tk.Label(w, width=5, anchor="e")
                b.config(command=lambda x, v=v: v.config(text=f"{x}%"))
                b.set(round(saved.get(n, 1.0) * 100))
                v.config(text=f"{b.get()}%")
                put = lambda e=None, n=n, b=b, wheel=wheel: loop.call_soon_threadsafe(hub.set_speed, n, b.get() / 100, bool(wheel))
                b.bind("<ButtonRelease-1>", put)
                b.bind("<KeyRelease>", put)
                b.grid(row=i, column=1 + wheel * 2, padx=(12, 4), pady=4)
                v.grid(row=i, column=2 + wheel * 2)
                both.append((b, put))
            tk.Button(w, text="100%", font=SF, pady=1, command=lambda both=both: [(b.set(100), put()) for b, put in both]).grid(row=i, column=5, padx=(8, 0))
        tk.Label(w, text="조종하는 중에는 Ctrl+Alt+더하기 와 Ctrl+Alt+빼기 로도 포인터 속도를 바꿀 수 있습니다" if names else "아직 연결한 기기가 없습니다", font=SF, fg=DIM).grid(row=len(names) + 1, column=0, columnspan=6, sticky="w", pady=(6, 0))
        w.geometry(f"+{cv.winfo_rootx() + 20}+{cv.winfo_rooty() + 20}")
        w.lift()
        w.focus_force()

    bar = tk.Frame(lay)
    bar.place(relx=1, y=-2, anchor="ne")
    tk.Button(bar, text="마우스 속도", font=SF, pady=1, command=speeds).pack(side="left", padx=4)
    tk.Button(bar, text="칸 늘리기", font=SF, pady=1, command=lambda: (view.update(M=view["M"] + 1), draw())).pack(side="left", padx=4)
    tk.Button(bar, text="줄이기", font=SF, pady=1, command=lambda: (view.update(M=max(1, view["M"] - 1)), draw())).pack(side="left")

    con = card(right, "연결 정보")
    f = tk.Frame(con)
    f.pack(anchor="w")
    fields = [row(f, "호스트 IP", lambda: m["ip"], 0),
              row(f, "태블릿 주소", lambda: f"{'https' if m['tls'] else 'http'}://{m['ip']}:{m['tls'] or m['port']}/tablet", 1),
              row(f, "보안 키", lambda: hub.key, 2)]

    def refresh():
        for v, g in fields:
            if v.get() != g():
                v.set(g())  # 같은 값이면 건드리지 않아 선택한 글자가 풀리지 않는다
        root.after(1000, refresh)

    refresh()

    def newkey():
        old = [n for n, p in hub.peers.items() if not p.secure]
        off = [n for n in hub.pos if not hub.online(n)]
        on = {n: p for n, p in hub.peers.items() if p.secure}
        t = f"새 키를 자동으로 받는 기기: {' / '.join(on) or '없음'}\n모르는 기기가 있으면 취소하고 그 기기를 끈 뒤 다시 하세요"
        if old:
            t += f"\n옛 버전이라 못 받는 기기: {' / '.join(old)}"
        if off:
            t += f"\n꺼져 있어 다시 연결해야 하는 기기: {' / '.join(off)}"
        if messagebox.askokcancel("새 키", t):
            run(hub.rotate_key(server.new_key(), list(on.values())))  # 창을 보는 사이 붙은 기기에는 주지 않는다

    def pair():
        hub.open_pair()
        pb.config(text="허용 중")
        root.after(120000, lambda: pb.config(text="새 기기 연결 허용 (2분)"))

    b2 = tk.Frame(con)
    b2.pack(anchor="w", pady=(6, 0))
    pb = tk.Button(b2, text="새 기기 연결 허용 (2분)", bg=BLUE, fg="white", activebackground="#00559e", activeforeground="white", command=pair)
    pb.pack(side="left")
    tk.Button(b2, text="새 키 만들기", command=newkey).pack(side="left", padx=6)

    send = card(right, "파일 보내기")
    conf = card(right, "설정")
    for k, t in (("auto", "화면 크기와 가로세로를 자동으로 맞추기"), ("clipboard", "클립보드 공유"), ("edge", "화면 가장자리로 마우스를 옮겨 전환"), ("wrap", "왼쪽 끝과 오른쪽 끝을 이어 붙이기"), ("sleep", "폰이 나가면 공유 기기 재우기"), ("wake", "이 컴퓨터가 켜지면 공유 기기도 켜기")):
        v = tk.BooleanVar(value=hub.set[k])
        tk.Checkbutton(conf, text=t, variable=v, command=lambda k=k, v=v: run(hub.set_option(k, v.get()))).pack(anchor="w")
    bv = tk.BooleanVar(value=hub.set["bt"])

    def bt_turn():
        run(hub.set_option("bt", bv.get()))
        if bv.get() and hub.blue == "짝지은 폰 없음":
            os.startfile("ms-settings:bluetooth")  # 폰과 한 번 짝지어야 한다

    bc = tk.Checkbutton(conf, variable=bv, command=bt_turn)
    bc.pack(anchor="w")

    def bt_state():
        bc.config(text="폰이 가까이 오면 블루투스로 연결" + (f" · {hub.blue}" if hub.blue else ""))
        root.after(1000, bt_state)

    bt_state()
    autostart_box(conf)
    admin_box(conf)
    opts = tk.Frame(conf)
    opts.pack(anchor="w", pady=(6, 0))
    # 집에 두는 폰이 있으면 늘 집에 있는 것이 되므로 들고 다니는 폰을 고르게 한다
    mb = tk.Menubutton(opts)
    mm = mb["menu"] = tk.Menu(mb, tearoff=0, font=F)
    label = lambda: mb.config(text=f"들고 다니는 폰: {hub.main or '모든 폰'} ▾")

    def phones():
        mm.delete(0, "end")
        for n in ["", *(n for n, p in list(hub.peers.items()) if p.phone)]:
            mm.add_command(label=n or "모든 폰", command=lambda n=n: (run(hub.set_main(n)).result(5), label()))

    mm.config(postcommand=phones)
    label()
    mb.pack(side="left")
    ub = tk.Menubutton(opts, text="기기 업데이트 ▾")
    um = ub["menu"] = tk.Menu(ub, tearoff=0, font=F)

    def devices():
        um.delete(0, "end")
        for n in hub.pos:
            if n != hub.host:
                um.add_command(label=n + ver_line(n).replace("\n", " · "), state="normal" if can(n) else "disabled", command=lambda n=n: upgrade(n))

    um.config(postcommand=devices)
    ub.pack(side="left", padx=6)
    # 파일 공유: 링크를 만들어 클립보드로 복사하고 연결된 기기에도 보낸다
    link = {"v": ""}
    to = target_box(send, lambda: hub.targets(hub.host))
    f2 = tk.Frame(send)
    f2.pack(anchor="w")
    row(f2, "공유 링크", lambda: link["v"], 0)

    def pick():
        paths = filedialog.askopenfilenames(title="공유할 파일")
        one = to()
        for p in paths:
            link["v"] = run(hub.offer(p, one)).result(5)
        if paths and not one:  # 한 기기에만 보낸 파일의 링크가 클립보드 공유로 모두에게 퍼지지 않게 한다
            root.clipboard_clear()
            root.clipboard_append(link["v"])

    def tunnel():
        if tun["p"]:
            stop_tunnel()
            hub.public = None
            tb.config(text="외부 공유 켜기")
            return
        tb.config(text="외부 공유 준비 중", state="disabled")

        def done(url, err):
            def apply():
                hub.public = url
                tb.config(text="외부 공유 끄기" if url else "외부 공유 켜기", state="normal")
                if not url:
                    messagebox.showerror("외부 공유", f"터널을 열지 못했습니다\n{err}")
            ui.put(apply)

        threading.Thread(target=start_tunnel, args=(m["port"], done), daemon=True).start()

    def drain():
        while not ui.empty():
            ui.get()()
        root.after(300, drain)

    def ask(name, code, answer):  # 서버 스레드에서 불리므로 화면 스레드로 넘긴다
        def show():
            root.deiconify()
            answer(messagebox.askyesno("새 기기 연결", f"코드 {code}\n\n새 기기 화면의 코드와 같으면 예를 누르세요\n다르면 아니요를 누르세요\n\n기기가 알린 이름: \"{name}\"", default="no"))
        ui.put(show)

    hub.ask = ask
    b3 = tk.Frame(send)
    b3.pack(anchor="w", pady=(6, 0))
    tk.Button(b3, text="파일 공유", command=pick).pack(side="left")
    tk.Button(b3, text="폴더 보내기", command=lambda: (p := filedialog.askdirectory(title="보낼 폴더")) and share([p])).pack(side="left", padx=6)
    tb = tk.Button(b3, text="외부 공유 켜기", command=tunnel, state="normal" if sys.platform == "win32" else "disabled")
    tb.pack(side="left")
    drain()
    tick()


def join_mode(auto=False):
    clear()
    root.geometry("")
    header()
    body = tk.Frame(root, bg=BG)
    body.pack(padx=16, pady=(0, 6), fill="x")
    con, send_box, conf = card(body, "호스트 연결"), card(body, "파일 보내기"), card(body, "설정")
    f = tk.Frame(con)
    f.pack(anchor="w")
    ip, key = tk.StringVar(value=cfg.get("ip", "")), tk.StringVar(value=cfg.get("key", ""))
    for i, (t, v) in enumerate((("호스트 IP", ip), ("보안 키", key))):
        tk.Label(f, text=t, fg=DIM, width=9, anchor="w").grid(row=i, column=0, pady=3)
        tk.Entry(f, textvariable=v, font=("Consolas", 11), width=32).grid(row=i, column=1, ipady=3)
    st = tk.Label(con, text="호스트에서 새 기기 연결 허용을 누르세요", fg=BLUE, wraplength=380, justify="left")
    st.pack(anchor="w", pady=6)
    found, files = queue.Queue(), queue.Queue()
    need = {"v": not (cfg.get("ip") and cfg.get("key"))}  # 보안 키가 없거나 틀려서 새로 받아야 한다

    def search():
        while True:
            r = need["v"] and client.discover()
            if r:
                code = []

                def show(c):
                    code.append(c)
                    need["code"] = True  # 비교할 코드가 다른 안내에 덮이지 않게 한다
                    msgs.put(f"코드 {c}\n호스트 화면에도 같은 코드가 보이면 거기서 예를 누르세요")

                try:
                    k = asyncio.run(client.pair(r["ip"], r["port"], socket.gethostname(), show, r["tls"]))
                    if k:
                        need["v"] = False
                        found.put((r["ip"], k))
                        msgs.put(f"코드 {code[0]}\n호스트에서 같은 코드를 허용했으면 연결을 누르세요")
                    else:
                        need["code"] = False
                        msgs.put("호스트가 연결을 허용하지 않았습니다")
                except Exception:
                    if code:
                        need["code"] = False
                        msgs.put("새 기기 연결이 중간에 끊겼습니다")
            time.sleep(0.5)

    def fill():
        while not found.empty():
            h, k = found.get()
            ip.set(h)
            key.set(k)
        while not files.empty():
            toast(files.get())
        while not msgs.empty():
            st.config(text=msgs.get())
        root.after(200, fill)

    link = {}  # 접속 스레드는 하나만 돌고 연결을 다시 누르면 주소와 키만 바꿔 바로 다시 붙는다

    def go_connect():
        connect(ip.get().strip(), key.get().strip(), st, btn, link, need, found, files)

    sl = tk.Scale(conf, from_=25, to=300, resolution=5, orient="horizontal", length=320, label="포인터 크기 %",
             command=lambda v: save_cfg(cs=int(float(v))))
    sl.set(cfg.get("cs", 50))
    sl.pack(anchor="w")
    btn = tk.Button(con, text="연결", width=14, bg=BLUE, fg="white", activebackground="#00559e", activeforeground="white", command=go_connect)
    btn.pack(anchor="w")

    def send(paths=None):
        paths = paths or filedialog.askopenfilenames(title="보낼 파일")
        a = argparse.Namespace(host=ip.get().strip(), key=key.get().strip(), port=24800, name=socket.gethostname(), tls=link["a"].tls if link else True, to=to())

        def go():
            for p in paths:
                msgs.put(f"보내는 중 {os.path.basename(p)}")
                try:
                    ok = asyncio.run(client.send_file(a, p))
                    msgs.put(f"전송 완료 {os.path.basename(p)}" if ok else "전송 실패 보안 키와 보낼 기기를 확인하세요")
                except Exception as e:
                    msgs.put(f"전송 실패 {type(e).__name__} {getattr(e, 'filename', None) or ''}")

        threading.Thread(target=go, daemon=True).start()

    to = target_box(send_box, lambda: link["a"].state.get("names", []) if link else [])
    b = tk.Frame(send_box)
    b.pack(anchor="w", pady=(6, 0))
    tk.Button(b, text="파일 보내기 (끌어다 놓아도 됩니다)", command=send).pack(side="left")
    tk.Button(b, text="폴더 보내기", command=lambda: (p := filedialog.askdirectory(title="보낼 폴더")) and send([p])).pack(side="left", padx=6)
    drop[0] = send
    autostart_box(conf)
    admin_box(conf)
    if auto and ip.get() and key.get():
        st.config(text="저장된 설정으로 연결합니다")
        go_connect()  # 기존 설정 그대로 적용
    threading.Thread(target=search, daemon=True).start()
    fill()


if sys.platform == "win32":
    # 인자 형식을 알려 주지 않으면 맨 위 표시값 -1 이 64비트에서 잘못 넘어가 호출이 실패하고 창이 왼쪽 위에 멈춘다
    SWP = ctypes.windll.user32.SetWindowPos
    SWP.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]


def sys_cursor(big):
    """공유 중에는 윈도 자체 포인터도 가장 큰 화살표로 바꾸고 끝나면 원래대로 되돌린다"""
    if sys.platform != "win32":
        return
    u = ctypes.windll.user32
    if big:
        u.LoadImageW.restype = ctypes.c_void_p
        u.SetSystemCursor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        h = u.LoadImageW(None, os.path.expandvars(r"%SystemRoot%\Cursors\aero_arrow.cur"), 2, 0, 0, 0x10)
        if h:
            u.SetSystemCursor(h, 32512)
    else:
        u.SystemParametersInfoW(0x57, 0, None, 0)  # 시스템 커서를 처음 상태로


def cur_r():
    return int(30 * cfg.get("cs", 50) / 100)  # 커서 창에서 끝점이 있는 위치


def make_cursor():
    """윈도가 주입된 마우스를 숨기는 기기를 위해 직접 그리는 클릭이 통과되는 커서"""
    sc = cfg.get("cs", 50) / 100
    cur = tk.Toplevel(root)
    cur.overrideredirect(True)
    cur.attributes("-topmost", True)
    cur.attributes("-transparentcolor", "#010203")
    cur.config(bg="#010203")
    R = cur_r()
    w = max(2, int(3 * sc))
    c = tk.Canvas(cur, width=int(R + 46 * sc), height=int(R + 60 * sc), bg="#010203", highlightthickness=0)
    # 어디서나 보이게 파란 테두리 분홍 고리와 큰 흰 화살표에 검은 윤곽을 겹쳐 그린다 끝점이 (R R) 이다
    for r, col, ww in ((28, "#0067c0", 5), (20, "#ff4081", 4)):
        r = r * sc
        c.create_oval(R - r, R - r, R + r, R + r, outline=col, width=max(2, int(ww * sc)))
    k = 2.7 * sc
    pts = [(0, 0), (0, 17), (4.5, 13), (8, 20), (10.5, 19), (7, 12), (12.5, 12)]
    c.create_polygon([v for x, y in pts for v in (R + x * k, R + y * k)], fill="white", outline="black", width=w + 1, joinstyle="round")
    c.pack()
    cur.geometry("+0+0")
    cur.update_idletasks()
    if sys.platform == "win32":
        u = ctypes.windll.user32
        h = u.GetParent(cur.winfo_id()) or cur.winfo_id()
        # 레이어드 + 클릭 통과 + 포커스 안 가져감 + 작업 표시줄에 안 나옴
        u.SetWindowLongW(h, -20, u.GetWindowLongW(h, -20) | 0x80000 | 0x20 | 0x08000000 | 0x80)
        cur.hwnd = h
    cur.withdraw()
    return cur


def connect(ip, key, st, btn, link, need, found, files):
    if not ip or not key:
        st.config(text="호스트 IP와 보안 키를 넣으세요")
        return
    save_cfg(ip=ip, key=key, mode="join")
    need.update(v=False, code=False)
    say = lambda t: need["code"] or msgs.put(t)
    if link:  # 이미 접속 스레드가 돌고 있다
        link["a"].host, link["a"].key = ip, key
        link["a"].state["kick"] = True
        link["wake"].set()
        st.config(text="다시 연결하는 중")
        return
    state = {}
    if sys.platform != "win32":  # 윈도는 접속 스레드가 화면 크기를 직접 묻는다
        client.SCREEN = (root.winfo_screenwidth(), root.winfo_screenheight())
    a = argparse.Namespace(host=ip, key=key, port=24800, name=socket.gethostname(), tls=True, status=say, state=state)
    a.on_file = lambda p: files.put(f"받은 파일 {p.name}\n{server.INBOX}")
    a.on_note = files.put
    a.on_update = now.set
    a.on_key = lambda k: (save_cfg(key=k), found.put((a.host, k)), msgs.put("호스트가 보안 키를 바꿔 새 키를 저장했습니다"))
    link.update(a=a, wake=threading.Event())
    btn.config(text="다시 연결")
    server.sweep()
    curh, shown, used, moved = [make_cursor()], [False], [cfg.get("cs", 50)], [0.0]
    global busy
    busy = lambda: bool(state.get("active"))

    def follow():
        try:
            follow_once()
        except Exception as e:  # 한 번의 오류로 커서 갱신이 멈추지 않게 한다
            st.config(text=f"커서 오류 {e}")
        root.after(8 if shown[0] or time.time() - getattr(a, "near", 0) < 3 else 50, follow)  # 곧 넘어올 것 같지 않으면 천천히 살핀다

    def follow_once():
        if used[0] != cfg.get("cs", 50):  # 크기를 바꿨으면 커서를 다시 만든다
            used[0] = cfg.get("cs", 50)
            curh[0].destroy()
            curh[0] = make_cursor()
            shown[0] = False
        cur = curh[0]
        win = sys.platform == "win32"
        if state.get("active"):
            if win:
                pt = ctypes.wintypes.POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                x, y = pt.x, pt.y
            else:
                x, y = root.winfo_pointerxy()
            r = cur_r()
            if not shown[0]:
                cur.deiconify()
                shown[0] = True
                fine_timer(True)
                sys_cursor(True)
            still = 0x0002 if time.time() - moved[0] < 0.05 else 0  # glide 가 옮기는 중이면 맨 위로만 올린다 둘이 같이 옮기면 뒤늦은 쪽이 옛 자리로 되돌려 떨린다
            if win and SWP(cur.hwnd, -1, x - r, y - r, 0, 0, 0x0001 | 0x0010 | 0x0040 | still):  # 이동과 맨 위 올리기를 한 번에 한다
                pass
            else:  # 실패하면 예전 방식으로 옮긴다
                cur.geometry(f"+{x - r}+{y - r}")
                cur.lift()
        elif shown[0]:
            cur.withdraw()
            shown[0] = False
            fine_timer(False)
            sys_cursor(False)

    def glide():
        """받은 이동을 넣자마자 커서 창도 옮긴다. 화면 타이머는 15밀리초쯤이라 그것만으로는 늘 뒤처진다"""
        if shown[0] and sys.platform == "win32":
            moved[0] = time.time()
            pt = ctypes.wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            SWP(curh[0].hwnd, None, pt.x - cur_r(), pt.y - cur_r(), 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x4000)  # 화면 스레드를 기다리지 않는다

    a.on_move = glide
    follow()

    def worker():
        tries = 0
        while True:
            t0, key_used = time.time(), a.key
            try:
                asyncio.run(client.run(a))
                say("연결이 끊겼습니다 다시 시도합니다")
            except client.Denied as e:  # 키가 틀리면 새 기기 연결을 기다리면서 계속 시도한다
                say(f"{e}\n호스트에서 새 기기 연결 허용을 누르면 다시 연결할 수 있습니다" if "키" in str(e) else str(e))
                need["v"] = need["v"] or "키" in str(e) and link["a"].key == key_used
                link["wake"].wait(5)
                link["wake"].clear()
                continue
            except Exception as e:
                say(f"끊김 {type(e).__name__} {e}")
            tries = 0 if time.time() - t0 > 5 else tries + 1  # 한동안 붙어 있었으면 처음부터
            a.tls = tries % 3 != 2  # https 로 두 번 안 되면 포트가 막힌 것으로 보고 http 포트로 한 번 시도한다
            if client.relocate(a, tries):
                save_cfg(ip=a.host)
                msgs.put(f"호스트 주소가 바뀌어 {a.host} 로 다시 연결합니다")
            link["wake"].wait(client.backoff(tries))
            link["wake"].clear()

    threading.Thread(target=worker, daemon=True).start()


if client_only:
    join_mode(auto=True)
elif cfg.get("mode") == "host":
    host_mode()
elif cfg.get("mode") == "join":
    join_mode(auto=True)
else:
    home()
tray = None
hist = []  # 최근 복사한 글 (글 시각) 최대 10개 메모리에만 두고 10분이 지나면 지운다
last = [None]  # 마지막으로 본 클립보드 값 기록이 지워져도 같은 값을 다시 넣지 않는다


def watch_clip():
    cw = client.clipimg.Watch()
    cw.s = None  # 켤 때 들어 있던 글도 기록한다
    while True:
        try:
            now = time.time()
            n = len(hist)
            hist[:] = [h for h in hist if now - h[1] <= 600]
            t = client.paste() if cw.changed() else None
            if t == "":
                cw.s = None  # 다른 프로그램이 잡고 있어 못 읽었을 수 있으니 다음에 다시 본다
            if t and t.strip() and t != last[0] and not client.clipimg.private():  # 암호 관리자가 복사한 비밀번호는 남기지 않는다
                last[0] = t
                hist[:] = [h for h in hist if h[0] != t]
                hist.insert(0, (t, now))
                del hist[10:]
                n = -1
            if tray and n != len(hist):
                tray.update_menu()
        except Exception:
            pass
        time.sleep(1)


threading.Thread(target=watch_clip, daemon=True).start()

try:
    import pystray
    from PIL import Image, ImageDraw

    def pick(t):
        return lambda: client.pyperclip.copy(t)  # 복사하면 기존 동기화가 다른 기기로 보낸다

    def clip_menu():
        if not hist:
            yield pystray.MenuItem("(비어 있음)", None, enabled=False)
        for t, _ in list(hist):
            lab = " ".join(t.split())[:40] or "(공백)"
            yield pystray.MenuItem(lab.replace("&", "&&"), pick(t))
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("기록 지우기", lambda: (hist.clear(), tray.update_menu()))

    def show():
        root.deiconify()
        root.lift()

    img = Image.new("RGBA", (64, 64), (0, 103, 192, 255))
    ImageDraw.Draw(img).rectangle((14, 20, 50, 44), outline="white", width=4)
    tray = pystray.Icon("mwb", img, "Mouse Without Borders", pystray.Menu(
        pystray.MenuItem("열기", lambda: root.after(0, show), default=True),
        pystray.MenuItem("클립보드 기록", pystray.Menu(clip_menu)),
        pystray.MenuItem("종료", lambda: root.after(0, quit_all))))
    tray.run_detached()
except Exception:
    tray = None  # 트레이를 못 만들면 예전처럼 창을 닫으면 끝낸다

if DND_FILES:
    root.drop_target_register(DND_FILES)
    root.dnd_bind("<<Drop>>", lambda e: drop[0] and drop[0](list(root.tk.splitlist(e.data))))
if "--minimized" in sys.argv:
    root.withdraw() if tray else root.iconify()
root.protocol("WM_DELETE_WINDOW", root.withdraw if tray else quit_all)  # 트레이가 있으면 닫기는 숨기기이고 종료는 트레이 메뉴에서

def toast(text):
    w = tk.Toplevel(root)
    w.overrideredirect(True)
    w.attributes("-topmost", True)
    tk.Label(w, text=text, font=("Malgun Gothic", 14), bg="#222", fg="#fff", padx=18, pady=10).pack()
    w.geometry(f"+{root.winfo_screenwidth() // 2 - 100}+40")
    w.after(2500, w.destroy)


says = queue.Queue()  # 업데이트 스레드가 띄울 알림. 화면은 화면 스레드에서만 건드린다


def say_updates():
    while not says.empty():
        toast(says.get())
    if sys.platform == "win32" and ctypes.windll.kernel32.WaitForSingleObject(_show, 0) == 0:  # 이미 켜져 있는데 또 켰다
        root.deiconify()
        root.lift()
        root.focus_force()
        toast(f"이미 켜져 있습니다 버전 {update.own_ver()}")
    root.after(300, say_updates)


def auto_update():
    """처음 20초 뒤와 30분마다 새 버전을 보고 있으면 받아서 바꾸고 다시 시작한다 조종 중이면 끝날 때까지 1분마다 다시 본다"""
    if not getattr(sys, "frozen", False):
        return
    tell = says.put
    asked = now.wait(20)
    update.tidy()
    while True:
        now.clear()
        wait = 1800
        try:
            if asked:
                tell("새 버전을 확인합니다")
            if busy() and not asked:
                wait = 60
            else:
                data, ver = update.latest()
                if data:
                    update.replace_and_restart(data)
                if asked:
                    tell(f"이미 최신입니다 버전 {ver}" if ver <= update.own_ver() else "받은 파일이 맞지 않아 업데이트하지 않았습니다")
        except Exception as e:  # 인터넷이 없거나 실패하면 다음 차례에 다시 본다
            if asked:
                tell(f"업데이트하지 못했습니다\n{e}")
        asked = now.wait(wait)


if cfg.get("ver") != update.own_ver():  # 버전이 실제로 바뀌어 떴을 때만 완료를 알린다
    if cfg.get("ver") or cfg.get("updated"):
        root.after(800, lambda: toast("업데이트 설치 완료"))
    save_cfg(ver=update.own_ver(), updated=False)
if getattr(sys, "frozen", False) and cfg.get("exe") != sys.executable:  # 자리가 바뀌었으면 자동 실행도 새 자리를 가리키게 한다
    save_cfg(exe=sys.executable)
    if autostart():
        autostart(True)
sys_cursor(False)  # 조종받는 중에 바뀌어 다시 떴으면 커진 포인터가 남아 있다
say_updates()
if cfg.get("admin") and sys.platform == "win32" and not admin():
    threading.Thread(target=elevate, daemon=True).start()
threading.Thread(target=auto_update, daemon=True).start()
root.mainloop()
