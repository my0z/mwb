"""암호화 접속과 파일 전송과 새 기기 연결을 실제 서버를 띄워 확인한다. 중간에 기록기를 두어 보안 키가 새지 않는지도 본다"""
import argparse, asyncio, os, pathlib, ssl, sys, tempfile, time, types, zipfile
import aiohttp, yarl
from aiohttp import web

sys.modules.setdefault("inputlib", types.SimpleNamespace(long_mm=lambda: 0, screen=None, leaving=lambda *a: True, near=lambda: None, trapped=lambda: None, blocked=lambda: None, Injector=None, edge_side=None, enter_xy=None))  # 화면 없는 곳에서도 돌게 한다
import client, folder, secure, server
from hub import Hub

KEY = "SecretKey1234567"
server.INBOX = pathlib.Path(tempfile.mkdtemp())
keep = []  # 중계 서버가 도중에 치워지지 않게 붙잡아 둔다
wire = bytearray()  # 엿듣는 사람이 보는 모든 바이트


async def tap(rport):
    async def pipe(r, w):
        try:
            while d := await r.read(65536):
                wire.extend(d)
                w.write(d)
                await w.drain()
        except ConnectionError:
            pass
        w.close()

    async def on(r, w):
        r2, w2 = await asyncio.open_connection("127.0.0.1", rport)
        await asyncio.gather(pipe(r, w2), pipe(r2, w))

    s = await asyncio.start_server(on, "127.0.0.1", 0)
    keep.append(s)
    return s.sockets[0].getsockname()[1]


async def join(s, a, name, **kw):
    raw = await s.ws_connect(f"http://127.0.0.1:{a.port}/ws")
    ws = await client.shake(raw, a)
    await ws.send_json({"t": "hello", "name": name, "kind": "pc", "w": 1, "h": 1, **kw})
    return raw, ws


async def until(raw, ws, t):
    while True:
        d = ws.read((await raw.receive(timeout=3)).data)
        if d["t"] == t:
            return d


def tls_ctx():
    f = pathlib.Path(tempfile.mkdtemp(), "c.pem")
    fp = secure.self_cert(f)
    assert secure.self_cert(f) == fp and (os.name == "nt" or f.stat().st_mode & 0o77 == 0)  # 다시 켜도 같은 인증서를 쓴다
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(f)
    return c, fp


async def join_files(s, b):
    base, pin = client.site(b)
    raw = await s.ws_connect(base + "/ws", ssl=pin)
    ws = await client.shake(raw, b)
    await ws.send_json({"t": "hello", "name": "f", "files": True, "share": True})
    await until(raw, ws, "ready")
    return raw, ws


