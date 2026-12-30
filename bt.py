"""와이파이가 없는 폰을 블루투스로 찾아 붙인다. 폰이 가까이 오면 폰이 연 통로를 이 컴퓨터의 암호화 포트에 이어 준다"""
import ctypes, socket, sys, threading, time, uuid

UUID = uuid.UUID("6d776200-7573-4b62-8d77-6d6f75736531")  # 앱의 Near.java 와 같은 값
IP = "127.0.0.2"  # 통로로 들어온 연결을 이 컴퓨터 자신의 연결(127.0.0.1)로 믿지 않게 다른 주소에서 온 것으로 만든다


class Info(ctypes.Structure):  # BLUETOOTH_DEVICE_INFO
    _fields_ = [("size", ctypes.c_ulong), ("addr", ctypes.c_ulonglong), ("cod", ctypes.c_ulong), ("on", ctypes.c_int), ("known", ctypes.c_int), ("paired", ctypes.c_int),
                ("times", ctypes.c_ushort * 16), ("name", ctypes.c_wchar * 248)]


class Search(ctypes.Structure):  # BLUETOOTH_DEVICE_SEARCH_PARAMS
    _fields_ = [("size", ctypes.c_ulong), ("paired", ctypes.c_int), ("known", ctypes.c_int), ("unknown", ctypes.c_int), ("on", ctypes.c_int), ("look", ctypes.c_int),
                ("wait", ctypes.c_ubyte), ("radio", ctypes.c_void_p)]


class Addr(ctypes.Structure):  # SOCKADDR_BTH
    _pack_ = 1
    _fields_ = [("family", ctypes.c_ushort), ("addr", ctypes.c_ulonglong), ("service", ctypes.c_ubyte * 16), ("port", ctypes.c_ulong)]


def scan():
    """짝지은 폰의 주소들. 블루투스가 없거나 꺼져 있으면 None"""
    if sys.platform != "win32":
        return None
    try:
        api, h = ctypes.WinDLL("bthprops.cpl"), ctypes.c_void_p()
    except OSError:
        return None
    for f in api.BluetoothFindFirstRadio, api.BluetoothFindFirstDevice:
        f.restype = ctypes.c_void_p
    r = api.BluetoothFindFirstRadio(ctypes.byref(ctypes.c_ulong(4)), ctypes.byref(h))
    if not r:
        return None
    ctypes.windll.kernel32.CloseHandle(h)
    api.BluetoothFindRadioClose(ctypes.c_void_p(r))
    out, d = [], Info(size=ctypes.sizeof(Info))
    f = api.BluetoothFindFirstDevice(ctypes.byref(Search(size=ctypes.sizeof(Search), paired=1)), ctypes.byref(d))
    more = bool(f)
    while more:
        if d.cod >> 8 & 31 == 2:  # 2 는 전화기
            out.append(d.addr)
        more = api.BluetoothFindNextDevice(ctypes.c_void_p(f), ctypes.byref(d))
    if f:
        api.BluetoothFindDeviceClose(ctypes.c_void_p(f))
    return out


def dial(addr):
    """가까이 있으면 연결된 소켓을 준다. 멀리 있으면 5초쯤 뒤 None"""
    s = socket.socket(32, socket.SOCK_STREAM, 3)  # AF_BTH 와 BTHPROTO_RFCOMM
    a = Addr(32, addr, (ctypes.c_ubyte * 16)(*UUID.bytes_le), 0)  # 포트가 0 이면 윈도가 UUID 로 폰의 통로를 찾는다. 파이썬의 connect 는 UUID 를 받지 않는다
    if ctypes.windll.ws2_32.connect(ctypes.c_void_p(s.fileno()), ctypes.byref(a), ctypes.sizeof(a)):
        s.close()
        return None
    return s


def bridge(s, port):
    """통로와 이 컴퓨터의 암호화 포트를 잇고 어느 한쪽이 끊길 때까지 기다린다"""
    try:
        c = socket.create_connection(("127.0.0.1", port), 5, (IP, 0))
    except OSError:
        s.close()
        return
    c.settimeout(None)
    c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def flow(a, b):
        try:
            while d := a.recv(4096):
                b.sendall(d)
        except OSError:
            pass
        for x in a, b:
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            x.close()

    t = threading.Thread(target=flow, args=(s, c), daemon=True)
    t.start()
    flow(c, s)
    t.join()


def run(hub):
    """폰이 붙어 있지 않으면 블루투스로 부른다. 부르는 쪽이 이 컴퓨터라 폰은 배터리를 거의 쓰지 않는다"""
    gone, due, links = time.time(), time.time() + 15, {}
    while True:
        time.sleep(3)
        if not hub.set["bt"]:
            hub.blue = "꺼짐"
            continue
        now = time.time()
        try:
            found, on = scan(), [p for n, p in list(hub.peers.items()) if hub.carried(n)]
            near = any(p.ip == IP for p in on)
            hub.blue = "블루투스 없음" if found is None else "블루투스로 연결됨" if near else "와이파이로 연결됨" if on else "찾는 중" if found else "짝지은 폰 없음"
            if on:
                gone, due = now, now + (0 if near else 6)  # 블루투스가 끊겼으면 곧바로 부르고 와이파이가 끊겼으면 스스로 다시 붙을 틈을 준다
            if on or now < due:
                continue
            for a in found or ():  # 한 폰이 받아도 나머지를 마저 부른다. 들고 다니는 폰이 뒤에 있을 수 있다
                if not (a in links and links[a].is_alive()) and (s := dial(a)):
                    links[a] = threading.Thread(target=bridge, args=(s, hub.meta["tls"]), daemon=True)
                    links[a].start()
        except Exception as e:  # 한 번의 오류로 찾기를 그만두지 않는다
            hub.blue = f"오류 {type(e).__name__}"
        now = time.time()
        due = now + (0 if now - gone < 30 else 15)  # 막 끊겼을 때는 나간 것으로 보기 전에 자주 부른다
