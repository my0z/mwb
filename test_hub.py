import asyncio, json
from hub import Hub, Peer


class Fake:
    def __init__(self):
        self.out = []

    async def send_str(self, s):
        self.out.append(json.loads(s))

    async def close(self):
        pass


def msgs(f, t):
    return [m for m in f.out if m["t"] == t]


async def main():
    h = Hub("k", "pc")
    got = []
    h.host_cb = got.append
    f = {n: Fake() for n in "abcd"}
    for n in "abcd":
        await h.join(n, Peer(f[n], "tablet"))
    assert h.pos == {"pc": (0, 0), "a": (1, 0), "b": (0, 1), "c": (0, -1), "d": (-1, 0)}, h.pos
    # 위아래 양옆
    await h.edge("pc", "right", 0.4)
    assert h.active == "a" and msgs(f["a"], "enter")[-1] == {"t": "enter", "side": "left", "p": 0.4, "y": 0.4}
    await h.edge("a", "left", 0.5)
    await h.edge("pc", "down", 0.3)
    assert h.active == "b" and msgs(f["b"], "enter")[-1]["side"] == "up"
    # 옆의 옆 (사이가 비어도 건너뜀)
    await h.set_pos("d", -3, 0)
    await h.edge("b", "up", 0.5)
    await h.edge("pc", "left", 0.5)
    assert h.active == "d", h.active
    await h.edge("d", "left", 0.5)
    assert h.active == "d"  # 끝 순환 꺼짐
    await h.set_option("wrap", True)
    await h.edge("d", "left", 0.5)
    assert h.active == "a"  # 반대쪽 끝으로 순환
    await h.edge("b", "up", 0.5)  # 활성 아닌 기기의 요청은 무시
    assert h.active == "a"
    # 겹쳐 놓아도 된다
    await h.set_pos("a", 0, 1)
    assert h.pos["a"] == (0, 1) and h.pos["b"] == (0, 1)
    # 접속 끊김
    await h.switch("c")
    await h.drop("c", h.peers["c"])
    assert h.active == "pc" and "c" in h.pos
    await h.forget("a")  # 접속 중이면 못 지운다
    assert "a" in h.pos
    await h.forget("c")
    assert "c" not in h.pos
    await h.rotate_key("new", [])
    assert h.key == "new"
    await h.clip("a", "hi")
    assert got[-1] == {"t": "clip", "text": "hi"}
    print("ok")


asyncio.run(main())


async def extra():
    import pathlib, tempfile
    h = Hub("k", "pc")
    h.meta = {"ip": "1.2.3.4", "port": 24800, "tls": False}
    got = []
    h.host_cb = got.append
    a, t = Fake(), Fake()
    await h.join("a", Peer(a, "pc"))
    await h.join("t", Peer(t, "tablet"))
    p = pathlib.Path(tempfile.mkdtemp()) / "한 글.txt"
    p.write_text("x")
    tok = h.add_share(p)
    assert h.url(tok) == f"http://1.2.3.4:24800/f/{tok}/%ED%95%9C%20%EA%B8%80.txt", h.url(tok)
    h.public = "https://x.trycloudflare.com"
    assert h.url(tok).startswith("https://x.trycloudflare.com/f/")
    await h.clip_image("a", "AAAA")
    assert got[-1] == {"t": "clipimg", "png": "AAAA"} and not msgs(a, "clipimg") and not msgs(t, "clipimg")
    await h.clip_image("pc", "BBBB")
    assert msgs(a, "clipimg") and not msgs(t, "clipimg")  # 태블릿에는 이미지를 보내지 않는다
    await h.set_option("clipboard", False)
    await h.clip("", "link", force=True)
    assert msgs(a, "clip") and msgs(t, "clip")
    print("extra ok")


asyncio.run(extra())

# 이동 합치기: 느린 기기에서도 총 이동량이 같고 버튼 순서가 지켜진다
import asyncio as _a
class _W:
    def __init__(s): s.out = []
    async def send_str(s, t):
        await _a.sleep(0.01); s.out.append(json.loads(t))
