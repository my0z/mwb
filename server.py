"""Mouse Without Borders 호스트. python server.py 로 실행하고 http://localhost:24800 을 연다."""
import argparse, asyncio, base64, hashlib, hmac, json, os, pathlib, re, secrets, shutil, socket, ssl, string, sys, threading, time, types, urllib.parse, uuid, zipfile
from aiohttp import web, WSMsgType
from hub import Hub, Peer
import bt, folder, media, secure, update

UI = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent)) / "ui"
CONF = pathlib.Path.home() / ".mwb.json"
INBOX = pathlib.Path.home() / "MWB-받은파일"
SEND = ".mwb-send"  # 폴더를 묶고 푸는 동안 쓰는 받은편지함 안의 임시 폴더
CERT = pathlib.Path.home() / ".mwb-cert.pem"
BIG = 64 * 1024 * 1024


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # 패킷은 보내지 않고 쓸 주소만 알아낸다
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


_wlock = threading.Lock()


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write_json(path, obj):
    """임시 파일에 다 쓴 뒤 바꿔치기한다 쓰는 도중 꺼져도 설정이 깨지지 않는다. 소유자만 읽는다"""
    with _wlock:
        tmp = path.with_name(path.name + ".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(json.dumps(obj))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def new_key():
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(16))


class Pair(asyncio.DatagramProtocol):
    """같은 네트워크의 'MWB?' 요청에 호스트 주소를 알려준다 (연결 허용 시간 동안만). 보안 키는 /pair 에서 암호화해 건넨다."""

    def __init__(self, hub):
        self.hub = hub

    def connection_made(self, t):
        self.t = t

    def datagram_received(self, data, addr):
        if data.startswith(b"MWB!"):  # 보안 키를 아는 기기가 서명해서 물으면 키를 알려주지 않고 새 주소만 답한다 호스트 IP가 바뀌어도 다시 찾게 한다
            try:
                nonce, mac = data[4:].decode().split(" ")
                good = hmac.compare_digest(mac, hmac.new(self.hub.key.encode(), nonce.encode(), hashlib.sha256).hexdigest())
            except (ValueError, UnicodeDecodeError):
                return
            if good:
                ip, port = self.hub.meta["ip"], self.hub.meta["port"]
                tag = hmac.new(self.hub.key.encode(), f"MWB-reply|{nonce}|{ip}|{port}".encode(), hashlib.sha256).hexdigest()  # 키를 아는 호스트만 만들 수 있는 답이라는 증거
                self.t.sendto(json.dumps({"ip": ip, "port": port, "mac": tag}).encode(), addr)
            return
        if data == b"MWB?" and time.time() < self.hub.pair_until:
            m = self.hub.meta
            self.t.sendto(json.dumps({"ip": m["ip"], "port": m["port"], "tls": m.get("tls") or 0}).encode(), addr)


def nodelay(transport):
    """작은 이동 패킷이 모였다 나가며 끊겨 보이지 않게 Nagle 을 끈다"""
    try:
        transport.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except (AttributeError, OSError):
        pass


def loopback(req):
    return req.remote in ("127.0.0.1", "::1")


def trusted(req):
    """관리 화면은 같은 컴퓨터의 localhost 주소와 같은 출처에서만 연다 (웹 소켓 탈취와 DNS 리바인딩 방어)."""
    host = req.headers.get("Host", "")
    origin = req.headers.get("Origin")
    return loopback(req) and host.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]") and (
        origin is None or origin.split("://", 1)[-1] == host)


