"""블루투스 통로를 진짜 호스트 서버와 진짜 클라이언트로 본다. 전파만 보통 소켓으로 바꾼다"""
import argparse, asyncio, os, socket, ssl, sys, tempfile, threading, time, types

home = tempfile.mkdtemp()
os.environ["HOME"] = os.environ["USERPROFILE"] = home


class Inj:
    m = types.SimpleNamespace(position=(500, 500))
    apply = lambda self, d: None
    release_all = lambda self: None


sys.modules["inputlib"] = types.SimpleNamespace(long_mm=lambda: 0, screen=None, leaving=lambda *a: True, near=lambda: None, trapped=lambda: None, blocked=lambda: None, Injector=Inj, edge_side=lambda *a: None, enter_xy=lambda *a: (5, 5))
import pyperclip

pyperclip.paste, pyperclip.copy = lambda: "", lambda t: None
import bt, client, clipimg, server

clipimg.files, clipimg.get, client.SCREEN = lambda: [], lambda: None, (1000, 1000)
print("진짜 블루투스", bt.scan(), flush=True)  # 빌드 기계에는 없다 살피는 코드가 죽지 않는지만 본다
if sys.platform == "win32":
    try:
        assert bt.dial(0x112233445566) is None
    except OSError as e:
        print("소켓을 못 연다", e)


def until(f, what, t=12):
    end = time.time() + t
    while not (r := f()):
        assert time.time() < end, what
        time.sleep(0.05)
    return r


# 폰 노릇: 호스트가 부르면 그 소켓을 앱처럼 이 컴퓨터의 다른 포트로 이어 준다
door = socket.create_server(("127.0.0.1", 0))
far, calls, links = [False], [], []


def dial(addr):
    calls.append((addr, bt.time.time()))
    if addr == 8:
        s, other = socket.socketpair()  # 받기만 하고 아무것도 하지 않는 다른 폰
        links.append(other)
        return s
    if far[0]:
        return None
    s, phone = socket.socketpair()
    links.append(phone)

    def carry():
        c, _ = door.accept()

        def flow(a, b):
            try:
                while d := a.recv(4096):
                    b.sendall(d)
            except OSError:
                pass
            for x in a, b:
                x.close()

        threading.Thread(target=flow, args=(phone, c), daemon=True).start()
        flow(c, phone)

    threading.Thread(target=carry, daemon=True).start()
    return s


now, base = time.time, time.time()
bt.time = types.SimpleNamespace(time=lambda: base + (now() - base) * 30, sleep=lambda s: time.sleep(s / 30))  # 기다리는 시간만 서른 배 빠르게 한다
bt.scan, bt.dial = lambda: [8, 7], dial
hub, loop, _ = server.start(24870, "host")
until(lambda: hub.meta.get("fp"), "서버")
hub.grace, port = 0.5, door.getsockname()[1]
said = []


def app():  # 폰 앱
    a = argparse.Namespace(host="127.0.0.1", port=port - 2, key=hub.key, name="phone", tls=True, state={}, status=said.append)
    while True:
        try:
            asyncio.run(client.run(a))
        except Exception:
            pass
        time.sleep(0.1)


real = server.Peer
server.Peer = lambda *a: (lambda p: (setattr(p, "phone", True), p)[1])(real(*a))
threading.Thread(target=app, daemon=True).start()
p = until(lambda: hub.peers.get("phone"), "블루투스로 붙지 않았다")
assert p.ip == bt.IP and p.secure
until(lambda: hub.home, "돌아온 것을 모른다")
until(lambda: hub.blue == "블루투스로 연결됨", hub.blue)
n = len(calls)
time.sleep(1.5)
assert len(calls) == n and hub.peers["phone"] is p, "붙어 있는데 또 불렀다"

# 통로로는 관리 화면에 들어갈 수 없다
s = bt.dial(1)
threading.Thread(target=bt.bridge, args=(s, hub.meta["tls"]), daemon=True).start()
ctx = ssl.create_default_context()
ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
c = ctx.wrap_socket(socket.create_connection(("127.0.0.1", port)))
c.sendall(b"GET /admin HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MTIzNDU2Nzg5MDEyMzQ1Ng==\r\n\r\n")
head = c.recv(200)
assert b" 403 " in head.split(b"\r\n")[0], head
c.close()

# 잠깐 끊긴 것은 기기를 재우기 전에 바로 다시 붙는다
n = len(calls)
for x in links:
    x.close()
until(lambda: hub.peers.get("phone") is not p, "끊긴 것을 모른다")
t = bt.time.time()
until(lambda: len(calls) > n, "다시 부르지 않는다")
assert calls[n][1] - t < 10, f"{calls[n][1] - t:.0f}초 뒤에야 다시 불렀다"
until(lambda: "phone" in hub.peers, "다시 붙지 않았다")
assert hub.home

# 멀어지면 나간 것으로 보고 다시 오면 저절로 붙는다
far[0] = True
for x in links:
    x.close()
until(lambda: "phone" not in hub.peers, "끊긴 것을 모른다")
until(lambda: hub.home is False, "나간 것으로 보지 않는다")
time.sleep(1)
assert "phone" not in hub.peers and len(calls) > n
far[0] = False
until(lambda: "phone" in hub.peers and hub.home, "돌아왔는데 붙지 않는다")
hub.set["bt"] = False
until(lambda: hub.blue == "꺼짐", hub.blue)
print("bt ok", flush=True)
os._exit(0)
