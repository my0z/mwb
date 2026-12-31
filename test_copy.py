"""복사 붙여넣기를 진짜 client.run 과 Host.tick 으로 확인한다. 마우스와 클립보드와 화면만 가짜다"""
import argparse, asyncio, pathlib, queue, ssl, sys, tempfile, threading, time, types


class Mouse:
    position = (500, 500)


class Inj:
    def __init__(self):
        self.m = Mouse()

    def apply(self, d):
        pass

    release_all = lambda self: None


sys.modules["inputlib"] = types.SimpleNamespace(long_mm=lambda: 0, screen=lambda: (1000, 1000), leaving=lambda *a: True, near=lambda: None, Injector=Inj, edge_side=lambda x, y, w, h: None, enter_xy=lambda *a: (5, 5), fine_timer=lambda on: None, held=lambda: False, unclip=lambda: None, trapped=lambda: None, blocked=lambda: None)
sys.modules["pynput"] = types.SimpleNamespace(keyboard=types.SimpleNamespace(Key=str))
import pyperclip

CB, F, IMG, put, broken = [""], [], [None], [], [False]


def copy(t):
    if broken[0]:
        raise pyperclip.PyperclipException("다른 프로그램이 클립보드를 쓰는 중")
    CB[0] = t


pyperclip.paste, pyperclip.copy = lambda: CB[0], copy
from aiohttp import web

import client, clipimg, host, secure, server
from hub import Hub

clipimg.files, clipimg.get, clipimg.seq = lambda: list(F), lambda: IMG[0], lambda: None
clipimg.put_files, clipimg.put = lambda p: put.append([x.name for x in p]), lambda b: None
client.SCREEN = (1000, 1000)
server.INBOX = pathlib.Path(tempfile.mkdtemp())


def host_side():
    """호스트 화면 쪽. 메시지 하나가 실패해도 감시가 이어지고 같은 글을 다시 복사해도 나간다"""
    sent, again = [], []
    hub = types.SimpleNamespace(host="host", active="pad", cf=None, clip=lambda s, t: sent.append(t), clip_image=lambda s, b: sent.append("이미지"), uncopied=lambda s: None)
    root = types.SimpleNamespace(after=lambda ms, f: again.append(f), winfo_screenwidth=lambda: 1000, winfo_screenheight=lambda: 1000)
    h = host.Host.__new__(host.Host)
    h.__dict__.update(hub=hub, root=root, q=queue.Queue(), cw=clipimg.Watch(), local=False, odd=0.0, down=set(), sure=False, clip="", img=None, mine=[], last_clip=0.0, delay=10, cool=0, told=(1000, 1000), go=lambda c: None, toast=lambda t, ms: None)
    broken[0] = True
    h.q.put({"t": "clip", "text": "못 씀"})
    try:
        h.tick()
    except pyperclip.PyperclipException:
        pass
    broken[0] = False
    assert again, "클립보드 오류 한 번에 호스트 감시가 멈췄다"

    def tick(text, png=None):
        CB[0], IMG[0], h.last_clip = text, png, 0.0
        h.tick()

    tick("가")
    tick("", b"png")
    tick("가")
    tick("", b"png")
    assert sent[-4:] == ["가", "이미지", "가", "이미지"], sent
    CB[0], IMG[0] = "", None


async def main():
    h = Hub("K" * 16, "host")
    note = []
    h.host_cb, h.tmp = note.append, server.INBOX / server.SEND
    f = pathlib.Path(tempfile.mkdtemp(), "c")
    h.meta = {"ip": "x", "port": 1, "tls": 0, "fp": secure.self_cert(f)}
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(f)
    r = web.AppRunner(server.make_app(h))
    await r.setup()
    s = web.TCPSite(r, "127.0.0.1", 0, ssl_context=c)
    await s.start()
    a = argparse.Namespace(host="127.0.0.1", port=s._server.sockets[0].getsockname()[1] - 2, key="K" * 16, name="b", tls=True, state={}, status=lambda t: None)
    ended = []

    def work():
        try:
            asyncio.run(client.run(a))
        except Exception as e:
            ended.append(e)

    threading.Thread(target=work, daemon=True).start()

    async def till(f, what, t=6):
        end = time.time() + t
        while not (r := f()):
            assert time.time() < end and not ended, (what, ended, note[-3:])
            await h.hb()
            await asyncio.sleep(0.02)
        return r

    texts = lambda: [m["text"] for m in note if m["t"] == "clip"]
    await till(lambda: "b" in h.peers, "연결")
    await asyncio.sleep(0.4)
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "x.txt").write_text("x")
    (d / "폴더").mkdir()
    (d / "폴더" / "y").write_text("y")

    # 호스트에서 복사한 파일은 넘어갈 때 간다
    await h.copied("host", "h1", [str(d / "x.txt"), str(d / "폴더")])
    assert not put
    await h.switch("b")
    await till(lambda: put, "호스트에서 PC")
    assert put == [["x.txt", "폴더"]]

    # 마우스 위치를 한 번 못 읽어도 (잠금 화면) 감시가 이어진다
    Mouse.position = None
    await asyncio.sleep(0.5)
    Mouse.position = (500, 500)
    CB[0] = "가"
    await till(lambda: texts() == ["가"], "마우스 위치 오류 뒤 글 복사")

    # PC 에서 복사한 파일은 돌아올 때 오고 받은 zip 은 남지 않는다
    F[:] = [str(d / "폴더")]
    await till(lambda: h.cf and h.cf["src"] == "b", "복사 알림")
    await h.switch("host")
    m = await till(lambda: next((n for n in note if n["t"] == "clipfiles"), None), "PC 에서 호스트")
    assert [p.name for p in m["paths"]] == ["폴더"]
    left = list((server.INBOX / server.SEND).glob("clip-*/clip.zip"))
    assert len(left) == 1, left  # 호스트가 보낸 것 하나만 남는다

    # 파일을 복사한 뒤 아까와 같은 글을 다시 복사해도 나간다
    F.clear()
    CB[0] = "가"
    await till(lambda: texts() == ["가", "가"], "같은 글 다시 복사")
    assert h.cf is None

    # 클립보드가 막혀 있어도 연결이 끊기지 않는다
    broken[0] = True
    await h.clip("host", "나")
    await asyncio.sleep(0.4)
    broken[0] = False
    await h.clip("host", "다")
    await till(lambda: CB[0] == "다", "막힌 뒤 글 받기")

    # 복사한 기기가 나가면 복사해 둔 파일도 잊는다
    F[:] = [str(d / "x.txt")]
    await till(lambda: h.cf, "복사 알림 둘")
    await h.drop("b", h.peers["b"])
    assert h.cf is None

    # 다른 운영체제에서는 되고 윈도에서는 안 되는 이름도 저장한다
    b = argparse.Namespace(**{**vars(a), "name": "phone"})
    p = d / "x.txt"
    real, client.os.path.basename = client.os.path.basename, lambda q: "가:나?.txt"
    try:
        assert await client.send_file(b, str(p))
    finally:
        client.os.path.basename = real
    m = await till(lambda: next((n for n in note if n["t"] == "file"), None), "파일")
    assert m["name"] == "가_나_.txt" and (server.INBOX / m["name"]).read_text() == "x"
    print("copy ok", flush=True)
    server.os._exit(0)


host_side()
asyncio.run(main())