async def https(hub, run, a):
    ctx, hub.meta["fp"] = tls_ctx()
    site = web.TCPSite(run, "127.0.0.1", 0, ssl_context=ctx)
    await site.start()
    port = hub.meta["tls"] = site._server.sockets[0].getsockname()[1]
    b = argparse.Namespace(**{**vars(a), "port": port - 2, "tls": True, "fp": None})
    async with aiohttp.ClientSession() as s:
        async def enter(p, name):
            base, ssl_ = client.site(p)
            raw = await s.ws_connect(base + "/ws", ssl=ssl_)
            ws = await client.shake(raw, p)
            await ws.send_json({"t": "hello", "name": name, "kind": "pc", "fetch": True})
            await until(raw, ws, "ready")
            return raw, ws

        raw, ws = await enter(b, "t")
        assert b.fp == hub.meta["fp"]
        # 이미지는 다른 연결로 받아 간다 http 로는 주지 않는다
        await hub.clip_image("host", "UE5H")
        k = (await until(raw, ws, "clipget"))["k"]
        base, pin = client.site(b)
        assert await (await s.get(f"{base}/clip/{k}", ssl=pin)).read() == b"PNG"
        assert (await s.get(f"{base}/clip/x", ssl=pin)).status == 404
        assert (await s.get(f"http://127.0.0.1:{a.port}/clip/{k}")).status == 404
        await client.send_image(b, b"PNG2")
        # 보내는 중에 다른 기기가 동시에 받는다
        raw, ws = await join_files(s, b)
        inbox, server.INBOX = server.INBOX, pathlib.Path(tempfile.mkdtemp())
        base, pin = client.site(b)
        for whole in (True, False):
            tk = await (await s.get(base + "/ticket", ssl=pin)).json()
            pr, pc = secure.keypair()
            fr = list(secure.frames(secure.file_key(KEY, secure.shared(pr, tk["p"]), tk["n"], tk["p"], pc), {"k": "file", "name": "가 나%.txt", "from": "x"}, [b"one", b"two"]))
            go = asyncio.Event()

            async def body():
                yield b"".join(fr[:2])
                await go.wait()
                if not whole:
                    raise ConnectionError  # 보내다 끊긴다
                yield b"".join(fr[2:])

            up = asyncio.ensure_future(s.post(base + "/box", params={"n": tk["n"], "p": pc}, data=body(), ssl=pin))
            m = await until(raw, ws, "file")
            async with s.get(yarl.URL(base + m["p"], encoded=True), ssl=pin) as r:
                assert await r.content.readexactly(3) == b"one" and not up.done()  # 아직 보내는 중인데 먼저 받았다
                go.set()
                try:
                    assert await r.read() == b"two" and whole
                except aiohttp.ClientError:
                    assert not whole  # 잘린 파일을 다 받은 것으로 여기지 않는다
            await asyncio.gather(up, return_exceptions=True)
            while hub.live:
                await asyncio.sleep(0.01)
            assert [f.name for f in server.INBOX.iterdir()] == ["가 나%.txt"]
        # 꺼져 있던 기기는 다시 붙을 때 한 번만 받는다
        late = pathlib.Path(tempfile.mkdtemp(), "늦게.txt")
        late.write_bytes(b"late")
        await raw.close()
        while "f" in hub.peers:
            await asyncio.sleep(0.01)
        await hub.offer(late)
        raw, ws = await join_files(s, b)
        m = await until(raw, ws, "file")
        assert (await client.get_file(b, m, lambda t: None)).read_bytes() == b"late" and not hub.wait["f"]
        old = server.INBOX / ("0" * 16 + ".part")
        old.write_bytes(b"")
        (server.INBOX / "my.part").write_bytes(b"")
        server.sweep()
        assert not old.exists() and (server.INBOX / "my.part").exists()
        # 폴더는 폴더로 도착한다: 호스트에서 보낼 때와 다른 기기에서 보낼 때
        top = pathlib.Path(tempfile.mkdtemp(), "내 폴더")
        (top / "안" / "빈 폴더").mkdir(parents=True)
        (top / "a.txt").write_bytes(b"a")
        (top / "안" / "큰.bin").write_bytes(big_ := bytes(range(256)) * 9000)
        (top / "밖").symlink_to("/etc")

        def same(d):
            return (sorted(p.relative_to(d).as_posix() for p in d.rglob("*")) == ["a.txt", "안", "안/빈 폴더", "안/큰.bin"]
                    and (d / "안" / "큰.bin").read_bytes() == big_)

        box_, server.INBOX = server.INBOX, pathlib.Path(tempfile.mkdtemp())
        hub.tmp = server.INBOX / server.SEND
        await hub.offer(top)
        m = await until(raw, ws, "file")
        assert m["dir"] and same(await client.get_file(b, m, lambda t: None))
        up = asyncio.ensure_future(client.send_file(b, top))
        m = await until(raw, ws, "file")
        assert await up and same(await client.get_file(b, m, lambda t: None))
        while hub.live or len([p for p in server.INBOX.iterdir() if p.name != server.SEND]) < 3:  # 둘은 기기가 하나는 호스트가 풀었다
            await asyncio.sleep(0.01)
        assert all(same(p) for p in server.INBOX.iterdir() if p.name != server.SEND)
        # 고른 기기에만 간다. 없는 기기를 고르면 모두에게 가지 않고 거절된다
        note = []
        hub.host_cb = note.append
        one = argparse.Namespace(**{**vars(b), "name": "g", "to": ["f"]})
        before = set(server.INBOX.iterdir())
        assert await client.send_file(one, top / "a.txt")
        m = await until(raw, ws, "file")
        while hub.live:
            await asyncio.sleep(0.01)
        assert m["name"] == "a.txt" and set(server.INBOX.iterdir()) == before and not note
        one.to = ["없음"]
        assert not await client.send_file(one, top / "a.txt")
        # 호스트에서 복사한 파일은 마우스가 넘어간 PC 에만 간다
        (top / "안" / "a.txt").write_bytes(b"b")
        await hub.copied("host", "id1", [str(top / "a.txt"), str(top / "안"), str(top / "안" / "a.txt")])
        await hub.pull("f", True)  # 조종 중이 아닌 기기가 달라고 해도 주지 않는다
        assert not hub.got
        await hub.switch("f")
        m = await until(raw, ws, "file")
        got = await client.get_file(b, m, lambda t: None)
        assert m["clip"] == "id1" and [p.name for p in got] == ["a-1.txt", "a.txt", "안"] and (got[0]).read_bytes() == b"b"
        # 다른 기기에서 복사한 파일은 호스트로 돌아올 때 달라고 하고 호스트 클립보드에 들어간다
        await ws.send_json({"t": "copied", "id": "id2"})
        while hub.cf["id"] != "id2":
            await asyncio.sleep(0.01)
        await hub.switch("host")
        m = await until(raw, ws, "want")
        me = argparse.Namespace(**{**vars(b), "name": "f"})
        assert await client.give(me, [str(top / "a.txt")], m)
        while not any(n["t"] == "clipfiles" for n in note):
            await asyncio.sleep(0.01)
        n = note[-1]
        assert n["id"] == "id2" and [p.name for p in n["paths"]] == ["a.txt"] and set(server.INBOX.iterdir()) == before
        # 그사이 다른 것을 복사했으면 받지 않는다
        await hub.clip("host", "글")
        assert hub.cf is None and not await client.give(me, [str(top / "a.txt")], m)
        hub.host_cb = lambda m: None
        bad = server.INBOX / "x.zip"
        for name, how in (("../../bad", zipfile.ZIP_STORED), ("d/bomb", zipfile.ZIP_DEFLATED)):
            with zipfile.ZipFile(bad, "w", how) as z:
                z.writestr(name, b"0" * 9)
            try:
                folder.unpack(bad, server.INBOX)
            except zipfile.BadZipFile:
                assert how == zipfile.ZIP_DEFLATED
        # 두 항목이 같은 데이터를 가리키게 고친 zip
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("d/a", b"0" * 5000)
            i = z.infolist()[0]
            z.filelist += [i] * 3
        try:
            folder.unpack(bad, server.INBOX)
            raise SystemExit("겹친 zip 을 풀었다")
        except zipfile.BadZipFile as e:
            assert str(e) == "폴더 형식", e
        assert not (server.INBOX.parent / "bad").exists() and not list(server.INBOX.glob("d*"))
        server.INBOX = box_
        # 받는 프로그램으로 저장까지
        big = pathlib.Path(tempfile.mkdtemp(), "큰 파일.bin")
        big.write_bytes(body_ := bytes(range(256)) * 20000)
        await hub.offer(big)
        m = await until(raw, ws, "file")
        dest = await client.get_file(b, m, lambda t: None)
        assert dest.name == big.name and dest.read_bytes() == body_
        assert folder.safe_name("../a\\b:c") == "_a_b_c" and folder.safe_name("NUL.txt") == "_NUL.txt"
        server.INBOX = inbox
        # 인증서를 확인하지 않은 접속에는 이미지 주소를 주지 않는다
        raw = await s.ws_connect(f"https://127.0.0.1:{port}/ws", ssl=False)
        pr, pc = secure.keypair()
        await raw.send_json({"t": "hi", "n": "1", "p": pc})
        d = await raw.receive_json()
        ws = secure.Channel(raw, secure.session(KEY, secure.shared(pr, d["p"]), "1", pc, d["n"], d["p"], False))
        await ws.send_json({"t": "hello", "name": "u", "fetch": True})
        await until(raw, ws, "ready")
        assert not hub.peers["u"].fetch
        # 다른 인증서를 내미는 중간자: 같은 허브라 키까지 알아도 지문이 달라 거절된다
        fake = web.TCPSite(run, "127.0.0.1", 0, ssl_context=tls_ctx()[0])
        await fake.start()
        m = argparse.Namespace(**{**vars(b), "port": fake._server.sockets[0].getsockname()[1] - 2, "fp": None})
        try:
            await enter(m, "m")
            raise SystemExit("가짜 인증서를 받아들였다")
        except client.Denied:
            pass
        m.fp = b.fp
        try:
            await client.send_image(m, b"x")
            raise SystemExit("지문이 다른데 보냈다")
        except aiohttp.ServerFingerprintMismatch:
            pass
        # 같은 네트워크의 브라우저는 https 로 넘긴다 외부 터널과 이 컴퓨터는 그대로 둔다
        server.loopback, keep_ = lambda r: False, server.loopback
        r = await s.get(f"http://127.0.0.1:{a.port}/f/a/b%20c", allow_redirects=False)
        assert r.status == 307 and r.headers["Location"] == f"https://127.0.0.1:{port}/f/a/b%20c", r.headers
        assert (await s.get(f"http://127.0.0.1:{a.port}/f/a/b", allow_redirects=False, headers={"Cf-Connecting-Ip": "1.1.1.1"})).status == 404
        server.loopback = keep_
        hub.pair_until, hub.ask = time.time() + 60, lambda n, c, cb: cb(True)
        hub.pair_tries = 5
        assert await client.pair("127.0.0.1", 1, "p", str, port) == KEY


