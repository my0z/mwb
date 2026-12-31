"""넘어간 뒤 마우스를 움직인 만큼 그대로 전달되는지 본다. 빨리 움직여도 멈추거나 튀지 않아야 한다"""
import asyncio, os, sys, threading, time, tkinter as tk, types

root = tk.Tk()
root.withdraw()
import host

got, loop = [], asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()


async def forward(m):
    got.append((time.perf_counter(), m))


async def nothing(*a):
    pass


hub = types.SimpleNamespace(forward=forward, near=lambda: None, nigh=0, edge=nothing, clip=nothing, clip_image=nothing, resized=nothing, uncopied=nothing, copied=nothing, switch_index=nothing, host="pc", active="pc", cf=None)
h = host.Host(hub, loop, root)
if sys.platform == "win32":
    import ctypes
    u = ctypes.windll.user32
    u.SystemParametersInfoW(4, 0, (ctypes.c_int * 3)(0, 0, 0), 0)  # 포인터 가속을 꺼야 움직인 만큼을 정확히 안다
    u.SystemParametersInfoW(0x71, 0, ctypes.c_void_p(10), 0)
    push = lambda dx, dy: u.mouse_event(1, dx, dy, 0, 0)
else:
    from Xlib import X, display
    from Xlib.ext import xtest
    d = display.Display()

    def push(dx, dy):
        xtest.fake_input(d, X.MotionNotify, 1, x=dx, y=dy)
        d.flush()

out = {}


def drive():
    try:
        for step in 2, 7, 9, 11, 13, 17, 25:
            h.inj.m.position = (h.W - 2, h.H // 3)  # 오른쪽 끝에서 넘어가는 순간에도 손은 계속 움직인다
            time.sleep(0.2)
            got.clear()
            if sys.platform == "win32" and step == 7:  # 다른 프로그램이 포인터를 작은 네모 안에 가둬 두었어도 풀고 넘어간다
                u.ClipCursor((ctypes.c_long * 4)(100, 100, 200, 200))
            hub.active = "pad"
            hub.host_cb({"t": "leave"})
            for _ in range(75):
                push(-2, 1)
                time.sleep(0.002)
            first = [m for _, m in got if m["t"] == "move"]
            x, y = sum(m["dx"] for m in first), sum(m["dy"] for m in first)  # 화면을 가로채는 동안 움직인 것은 한 번에 온다 그래도 손이 움직인 것보다 많으면 튄 것이다
            assert -150 <= x <= 0 <= y <= 75, ("넘어가자마자 튀었다", first)
            time.sleep(0.1)
            got.clear()
            sent, end = 0, time.perf_counter() + 0.8
            t = time.perf_counter()
            while t < end:
                if sys.platform == "win32" and step == 11 and sent % 1100 == 0:  # 조종하는 동안 0.2초마다 다시 가둔다
                    u.ClipCursor((ctypes.c_long * 4)(h.c[0] - 40, h.c[1] - 40, h.c[0] + 40, h.c[1] + 40))
                push(step, 3)
                sent += step
                t += 0.002
                time.sleep(max(0, t - time.perf_counter()))
            time.sleep(0.2)
            mv = [(at, m["dx"]) for at, m in got if m["t"] == "move"]
            gaps = [b[0] - a[0] for a, b in zip(mv, mv[1:])]
            out[step] = (sum(v for _, v in mv) / sent, max(gaps) * 1000, min(v for _, v in mv), max(v for _, v in mv))
            print(f"{step}픽셀씩", "전달된 비율 %.3f 가장 길게 멈춘 시간 %.0f 밀리초 한 번에 간 거리 %d 에서 %d" % out[step], flush=True)
            if sys.platform == "win32" and step == 17:  # 떼는 신호가 사라져도 저쪽 단추는 풀려야 한다
                h.btn(types.SimpleNamespace(num=1), True)
                time.sleep(0.2)
                assert 1 in h.down, "윈도가 눌린 것을 모른다고 바로 떼면 끌기가 끊긴다"
                u.mouse_event(0x20, 0, 0, 0, 0)
                time.sleep(0.2)
                u.mouse_event(0x40, 0, 0, 0, 0)
                time.sleep(0.2)
                b = [m["down"] for _, m in got if m["t"] == "btn" and m["b"] == 1]
                assert b == [True, False], ("단추가 눌린 채 남았다", b)
            hub.active = "pc"
            if step == 25:  # 돌아오라는 알림이 사라져도 스스로 풀려야 한다
                time.sleep(1.2)
                assert h.local, "포인터가 갇힌 채 남았다"
            hub.host_cb({"t": "enter", "side": "center", "p": 0.5})
            time.sleep(0.2)
    except BaseException as e:
        out["오류"] = e
    root.after(0, root.quit)


h.start()
threading.Thread(target=drive, daemon=True).start()
root.after(30000, root.quit)
root.mainloop()
if "오류" in out:
    raise out["오류"]
assert len(out) == 7, out
for name, (ratio, gap, lo, _) in out.items():  # 11 은 가두는 순간 윈도가 포인터를 네모 안으로 당기는 것까지 이동으로 온다
    assert (0.85 if name == 11 else 0.97) < ratio < 1.03 and lo >= (-150 if name == 11 else 0) and gap < 45, (name, out[name])
print("host ok", flush=True)
os._exit(0)
