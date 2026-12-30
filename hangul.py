"""두벌식 자판으로 친 글쇠를 한글로 모은다. 안드로이드와 웹 태블릿에는 입력기를 거치지 않고 글자를 바로 넣으므로 호스트가 모아서 보낸다"""
KEYS = dict(zip("rRseEfaqQtTdwWczxvgkoiOjpuPhynbml", "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎㅏㅐㅑㅒㅓㅔㅕㅖㅗㅛㅜㅠㅡㅣ"))
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
PAIR = {"ㅗㅏ": "ㅘ", "ㅗㅐ": "ㅙ", "ㅗㅣ": "ㅚ", "ㅜㅓ": "ㅝ", "ㅜㅔ": "ㅞ", "ㅜㅣ": "ㅟ", "ㅡㅣ": "ㅢ",
        "ㄱㅅ": "ㄳ", "ㄴㅈ": "ㄵ", "ㄴㅎ": "ㄶ", "ㄹㄱ": "ㄺ", "ㄹㅁ": "ㄻ", "ㄹㅂ": "ㄼ", "ㄹㅅ": "ㄽ", "ㄹㅌ": "ㄾ", "ㄹㅍ": "ㄿ", "ㄹㅎ": "ㅀ", "ㅂㅅ": "ㅄ"}


def split(buf):
    """한 글자를 이루는 자모를 첫소리 가운뎃소리 끝소리로 나눈다"""
    n = 1 if buf and buf[0] in CHO else 0
    v = n
    while v < len(buf) and buf[v] in JUNG:
        v += 1
    return buf[:n], buf[n:v], buf[v:]


def text(buf):
    c, v, f = split(buf)
    v, f = PAIR.get(v, v), PAIR.get(f, f)
    return chr(0xAC00 + (CHO.index(c) * 21 + JUNG.index(v)) * 28 + JONG.index(f or " ")) if c and v else c + v


def add(buf, key):
    """모으던 자모에 글쇠 하나를 더해 (다 된 글자의 자모, 아직 모으는 자모) 를 준다"""
    j = KEYS.get(key) or KEYS[key.lower()]
    c, v, f = split(buf)
    if j in JUNG:
        if f:
            return buf[:-1], buf[-1] + j  # 끝소리는 다음 글자의 첫소리로 넘어간다
        return ("", buf + j) if not v or v + j in PAIR else (buf, j)
    return ("", buf + j) if not buf or c and v and (f + j in PAIR if f else j in JONG) else (buf, j)
