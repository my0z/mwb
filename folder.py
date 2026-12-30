"""폴더를 압축 없는 zip 하나로 묶어 보내고 받는 쪽에서 다시 폴더로 푼다"""
import os, pathlib, re, secrets, shutil, time, zipfile

CHUNK = 1 << 20


def safe_name(name):
    """받은 이름으로 다른 폴더에 쓰거나 윈도 예약 이름을 쓰지 못하게 한다"""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", str(name)).strip(" .")[-150:] or "file"
    return "_" + name if re.match(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name, re.I) else name


def title(top):
    return pathlib.Path(top).name or "드라이브"  # D:/ 처럼 이름이 없는 경우


def walk(top):
    """(실제 경로 zip 안의 이름) 읽지 못하는 폴더가 있으면 빠뜨리지 않고 오류를 낸다. 링크는 폴더 밖을 가리킬 수 있어 뺀다"""
    top = pathlib.Path(top)

    def fail(e):
        raise e

    for d, dirs, names in os.walk(top, onerror=fail):
        dirs[:] = [n for n in dirs if n != ".mwb-send" and not os.path.islink(os.path.join(d, n))]
        rel = pathlib.Path(title(top), pathlib.Path(d).relative_to(top)).as_posix()
        yield d, rel + "/"
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p) and not os.path.islink(p):
                yield p, f"{rel}/{n}"


def many(paths, top):
    """여러 파일과 폴더를 top 이라는 폴더 하나에 담은 것처럼 훑는다. 이름이 겹치면 번호를 붙인다"""
    yield None, top + "/"
    used = set()
    for p in paths:
        name, i = title(p), 1
        stem, ext = (name, "") if os.path.isdir(p) else os.path.splitext(name)
        while name.lower() in used:
            name, i = f"{stem}-{i}{ext}", i + 1
        used.add(name.lower())
        if os.path.isdir(p):
            for q, n in walk(p):
                yield q, f"{top}/{name}/{n.partition('/')[2]}"
        else:
            yield p, f"{top}/{name}"


def size(items, limit=float("inf")):
    """크기 합. limit 을 넘으면 더 세지 않는다"""
    all_ = 0
    for p, n in items:
        if not n.endswith("/"):
            all_ += os.path.getsize(p)
        if all_ > limit:
            break
    return all_


def trim(tmp):
    """복사 붙여넣기용 임시 폴더는 최근 여섯 개만 남긴다"""
    old = sorted(tmp.glob("clip-*"), key=lambda d: d.stat().st_mtime)[:-6]
    for d in old:
        shutil.rmtree(d, ignore_errors=True)


class _Sink:
    def __init__(self):
        self.buf = bytearray()

    def write(self, b):
        self.buf += b
        return len(b)

    def flush(self):
        pass


def pack(items):
    """zip 을 만드는 대로 1MB 이하 조각으로 내보낸다. 임시 파일이 없어 바로 보내기 시작한다"""
    out = _Sink()

    def ready(least):
        while len(out.buf) >= least and out.buf:
            yield bytes(out.buf[:CHUNK])
            del out.buf[:CHUNK]

    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for p, n in items:
            if n.endswith("/"):
                z.writestr(zipfile.ZipInfo(n), b"")
            else:
                with open(p, "rb") as src, z.open(zipfile.ZipInfo.from_file(p, n, strict_timestamps=False), "w", force_zip64=True) as dst:
                    while c := src.read(CHUNK):
                        dst.write(c)
                        yield from ready(CHUNK)
            yield from ready(CHUNK)
    yield from ready(1)


def unpack(path, inbox, clip=False):
    """받은 zip 을 받은편지함에 폴더로 푼다. 다 풀린 뒤에 제 이름으로 바꾸므로 반쯤 풀린 폴더가 보이지 않는다.
    clip 이면 붙여넣기용이라 임시 폴더에 둔 채 안에 든 것들의 경로를 돌려준다"""
    tmp = inbox / ".mwb-send" / (("clip-" if clip else "") + secrets.token_hex(4))
    done = False
    try:
        with zipfile.ZipFile(path) as z:
            tops = {n.split("/")[0] for n in z.namelist()}
            # 우리가 만든 zip 은 압축이 없다 압축된 것은 풀면 디스크를 채우는 폭탄일 수 있어 받지 않는다
            # 여러 항목이 같은 데이터를 겹쳐 가리키는 폭탄은 크기 합이 zip 보다 커서 걸러진다
            if (len(tops) != 1 or any(i.compress_type != zipfile.ZIP_STORED for i in z.infolist())
                    or sum(max(i.file_size, i.compress_size) for i in z.infolist()) > os.path.getsize(path)):
                raise zipfile.BadZipFile("폴더 형식")
            z.extractall(tmp)  # 위로 올라가는 경로와 절대 경로는 파이썬이 걸러낸다
        top, = tmp.iterdir()
        if clip:
            done = True
            trim(tmp.parent)
            return sorted(top.iterdir())
        dest, i = inbox / top.name, 1
        while dest.exists():
            dest, i = inbox / f"{top.name}-{i}", i + 1
        for t in range(20):
            try:
                top.rename(dest)
                return dest
            except OSError:  # 백신이 잠깐 잡고 있으면 조금 뒤에 다시 한다
                if t == 19:
                    raise
                time.sleep(0.25)
    finally:
        if not done:
            shutil.rmtree(tmp, ignore_errors=True)