def make_app(hub):
    @web.middleware
    async def guard(req, handler):
        web_path = req.path in ("/", "/tablet") or req.path.startswith("/f/")
        if "Cf-Connecting-Ip" in req.headers:  # 외부 터널로 들어온 요청은 파일 내려받기만 허용한다
            if not req.path.startswith("/f/"):
                raise web.HTTPNotFound()
        elif web_path and not req.secure and hub.meta.get("tls") and not loopback(req):
            raise web.HTTPTemporaryRedirect(req.url.with_scheme("https").with_port(hub.meta["tls"]))
        return await handler(req)

    async def tail(req, f):
        """아직 올라오는 중인 파일을 오는 대로 내보낸다"""
        f.readers += 1
        try:
            r = web.StreamResponse(headers={"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(f.name)})
            r.enable_chunked_encoding()
            await r.prepare(req)
            sent = 0
            with open(f.part, "rb") as src:
                while True:
                    tick, end = f.tick, f.end
                    while sent < f.got:
                        c = src.read(min(1 << 18, f.got - sent))
                        await r.write(c)
                        sent += len(c)
                    if end:
                        await r.write_eof()
                        return r
                    if end is False:
                        req.transport.abort()  # 보내던 쪽이 끊겼다 받는 쪽이 다 받은 줄 알지 않게 연결을 끊는다
                        return r
                    if f.tick is tick:
                        await tick.wait()
        finally:
            f.readers -= 1

    async def file_get(req):
        token = req.match_info["token"]
        hub.wait.get(req.query.get("d"), {}).pop(token, None)  # 받아 가기 시작했다
        if token in hub.live:
            return await tail(req, hub.live[token])
        p = hub.shares.get(token)
        if not p or not p.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(p.name)})

    def legacy():  # 옛 버전 기기가 스스로 업그레이드할 때까지만 평문을 받는다
        return time.time() < hub.legacy_until

    def need_key(req):
        if not legacy() or not hmac.compare_digest(req.headers.get("X-Key", "").encode(), hub.key.encode()):
            raise web.HTTPForbidden()

    async def img(req):
        need_key(req)
        await hub.clip_image(req.query.get("name", ""), base64.b64encode(await req.read()).decode())
        return web.Response(text="ok")

    jobs = set()  # 도중에 치워지지 않게 붙잡아 둔다

    async def store(name, chunks, src="", size=0, isdir=False, to=None, clip=None):
        """받은편지함에 저장하면서 동시에 다른 기기로 내보낸다 다 받기 전에는 .part 로 둔다"""
        name = folder.safe_name(pathlib.PurePosixPath(str(name).replace("\\", "/")).name)  # 경로 조작과 윈도에서 못 쓰는 이름을 막는다
        INBOX.mkdir(exist_ok=True)
        token = secrets.token_urlsafe(16)
        f = hub.live[token] = types.SimpleNamespace(part=INBOX / f"{secrets.token_hex(8)}.part", name=name, isdir=isdir, to=to, clip=clip, got=0, end=None, readers=0, tick=asyncio.Event())

        def step():
            t, f.tick = f.tick, asyncio.Event()
            t.set()

        try:
            with open(f.part, "wb") as w:
                if not clip:
                    await hub.announce(src, token, name, size, isdir, to)
                elif to != [hub.host]:
                    await hub.announce_clip(to[0], token, name, size, clip)
                async for c in chunks:
                    w.write(c)
                    w.flush()
                    f.got += len(c)
                    step()
            f.end = True
        finally:
            f.end = bool(f.end)
            step()
            # 받는 기기가 읽는 동안에는 윈도에서 이름을 바꿀 수 없어 마저 읽기를 뒤에서 기다린다
            jobs.add(t := asyncio.ensure_future(settle(token, f)))
            t.add_done_callback(jobs.discard)

    async def settle(token, f):
        while f.readers:
            await asyncio.sleep(0.05)
        mine = f.to is None or hub.host in f.to  # 다른 기기에만 보낸 것은 호스트에 남기지 않는다
        for _ in range(20):
            try:
                if not f.end:
                    if f.clip:
                        hub.got.discard(f.to[0])  # 다시 넘어갈 때 또 받게 한다
                    f.part.unlink(missing_ok=True)
                    break
                if f.isdir or not mine:  # zip 은 다른 기기가 받아 가게 임시 폴더에 두고 여기에는 폴더로 푼다
                    dest = INBOX / SEND / (("clip-" if f.clip else "") + secrets.token_hex(4)) / f.name
                    dest.parent.mkdir(parents=True)
                    f.part.rename(dest)
                    hub.shares[token] = dest
                    break
                dest, i = INBOX / f.name, 1
                while dest.exists():
                    dest, i = INBOX / f"{pathlib.Path(f.name).stem}-{i}{pathlib.Path(f.name).suffix}", i + 1
                f.part.rename(dest)
                hub.shares[token] = dest
                break
            except OSError:  # 백신이 잠깐 잡고 있으면 조금 뒤에 다시 한다
                await asyncio.sleep(0.25)
        del hub.live[token]
        if token in hub.shares:
            name = hub.shares[token].name
            if f.clip:
                await asyncio.to_thread(folder.trim, INBOX / SEND)
                if mine:
                    try:
                        hub.host_cb({"t": "clipfiles", "id": f.clip, "paths": await asyncio.to_thread(folder.unpack, hub.shares[token], INBOX, True)})
                    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
                        hub.host_cb({"t": "note", "text": "복사한 파일을 풀지 못했습니다"})
                    hub.shares.pop(token).unlink(missing_ok=True)  # 풀었으니 zip 은 자리만 차지한다
                return
            if f.isdir and mine:
                try:
                    name = (await asyncio.to_thread(folder.unpack, hub.shares[token], INBOX)).name
                except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
                    name += " 폴더를 풀지 못했습니다"
            if mine:
                hub.host_cb({"t": "file", "name": name})
            await hub.link(token, False, f.to)  # 호스트에는 이미 저장됐으니 복사해 둔 내용을 덮지 않는다
        elif f.end:
            f.part.unlink(missing_ok=True)
            hub.host_cb({"t": "note", "text": f"파일을 저장하지 못했습니다 {f.name}"})

    async def upload(req):
        need_key(req)
        await store(req.query.get("name", "file"), req.content.iter_chunked(1 << 20))
        return web.json_response({"url": "ok"})  # 옛 버전은 값이 있는지만 본다

    tickets = {}  # 일회용 난수와 (만료 시각 일회용 키) 한 번 쓰면 지워서 엿들은 전송을 다시 보낼 수 없다

    async def ticket(req):
        now = time.time()
        for n in [n for n, t in tickets.items() if t[0] < now]:
            del tickets[n]
        if len(tickets) >= 200:
            raise web.HTTPTooManyRequests()
        n = secure.nonce()
        priv, ps = secure.keypair()
        tickets[n] = now + 30, priv, ps
        return web.json_response({"n": n, "p": ps})

    async def box(req):
        """암호화한 파일이나 이미지를 받는다"""
        n = req.query.get("n", "")
        end, priv, ps = tickets.pop(n, (0, None, None))
        if end < time.time():
            raise web.HTTPForbidden()
        try:
            pc = req.query["p"]
            chunks = secure.unframe(secure.file_key(hub.key, secure.shared(priv, pc), n, ps, pc), req.content)
            meta = json.loads(await chunks.__anext__())
            if meta["k"] == "img":
                buf = bytearray()
                async for c in chunks:
                    buf += c
                    if len(buf) > BIG:
                        raise web.HTTPRequestEntityTooLarge(max_size=BIG, actual_size=len(buf))
                await hub.clip_image(str(meta["name"]), base64.b64encode(buf).decode())
            else:
                src, to, clip = str(meta.get("from", "")), meta.get("to"), meta.get("clip")
                if to is not None:  # 고른 기기가 없으면 모두에게 보내지 말고 거절한다
                    to = [n for n in to if n in hub.targets(src)]
                    if not to:
                        raise ValueError("보낼 기기가 없습니다")
                if clip and not (hub.cf and hub.cf["id"] == clip and hub.cf["src"] == src and to and len(to) == 1 and to[0] in hub.got):
                    raise ValueError("그사이 다른 것을 복사했습니다")
                await store(meta["name"], chunks, src, int(meta.get("size", 0)), meta.get("dir") is True, to, clip)
        except (secure.InvalidTag, asyncio.IncompleteReadError, ValueError, KeyError, TypeError, StopAsyncIteration):
            raise web.HTTPForbidden()
        return web.json_response({"ok": True})

    apk = UI.parent / "MouseWithoutBorders.apk"

    app_sha = hashlib.sha256(apk.read_bytes()).hexdigest() if apk.exists() else None

    async def app_ver(req):  # 옛 안드로이드 앱이 최신 여부를 묻는다 새 앱은 암호화된 연결로 받는다
        need_key(req)
        if not app_sha:
            raise web.HTTPNotFound()
        mac = hmac.new(hub.key.encode(), app_sha.encode(), hashlib.sha256).hexdigest()
        return web.json_response({"ver": update.own_ver(), "sha": app_sha, "mac": mac})

    async def app_apk(req):  # 누구나 받을 수 있는 공개 파일이라 키를 묻지 않는다 기기가 해시를 확인한다
        if not apk.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(apk)

    async def page(req):
        return web.FileResponse(UI / ("index.html" if trusted(req) else "tablet.html"))

    async def tablet(req):
        return web.FileResponse(UI / "tablet.html")

    async def pic(req):
        tok, png = hub.pic
        if not req.secure or not tok or not hmac.compare_digest(req.match_info["tok"].encode(), tok.encode()):
            raise web.HTTPNotFound()
        return web.Response(body=png, content_type="image/png")

    async def noble(req):
        return web.FileResponse(UI / "noble.js")

    async def first(ws):
        """인증 전 메시지 하나를 받는다 5초 안에 안 오면 끊는다"""
        m = await ws.receive(timeout=5)
        if m.type not in (WSMsgType.TEXT, WSMsgType.BINARY):
            raise ValueError("닫힘")
        return m

    async def ws_client(req):
        ws = web.WebSocketResponse(heartbeat=1.5, compress=False, max_msg_size=2_000_000)
        ws._pong_heartbeat = 5  # 기본값은 0.75초라 와이파이가 잠깐 멈칫해도 끊긴다 이 값을 정하는 공개 옵션이 없어 직접 넣고 test_link 로 지킨다
        await ws.prepare(req)
        nodelay(req.transport)
        peer = name = None
        out, safe, bound = ws, False, False
        try:
            d = json.loads((await first(ws)).data)
            if d["t"] == "hi":
                nc, pc, ns = str(d["n"])[:64], str(d["p"])[:400], secure.nonce()
                priv, ps = secure.keypair()
                z = secure.shared(priv, pc)
                key, bound = hub.key, bool(d.get("b")) and req.secure  # 기기가 이 인증서로 직접 붙었는지
                await ws.send_json({"t": "ch", "n": ns, "p": ps, "mac": secure.host_proof(key, nc, pc, ns, ps, *([hub.meta["fp"]] if bound else []))})
                out, safe = secure.Channel(ws, secure.session(key, z, nc, pc, ns, ps, True)), True
                d = out.read((await first(ws)).data)  # 키를 모르면 여기서 열리지 않는다
                name = str(d.get("name", "")).strip()[:32]
            else:
                name = str(d.get("name", "")).strip()[:32]
                if d["t"] != "hello" or not legacy() or name in hub.secured or not hmac.compare_digest(str(d.get("key", "")).encode(), hub.key.encode()):
                    await ws.send_json({"t": "deny"})
                    return ws
            if not name or name == hub.host:
                await out.send_json({"t": "deny", "why": "name"})
                return ws
            ver = str(d.get("ver", 0))
            if safe and key != hub.key:  # 인사를 나누는 사이 새 키로 바뀌었으면 옛 키로 들이지 않는다 join 까지 기다리는 곳이 없어야 한다
                return ws
            peer = Peer(out, d.get("kind", "pc"), d.get("w", 0), d.get("h", 0), d.get("phone") is True, int(ver) if ver.isdecimal() else 0, safe, bound and d.get("fetch") is True, bound and d.get("files") is True, bound and d.get("share") is True, d.get("ko") is True, d.get("mm", 0))
            peer.ip = req.remote or ""
            mac = str(d.get("mac", "")).lower()
            if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                hub.macs[name] = mac
            await hub.join(name, peer)
            await out.send_json({"t": "ready", "name": name})
            await out.send_json({"t": "macs", "m": {k: v for k, v in hub.macs.items() if k != name}})  # 꺼진 기기를 깨우도록 목록을 준다
            if safe and app_sha and peer.kind == "tablet" and peer.ip != bt.IP:
                await out.send_json({"t": "app", "ver": update.own_ver(), "sha": app_sha})
            if peer.files:
                await hub.missed(name)
            if peer.share:
                await hub.tell_copied()
            async for m in ws:
                if m.type != (WSMsgType.BINARY if safe else WSMsgType.TEXT):
                    continue
                try:
                    d = out.read(m.data) if safe else json.loads(m.data)
                    if d["t"] == "edge":
                        await hub.edge(name, d["side"], float(d.get("p", d.get("y", 0.5))))  # y 는 옛 클라이언트용
                    elif d["t"] == "size" and hub.peers.get(name) is peer:
                        await hub.resized(name, d["w"], d["h"], d.get("mm", 0))
                    elif d["t"] == "bat" and hub.peers.get(name) is peer:
                        await hub.battery(name, (min(100, max(0, int(d["p"]))), d.get("c") is True))
                    elif d["t"] == "clip":
                        await hub.clip(name, str(d["text"]))
                    elif d["t"] == "copied" and peer.share:
                        await hub.copied(name, str(d["id"])[:64])
                    elif d["t"] == "uncopied":
                        await hub.uncopied(name)
                    elif d["t"] == "paste":
                        await hub.pull(name, True)
                except (KeyError, ValueError, TypeError):
                    pass  # 잘못된 메시지 하나로 연결을 끊지 않는다
        except (secure.InvalidTag, asyncio.TimeoutError, KeyError, ValueError, TypeError, AttributeError, ConnectionError):
            pass  # 인증에 실패했거나 변조된 연결은 조용히 끊는다
        finally:
            if peer:
                await hub.drop(name, peer)
        return ws

    pairing = [False]

    async def ws_pair(req):
        """새 기기에 보안 키를 암호화해 건넨다. 호스트 화면에서 코드를 확인하고 허용해야 한다"""
        if time.time() > hub.pair_until or pairing[0] or not hub.ask:
            raise web.HTTPForbidden()
        pairing[0] = True
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=4096)
        try:
            await ws.prepare(req)
            d = json.loads((await first(ws)).data)
            name = "".join(c for c in str(d["name"]) if c.isalnum() or c in " -_.")[:32]
            if sum(c.isnumeric() for c in name) > 4:
                name = "".join("#" if c.isnumeric() else c for c in name)  # 이름으로 허용 창에 가짜 코드를 넣지 못하게 한다
            promise = str(d["c"])
            priv, pb = secure.keypair()
            nb = secure.nonce()
            hub.pair_tries -= 1  # 코드를 알아낸 뒤 끊고 다시 하는 식으로 맞는 코드를 찾지 못하게 횟수를 묶는다
            await ws.send_json({"pub": pb, "n": nb})
            d = json.loads((await first(ws)).data)
            pa, na = str(d["pub"]), str(d["n"])
            if not hmac.compare_digest(secure.commit(pa, na).encode(), promise.encode()):
                return ws
            code, k = secure.agree(priv, pa, pa, na, pb, nb)
            lp = asyncio.get_running_loop()
            fut = lp.create_future()
            hub.ask(name, code, lambda ok: lp.call_soon_threadsafe(lambda: fut.done() or fut.set_result(ok)))
            gone = asyncio.ensure_future(ws.receive())  # 답을 기다리는 동안 기기가 나가면 바로 풀어 준다
            await asyncio.wait({fut, gone}, timeout=60, return_when=asyncio.FIRST_COMPLETED)
            if not (fut.done() and fut.result()) and not gone.done():
                hub.pair_until = 0  # 거절하거나 답이 없으면 다시 묻지 않는다
            if fut.done() and fut.result():
                await ws.send_json({"box": secure.Box(k, k).seal(hub.key.encode()).hex()})
            else:
                await ws.send_json({"no": True})
            fut.cancel()
            gone.cancel()
        except (asyncio.TimeoutError, KeyError, ValueError, TypeError, AttributeError, ConnectionError):
            pass
        finally:
            pairing[0] = False
            if hub.pair_tries <= 0:
                hub.pair_until = 0
            if not ws.closed and ws.prepared:
                await ws.close()
        return ws

    async def ws_admin(req):
        if not trusted(req):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(req)
        hub.admins.add(ws)
        await hub.push()
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                d = json.loads(m.data)
                t = d["t"]
                if t == "pos":
                    await hub.set_pos(d["name"], d["x"], d["y"])
                elif t == "set":
                    await hub.set_option(d["k"], d["v"])
                elif t == "switch":
                    await hub.switch(d["name"])
                elif t == "pair":
                    hub.open_pair()
                elif t == "genkey":
                    await hub.rotate_key(new_key(), [])  # 이 화면은 받을 기기를 확인받지 않으므로 모두 다시 연결하게 한다
        finally:
            hub.admins.discard(ws)
        return ws

    app = web.Application(middlewares=[guard], client_max_size=BIG)
    app.add_routes([web.get("/f/{token}/{name}", file_get), web.post("/up", upload), web.post("/img", img), web.get("/ticket", ticket), web.post("/box", box), web.get("/pair", ws_pair), web.get("/noble.js", noble), web.get("/clip/{tok}", pic), web.get("/app/ver", app_ver), web.get("/app.apk", app_apk), web.get("/", page), web.get("/tablet", tablet), web.get("/ws", ws_client), web.get("/admin", ws_admin)])
    return app


