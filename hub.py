import asyncio, base64, json, os, pathlib, secrets, socket, subprocess, sys, time, urllib.parse
import bt, folder, hangul, layout

D = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
DEAD = 0.04  # 전체 배치의 바깥 가장자리 양 끝 모서리 근처에서는 전환하지 않는다 창 닫기나 시작 버튼을 누르다 넘어가는 것을 막는다
OPP = {"left": "right", "right": "left", "up": "down", "down": "up"}


def alive(ip):
    """앱 연결이 끊겼어도 폰이 아직 같은 네트워크에 있는지 본다. 윈도 ping 은 닿지 못해도 0 을 돌려줄 때가 있어 TTL 이 찍혔는지로 본다"""
    if not ip:
        return False
    win = sys.platform == "win32"
    try:
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "PING.EXE") if win else "ping"  # exe 옆에 놓인 가짜 ping 을 실행하지 않는다
        r = subprocess.run([exe, "-n" if win else "-c", "4", ip], capture_output=True, timeout=20, creationflags=0x08000000 if win else 0)
        return b"ttl=" in r.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def magic(macs, ip):
    """꺼지거나 잠든 PC 를 켜는 신호(WOL)를 ip 가 있는 네트워크에 뿌린다"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0))  # 어댑터가 여럿이어도 기기들이 있는 쪽으로 나가게 한다
            for m in macs:
                for to in "255.255.255.255", ip.rsplit(".", 1)[0] + ".255":
                    s.sendto(b"\xff" * 6 + bytes.fromhex(m.replace(":", "")) * 16, (to, 9))
    except OSError:
        pass  # 부팅 직후라 네트워크가 아직 없으면 다음 차례에 다시 보낸다


class Peer:
    ip, beat = "", None

    def __init__(self, ws, kind="pc", w=0, h=0, phone=False, ver=0, secure=False, fetch=False, files=False, share=False, ko=False, mm=0):
        self.mm = mm  # 화면 긴 쪽의 길이 (밀리미터)
        self.ko, self.jamo = ko, ""  # 한글을 모아 보내야 하는 기기인지와 지금 모으는 자모
        self.ws, self.kind, self.w, self.h, self.phone, self.ver, self.secure, self.fetch, self.files, self.share = ws, kind, w, h, phone, ver, secure, fetch, files, share
        self.told = None  # 마지막으로 알려 준 기기 이름 목록
        self.rem, self.mv, self.pump, self.lock = [0.0, 0.0], [0, 0], False, asyncio.Lock()  # 밀린 이동량과 순서 보장용
        self.roll = 0.0  # 아직 보내지 않은 휠 나머지


class Hub:
    """컴퓨터와 태블릿을 격자에 놓고 입력을 활성 기기로 보낸다."""

    def __init__(self, key, host, pos=None, settings=None):
        self.key, self.host = key, host
        self.peers = {}
        self.pos = {host: (0, 0)}
        self.size = {}  # 기기별 (가로 세로) 칸 수 없으면 1 곱하기 1
        for n, p in (pos or {}).items():
            if n != host:
                self.pos[n] = tuple(p)
        self.seen = {}  # 기기가 알려 온 화면 (가로칸 세로칸 가로가 긴지)
        self.hand = {}  # 자동으로 맞추는 중에 사용자가 손으로 정한 크기 (가로칸 세로칸 그때 가로가 길었는지)
        self.base = {}  # 사용자가 마지막으로 놓은 배치 (x y 가로 세로) 크기가 바뀌면 여기서 다시 셈한다
        self.active = host
        self.set = {"auto": True, "clipboard": True, "edge": True, "wrap": False, "sleep": True, "wake": True, "bt": True, **(settings or {})}
        self.admins = set()
        self.speeds, self.wheels = {}, {}  # 기기별 포인터 속도와 휠 속도 배율
        self.macs = {}  # 기기별 맥 주소 꺼진 기기를 깨우는 데 쓴다
        self.shares, self.public = {}, None  # 파일 공유 토큰과 외부 주소
        self.live = {}  # 지금 올라오는 중인 파일 (토큰별) 다 오기 전부터 다른 기기로 내보낸다
        self.wait = {}  # 기기별 아직 받아 가지 않은 파일 {토큰: (이름 크기 시각 폴더인지)} 꺼져 있던 기기는 다시 붙을 때 받는다
        self.pic = (None, b"")  # 마지막으로 복사한 이미지 (토큰 PNG)
        self.tmp = None  # 묶은 폴더를 두는 곳
        self.cf, self.got = None, set()  # 탐색기에서 복사한 파일 {id src paths} 과 이미 넘겨준 기기
        self.pair_until = 0.0  # 이 시각까지만 새 기기 연결 요청을 받는다
        self.pair_tries = 0
        self.ask = None  # 새 기기를 허용할지 화면으로 묻는 함수 (이름 코드 답함수) 화면이 없으면 받지 않는다
        self.secured, self.legacy_until = set(), 0.0  # 암호화로 접속해 본 기기와 옛 버전의 평문 접속을 받아 주는 기한
        self.meta = {}
        self.vers, self.latest = {}, 0  # 기기별 마지막으로 본 프로그램 버전과 호스트의 최신 버전
        self.bat, self.low = {}, set()  # 붙어 있는 기기의 배터리 (퍼센트 충전 중인지) 와 부족하다고 이미 알린 기기
        self.main, self.last_ip, self.alive = "", "", alive  # 나가는지 볼 폰 (비면 모든 폰) 과 마지막으로 끊긴 그 폰의 주소
        self.ko = False  # 한글을 모아 보내는 기기에 쓰는 한영 상태
        self.nigh = 0.0  # 곧 넘어갈 수 있다고 마지막으로 알린 시각
        self.slept, self.rousing, self.lit = None, None, None  # 잠들기 전 마지막 입력과 깨우는 중인 작업과 이미 켜라고 한 기기
        self.magic, self.rounds = magic, (0, 5, 10, 15, 30, 30, 30)  # 네트워크가 늦게 잡히거나 신호가 사라질 수 있어 2분 동안 되풀이한다
        self.blue = ""  # 블루투스로 폰을 찾는 상태
        self.home, self.grace, self.away_task = None, 20.0, None  # 폰이 네트워크에 있는지와 떠난 것으로 보기 전 유예 시간
        self.host_cb = lambda m: None
        self.on_change = lambda: None

    def online(self, n):
        return n == self.host or n in self.peers

    async def send(self, n, m):
        if n == self.host:
            self.host_cb(m)
        elif n in self.peers:
            try:
                await self.peers[n].ws.send_str(json.dumps(m, separators=(",", ":")))
            except (ConnectionError, RuntimeError):
                pass  # 끊긴 기기는 접속 처리기가 정리한다

    def state(self):
        return {
            "t": "state", "key": self.key, "host": self.host, "active": self.active,
            "pos": self.pos, "size": self.size, "set": self.set, **self.meta,
            "machines": {n: {"kind": self.peers[n].kind if n in self.peers else "pc",
                             "online": self.online(n), "ver": self.vers.get(n, 0), "bat": self.bat.get(n)} for n in self.pos},
        }

    async def push(self):
        for a in list(self.admins):
            try:
                await a.send_str(json.dumps(self.state()))
            except ConnectionError:
                self.admins.discard(a)
        for n, p in list(self.peers.items()):
            l = self.targets(n)
            if p.share and p.told != l:  # 보낼 기기를 고를 수 있게 이름을 알려 준다
                p.told = l
                await self.send(n, {"t": "names", "l": l})

    def targets(self, src):
        """파일을 보낼 수 있는 기기들. 끊겨 있어도 나중에 받을 수 있으면 넣는다"""
        return [n for n in list(self.pos) if n != src and (self.online(n) or n in self.secured)]

    def span(self, n, ax):
        """기기가 한 축에서 차지하는 (시작 길이)"""
        x, y = self.pos[n]
        w, h = self.size.get(n, (1, 1))
        return (x, w) if ax == 0 else (y, h)

    def free_cell(self):
        # 기기 크기와 상관없이 이미 덮인 칸을 피해 호스트에서 가까운 빈 칸을 찾는다
        # 자동으로 맞추는 중이면 커지기 전의 배치에서 찾아야 처음 붙은 기기가 오른쪽에 놓인다
        taken = set()
        for n in self.pos:
            x, y, w, h = self.set["auto"] and self.base.get(n) or (*self.pos[n], *self.size.get(n, (1, 1)))
            for i in range(int(x // 1), int(-(-(x + w) // 1))):
                for j in range(int(y // 1), int(-(-(y + h) // 1))):
                    taken.add((i, j))
        for r in range(1, 60):  # 호스트에서 가까운 빈 칸 오른쪽이 먼저
            for x in range(r, -r - 1, -1):
                for y in sorted({r - abs(x), abs(r - abs(x)) * -1}, reverse=True):
                    if (x, y) not in taken:
                        return (x, y)

    def target(self, src, side, p):
        """가장자리를 넘을 때 들어갈 기기와 그 기기에서의 위치 비율. 기기 크기와 위치가 달라도 실제 겹치는 곳으로 들어간다"""
        ax = 0 if side in ("left", "right") else 1
        sign, perp = D[side][ax], 1 - ax
        ss, sl = self.span(src, ax)
        ps, pl = self.span(src, perp)
        c = ps + min(max(p, 0.0), 1.0) * pl
        ahead, behind = [], []
        for n in self.pos:
            if n == src or not self.online(n):
                continue
            ds, dl = self.span(n, ax)
            qs, ql = self.span(n, perp)
            dd = (ds + dl / 2 - (ss + sl / 2)) * sign  # 진행 방향으로 얼마나 앞인지
            gap = (ds - (ss + sl)) if sign > 0 else (ss - (ds + dl))
            off = 0 if qs - 1e-9 <= c <= qs + ql + 1e-9 else min(abs(c - qs), abs(c - qs - ql))
            if dd > 0 and off and gap < -1e-9:
                continue  # 옆에 나란히 있으면서 조금 비껴 있을 뿐인 기기는 그쪽에 있는 것이 아니다
            (ahead if dd > 0 else behind).append(((round(off, 6), max(gap, 0), dd), n, qs, ql))
        seam = True  # 맞닿은 기기 사이의 진짜 경계인지
        if ahead:
            k, n, qs, ql = min(ahead)
            seam = k[0] == 0
        elif self.set["wrap"] and ax == 0 and behind:  # 위아래는 잇지 않는다 맨 위로 올렸는데 아래에 있는 기기의 밑에서 나오면 헷갈린다
            _, n, qs, ql = min(behind, key=lambda t: (t[0][0], t[0][2]))  # 가장 먼 쪽
            seam = False
        else:
            return None, 0.5, False
        return n, min(max((c - qs) / ql, 0.0), 1.0), seam

    def neighbor(self, src, side, p=0.5):
        return self.target(src, side, p)[0]

    async def switch(self, dst, side="center", p=0.5):
        if not self.online(dst) or dst == self.active:
            return
        old, self.active = self.active, dst
        # y 는 옛 클라이언트용. 떠나는 기기의 연결이 느려도 들어갈 기기는 기다리지 않는다
        await asyncio.gather(self.send(dst, {"t": "enter", "side": side, "p": p, "y": p}), self.send(old, {"t": "leave"}))
        await self.push()
        await self.pull(dst)

    async def switch_index(self, i):
        names = list(self.pos)
        if 1 <= i <= len(names):
            await self.switch(names[i - 1])

    async def edge(self, src, side, p):
        if src != self.active or not self.set["edge"] or side not in D:
            return
        d, q, seam = self.target(src, side, p)
        if d and (seam or DEAD <= p <= 1 - DEAD):  # 기기끼리 맞닿은 경계는 끝까지 되고 바깥 가장자리는 모서리를 막는다
            pass
        else:
            return
        if d:
            await self.switch(d, OPP[side], q)

    def speed(self, up):
        """지금 조종 중인 기기의 포인터 속도를 25퍼센트씩 올리거나 내린다"""
        n = self.active
        if n == self.host:
            return
        self.set_speed(n, self.speeds.get(n, 1.0) * (1.25 if up else 0.8))
        self.host_cb({"t": "speed", "n": n, "v": self.speeds[n]})

    def set_speed(self, n, v, wheel=False):
        (self.wheels if wheel else self.speeds)[n] = round(min(4.0, max(0.25, v)), 2)
        self.on_change()

    async def forward(self, m):
        n = self.active
        p = self.peers.get(n)
        if p is None:
            return
        if m["t"] == "move":
            if time.time() - self.nigh > 1:
                self.near()
            # 느린 기기에 이동이 쌓이면 합쳐서 한 번에 보낸다 지연이 늘어나지 않고 총 이동량은 같다
            k = self.speeds.get(n, 1.0)
            fx, fy = m["dx"] * k + p.rem[0], m["dy"] * k + p.rem[1]
            p.mv[0] += int(fx)  # 소수점 나머지는 다음 이동에 더해 속도가 정확히 유지된다
            p.mv[1] += int(fy)
            p.rem = [fx - int(fx), fy - int(fy)]
            if not p.pump:
                p.pump = True
                asyncio.ensure_future(self._pump(n, p))
            return
        if m["t"] == "scroll":
            step = 1 if p.kind == "pc" else 0.25  # 옛 윈도 프로그램은 한 칸보다 작은 휠을 버린다
            v = m["dy"] * self.wheels.get(n, 1.0) + (p.roll if p.roll * m["dy"] > 0 else 0.0)  # 방향을 바꾸면 남은 것은 버린다
            dy = int(v / step + (1e-6 if v > 0 else -1e-6)) * step
            p.roll = v - dy
            if not dy:
                return
            m = {"t": "scroll", "dy": dy}
        async with p.lock:  # 이동과 버튼 키의 순서를 지킨다
            await self._drain(n, p)
            await self.send(n, self._hangul(p, m) if p.ko else m)

    def _hangul(self, p, m):
        """한글 상태면 글쇠를 모아 글자로 바꾼다. del 은 바꿔 넣을 바로 앞의 글자다"""
        if m["t"] == "btn":
            p.jamo = ""  # 다른 곳을 눌렀을 수 있다
        if m["t"] != "key" or not m["down"] or (m.get("name") or "").startswith("shift"):
            return m
        old, c = p.jamo, m.get("c", "")
        if m.get("vk") == 0x15:
            self.ko, p.jamo = not self.ko, ""
            return {"t": "ko", "on": self.ko}
        if self.ko and c.isascii() and c.isalpha():
            done, p.jamo = hangul.add(old, c)
            return {**m, "c": (hangul.text(done) if done != old else "") + hangul.text(p.jamo), "del": "" if done == old else hangul.text(old)}
        if m.get("k") == "BackSpace" and len(old) > 1:
            p.jamo = old[:-1]
            return {**m, "k": "", "c": hangul.text(p.jamo), "del": hangul.text(old)}
        p.jamo = ""
        return m

    async def _drain(self, n, p):
        dx, dy = p.mv
        p.mv = [0, 0]
        if (dx or dy) and self.active == n:
            await self.send(n, {"t": "move", "dx": dx, "dy": dy})

    async def _pump(self, n, p):
        try:
            while p.mv[0] or p.mv[1]:
                async with p.lock:
                    await self._drain(n, p)
        finally:
            p.pump = False

    def add_share(self, path):
        token = secrets.token_urlsafe(16)
        self.shares[token] = pathlib.Path(path)
        return token

    def url(self, token):
        tls = self.meta.get("tls")
        base = self.public or f"{'https' if tls else 'http'}://{self.meta['ip']}:{tls or self.meta['port']}"
        return f"{base}/f/{token}/{urllib.parse.quote(self.shares[token].name)}"

    async def announce(self, src, token, name, size=0, isdir=False, to=None):
        """파일을 스스로 받아 저장하는 기기들에 알린다 사람이 링크를 누르지 않아도 바로 받는다"""
        for n in list(self.pos):
            if n != src and (to is None or n in to) and (self.peers[n].files if n in self.peers else n in self.secured):
                w = self.wait.setdefault(n, {})
                w[token] = (name, size, time.time(), isdir)
                if len(w) > 50:
                    del w[next(iter(w))]
                await self.tell_file(n, token)

    async def tell_file(self, n, token):
        if n in self.peers and self.peers[n].ip == bt.IP:
            return  # 블루투스로는 받을 수 없다 와이파이로 다시 붙으면 그때 알린다
        name, size, _, isdir = self.wait[n][token]
        await self.send(n, {"t": "file", "p": f"/f/{token}/{urllib.parse.quote(name)}?d={urllib.parse.quote(n, safe='')}", "name": name, "size": size, "dir": isdir})

    async def missed(self, n):
        """끊겨 있는 동안 온 파일을 하루까지 다시 알린다"""
        for token, (_, _, at, _) in list(self.wait.get(n, {}).items()):
            if time.time() - at < 86400 and (token in self.live or token in self.shares and self.shares[token].is_file()):
                await self.tell_file(n, token)
            else:
                self.wait[n].pop(token, None)

    async def link(self, token, host=True, to=None):
        """스스로 받지 못하는 기기(웹 태블릿과 옛 버전)와 호스트에는 링크를 클립보드로 준다"""
        for n in [self.host, *self.peers]:
            if host and n == self.host or n in self.peers and not self.peers[n].files and (to is None or n in to):
                await self.send(n, {"t": "clip", "text": self.url(token)})

    async def offer(self, path, to=None):
        """호스트에 있는 파일이나 폴더를 모든 기기나 to 에 든 기기로 보낸다"""
        path = pathlib.Path(path)
        if to and not set(to) <= set(self.targets(self.host)):
            raise ValueError("보낼 기기가 없습니다")
        if isdir := path.is_dir():
            path = await asyncio.to_thread(self._zip, folder.walk(path), folder.title(path))
        token = self.add_share(path)
        await self.announce(self.host, token, path.name, path.stat().st_size, isdir, to)
        await self.link(token, to is None, to)
        return self.url(token)

    def _zip(self, items, name, pre=""):
        # shortcut: 끊긴 기기가 나중에 받도록 프로그램을 다시 켤 때까지 남긴다 디스크가 모자라면 하루 지난 것을 지우게 바꾼다
        z = self.tmp / (pre + secrets.token_hex(4)) / f"{name}.zip"
        z.parent.mkdir(parents=True)
        try:
            with open(z, "wb") as f:
                f.writelines(folder.pack(items))
        except BaseException:
            z.unlink(missing_ok=True)
            raise
        folder.trim(self.tmp)
        return z

    async def copied(self, src, id_, paths=None):
        """탐색기에서 파일을 복사했다. 바로 퍼뜨리지 않고 마우스가 넘어간 PC 에만 그때 넘긴다"""
        self.cf, self.got = {"id": id_, "src": src, "paths": paths}, set()
        await self.tell_copied()
        await self.pull(self.active)  # 크기를 재는 사이 이미 넘어갔을 수 있다

    async def uncopied(self, src=None):
        """다른 것을 복사했으므로 복사해 둔 파일을 잊는다"""
        if self.cf and src in (None, self.cf["src"]):
            self.cf = None
            await self.tell_copied()

    async def tell_copied(self):
        for n, p in list(self.peers.items()):
            if p.share and p.kind == "tablet":  # 안드로이드는 Ctrl+V 를 눌렀을 때 달라고 한다
                await self.send(n, {"t": "clipfiles", "on": bool(self.cf) and self.set["clipboard"] and self.cf["src"] != n})

    async def pull(self, n, save=False):
        """복사해 둔 파일을 n 에 넘긴다. PC 는 클립보드에 넣고 save 면 그냥 파일로 저장한다. 지금 조종 중인 기기만 받을 수 있다"""
        p, c = self.peers.get(n), self.cf
        if not c or n != self.active or not self.set["clipboard"] or n == c["src"] or n in self.got:
            return
        if n != self.host and not (p and p.share and (save or p.kind == "pc")):
            return
        self.got.add(n)
        if c["src"] == self.host:
            self.job = asyncio.ensure_future(self._give(n, c, save))
        else:
            await self.send(c["src"], {"t": "want", "id": c["id"], "to": n, "save": save})

    async def _give(self, n, c, save):
        try:
            if save and len(c["paths"]) == 1:
                await self.offer(c["paths"][0], [n])
                return
            top = "복사한 파일 " + time.strftime("%H%M%S") if save else "clip"
            z = await asyncio.to_thread(self._zip, folder.many(c["paths"], top), top, "clip-")
            token = self.add_share(z)
            if save:
                await self.announce(self.host, token, z.name, z.stat().st_size, True, [n])
            else:
                await self.announce_clip(n, token, z.name, z.stat().st_size, c["id"])
        except (OSError, ValueError) as e:
            self.got.discard(n)
            self.host_cb({"t": "note", "text": f"복사한 파일을 넘기지 못했습니다\n{e}"})

    async def announce_clip(self, n, token, name, size, id_):
        await self.send(n, {"t": "file", "p": f"/f/{token}/{urllib.parse.quote(name)}", "name": name, "size": size, "dir": True, "clip": id_})

    async def clip_image(self, src, b64):
        await self.uncopied()
        if self.set["clipboard"]:
            tok = secrets.token_urlsafe(16)
            self.pic = (tok, base64.b64decode(b64))
            for n in [self.host, *self.peers]:
                if n != src and n in self.peers and self.peers[n].fetch:
                    await self.send(n, {"t": "clipget", "k": tok})  # 큰 이미지가 마우스와 같은 통로를 막지 않게 따로 받아 가게 한다
                elif n != src and (n == self.host or n in self.peers and self.peers[n].kind == "pc"):
                    await self.send(n, {"t": "clipimg", "png": b64})

    async def clip(self, src, text, force=False):
        await self.uncopied()
        if self.set["clipboard"] or force:
            for n in [self.host, *self.peers]:
                if n != src:
                    await self.send(n, {"t": "clip", "text": text})

    async def join(self, name, peer):
        old = self.peers.get(name)
        before, self.vers[name] = self.vers.get(name, 0), peer.ver
        if before and peer.ver > before:  # 업그레이드 뒤 다시 붙으면 완료를 호스트에 알린다
            self.host_cb({"t": "upgraded", "n": name, "v": peer.ver})
        self.peers[name] = peer
        if name not in self.pos:
            self.pos[name] = self.free_cell()
            self.base.pop(name, None)
        self.see(name, peer.w, peer.h, peer.mm)
        self.fit()
        if peer.secure:
            self.secured.add(name)
        if old:
            await self.uncopied(name)  # 다시 붙은 기기는 전에 복사했다고 알린 것을 모른다
            asyncio.ensure_future(old.ws.close())  # 끊긴 옛 연결은 닫는 데 10초까지 걸리므로 기다리지 않는다
            if self.active == name:  # 새 연결은 조종 중인 줄 모르므로 호스트로 되돌린다
                self.active = self.host
                self.host_cb({"t": "enter", "side": "center", "p": 0.5})
        self.on_change()
        await self.push()
        await self.light(name)
        if self.carried(name):
            await self.presence()
        elif self.home:  # 자다 깨어 다시 붙은 기기는 폰이 돌아온 것을 모른다
            await self.send(name, {"t": "presence", "home": True})

    async def battery(self, name, v):
        """기기의 배터리를 적어 두고 충전하지 않는데 15퍼센트 아래로 내려가면 호스트에 한 번 알린다. 배터리가 없는 기기는 None 이다"""
        if v is None or v == self.bat.get(name):
            return
        self.bat[name] = v
        if v[1] or v[0] > 20:
            self.low.discard(name)
        elif v[0] <= 15 and name not in self.low and name != self.host:  # 호스트 자신은 윈도가 알린다
            self.low.add(name)
            self.host_cb({"t": "low", "n": name, "v": v[0]})
        await self.push()

    def carried(self, name, peer=None):
        """들고 다니는 폰인지 본다. 고른 폰이 있으면 그 폰만이고 집에 두는 다른 폰은 공유 기기로 친다"""
        p = peer or self.peers.get(name)
        return bool(p and p.phone and self.main in ("", name))

    async def drop(self, name, peer):
        if self.peers.get(name) is not peer:
            return
        del self.peers[name]
        self.bat.pop(name, None)  # 끊긴 기기의 옛 값을 지금 값처럼 보이지 않는다
        await self.uncopied(name)
        if self.active == name:
            self.active = self.host
            self.host_cb({"t": "enter", "side": "center", "p": 0.5})
        await self.push()
        if self.carried(name, peer):
            self.last_ip = "" if peer.ip == bt.IP else peer.ip  # 블루투스가 끊겼으면 정말 멀어진 것이다
            await self.presence()

    def woke(self, gap, used):
        """이 컴퓨터가 자다 깨어 사람이 쓰기 시작했으면 참. 윈도가 밤에 혼자 깨어 점검할 때는 아무도 쓰지 않으므로 거짓이다"""
        if gap > 30:
            self.slept = used
        elif self.slept is not None and used != self.slept:
            self.slept = None
            return True
        return False

    def rouse(self):
        """메인 컴퓨터가 켜졌으니 꺼진 PC 는 켜고 붙어 있거나 곧 붙는 기기는 화면을 켠다"""
        if self.set["wake"]:
            if self.rousing:
                self.rousing.cancel()
            self.rousing = asyncio.ensure_future(self._rouse())

    async def _rouse(self):
        self.lit = set()
        for n in list(self.peers):
            await self.light(n)
        for s in self.rounds:
            await asyncio.sleep(s)
            await asyncio.to_thread(self.magic, [m for n, m in self.macs.items() if n in self.pos and not self.online(n)], self.meta.get("ip", ""))
        self.lit = None

    async def light(self, n):
        """깨우는 동안 기기마다 한 번만 화면을 켜게 한다. 들고 다니는 폰으로 고른 폰은 빼 둔다"""
        if self.lit is not None and n not in self.lit and n != self.main:
            self.lit.add(n)
            await self.send(n, {"t": "wakeup"})

    async def presence(self):
        """폰이 하나라도 접속해 있으면 집에 있는 것이다 돌아오면 바로 알리고 떠나면 유예 뒤에 알린다"""
        here = any(map(self.carried, self.peers))
        if self.away_task:
            self.away_task.cancel()
            self.away_task = None
        if here and self.home is not True:
            self.home = True
            await self.tell(True)
        elif not here and self.home:
            self.away_task = asyncio.ensure_future(self._away())

    async def _away(self):
        await asyncio.sleep(self.grace)
        while await asyncio.to_thread(self.alive, self.last_ip):  # 앱만 끊긴 것이면 나간 것이 아니다
            await asyncio.sleep(self.grace)
        self.home = False
        await self.tell(False)

    async def tell(self, home):
        for n in [self.host, *self.peers]:
            if not self.carried(n):
                await self.send(n, {"t": "presence", "home": home, "sleep": self.set["sleep"]})

    async def set_main(self, name):
        self.main = name
        self.on_change()
        await self.presence()

    def open_pair(self):
        """새 기기 연결을 2분 동안 다섯 번까지 받는다"""
        self.pair_until, self.pair_tries = time.time() + 120, 5

    def see(self, name, w, h, mm=0):
        """기기의 화면 크기와 방향을 적고 배치에 맞춘다. 바뀐 것이 있으면 참이다"""
        p = self.peers.get(name)
        c = layout.cells(w, h, mm, p.kind if p else "pc", bool(p and p.phone))
        if not c or self.seen.get(name) == c or name not in self.pos:
            return False
        self.seen[name] = c
        return self.fit()

    def fit(self):
        """알려 온 화면대로 크기를 바꾸고 서로 붙어 있던 기기들을 다시 붙인다"""
        if not self.set["auto"]:
            return False
        was = dict(self.pos), dict(self.size)
        for n in self.pos:
            self.base.setdefault(n, (*self.pos[n], *self.size.get(n, (1, 1))))
            if n in self.seen:
                w, h, wide = self.seen[n]
                if n in self.hand:
                    w, h, then = self.hand[n]
                    if then != wide:  # 손으로 정한 크기도 눕히거나 세우면 따라 돈다
                        w, h = h, w
                self.size[n] = (w, h)
        self.pos.update(layout.settle({n: self.base[n] for n in self.pos}, {n: self.size.get(n, (1, 1)) for n in self.pos}, self.host))
        return was != (self.pos, self.size)

    def keep(self):
        """지금 보이는 배치를 사용자가 놓은 배치로 삼는다"""
        self.base = {n: (*self.pos[n], *self.size.get(n, (1, 1))) for n in self.pos}

    async def resized(self, name, w, h, mm=0):
        """화면이 돌아가거나 해상도가 바뀌었다"""
        if self.see(name, w, h, mm):
            self.on_change()
            await self.push()

    async def set_rect(self, name, x, y, w=None, h=None):
        """위치와 크기를 바꾼다 0.25칸 단위이고 다른 기기와 겹쳐도 된다"""
        if name not in self.pos:
            return
        sn = lambda v: round(float(v) * 4) / 4
        w0, h0 = self.size.get(name, (1, 1))
        w = min(8.0, max(0.25, sn(w0 if w is None else w)))
        h = min(8.0, max(0.25, sn(h0 if h is None else h)))
        self.pos[name] = (sn(x), sn(y))
        self.size[name] = (w, h)
        if self.set["auto"] and (w, h) != (w0, h0):
            self.hand[name] = (w, h, self.seen[name][2] if name in self.seen else w >= h)
        self.keep()
        self.on_change()
        await self.push()

    async def set_pos(self, name, x, y):
        await self.set_rect(name, x, y)

    async def rotate_key(self, key, to):
        """새 키로 바꾼다. to 에 든 (사용자가 확인한) 연결에만 새 키를 건네고 나머지는 끊겨서 다시 연결해야 한다"""
        self.key = key
        self.legacy_until = 0.0  # 새 키는 평문으로 받지 않는다
        self.on_change()
        for p in to:
            if p.secure:
                try:  # 이름으로 보내면 그사이 같은 이름으로 바뀐 연결에 갈 수 있어 확인한 연결에 바로 보낸다
                    await p.ws.send_str(json.dumps({"t": "rekey", "key": key}))
                except (ConnectionError, RuntimeError):
                    pass
        await asyncio.gather(*(p.ws.close() for p in list(self.peers.values())))
        await self.push()

    def near(self):
        """마우스가 곧 넘어갈 수 있으니 기기들의 와이파이를 미리 깨운다. 자던 무선은 첫 신호를 늦게 받는다"""
        self.nigh = time.time()
        asyncio.ensure_future(self.hb("near"))

    async def hb(self, t="hb"):
        """끊긴 연결을 양쪽이 빨리 알아채도록 작은 신호를 보낸다"""
        for n, p in list(self.peers.items()):
            if not p.beat or p.beat.done():  # 한 기기로 보내기가 막혀도 다른 기기의 신호가 늦지 않게 따로 보낸다
                p.beat = asyncio.ensure_future(self.send(n, {"t": t}))

    async def forget(self, name):
        """접속 중이 아닌 기기를 배치에서 지운다 (호스트는 지울 수 없다)"""
        if name != self.host and not self.online(name) and name in self.pos:
            del self.pos[name]
            for d in self.size, self.seen, self.hand:
                d.pop(name, None)
            self.keep()
            self.speeds.pop(name, None)
            self.wheels.pop(name, None)
            self.secured.discard(name)
            self.vers.pop(name, None)
            if self.main == name:
                self.main = ""
            self.wait.pop(name, None)
            self.on_change()
            await self.push()

    async def set_option(self, k, v):
        if k in self.set:
            self.set[k] = bool(v)
            if k == "auto" and v:  # 다시 켜면 손으로 정한 크기도 버리고 새로 맞춘다
                self.hand.clear()
                self.keep()
                self.fit()
            self.on_change()
            await self.push()