async def _mv():
    h = Hub("k", "H"); w = _W(); h.peers["t"] = Peer(w); h.pos["t"] = (1, 0); h.active = "t"
    for _ in range(50): await h.forward({"t": "move", "dx": 1, "dy": 2})
    await h.forward({"t": "btn", "b": 1, "down": True})
    await _a.sleep(0.1)
    mv = [m for m in w.out if m["t"] == "move"]
    assert sum(m["dx"] for m in mv) == 50 and sum(m["dy"] for m in mv) == 100 and len(mv) < 50
    i = [m["t"] for m in w.out].index("btn")
    assert sum(m["dx"] for m in w.out[:i] if m["t"] == "move") == 50  # 버튼 앞에 이동이 모두 나간다
_a.run(_mv())
print("move ok")

async def _sp():
    h = Hub("k", "H"); w = _W(); h.peers["t"] = Peer(w); h.pos["t"] = (1, 0); h.active = "t"
    h.speeds["t"] = 1.5
    for _ in range(10): await h.forward({"t": "move", "dx": 1, "dy": 1})
    await _a.sleep(0.2)
    assert sum(m["dx"] for m in w.out if m["t"] == "move") == 15  # 소수 나머지까지 정확히
    got = []; h.host_cb = got.append
    h.speed(True); assert h.speeds["t"] == 1.88 and got[0]["t"] == "speed"
    h.set_speed("t", 9); assert h.speeds["t"] == 4.0
    h.set_speed("t", 0.5); w.out.clear()
    for _ in range(10): await h.forward({"t": "move", "dx": 1, "dy": 1})
    await _a.sleep(0.2)
    assert sum(m["dx"] for m in w.out if m["t"] == "move") == 5

    async def roll(k, *dys, kind="pc"):
        h.peers["t"].kind, h.peers["t"].roll = kind, 0.0
        h.set_speed("t", k, True); w.out.clear()
        for dy in dys: await h.forward({"t": "scroll", "dy": dy})
        return [m["dy"] for m in w.out if m["t"] == "scroll"]
    assert await roll(1, 1, -1) == [1, -1]
    assert await roll(0.5, 1, 1, 1, 1) == [1, 1]  # 윈도에는 한 칸 단위로만 보낸다
    assert await roll(1.5, -1, -1) == [-1, -2]
    assert await roll(0.5, 1, -1, -1) == [-1]  # 방향을 바꾸면 남은 것은 버린다
    assert await roll(1, *[0.1] * 20) == [1, 1]  # 터치패드처럼 잘게 와도 총량이 같다
    assert await roll(0.5, 1, 1, kind="tablet") == [0.5, 0.5]
    del h.peers["t"]; h.active = "H"
    await h.forget("t"); assert "t" not in h.speeds and "t" not in h.wheels  # 지웠다 다시 연결하면 처음 속도로 시작한다
_a.run(_sp())
print("speed ok")


async def _geo():
    # 태블릿(호스트)이 가로 2칸 그 아래에 폰과 PC가 나란히
    h = Hub("k", "tab"); fa, fb = Fake(), Fake()
    await h.join("phone", Peer(fa, "phone")); await h.join("pc", Peer(fb, "pc"))
    await h.set_rect("tab", 0, 0, 2, 1); await h.set_rect("phone", 0, 1, 1, 1); await h.set_rect("pc", 1, 1, 1, 1)
    await h.edge("tab", "down", 0.25)
    assert h.active == "phone" and abs(msgs(fa, "enter")[-1]["p"] - 0.5) < 1e-9
    await h.edge("phone", "up", 0.5)
    await h.edge("tab", "down", 0.75)
    assert h.active == "pc" and abs(msgs(fb, "enter")[-1]["p"] - 0.5) < 1e-9
    await h.edge("pc", "up", 0.5)  # PC 가운데는 태블릿의 3/4 지점
    assert h.active == "tab"
    await h.set_rect("pc", 1, 1, 0.5, 0.5)  # 크기 조절 0.25 단위
    assert h.size["pc"] == (0.5, 0.5)
    await h.set_rect("pc", 1.1, 1, 99, 0)
    assert h.pos["pc"] == (1.0, 1) and h.size["pc"] == (8.0, 0.25)
