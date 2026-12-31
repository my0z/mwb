"""화면의 실제 크기로 배치 그림의 칸 크기를 정하고 크기가 바뀐 기기들을 다시 맞붙인다"""


def snap(v):
    return round(v * 4) / 4


def number(v, lo, hi):
    """밖에서 온 값이 범위 안의 수일 때만 쓴다"""
    return v if type(v) in (int, float) and lo <= v <= hi else 0


def cells(w, h, mm=0, kind="pc", phone=False):
    """화면의 픽셀 수와 긴 쪽 길이(밀리미터)로 (가로 세로 가로가 긴지) 를 정한다. 모르면 None 이다

    폰이 모니터 옆에서 너무 작아 글과 단추가 안 보이지 않게 크기 차이는 제곱근으로 줄인다. 24인치 모니터의 가로가 2칸이다"""
    w, h, mm = number(w, 1, 100000), number(h, 1, 100000), number(mm, 80, 3000)
    if not w or not h:
        return None
    mm = mm or (max(w, h) * 25.4 / 96 if kind == "pc" else 150 if phone else 250)  # 길이를 알리지 않는 옛 버전은 어림한다
    long = 2 * (min(max(mm, 80), 3000) / 530) ** 0.5
    fit = lambda v: min(8.0, max(0.25, snap(long * v / max(w, h))))
    return fit(w), fit(h), w >= h


def apart(a, b, ax):
    """두 네모가 그 축에서 떨어진 거리. 겹치면 음수다"""
    return max(b[ax] - a[ax] - a[ax + 2], a[ax] - b[ax] - b[ax + 2])


def far(a, b):
    """두 네모가 떨어진 정도. 모서리만 닿은 것은 변이 맞닿은 것보다 멀다"""
    x, y = apart(a, b, 0), apart(a, b, 1)
    return max(x, 0) + max(y, 0), min(x, y) >= 0


def settle(base, size, root):
    """base {이름: (x y 가로 세로)} 에서 크기가 size 로 바뀌었을 때의 자리 {이름: (x y)}. root 는 움직이지 않는다

    늘 처음 배치에서 다시 셈하므로 폰을 눕혔다 세우면 원래 배치로 돌아온다"""
    out = {root: (*base[root][:2], *size[root])}
    while len(out) < len(base):
        # 이미 놓은 것과 가장 가까운 기기를 골라 같은 쪽에 같은 간격으로 붙인다
        _, n, p = min(((far(base[n], base[p]), i, j), n, p) for i, n in enumerate(base) if n not in out for j, p in enumerate(out))
        b, q, now = base[n], base[p], out[p]
        ax = 0 if apart(b, q, 0) >= apart(b, q, 1) else 1
        at = [0.0, 0.0]
        after = b[ax] + b[ax + 2] / 2 >= q[ax] + q[ax + 2] / 2
        at[ax] = now[ax] + now[ax + 2] + apart(b, q, ax) if after else now[ax] - apart(b, q, ax) - size[n][ax]
        o = 1 - ax  # 나란한 축에서는 가운데가 놓인 비율을 지킨다
        at[o] = snap(now[o] + (b[o] + b[o + 2] / 2 - q[o]) / q[o + 2] * now[o + 2] - size[n][o] / 2)
        if apart(b, q, o) < 0:  # 맞닿아 있던 변이 어긋나 떨어지지 않게 한 칸의 4분의 1은 겹쳐 둔다
            at[o] = min(max(at[o], now[o] - size[n][o] + 0.25), now[o] + now[o + 2] - 0.25)
        out[n] = (*clear(n, at, base, size, out), *size[n])
    return {n: r[:2] for n, r in out.items()}


def clear(n, at, base, size, out):
    """원하는 자리가 이미 놓인 기기와 새로 겹치면 겹치지 않는 가장 가까운 자리를 고른다. 위아래 양옆 순서가 바뀌는 자리는 피한다"""
    w, h = size[n]
    rest = [p for p in out if max(apart(base[n], base[p], 0), apart(base[n], base[p], 1)) >= 0]  # 사용자가 겹쳐 놓은 것은 그대로 둔다
    best = None
    for x in {at[0], *(out[p][0] + out[p][2] for p in rest), *(out[p][0] - w for p in rest)}:
        for y in {at[1], *(out[p][1] + out[p][3] for p in rest), *(out[p][1] - h for p in rest)}:
            r = x, y, w, h
            if any(max(apart(r, out[p], 0), apart(r, out[p], 1)) < 0 for p in rest):
                continue
            swapped = sum(not any(apart(base[n], base[p], i) >= 0 and apart(r, out[p], i) >= 0 and (base[n][i] > base[p][i]) == (r[i] > out[p][i]) for i in (0, 1)) for p in rest)
            key = swapped, abs(x - at[0]) + abs(y - at[1]), x, y
            best = min(best or key, key)
    return best[2:]
