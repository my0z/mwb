"""다른 컴퓨터에서 실행하는 에이전트. python client.py --host 192.168.0.10 --key 보안키"""
import argparse, asyncio, copy, hashlib, hmac, ipaddress, json, os, socket, sys, threading, time
import aiohttp
import yarl
import folder, secure
import server
import update
import pyperclip
import clipimg
import inputlib
import media
from inputlib import Injector, edge_side, enter_xy, leaving, near, blocked, trapped


def discover(timeout=0.9):
    """같은 네트워크의 호스트를 찾아 {ip port} 를 돌려준다. 호스트가 연결을 허용한 동안만 응답한다.
    방송 한 번이 사라져도 기다리지 않게 0.3초마다 세 번 보내고 첫 답을 쓴다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout / 3)
    try:
        for _ in range(3):
            try:
                s.sendto(b"MWB?", ("255.255.255.255", 24801))
                d, addr = s.recvfrom(1024)
                d = json.loads(d)
                return {"ip": addr[0], "port": int(d["port"]), "tls": int(d.get("tls") or 0)}  # 답이 온 주소가 실제로 닿는 주소다
            except socket.timeout:
                continue
    except (OSError, ValueError, KeyError, TypeError):
        pass
    finally:
        s.close()
    return None


def find_host(key, timeout=0.9):
    """저장한 호스트 주소로 안 붙을 때 보안 키로 서명해 묻는다 호스트 IP가 바뀌었어도 허용 시간과 상관없이 찾는다"""
    nonce = os.urandom(8).hex()
    q = f"MWB!{nonce} {hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()}".encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        for _ in range(3):
            s.sendto(q, ("255.255.255.255", 24801))
            end = time.time() + timeout / 3
            while time.time() < end:  # 가짜 답은 버리고 진짜 답을 계속 기다린다
                try:
                    s.settimeout(max(end - time.time(), 0.01))
                    r = json.loads(s.recvfrom(1024)[0])
                    ip = str(r["ip"])
                    ipaddress.IPv4Address(ip)
                    tag = hmac.new(key.encode(), f"MWB-reply|{nonce}|{ip}|{r['port']}".encode(), hashlib.sha256).hexdigest()
                    if hmac.compare_digest(str(r["mac"]), tag):
                        return {"ip": ip, "port": r["port"]}
                except socket.timeout:
                    break
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    finally:
        s.close()
    return None


def relocate(a, tries):
    """세 번 연속 실패할 때마다 호스트 주소가 바뀌었는지 보고 바뀌었으면 고친다 바뀌었으면 True"""
    if tries and tries % 3 == 0:
        r = find_host(a.key)
        if r and r.get("ip") and r["ip"] != a.host:
            a.host = r["ip"]
            return True
    return False


def backoff(n):
    """처음엔 바로 다시 붙고 실패할수록 조금씩 늘린다 (최대 2초)"""
    return (0, 0.2, 0.5, 1, 2)[min(n, 4)]


def nodelay(ws):
    try:
        ws._response.connection.transport.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass


def paste():
    try:
        return pyperclip.paste()
    except Exception:
        return ""  # 클립보드를 못 읽어도 연결은 유지한다


SCREEN = None  # 런처가 미리 채운다 (스레드에서는 tkinter를 쓸 수 없다)


def screen():
    global SCREEN
    if SCREEN:
        return SCREEN
    if sys.platform == "win32":
        return inputlib.screen()
    import tkinter
    r = tkinter.Tk()
    r.withdraw()
    w, h = r.winfo_screenwidth(), r.winfo_screenheight()
    r.destroy()
    SCREEN = w, h
    return SCREEN


class Denied(Exception):
    """보안 키나 이름이 맞지 않아 그대로는 다시 시도해도 붙지 않는다"""


def site(a):
    """(호스트 주소 와 ssl 값). 인증서는 기관이 아니라 접속할 때 보안 키로 확인한 지문으로 검증한다"""
    if not a.tls:
        return f"http://{a.host}:{a.port}", None
    fp = getattr(a, "fp", None)
    return f"https://{a.host}:{a.port + 2}", aiohttp.Fingerprint(bytes.fromhex(fp)) if fp else False


async def post_box(a, meta, chunks):
    """파일이나 이미지를 암호화해 호스트에 올린다"""
    base, ctx = site(a)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=5)) as s:
        async with s.get(base + "/ticket", ssl=ctx) as r:
            r.raise_for_status()
            d = await r.json()
        n, ps = str(d["n"]), str(d["p"])
        priv, pc = secure.keypair()
        k = secure.file_key(a.key, secure.shared(priv, ps), n, ps, pc)

        async def body():
            for f in secure.frames(k, meta, chunks):
                yield f

        async with s.post(base + "/box", params={"n": n, "p": pc}, data=body(), ssl=ctx) as r:
            return r.status == 200


def to(a):
    return {"to": a.to} if getattr(a, "to", None) else {}


async def send_zip(a, items, arg, name, **more):
    return await post_box(a, {"k": "file", "dir": True, "name": name + ".zip", "size": folder.size(items(arg)), "from": a.name, **to(a), **more}, folder.pack(items(arg)))


LIMIT = 1 << 30  # 복사한 파일이 이보다 크면 마우스가 넘어갈 때 저절로 보내지 않는다


async def give(a, paths, d):
    """탐색기에서 복사한 파일을 달라는 기기에 보낸다"""
    a.to = [str(d["to"])]
    if d.get("save") and len(paths) == 1:
        return await send_file(a, paths[0])
    top = "복사한 파일 " + time.strftime("%H%M%S") if d.get("save") else "clip"
    return await send_zip(a, lambda l: folder.many(l, top), paths, top, **({} if d.get("save") else {"clip": d["id"]}))


async def send_file(a, path):
    """파일이나 폴더를 보낸다 호스트는 받으면서 바로 다른 기기로 넘긴다"""
    if os.path.isdir(path):
        return await send_zip(a, folder.walk, path, folder.title(path))
    with open(path, "rb") as f:
        return await post_box(a, {"k": "file", "name": os.path.basename(path), "size": os.path.getsize(path), "from": a.name, **to(a)}, iter(lambda: f.read(secure.CHUNK), b""))


async def get_file(a, m, status):
    """다른 기기가 보낸 파일을 받아 저장한 경로를 돌려준다"""
    base, ctx = site(a)
    name = folder.safe_name(m["name"])
    server.INBOX.mkdir(exist_ok=True)
    part = server.INBOX / f"{secure.nonce()}.part"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=5, sock_read=60), read_bufsize=secure.CHUNK) as s:
            async with s.get(yarl.URL(base + m["p"], encoded=True), ssl=ctx) as r:
                r.raise_for_status()
                got, said = 0, time.time()
                with open(part, "wb") as f:
                    async for c in r.content.iter_any():
                        f.write(c)
                        got += len(c)
                        if m.get("size") and time.time() - said > 0.5:
                            said = time.time()
                            status(f"받는 중 {name} {min(got * 100 // m['size'], 100)}%")
        if m.get("dir") is True:
            status(f"푸는 중 {name}")
            return folder.unpack(part, server.INBOX, bool(m.get("clip")))
        dest, i = server.INBOX / name, 1
        while dest.exists():
            dest, i = server.INBOX / f"{os.path.splitext(name)[0]}-{i}{os.path.splitext(name)[1]}", i + 1
        part.rename(dest)
        return dest
    finally:
        part.unlink(missing_ok=True)


def take_file(a, m, status):
    """입력 연결이 잠깐 끊겨도 받기가 이어지게 따로 도는 스레드에서 받는다"""
    try:
        for i in range(4):
            try:
                dest = asyncio.run(get_file(a, m, status))
                break
            except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, asyncio.TimeoutError):
                if i == 3:
                    raise
                time.sleep(1 + 2 * i)  # 와이파이가 잠깐 끊긴 것이면 처음부터 다시 받는다 보낸 쪽이 취소했으면 404 로 끝난다
        if m.get("clip"):
            a.on_clip(m["clip"], dest)
            return
        status(f"받은 파일 {dest.name}")
        getattr(a, "on_file", lambda p: None)(dest)
    except Exception as e:
        status(f"파일을 받지 못했습니다 {m.get('name')} {type(e).__name__}")


async def send_image(a, png):
    await post_box(a, {"k": "img", "name": a.name}, (png[i:i + secure.CHUNK] for i in range(0, len(png), secure.CHUNK)))


async def pair(ip, port, name, show, tls=0):
    """허용 시간이 열린 호스트에 연결을 요청하고 보안 키를 받는다. show(코드) 로 비교할 코드를 보여 준다. 거절되면 None"""
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(f"https://{ip}:{tls}/pair" if tls else f"http://{ip}:{port}/pair", ssl=False if tls else None, max_msg_size=4096) as ws:
            priv, pa = secure.keypair()
            na = secure.nonce()
            await ws.send_json({"name": name, "c": secure.commit(pa, na)})
            d = await ws.receive_json(timeout=5)
            pb, nb = str(d["pub"]), str(d["n"])
            await ws.send_json({"pub": pa, "n": na})
            code, k = secure.agree(priv, pb, pa, na, pb, nb)
            show(code)
            d = await ws.receive_json(timeout=70)
            return secure.Box(k, k).open(bytes.fromhex(d["box"])).decode() if "box" in d else None


async def shake(ws, a):
    """호스트가 보안 키를 아는지 먼저 확인하고 암호화된 통로를 만든다. 옛 호스트라도 평문으로 되돌아가지 않는다"""
    nc = secure.nonce()
    priv, pc = secure.keypair()
    tls = ws.get_extra_info("ssl_object")
    fp = [secure.fingerprint(tls.getpeercert(True))] if tls else []
    await ws.send_json({"t": "hi", "n": nc, "p": pc, "b": len(fp)})
    try:
        d = json.loads((await ws.receive(timeout=5)).data)
    except (ValueError, TypeError):
        raise ConnectionError("호스트가 답하지 않습니다")
    if d.get("t") != "ch":
        raise Denied("호스트 프로그램을 새 버전으로 바꾸세요")
    ns, ps = str(d.get("n")), str(d.get("p"))
    if not hmac.compare_digest(str(d.get("mac")).encode(), secure.host_proof(a.key, nc, pc, ns, ps, *fp).encode()):
        raise Denied("보안 키가 맞지 않습니다")
    a.fp = fp[0] if fp else None
    return secure.Channel(ws, secure.session(a.key, secure.shared(priv, ps), nc, pc, ns, ps, False))


async def run(a):
    W, H = screen()
    inj = Injector()
    status = getattr(a, "status", lambda s: None)
    a.fp = None  # 새로 붙을 때마다 다시 확인한다
    base, ctx = site(a)
    st = getattr(a, "state", None)  # 런처가 커서 표시용으로 active 를 읽는다
    st = {} if st is None else st
    st.update(cid=None, mine=None, names=[], active=False, cool=0.0, clip=paste(), seen=time.time(), kick=False)
    # 포트가 막혀 답이 없으면 3초 만에 포기하고 다른 포트로 시도한다
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=3)) as s:
        async with s.ws_connect(base + "/ws", ssl=ctx, timeout=aiohttp.ClientWSTimeout(ws_close=2), max_msg_size=96 * 1024 * 1024, heartbeat=10, compress=0) as raw:
            nodelay(raw)
            ws = await shake(raw, a)
            st["seen"] = time.time()
            await ws.send_json({"t": "hello", "name": a.name, "kind": "pc", "w": W, "h": H, "mm": inputlib.long_mm(), "mac": server.my_mac(), "ver": update.own_ver(), "fetch": bool(a.fp), "files": bool(a.fp), "share": bool(a.fp)})

            cw = clipimg.Watch()

            async def image(png):
                try:
                    await send_image(a, png)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                    status("이미지를 보내지 못했습니다")

            async def fetch(k):
                try:
                    base, ctx = site(a)
                    async with s.get(f"{base}/clip/{k}", ssl=ctx) as r:
                        r.raise_for_status()
                        png = await r.read()
                    if st["pic"] == k:  # 받는 사이 다른 것을 복사했으면 덮어쓰지 않는다
                        st["img"], st["clip"] = hash(png), None
                        clipimg.put(png)
                        cw.mark()
                except Exception as e:
                    status(f"이미지 복사 오류 {type(e).__name__}")

            async def copied(paths):
                """복사한 파일이 있다고만 알린다. 실제로 보내는 것은 마우스가 다른 PC 로 넘어갈 때다"""
                try:
                    big = await asyncio.to_thread(lambda: folder.size(folder.many(paths, "clip"), LIMIT)) > LIMIT
                except OSError as e:
                    status(f"복사한 파일을 읽지 못했습니다 {e.filename or ''}")
                    return
                if big:
                    status("복사한 파일이 1GB 를 넘습니다 이 창에 끌어다 놓아 보내세요")
                elif st["mine"] and st["mine"][1] is paths:
                    await ws.send_json({"t": "copied", "id": st["mine"][0]})

            def paste_files(cid, paths):  # 받는 스레드에서 불린다
                if st["cid"] == cid:  # 받는 사이 다른 것을 복사했으면 덮어쓰지 않는다
                    clipimg.put_files(paths)
                    getattr(a, "on_note", status)("복사한 파일을 붙여넣을 수 있습니다")

            a.on_clip = paste_files

            async def hand(paths, d):
                try:
                    if not await asyncio.to_thread(lambda: asyncio.run(give(copy.copy(a), paths, d))):
                        status("복사한 파일을 넘기지 못했습니다")
                except Exception as e:
                    status(f"복사한 파일을 넘기지 못했습니다 {type(e).__name__} {getattr(e, 'filename', None) or ''}")

            came = asyncio.Event()

            async def watch():
                nonlocal W, H
                last_clip, bat, bat_at = 0.0, None, 0.0
                while True:
                    # 조작 중이 아닐 때는 천천히 깨어나 자원을 아낀다
                    if st["active"]:
                        await asyncio.sleep(0.008)
                    else:
                        try:
                            await asyncio.wait_for(came.wait(), 0.25)  # 넘어오면 바로 깨어난다
                        except asyncio.TimeoutError:
                            pass
                    try:
                        now = time.time()
                        if now - st["seen"] > 6 or st["kick"]:  # 소식이 끊기거나 연결 정보가 바뀌면 바로 다시 붙게 연결을 닫는다
                            await ws.close()
                            return
                        if st["active"]:
                            x, y = inj.m.position
                            side = edge_side(x, y, W, H)
                            if side and leaving(side, st["side"], st["cool"]):
                                st["cool"] = now + 0.1  # 이웃이 없으면 leave 가 안 오므로 계속 제어한다
                                await ws.send_json({"t": "edge", "side": side, "p": y / H if side in ("left", "right") else x / W})
                        if who := trapped():
                            getattr(a, "on_note", status)(f"포인터가 작은 네모에 갇혀서 풀었습니다\n그때 맨 앞에 있던 창: {who}")
                        if who := blocked():
                            getattr(a, "on_note", status)(f"관리자 권한 창에서는 마우스와 키보드가 제대로 듣지 않습니다\n{who}\n설정에서 관리자 권한으로 켜기를 누르세요")
                        if screen() != (W, H):  # 화면을 돌리거나 해상도를 바꿨다
                            W, H = screen()
                            await ws.send_json({"t": "size", "w": W, "h": H, "mm": inputlib.long_mm()})
                        if now - bat_at > 10:
                            bat_at, b = now, media.battery()
                            if b and b != bat:
                                bat = b
                                await ws.send_json({"t": "bat", "p": b[0], "c": b[1]})
                        if now - last_clip < 0.5 or not cw.changed():
                            continue
                        last_clip = now
                        paths = clipimg.files()
                        if not paths and st["mine"]:
                            st["mine"] = None
                            await ws.send_json({"t": "uncopied"})
                        if paths:
                            st["cid"], st["mine"] = None, (secure.nonce(), paths)
                            if st["names"]:  # 이 기능을 아는 호스트일 때만
                                st["size"] = asyncio.create_task(copied(paths))
                            st["clip"] = None
                            continue
                        c = paste()
                        if not c:
                            st["clip"] = None  # 사이에 다른 것을 복사했으면 같은 글도 다시 보낸다
                        if c and c != st["clip"]:
                            st["clip"], st["cid"], st["img"] = c, None, None
                            if len(json.dumps(c)) < 1_900_000:  # 호스트가 받는 한도를 넘으면 연결이 끊기므로 보내지 않는다
                                await ws.send_json({"t": "clip", "text": c})
                            else:
                                status("클립보드가 2MB 를 넘어 공유하지 않았습니다")
                        elif not c and (png := clipimg.get()) and hash(png) != st.get("img"):
                            st["img"], st["cid"] = hash(png), None
                            st["up"] = asyncio.create_task(image(png))  # 올리는 동안에도 가장자리 감지는 계속한다
                    except Exception as e:  # 잠금 화면에서 마우스 위치를 못 읽는 것 같은 한 번의 오류로 감시가 멈추지 않게 한다
                        status(f"감시 오류 {type(e).__name__}")

            task, lit = asyncio.create_task(watch()), 0.0
            try:
                async for m in raw:
                    st["seen"] = time.time()
                    try:
                        d = ws.read(m.data)
                        t = d["t"]
                    except (ValueError, KeyError, TypeError):
                        continue
                    if t == "deny":
                        raise Denied("이 기기 이름이 호스트와 같습니다")
                    if t == "rekey":  # 호스트가 키를 바꿨다 곧 끊기므로 새 키로 다시 붙는다
                        a.key = str(d["key"])
                        getattr(a, "on_key", lambda k: None)(a.key)
                        continue
                    if t == "ready":
                        status("연결됨 (https)" if a.tls else "연결됨 (http 이지만 내용은 암호화됨)")
                    if t == "enter":
                        x, y = enter_xy(d.get("side"), d.get("p", d.get("y", 0.5)), W, H)
                        try:
                            inj.apply({"t": "abs", "x": int(x), "y": int(y)})
                        except Exception as e:
                            status(f"커서 이동 오류 {type(e).__name__}")
                        st["active"], st["side"], st["cool"] = True, d.get("side"), time.time() + 0.05
                        came.set()
                        lit = 0.0
                        status("이 기기를 조작 중")
                    elif t == "leave":
                        st["active"] = False
                        came.clear()
                        inj.release_all()
                        status("연결됨 (https)" if a.tls else "연결됨 (http 이지만 내용은 암호화됨)")
                    elif t == "presence":
                        await asyncio.to_thread(media.resume if d["home"] else media.pause)
                        if not d["home"] and d.get("sleep"):
                            threading.Thread(target=media.nap, args=(getattr(a, "on_note", status),), daemon=True).start()
                    elif t == "near":
                        a.near = time.time()
                        near()
                    elif t == "wakeup":  # 메인 컴퓨터가 켜졌다
                        media.back.set()
                        media.light()
                    elif t == "update":  # 언제 볼지만 호스트가 정하고 파일은 서명을 확인해 직접 받는다
                        getattr(a, "on_update", lambda: None)()
                    elif t == "names":
                        st["names"] = [str(n) for n in d["l"]]
                    elif t == "want":  # 내가 복사했다고 알린 것만 준다 경로는 주고받지 않는다
                        if st["mine"] and st["mine"][0] == d["id"]:
                            st["hand"] = asyncio.create_task(hand(st["mine"][1], d))
                    elif t == "file" and a.fp and str(d["p"]).startswith("/f/"):
                        if d.get("clip"):
                            st["cid"] = d["clip"]
                        threading.Thread(target=take_file, args=(copy.copy(a), d, status), daemon=True).start()  # 확인된 인증서 지문을 그대로 쓴다
                    elif t == "clipget" and a.fp:  # 확인된 https 가 아니면 주소를 보내지 않는다
                        st["pic"], st["cid"], st["mine"] = d["k"], None, None
                        st["down"] = asyncio.create_task(fetch(d["k"]))
                    elif t == "clip":
                        st["clip"], st["pic"], st["cid"], st["mine"], st["img"] = d["text"], None, None, None, None
                        try:
                            pyperclip.copy(d["text"])
                            cw.mark()
                        except Exception:  # 다른 프로그램이 클립보드를 잡고 있다고 연결을 끊지 않는다
                            status("다른 프로그램이 클립보드를 쓰고 있어 받은 글을 넣지 못했습니다")
                    elif t == "clipimg":
                        try:
                            png = clipimg.dec(d["png"])
                            st["img"], st["clip"] = hash(png), None
                            clipimg.put(png)
                            cw.mark()
                        except Exception as e:
                            status(f"이미지 복사 오류 {type(e).__name__}")
                    elif st["active"]:
                        try:
                            inj.apply(d)
                            if st["seen"] - lit > 5:  # 자리만 옮기는 것은 윈도가 사용으로 치지 않아 화면이 꺼지고 포인터가 숨는다
                                lit = st["seen"]
                                media.light()
                            if t == "move":
                                getattr(a, "on_move", lambda: None)()
                        except Exception as e:  # 지원 안 하는 키 하나로 연결을 끊지 않는다
                            status(f"입력 오류 {type(e).__name__} {d.get('name') or d['t']}")
            except secure.InvalidTag:
                raise ConnectionError("변조된 메시지를 받아 끊었습니다")
            finally:
                task.cancel()
                if st["active"]:  # 끊기는 순간 누르고 있던 키와 버튼이 눌린 채로 남지 않게 한다
                    inj.release_all()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--port", type=int, default=24800)
    p.add_argument("--name", default=socket.gethostname())
    a = p.parse_args()
    a.tls, tries = True, 0
    while True:
        t0 = time.time()
        try:
            asyncio.run(run(a))
        except Denied as e:
            raise SystemExit(str(e))
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            pass
        tries = 0 if time.time() - t0 > 5 else tries + 1  # 한동안 붙어 있었으면 처음부터
        a.tls = tries % 3 != 2  # https 로 두 번 안 되면 포트가 막힌 것으로 보고 http 포트로 한 번 시도한다
        relocate(a, tries)
        time.sleep(backoff(tries))


if __name__ == "__main__":
    main()