_a.run(_geo())
print("geo ok")

async def _dead():
    h = Hub("k", "pc"); f = Fake()
    await h.join("a", Peer(f, "pc"))
    await h.edge("pc", "right", 0.01)  # 맞닿은 경계는 모서리 끝까지 전환된다
    assert h.active == "a"
    await h.set_option("wrap", True)
    await h.edge("a", "right", 0.99)  # 바깥 가장자리에서 이어 붙이기는 모서리가 막힌다
    assert h.active == "a"
    await h.edge("a", "right", 0.5)
    assert h.active == "pc"
_a.run(_dead())


async def _top():
    """맨 위로 올렸을 때 아래나 옆에 있는 폰으로 가지 않는다"""
    h = Hub("k", "pc"); f = Fake()
    await h.join("phone", Peer(f, "phone"))
    await h.set_option("wrap", True)
    for x, y in (0, 1), (1, -0.25), (-1, -0.5), (1, 1):
        await h.set_rect("phone", x, y, 1, 1)
        await h.edge("pc", "up", 0.5)
        assert h.active == "pc", (x, y)
    await h.set_rect("phone", 0, -1, 1, 1)  # 진짜 위에 있으면 그 밑에서 이어진다
    await h.edge("pc", "up", 0.5)
    assert h.active == "phone" and msgs(f, "enter")[-1]["side"] == "down"
_a.run(_top())
print("dead ok")

async def _pres():
    h = Hub("k", "pc"); h.grace = 0.05; near = [False]; h.alive = lambda ip: near[0]
    got = []; h.host_cb = lambda m: got.append(m) if m["t"] == "presence" else None
    pc, ph = Fake(), Fake()
    await h.join("a", Peer(pc, "pc"))
    pe = Peer(ph, "tablet", phone=True)
    await h.join("phone", pe)
    assert got == [{"t": "presence", "home": True, "sleep": True}] and msgs(pc, "presence")[-1]["home"] is True
    await h.drop("phone", pe)
    await _a.sleep(0.01)
    await h.join("phone", pe)  # 유예 안에 돌아오면 떠난 것으로 치지 않는다
    await _a.sleep(0.4)
    assert len(got) == 1
    await h.drop("phone", pe)
    await _a.sleep(0.4)
    assert got[-1] == {"t": "presence", "home": False, "sleep": True} and msgs(pc, "presence")[-1]["home"] is False
    b = Fake(); await h.join("b", Peer(b, "pc"))
    assert not msgs(b, "presence")  # 나가 있는 동안 직접 켠 PC 는 재우지 않는다
    # 고른 폰만 본다 집에 두는 폰은 공유 기기라 함께 잔다
    ph2 = Fake(); await h.join("집폰", Peer(ph2, "tablet", phone=True)); await h.join("phone", pe)
    await h.set_main("phone")
    await h.join("b", Peer(b, "pc"))
    assert msgs(b, "presence")[-1]["home"] is True  # 자다 깨어 다시 붙으면 돌아온 것을 안다
    near[0] = True
    await h.drop("phone", pe); await _a.sleep(0.5)
    assert h.home is True  # 앱만 끊기고 네트워크에는 있다
    near[0] = False; await _a.sleep(0.5)
    assert h.home is False and msgs(ph2, "presence")[-1] == {"t": "presence", "home": False, "sleep": True}
    await h.set_option("sleep", False); await h.join("phone", pe); await h.drop("phone", pe); await _a.sleep(0.5)
    assert msgs(b, "presence")[-1]["sleep"] is False
    import hub as _hub, shutil as _sh
    assert not _sh.which("ping") or _hub.alive("127.0.0.1")
    assert not _hub.alive("") and not _hub.alive("no.such.host.invalid")

    import media, types, threading
    real = media.sys, media.last_input, media.suspend
    use, said, slept = [1], [], []
    media.sys, media.last_input, media.suspend = types.SimpleNamespace(platform="win32"), lambda: use[0], lambda: slept.append(1)
    media.nap(said.append, 0.05)
    assert slept == [1] and len(said) == 1 and media.napped == [True]
    media.napped[0] = False
    threading.Timer(0.3, lambda: use.__setitem__(0, 2)).start(); media.nap(said.append, 0.2)
    assert slept == [1]  # 그사이 PC 를 쓰면 재우지 않는다
    threading.Timer(0.3, media.resume).start(); media.nap(said.append, 0.2)
    assert slept == [1]  # 폰이 돌아와도 재우지 않는다
    media.sys, media.last_input, media.suspend = real
    if media.sys.platform == "win32":
        assert media.last_input() >= 0
