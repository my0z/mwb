"""클립보드 이미지 (윈도 전용). 다른 운영체제는 텍스트만 다룬다."""
import base64, ctypes, io, os, struct, sys, time

WIN = sys.platform == "win32"


def seq():
    return ctypes.windll.user32.GetClipboardSequenceNumber() if WIN else None


class Watch:
    """클립보드 일련번호가 바뀐 때만 True (윈도 밖에서는 늘 True)"""

    def __init__(self):
        self.s = seq()

    def changed(self):
        s = seq()
        if s is None:
            return True
        ch, self.s = s != self.s, s
        return ch

    def mark(self):  # 우리가 쓴 변경은 다시 보내지 않는다
        self.s = seq()


def private():
    """암호 관리자처럼 기록에 남기지 말라고 표시한 내용인지"""
    if not WIN:
        return False
    import win32clipboard as w
    return any(w.IsClipboardFormatAvailable(w.RegisterClipboardFormat(f)) for f in (
        "ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore", "CanIncludeInClipboardHistory"))


def get():
    """클립보드의 이미지를 PNG 바이트로 (없으면 None)"""
    if not WIN:
        return None
    from PIL import Image, ImageGrab
    try:
        im = ImageGrab.grabclipboard()
    except Exception:
        return None
    if not isinstance(im, Image.Image):
        return None  # 파일 목록이나 비어 있음
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _open(w):
    """다른 프로그램이 잠깐 쓰고 있으면 기다렸다가 연다"""
    for i in range(20):
        try:
            return w.OpenClipboard()
        except Exception:
            if i == 19:
                raise
            time.sleep(0.02)


def files():
    """탐색기에서 복사한 파일과 폴더의 경로들. 다른 기기에서 받아 넣어 둔 것은 다시 퍼뜨리지 않게 뺀다"""
    if not WIN:
        return []
    import win32clipboard as w
    if not w.IsClipboardFormatAvailable(w.CF_HDROP):
        return []
    try:
        _open(w)
    except Exception:
        return []
    try:
        l = list(w.GetClipboardData(w.CF_HDROP))
    except Exception:
        return []
    finally:
        w.CloseClipboard()
    return [p for p in l if os.sep + ".mwb-send" + os.sep not in p and os.path.exists(p)]


def put_files(paths):
    """탐색기에서 Ctrl+V 로 붙여넣을 수 있게 파일들을 클립보드에 넣는다"""
    if not WIN:
        return
    import win32clipboard as w
    data = struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(map(str, paths)) + "\0\0").encode("utf-16-le")
    _open(w)
    try:
        w.EmptyClipboard()
        w.SetClipboardData(w.CF_HDROP, data)
    finally:
        w.CloseClipboard()


def put(png):
    if not WIN:
        return
    import win32clipboard as w
    from PIL import Image
    out = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(out, "BMP")
    _open(w)
    try:
        w.EmptyClipboard()
        w.SetClipboardData(w.CF_DIB, out.getvalue()[14:])  # BMP 파일 머리 14바이트는 뺀다
    finally:
        w.CloseClipboard()


def enc(b):
    return base64.b64encode(b).decode()


def dec(s):
    return base64.b64decode(s)
