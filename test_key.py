"""윈도에서 한영 키와 쉬프트를 누른 글자가 진짜 글쇠로 들어가는지 본다. 글자로 넣으면 한글 입력기를 거치지 않아 ㄲ 이 R 로 찍힌다"""
import time

from pynput import keyboard

from inputlib import Injector, enter_xy, leaving, near

now = time.time()
assert not leaving("left", "left", now - 0.1) and leaving("right", "left", now - 0.1) and leaving("left", "left", now - 0.2)
assert enter_xy("left", 0, 100, 50) == (2, 2) and enter_xy("up", 1, 100, 50) == (97, 2)
import ctypes, inputlib
u = ctypes.windll.user32
side = lambda x: inputlib.edge_side(x, 50, 100, 100)
assert side(0) == "left" and side(50) is None
u.mouse_event(0x20, 0, 0, 0, 0)  # 가운데 단추를 누른 채 가장자리에 닿으면 넘어가지 않고 뗀 뒤에도 한 번 떨어져야 한다
time.sleep(0.1)
a = side(0)
u.mouse_event(0x40, 0, 0, 0, 0)
time.sleep(0.1)
assert (a, side(0), side(50), side(0)) == (None, None, None, "left"), a
m = Injector()
m.m.position = (150, 150)
u.ClipCursor((ctypes.c_long * 4)(100, 100, 200, 200))
m.m.position = (400, 400)
assert max(m.m.position) <= 200, "시험이 포인터를 가두지 못했다"
for _ in range(300):
    m.apply({"t": "move", "dx": 1, "dy": 1})
x, y = m.m.position
assert abs(x - y) <= 3 and x >= 440, ("작은 네모 안에 갇혔다", x, y)
u.ClipCursor((ctypes.c_long * 4)(100, 100, 200, 200))
assert inputlib.trapped() is None
time.sleep(1.1)
who = inputlib.trapped()
m.m.position = (400, 400)
assert who and m.m.position == (400, 400), ("갇힌 것을 풀지 못했다", who, m.m.position)
real, inputlib.admin = inputlib.admin, lambda: False  # 빌드 기계는 늘 관리자라 일반 권한인 척하고 창 살피기가 도는지만 본다
print("관리자", real(), "맨 앞 창", inputlib.blocked(), flush=True)
inputlib.admin = real
near()  # 와이파이가 없는 컴퓨터에서도 멈추지 않는다
got = []
hook = keyboard.Listener(win32_event_filter=lambda msg, d: got.append((d.vkCode, d.scanCode, msg)))
hook.start()
hook.wait()
inj = Injector()


def tap(*keys):
    for name, c, vk in keys:
        inj.apply({"t": "key", "name": name, "c": c, "vk": vk, "down": True})
    inj.release_all()


end = time.time() + 5
while not got:  # 갈고리가 걸리기 전에 넣은 글쇠는 보이지 않는다
    assert time.time() < end, "글쇠가 들어가지 않는다"
    tap((None, "a", 0x41))
    time.sleep(0.1)
time.sleep(0.5)
got.clear()
tap((None, "", 0x15), ("shift", "", None), (None, "R", 0x52))
time.sleep(1)
print(got)
assert [vk for vk, _, msg in got if msg == 0x100] == [0x15, 0xA0, 0x52]
print("key ok")
import media
b = media.battery()  # 시험 기계에는 배터리가 없을 수 있다
assert b is None or 0 <= b[0] <= 100 and type(b[1]) is bool, b
print("battery ok", b)