_a.run(_pres())
print("presence ok")

async def _wake():
    h = Hub("k", "pc"); sent = []; h.magic = lambda m, ip: sent.append(m); h.rounds = (0, 0.05, 0.05)
    a, t, p = Fake(), Fake(), Fake()
    h.macs = {"off": "00:11:22:33:44:55", "a": "00:11:22:33:44:66", "지운 기기": "00:11:22:33:44:77", "pc": "00:11:22:33:44:88"}
    h.pos["off"] = (3, 0); h.main = "phone"
    await h.join("a", Peer(a, "pc")); await h.join("phone", Peer(p, "tablet", phone=True))
    assert not msgs(a, "wakeup")
    h.rouse(); await _a.sleep(0.03)
    await h.join("t", Peer(t, "tablet")); await h.join("t", Peer(t, "tablet"))  # 늦게 붙어도 켜고 다시 붙었다고 또 켜지 않는다
    await _a.sleep(0.4)
    assert sent == [["00:11:22:33:44:55"]] * 3, sent  # 배치에 있고 꺼진 PC 만 깨운다
    assert len(msgs(a, "wakeup")) == len(msgs(t, "wakeup")) == 1 and not msgs(p, "wakeup")
    b = Fake(); await h.join("b", Peer(b, "pc")); assert not msgs(b, "wakeup")  # 평소에 붙는 기기는 건드리지 않는다
    h.set["wake"] = False; h.rouse(); await _a.sleep(0.05); assert len(sent) == 3
    assert [h.woke(1, 5), h.woke(1, 6), h.woke(900, 6), h.woke(1, 6), h.woke(1, 7), h.woke(1, 8)] == [False] * 4 + [True, False]
    import hub as _hub, socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); s.settimeout(2)
    class S(socket.socket):
        def sendto(self, d, to): return super().sendto(d, s.getsockname())
    real, _hub.socket.socket = socket.socket, S
    try: _hub.magic(["00:11:22:33:44:55"], "127.0.0.1")
    finally: _hub.socket.socket = real
    assert s.recv(200) == b"\xff" * 6 + bytes([0, 0x11, 0x22, 0x33, 0x44, 0x55]) * 16
    s.close(); _hub.magic(["00:11:22:33:44:55"], "256.1.1.1")  # 네트워크가 없어도 멈추지 않는다
_a.run(_wake())
print("wake ok")

async def _hop():
    h = Hub("k", "pc"); h.host_cb = lambda m: None
    class Slow(Fake):
        async def send_str(self, s):
            await super().send_str(s)
            if "leave" in s: await _a.sleep(0.3)
    a, b = Slow(), Fake()
    await h.join("a", Peer(a, "pc")); await h.join("b", Peer(b, "pc")); await h.switch("a")
    t = _a.ensure_future(h.switch("b")); await _a.sleep(0.05)
    assert msgs(b, "enter") and h.active == "b"  # 느린 기기에서 떠나도 바로 들어간다
    await h.forward({"t": "move", "dx": 5, "dy": 0}); await _a.sleep(0.02)
    assert msgs(b, "move") and msgs(a, "near") and [m["t"] for m in b.out if m["t"] in ("enter", "move")] == ["enter", "move"]
    await t
_a.run(_hop())
print("hop ok")