async def main():
    hub = Hub(KEY, "host")
    hub.meta = {"ip": "127.0.0.1", "port": 1}
    heard = []
    hub.host_cb = heard.append
    run = web.AppRunner(server.make_app(hub))
    await run.setup()
    site = web.TCPSite(run, "127.0.0.1", 0)
    await site.start()
    real = site._server.sockets[0].getsockname()[1]
    a = argparse.Namespace(host="127.0.0.1", port=await tap(real), key=KEY, name="a", tls=False, cafile=None)
    async with aiohttp.ClientSession() as s:
        # 접속과 양방향 암호화
        raw, ws = await join(s, a, "a", ver=3)
        assert (await until(raw, ws, "ready"))["name"] == "a"
        await ws.send_json({"t": "clip", "text": "비밀번호 hunter2"})
        await asyncio.sleep(0.1)
        assert heard[-1]["text"] == "비밀번호 hunter2"
        await asyncio.gather(*(hub.send("a", {"t": "x", "i": i}) for i in range(300)))  # 동시에 보내도 번호가 어긋나지 않는다
        await until(raw, ws, "macs")
        assert [(ws.read((await raw.receive()).data))["i"] for _ in range(300)] == list(range(300))
        # 틀린 키와 가짜 호스트
        for bad in ("x", KEY[:-1]):
            try:
                await join(s, argparse.Namespace(**{**vars(a), "key": bad}), "b")
                raise SystemExit("틀린 키가 통과했다")
            except client.Denied:
                pass
        # 키 없이 암호문을 지어내면 끊긴다
        r = await s.ws_connect(f"http://127.0.0.1:{a.port}/ws")
        await r.send_json({"t": "hi", "n": "1", "p": secure.keypair()[1]})
        await r.receive()
        await r.send_bytes(b"0" * 60)
        assert (await r.receive(timeout=3)).type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
        # 같은 이름으로 다시 붙을 때 옛 연결을 기다리지 않고 조종은 호스트로 돌아온다
        await hub.switch("a")
        assert hub.active == "a"
        t0 = time.time()
        raw2, ws2 = await join(s, a, "a", ver=3)  # raw 는 닫기에 답하지 않는 죽은 연결이다
        await until(raw2, ws2, "ready")
        assert time.time() - t0 < 1 and hub.active == "host" and heard[-1]["t"] == "enter"
        # 변조된 메시지
        await raw2.send_bytes(ws2.box.seal(b'{"t":"clip","text":"q"}')[:-1] + b"\0")
        while (await raw2.receive(timeout=3)).type == aiohttp.WSMsgType.BINARY:
            pass
        assert "a" not in hub.peers
        # 새 키는 암호화된 통로로 건네진다
        raw3, ws3 = await join(s, a, "a", ver=3)
        await until(raw3, ws3, "ready")
        rot = asyncio.ensure_future(hub.rotate_key("NewKey7890123456", [hub.peers["a"]]))
        assert (await until(raw3, ws3, "rekey"))["key"] == "NewKey7890123456"
        await raw3.receive()
        await rot
        hub.key = KEY
        # 사용자가 확인하지 않은 연결에는 새 키를 주지 않는다
        raw4, ws4 = await join(s, a, "a", ver=3)
        await until(raw4, ws4, "ready")
        rot = asyncio.ensure_future(hub.rotate_key("Other", []))
        while (m := await raw4.receive(timeout=3)).type == aiohttp.WSMsgType.BINARY:
            assert ws4.read(m.data)["t"] != "rekey"
        await rot
        hub.key = KEY
        # 옛 키로 인사를 나누는 사이 키가 바뀌면 들이지 않는다
        raw5 = await s.ws_connect(f"http://127.0.0.1:{a.port}/ws")
        ws5 = await client.shake(raw5, a)
        await hub.rotate_key("Other", [])
        await ws5.send_json({"t": "hello", "name": "late", "kind": "pc", "w": 1, "h": 1})
        assert (await raw5.receive(timeout=3)).type != aiohttp.WSMsgType.BINARY and "late" not in hub.peers
        hub.key = KEY
        # 파일과 이미지
        p = pathlib.Path(tempfile.mkdtemp(), "한글 이름.bin")
        body = bytes(range(256)) * 10000
        for data in (body, b""):
            p.write_bytes(data)
            assert await client.send_file(a, str(p))
        while hub.live:  # 이름 바꾸기는 뒤에서 끝난다
            await asyncio.sleep(0.01)
        got = sorted(server.INBOX.iterdir())
        assert sorted(f.read_bytes() for f in got) == [b"", body] and all(f.suffix == ".bin" for f in got), got
        await client.send_image(a, b"PNG" * 700000)
        assert heard[-1]["t"] == "clipimg"
        # 잘린 파일 틀린 키 재사용한 난수는 버리고 찌꺼기를 남기지 않는다
        for key, cut in ((KEY, 1), ("wrong", 0)):
            tk = await (await s.get(f"http://127.0.0.1:{real}/ticket")).json()
            n, (pr, pc) = tk["n"], secure.keypair()
            k = secure.file_key(key, secure.shared(pr, tk["p"]), n, tk["p"], pc)
            fr = list(secure.frames(k, {"k": "file", "name": "../../x"}, [b"abc"]))
            async with s.post(f"http://127.0.0.1:{real}/box", params={"n": n, "p": pc}, data=b"".join(fr[:len(fr) - cut])) as r:
                assert r.status == 403
            async with s.post(f"http://127.0.0.1:{real}/box", params={"n": n, "p": pc}, data=b"".join(fr)) as r:
                assert r.status == 403
        while hub.live:
            await asyncio.sleep(0.01)
        assert len(list(server.INBOX.iterdir())) == 2
        # 새 기기 연결: 허용 시간 밖이면 거절
        try:
            await client.pair("127.0.0.1", a.port, "new", print)
            raise SystemExit("허용 시간이 아닌데 받았다")
        except aiohttp.WSServerHandshakeError:
            pass
        # 코드를 알아낸 뒤 끊기를 되풀이하면 창이 닫힌다
        hub.open_pair()
        hub.ask = lambda *x: seen.append(x)
        seen = []
        for _ in range(5):
            async with s.ws_connect(f"http://127.0.0.1:{real}/pair") as w:
                await w.send_json({"name": "x", "c": "0"})
                await w.receive_json()
            await asyncio.sleep(0.05)
        assert hub.pair_until == 0 and not seen
        hub.open_pair()
        seen = []
        for answer in (True, False):
            hub.ask = lambda name, code, cb: (seen.append((name, code)), cb(answer))
            codes = []
            k = await client.pair("127.0.0.1", a.port, "ne\n\nw 1 2-3 456", codes.append)
            assert k == (KEY if answer else None) and seen[-1] == ("new # #-# ###", codes[0]) and len(codes[0]) == 6
        # 옛 버전 평문 접속은 기한 안에서만 되고 암호화로 붙어 본 이름은 안 된다
        async def old(name):
            w = await s.ws_connect(f"http://127.0.0.1:{real}/ws")
            await w.send_json({"t": "hello", "key": KEY, "name": name})
            return (await w.receive_json())["t"]
        assert await old("z") == "deny"
        hub.legacy_until = time.time() + 60
        assert await old("z") == "ready" and await old("a") == "deny"
    await https(hub, run, a)
    assert KEY.encode() not in wire and b"hunter2" not in wire and b"NewKey" not in wire and len(wire) > 2_000_000
    await run.cleanup()


asyncio.run(main())
# 쓰다가 깨진 설정 파일로도 시작한다
f = pathlib.Path(tempfile.mkdtemp(), "c.json")
f.write_text("{broken")
assert server.read_json(f) == {}
server.write_json(f, {"a": 1})
assert server.read_json(f) == {"a": 1} and (os.name == "nt" or f.stat().st_mode & 0o77 == 0)
print("secure ok")
