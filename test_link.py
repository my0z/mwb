"""와이파이가 잠깐 멈칫해도 끊지 않고 진짜로 끊기면 빨리 알아채는지 진짜 client.run 과 호스트 서버로 본다"""
import argparse, asyncio, pathlib, ssl, sys, tempfile, threading, time, types


class Inj:
    m = types.SimpleNamespace(position=(500, 500))
    apply = lambda self, d: None
    release_all = lambda self: None


sys.modules["inputlib"] = types.SimpleNamespace(long_mm=lambda: 0, screen=None, leaving=lambda *a: True, near=lambda: None, trapped=lambda: None, blocked=lambda: None, Injector=Inj, edge_side=lambda *a: None, enter_xy=lambda *a: (5, 5))
import pyperclip

pyperclip.paste, pyperclip.copy = lambda: "", lambda t: None
from aiohttp import web

import client, clipimg, secure, server
from hub import Hub

clipimg.files, clipimg.get, client.SCREEN = lambda: [], lambda: None, (1000, 1000)
KEY = "K" * 16


async def main():
    hub, joins, went = Hub(KEY, "host"), [], []
    f = pathlib.Path(tempfile.mkdtemp(), "c")
    hub.meta = {"ip": "x", "port": 1, "tls": 0, "fp": secure.self_cert(f)}
    join, drop = hub.join, hub.drop

    async def joined(n, p):
        joins.append(n)
        await join(n, p)

    async def dropped(n, p):
        went.append((n, time.time()))
        await drop(n, p)

    hub.join, hub.drop = joined, dropped
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(f)
    run = web.AppRunner(server.make_app(hub))
    await run.setup()
    site = web.TCPSite(run, "127.0.0.1", 0, ssl_context=ctx)
    await site.start()
    real = site._server.sockets[0].getsockname()[1]
    flow = asyncio.Event()  # 꺼 두면 회선이 멈춘다
    flow.set()

    async def pipe(r, w):
        try:
            while b := await r.read(65536):
                await flow.wait()
                w.write(b)
                await w.drain()
        except OSError:
            pass
        w.close()

    async def line(r, w):
        r2, w2 = await asyncio.open_connection("127.0.0.1", real)
        await asyncio.gather(pipe(r, w2), pipe(r2, w))

    proxy = await asyncio.start_server(line, "127.0.0.1", 0)
    port = proxy.sockets[0].getsockname()[1] - 2
    lost = []

    def pc():
        a = argparse.Namespace(host="127.0.0.1", port=port, key=KEY, name="pc", tls=True, state={}, status=lambda t: None)
        while not lost or lost[0] == 0:
            try:
                asyncio.run(client.run(a))
            except Exception:
                pass
            if lost:
                lost[0] = time.time()
            time.sleep(0.2)

    async def beat():
        while True:
            await asyncio.sleep(1)
            await hub.hb()

    keep = asyncio.create_task(beat())
    threading.Thread(target=pc, daemon=True).start()
    while "pc" not in hub.peers:
        await asyncio.sleep(0.05)
    wide = hub.size["pc"]
    client.SCREEN = (1000, 2000)  # 화면을 세우면 다시 붙지 않고도 배치가 따라온다
    await asyncio.sleep(1)
    assert hub.size["pc"][0] < hub.size["pc"][1] and hub.size["pc"] != wide, (wide, hub.size)
    for i in range(4):  # 2.5초씩 멈칫한다
        await asyncio.sleep(1.3)
        flow.clear()
        await asyncio.sleep(2.5)
        flow.set()
    await asyncio.sleep(1)
    print("붙은 횟수", len(joins), "끊긴 횟수", len(went), flush=True)
    assert len(joins) == 1 and not went, "잠깐 멈칫한 것으로 끊었다"
    # 한 기기의 보내기가 막혀도 다른 기기는 신호를 계속 받는다
    stuck = types.SimpleNamespace(send_str=lambda s: asyncio.Event().wait())
    hub.peers = {"막힘": types.SimpleNamespace(ws=stuck, beat=None), **hub.peers}
    await asyncio.sleep(7)
    del hub.peers["막힘"]
    assert len(joins) == 1 and not went, "한 기기가 막히자 다른 기기가 끊겼다"
    lost.append(0)
    t = time.time()
    flow.clear()  # 완전히 끊긴 경우
    while not went or not lost[0]:
        assert time.time() < t + 9, f"끊긴 것을 늦게 알아챈다 호스트 {went} PC {lost}"
        await asyncio.sleep(0.05)
    print(f"끊김 감지 호스트 {went[0][1] - t:.1f}초 PC {lost[0] - t:.1f}초")
    keep.cancel()


asyncio.run(main())
print("link ok")