async def _ver():
    h = Hub("k", "pc"); got = []; h.host_cb = lambda m: got.append(m)
    await h.join("a", Peer(Fake(), "pc", ver=5))
    await h.join("a", Peer(Fake(), "pc", ver=5))
    assert not [m for m in got if m["t"] == "upgraded"]
    await h.join("a", Peer(Fake(), "pc", ver=7))
    assert [m for m in got if m["t"] == "upgraded"] == [{"t": "upgraded", "n": "a", "v": 7}]
    assert h.state()["machines"]["a"]["ver"] == 7
_a.run(_ver())

async def _bat():
    h = Hub("k", "pc"); got = []; h.host_cb = lambda m: got.append(m)
    p = Peer(Fake(), "tablet")
    await h.join("a", p)
    low = lambda: [m["v"] for m in got if m["t"] == "low"]
    for v in (50, False), (15, False), (14, False), (14, True), (30, True), (12, False):
        await h.battery("a", v)
    await h.battery("a", None)
    await h.battery("pc", (5, False))
    assert low() == [15, 12] and h.state()["machines"]["a"]["bat"] == (12, False), got
    await h.drop("a", p)
    assert h.state()["machines"]["a"]["bat"] is None
_a.run(_bat())
print("bat ok")
print("ver ok")

async def _ko():
    async def typed(keys, ko=True):
        """글쇠를 보내고 기기가 하는 대로 글을 만든다. < 는 지우기 ^ 는 한영"""
        h = Hub("k", "pc"); f = Fake(); await h.join("t", Peer(f, "tablet", ko=ko)); h.active = "t"; n, out = len(f.out), ""
        for x in keys:
            await h.forward({"t": "key", "name": None, "c": "" if x in "<^" else x, "vk": 0x15 if x == "^" else 1, "k": "BackSpace" if x == "<" else x, "down": True})
        for m in f.out[n:]:
            m = m if isinstance(m, dict) else json.loads(m)
            if m["t"] == "key":
                if m.get("del"): assert out.endswith(m["del"]), (out, m); out = out[:-len(m["del"])]
                out = out + m["c"] if m["c"] else out[:-1] if m["k"] == "BackSpace" else out
        return out
    for k, want in (("^dkssudgktpdy", "안녕하세요"), ("^Rhc", "꽃"), ("^ekfrdl aksgdk", "닭이 많아"), ("^rkqtdl", "값이"), ("^rkqtl", "갑시"), ("^dhksfy", "완료"), ("^dmltk", "의사"),
                    ("^zzzz", "ㅋㅋㅋㅋ"), ("^bb", "ㅠㅠ"), ("^dksl<<<k", "ㅏ"), ("^dkssud<<<", "안"), ("^gks^ok", "한ok"), ("^rk1sk", "가1나"), ("^AkS", "만"), ("abR", "abR"), ("^dOdP", "얘예")):
        assert await typed(k) == want, (k, await typed(k), want)
    assert await typed("^rk", ko=False) == "rk"  # 윈도와 옛 앱에는 글쇠를 그대로 보낸다
_a.run(_ko())
print("ko ok")

import hmac as _h, hashlib as _hl
async def _find():
    import server
    h = Hub("k", "pc"); h.meta.update(ip="1.2.3.4", port=24800)
    got = []
    p = server.Pair(h)
    class T:
        def sendto(self, d, a): got.append(json.loads(d))
    p.t = T()
    n = "abcd"
    p.datagram_received(f"MWB!{n} {_h.new(b'k', n.encode(), _hl.sha256).hexdigest()}".encode(), ("x", 1))
    p.datagram_received(f"MWB!{n} {'0' * 64}".encode(), ("x", 1))
    p.datagram_received(b"MWB?", ("x", 1))  # 허용 시간이 아니면 키를 주지 않는다
    assert len(got) == 1 and got[0]["ip"] == "1.2.3.4" and got[0]["mac"] == _h.new(b'k', b'MWB-reply|abcd|1.2.3.4|24800', _hl.sha256).hexdigest()
_a.run(_find())
print("find ok")