def my_mac():
    n = uuid.getnode()
    return None if (n >> 40) & 1 else ":".join(f"{n >> i & 255:02x}" for i in range(40, -1, -8))  # 실제 어댑터가 없으면 무작위 값이라 버린다


def sweep():
    """꺼지면서 남은 받다 만 파일과 폴더를 보내던 임시 파일을 지운다"""
    shutil.rmtree(INBOX / SEND, ignore_errors=True)
    for f in INBOX.glob("*.part"):
        if re.fullmatch(r"([0-9a-f]{16}|[0-9a-f]{32})\.part", f.name):
            try:
                f.unlink()
            except OSError:
                pass


def start(port=24800, name=None):
    """서버를 스레드로 띄우고 (hub, loop, thread) 를 돌려준다."""
    sweep()
    conf = read_json(CONF)
    hub = Hub(conf.get("key") or new_key(), name or socket.gethostname(), conf.get("pos"), conf.get("set"))
    hub.speeds = {n: float(v) for n, v in conf.get("speeds", {}).items()}
    hub.wheels = {n: float(v) for n, v in conf.get("wheels", {}).items()}
    hub.size = {n: tuple(v) for n, v in conf.get("size", {}).items()}
    hub.base = {n: tuple(v) for n, v in conf.get("base", {}).items() if n in hub.pos}
    hub.hand = {n: tuple(v) for n, v in conf.get("hand", {}).items()}
    hub.vers = {n: v for n, v in conf.get("vers", {}).items() if type(v) is int}  # 호스트를 다시 켜도 꺼진 기기의 마지막 버전을 안다
    hub.latest = hub.vers[hub.host] = update.own_ver()
    hub.macs = {n: m for n, m in conf.get("macs", {}).items() if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", str(m))}
    if my_mac():
        hub.macs[hub.host] = my_mac()
    hub.main = str(conf.get("main", ""))
    hub.secured = set(conf.get("secured", []))
    # 처음 설치한 호스트에는 옛 기기가 없으므로 평문을 받지 않고 이전 버전에서 올라온 호스트만 14일 동안 받는다
    hub.legacy_until = conf.get("legacy_until", time.time() + 14 * 86400 if conf.get("key") else 0.0)
    hub.meta = {"ip": lan_ip(), "port": port, "tls": port + 2}

    def save():
        write_json(CONF, {"key": hub.key, "pos": hub.pos, "set": hub.set, "speeds": hub.speeds, "wheels": hub.wheels, "size": hub.size, "base": hub.base, "hand": hub.hand, "macs": hub.macs, "vers": hub.vers, "main": hub.main,
                          "secured": sorted(hub.secured), "legacy_until": hub.legacy_until})

    hub.on_change = save
    hub.tmp = INBOX / SEND
    save()
    hub.meta["fp"] = secure.self_cert(CERT)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT)
    loop = asyncio.new_event_loop()

    def serve():
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(make_app(hub))
        loop.run_until_complete(runner.setup())
        try:
            loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
        except OSError as e:
            hub.meta["error"] = str(e)
            return
        try:  # http 포트는 옛 버전 기기의 업그레이드와 이 컴퓨터의 관리 화면용으로 남긴다
            loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port + 2, ssl_context=ctx).start())
        except OSError:
            hub.meta["tls"] = 0  # 포트를 못 열면 기기들은 http 포트로 붙는다 내용은 그래도 암호화된다
        try:
            loop.run_until_complete(loop.create_datagram_endpoint(lambda: Pair(hub), local_addr=("0.0.0.0", 24801), allow_broadcast=True))
        except OSError:
            pass  # 포트가 이미 쓰이면 자동 찾기만 빠진다
        async def beat():
            while True:
                t = time.time()
                await asyncio.sleep(1)  # 1초마다 작은 신호를 보내 끊김을 빨리 알아챈다
                await hub.hb()
                await hub.battery(hub.host, media.battery())
                if sys.platform == "win32" and hub.woke(time.time() - t, media.last_input()):
                    hub.rouse()
                hub.meta["ip"] = lan_ip()  # 부팅 직후 네트워크가 없었거나 공유기가 주소를 바꿔도 따라간다

        loop.create_task(beat())
        loop.run_forever()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    threading.Thread(target=bt.run, args=(hub,), daemon=True).start()
    return hub, loop, t


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=24800)
    p.add_argument("--name", default=socket.gethostname())
    p.add_argument("--no-capture", action="store_true", help="화면 없이 중계만 한다")
    a = p.parse_args()
    hub, loop, t = start(a.port, a.name)
    print(f"관리 화면 http://localhost:{a.port}  태블릿 https://{hub.meta['ip']}:{a.port + 2}/tablet  보안 키 {hub.key}")
    if a.no_capture:
        t.join()
    else:
        import tkinter
        from host import Host
        root = tkinter.Tk()
        root.withdraw()
        Host(hub, loop, root).start()
        root.mainloop()


if __name__ == "__main__":
    main()
