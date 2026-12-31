"""화면 크기와 방향을 알려 오면 배치의 칸 크기가 맞춰지고 이웃이 떨어지거나 겹치지 않는지 본다"""
import asyncio, random
import layout
from hub import Hub, Peer
from test_hub import Fake

assert layout.cells(1920, 1080, 530) == (2.0, 1.0, True)
assert layout.cells(1080, 1920, 530) == (1.0, 2.0, False)
assert layout.cells(1440, 3040, 145, "tablet", True) == (0.5, 1.0, False)
for bad in (0, 0), (None, 5), ("a", 1), (float("nan"), 3), (True, 3), (-1, 5), (1e30, 1):
    assert layout.cells(*bad) is None, bad
assert layout.cells(1920, 1080, "x") == layout.cells(1920, 1080)

gap = lambda a, b: max(layout.apart(a, b, 0), layout.apart(a, b, 1))
rnd, loose = random.Random(1), 0
for _ in range(3000):
    # 격자에 서로 붙여 놓은 기기들의 크기를 아무렇게나 바꾼다
    cells = [(0, 0)]
    while len(cells) < rnd.randint(2, 6):
        x, y = rnd.choice(cells)
        dx, dy = rnd.choice([(1, 0), (-1, 0), (0, 1), (0, -1)])
        if (x + dx, y + dy) not in cells:
            cells.append((x + dx, y + dy))
    base = {str(i): (*c, 1, 1) for i, c in enumerate(cells)}
    assert layout.settle(base, {n: (1, 1) for n in base}, "0") == {n: b[:2] for n, b in base.items()}  # 그대로면 움직이지 않는다
    size = {n: (rnd.randint(1, 9) / 4, rnd.randint(1, 9) / 4) for n in base}
    at = layout.settle(base, size, "0")
    out = {n: (*at[n], *size[n]) for n in at}
    assert at["0"] == (0, 0)
    for a in out:
        assert all(gap(out[a], out[b]) >= 0 for b in out if a != b), (base, size, out)
        loose += min(gap(out[a], out[b]) for b in out if a != b) > 0
print("외톨이", loose)
assert not loose


async def main():
    h = Hub("k", "pc")
    await h.resized("pc", 1920, 1080, 530)
    f = Fake()
    await h.join("phone", Peer(f, "tablet", 1440, 3040, True, mm=145))
    assert h.size == {"pc": (2.0, 1.0), "phone": (0.5, 1.0)} and h.pos["phone"][0] == 2.0, (h.pos, h.size)
    before = dict(h.pos)
    await h.resized("phone", 3040, 1440, 145)  # 눕힌다
    assert h.size["phone"] == (1.0, 0.5) and h.pos["phone"][0] == 2.0
    await h.edge("pc", "right", 0.5)
    assert h.active == "phone"
    await h.resized("phone", 1440, 3040, 145)  # 다시 세우면 처음 배치로 돌아온다
    assert h.pos == before
    await h.set_rect("phone", 2, 0, 0.75, 1.5)  # 손으로 정한 크기도 돌리면 따라 돈다
    await h.resized("phone", 3040, 1440, 145)
    assert h.size["phone"] == (1.5, 0.75)
    await h.set_option("auto", False)
    await h.resized("phone", 1440, 3040, 145)
    assert h.size["phone"] == (1.5, 0.75)
    await h.set_option("auto", True)
    assert h.size["phone"] == (0.5, 1.0) and h.pos["phone"][0] == 2.0
    await h.join("old", Peer(Fake(), "pc"))  # 크기를 알리지 않는 기기도 겹치지 않게 놓인다
    r = {n: (*h.pos[n], *h.size.get(n, (1, 1))) for n in h.pos}
    assert all(gap(r[a], r[b]) >= 0 for a in r for b in r if a != b), r


asyncio.run(main())
print("layout ok")
