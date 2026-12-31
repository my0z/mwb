"""진짜 안드로이드(에뮬레이터)에서 옛 앱이 호스트에 붙어 스스로 업데이트되는지 본다. 1.apk 2.apk 3.apk 는 버전만 다른 같은 앱이다"""
import http.server, json, os, pathlib, re, shutil, subprocess, sys, tempfile, threading, time

HERE = pathlib.Path(__file__).parent
KEY, PKG = "test-key-0123456789", "kr.usb.mwb"
home = tempfile.mkdtemp()
pathlib.Path(home, ".mwb.json").write_text(json.dumps({"key": KEY}))


def adb(*a):
    return subprocess.run(["adb", *a], capture_output=True, text=True, timeout=60).stdout.strip()


def sh(c):
    return adb("shell", c)


def version():
    m = re.search(r"versionCode=(\d+)", sh(f"dumpsys package {PKG}"))
    return int(m[1]) if m else 0


def screen():
    sh("uiautomator dump /sdcard/u.xml")
    return sh("cat /sdcard/u.xml")


def host(ver):
    shutil.copy(HERE / f"{ver}.apk", HERE / "MouseWithoutBorders.apk")
    (HERE / "app.ver").write_text(str(ver))
    pathlib.Path(home, "phone").unlink(missing_ok=True)  # 앞 호스트가 남긴 기록을 지금 붙은 것으로 읽지 않는다
    code = """
import server, time, sys, os, asyncio, json
hub, loop, _ = server.start(name='host')
hub.main = 'other'
hub.host_cb = lambda m: open(sys.argv[3], 'w').write(m['text']) if m['t'] == 'clip' else m['t'] == 'low' and open(sys.argv[3] + '.low', 'w').write(str(m['v']))

async def typed(keys):
    await hub.send('phone', {'t': 'update'})
    await hub.switch('phone')
    for x in keys:
        await hub.forward({'t': 'key', 'name': None, 'c': '' if x in '<^' else x, 'vk': 21 if x == '^' else 1, 'k': 'BackSpace' if x == '<' else x, 'down': True})
    for k, c, down in ('ctrl_l', '', True), ('a', 'a', True), ('c', 'c', True), ('ctrl_l', '', False):
        await asyncio.sleep(.3)
        await hub.forward({'t': 'key', 'name': k if not c else None, 'c': c, 'vk': ord(c.upper()) if c else 162, 'k': k, 'down': down})

async def enter(keys):
    await hub.switch('phone')
    for x in [*keys, 'Return']:
        await hub.forward({'t': 'key', 'name': 'enter' if x == 'Return' else None, 'c': '' if x == 'Return' else x, 'vk': 1, 'k': x, 'down': True})

async def tab(n):
    await hub.switch('phone')
    for k, down in [('alt_l', True)] + [('tab', True), ('tab', False)] * n + [('alt_l', False)]:
        await hub.forward({'t': 'key', 'name': k, 'c': '', 'vk': 1, 'k': 'Tab' if k == 'tab' else k, 'down': down})
        await asyncio.sleep(.2)

last = ''
while 1:
    c = open(sys.argv[2]).read() if os.path.exists(sys.argv[2]) else ''
    if c and c != last:
        last = c
        loop.call_soon_threadsafe(hub.rouse) if c == 'boot' else asyncio.run_coroutine_threadsafe(enter(c[1:]), loop) if c.startswith('!') else asyncio.run_coroutine_threadsafe(tab(int(c[1])), loop) if c.startswith('@') else asyncio.run_coroutine_threadsafe(typed(c.strip()) if c.startswith('^') else hub.tell(c == 'home'), loop)
    p = hub.peers.get('phone')
    open(sys.argv[1], 'w').write(str(p.ver if p else 0))
    open(sys.argv[1] + '.size', 'w').write(json.dumps(hub.size.get('phone')))
    time.sleep(.5)
"""
    return subprocess.Popen([sys.executable, "-c", code, home + "/phone", home + "/cmd", home + "/clip"], cwd=HERE, env={**os.environ, "HOME": home})


def linked():
    """호스트에 붙어 있는 폰의 버전. 화면을 읽는 uiautomator 는 접근성 서비스를 잠시 꺼 버려서 쓰지 않는다"""
    try:
        return int(pathlib.Path(home, "phone").read_text() or 0)
    except (OSError, ValueError):
        return 0


def upgrade(ver, sdk):
    p, end, seen = host(ver), time.time() + 100, False
    try:
        while version() != ver:
            focus = sh("dumpsys window | grep mCurrentFocus")
            assert time.time() < end, f"버전 {ver} 로 바뀌지 않았다 설치된 {version()} 붙은 {linked()} {focus} {re.findall('text=.([^\"]+)', screen())}"
            assert sdk < 31 or "packageinstaller" not in focus.lower(), "확인 창이 떴다"
            if "packageinstaller" in focus.lower():  # 안드로이드 11 이하는 확인을 꼭 요구하므로 사람 대신 누른다
                m = re.search(r'resource-id="android:id/button1"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', screen())
                if m:
                    seen = True
                    x1, y1, x2, y2 = map(int, m.groups())
                    sh(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
            time.sleep(2)
        # 바뀐 뒤에도 접근성이 켜진 채로 다시 붙어야 한다
        end = time.time() + 40
        while linked() != ver:
            assert time.time() < end, f"업데이트 뒤 다시 붙지 않았다 {sh('settings get secure enabled_accessibility_services')}"
            time.sleep(1)
        print("버전", ver, "업데이트 됨", "확인 창을 눌렀다" if seen else "확인 창 없음", flush=True)
    finally:
        p.terminate()
        p.wait(10)


def wake_state(want, sec):
    end = time.time() + sec
    while want not in sh("dumpsys power | grep mWakefulness="):
        assert time.time() < end, f"화면 상태가 {want} 로 바뀌지 않았다 {sh('dumpsys power | grep mWakefulness=')} 붙은 버전 {linked()}"
        time.sleep(1)


def browser():
    """크롬 주소줄에서 엔터를 치면 이동하고 웹의 여러 줄 칸에는 진짜 엔터가 들어간다"""
    seen = []

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<meta name=viewport content='width=device-width'><textarea style='width:95vw;height:85vh' onkeydown=\"if(event.key=='Enter')location='/sent'\"></textarea>")

        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("0.0.0.0", 8123), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()

    def wait(path, sec):
        end = time.time() + sec
        while path not in seen and time.time() < end:
            time.sleep(0.5)
        return path in seen

    sh("echo 'chrome --disable-fre --no-default-browser-check --no-first-run' > /data/local/tmp/chrome-command-line; chmod 644 /data/local/tmp/chrome-command-line; am set-debug-app --persistent com.android.chrome; pm grant com.android.chrome android.permission.POST_NOTIFICATIONS")
    sh("am start -a android.intent.action.VIEW -d http://10.0.2.2:8123/start com.android.chrome")
    assert wait("/start", 60), ("크롬이 열리지 않았다", sh("dumpsys window | grep mCurrentFocus"))
    time.sleep(3)
    for i, y in enumerate((0, 150, 200, 250)):  # 주소줄 자리는 버전마다 조금 다르다
        sh(f"input tap 450 {y}" if y else "input keyevent KEYCODE_SEARCH")
        time.sleep(2)
        pathlib.Path(home, "cmd").write_text(f"!10.0.2.2:8123/go{i}")
        if wait(f"/go{i}", 8) or any(p != '/favicon.ico' for p in seen[1:]):
            break
    assert any(re.fullmatch(r"/go\d", p) for p in seen), ("주소줄 엔터로 이동하지 않았다", seen, sh("dumpsys window | grep mCurrentFocus"))
    print("주소줄 엔터로 이동 됨", seen, flush=True)
    time.sleep(3)
    sh("input tap 500 1000")
    time.sleep(3)
    pathlib.Path(home, "cmd").write_text("!hi")
    print("웹 여러 줄 칸 엔터", wait("/sent", 10), sh("dumpsys package com.android.chrome | grep -m1 versionName"), flush=True)


def alt_tab():
    def front(p):
        end = time.time() + 20
        while p not in sh("dumpsys window | grep mCurrentFocus"):
            assert time.time() < end, (p, sh("dumpsys window | grep mCurrentFocus"))
            time.sleep(0.5)
        time.sleep(2)

    for p in PKG, "com.android.chrome", "com.android.settings":
        sh(f"monkey -p {p} -c android.intent.category.LAUNCHER 1")
        front(p)
    pathlib.Path(home, "cmd").write_text("@1")
    front("com.android.chrome")
    pathlib.Path(home, "cmd").write_text("@2")
    front(PKG)
    sh("input keyevent KEYCODE_HOME")
    time.sleep(3)
    pathlib.Path(home, "cmd").write_text("@1 ")
    front(PKG)
    print("알트탭 앱 전환 됨", flush=True)


def sleep_and_wake():
    """들고 다니는 다른 폰이 나가면 1분 뒤 화면을 끄고 돌아오면 다시 켠다"""
    sh("svc power stayon true; input keyevent KEYCODE_WAKEUP")
    p, end = host(3), time.time() + 40
    try:
        while linked() != 3:
            assert time.time() < end, "호스트에 붙지 않았다"
            time.sleep(1)
        wake_state("Awake", 5)
        t = time.time()
        pathlib.Path(home, "cmd").write_text("away")
        while "Awake" in sh("dumpsys power | grep mWakefulness="):
            assert time.time() - t < 90, "폰이 나갔는데 화면이 꺼지지 않았다"
            time.sleep(1)
        assert time.time() - t > 50, "기다리지 않고 바로 꺼졌다"
        pathlib.Path(home, "cmd").write_text("home")
        wake_state("Awake", 30)
        print("화면 끄고 켜기 됨", flush=True)
        sh("svc power stayon false; input keyevent KEYCODE_SLEEP")
        time.sleep(3)
        assert "Awake" not in sh("dumpsys power | grep mWakefulness=")
        pathlib.Path(home, "cmd").write_text("boot")
        wake_state("Awake", 30)
        sh("input keyevent KEYCODE_SLEEP")
        time.sleep(3)
        assert "Awake" not in sh("dumpsys power | grep mWakefulness=")
        pathlib.Path(home, "cmd").write_text("@0")
        wake_state("Awake", 15)
        print("꺼진 화면으로 넘어가면 켜기 됨", flush=True)
        sh("svc power stayon true")
        print("메인 컴퓨터가 켜지면 화면 켜기 됨", flush=True)
        sh("am force-stop com.google.android.packageinstaller; input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
        sh(f"am start -n {PKG}/.MainActivity")
        time.sleep(5)
        got = ""
        for i in range(8):  # 탭을 눌러 가며 글을 넣을 수 있는 칸을 찾고 넣은 글은 Ctrl+A 와 Ctrl+C 로 되받는다
            sh("input keyevent KEYCODE_TAB")
            pathlib.Path(home, "cmd").write_text("^dkssudgktpdyRhcl<^" + " " * i)
            time.sleep(4)
            got = pathlib.Path(home, "clip").read_text() if pathlib.Path(home, "clip").exists() else ""
            if got:
                break
        assert "안녕하세요꼬ㅊ" in got, (got, linked(), sh("dumpsys window | grep mCurrentFocus"))
        print("한글 입력 됨", got, flush=True)
        browser()
        alt_tab()
        sh("dumpsys battery unplug; dumpsys battery set level 12")
        end, low = time.time() + 40, pathlib.Path(home, "clip.low")
        while not (low.exists() and low.read_text() == "12"):
            assert time.time() < end, "배터리를 알리지 않았다"
            time.sleep(1)
        assert f"{PKG}.CHECK" in sh("dumpsys alarm"), "잠든 사이 다시 붙을 알람이 없다"
        sh("dumpsys battery reset")
        print("배터리 알림 됨", flush=True)
        for turn, tall in (1, False), (0, True):
            sh(f"settings put system accelerometer_rotation 0; settings put system user_rotation {turn}; am start -n {PKG}/.MainActivity")
            end = time.time() + 40
            while not (s := json.loads(pathlib.Path(home, "phone.size").read_text() or "null")) or (s[0] < s[1]) != tall:
                assert time.time() < end, ("화면을 돌렸는데 배치가 따라오지 않았다", turn, s, sh("wm size; dumpsys window | grep -m3 -i mCurrentRotation"))
                time.sleep(1)
            print("화면 돌리기" if turn else "화면 되돌리기", s, flush=True)
    finally:
        p.terminate()
        p.wait(10)


sdk = int(sh("getprop ro.build.version.sdk"))
adb("root")
time.sleep(3)
adb("wait-for-device")
print(adb("install", str(HERE / "1.apk")), "sdk", sdk, flush=True)
assert version() == 1
sh("for p in com.google.android.apps.youtube.music com.google.android.youtube com.google.android.gm com.google.android.googlequicksearchbox com.google.android.apps.photos; do pm disable-user --user 0 $p; done")  # 시험과 상관없는 앱이 CPU 를 다 써서 느려진다
sh("settings put global hide_error_dialogs 1")  # 느린 시험 기계의 시스템 오류 창이 화면을 가리지 않게 한다
sh(f"appops set {PKG} REQUEST_INSTALL_PACKAGES allow")
d = f"/data/data/{PKG}"
prefs = pathlib.Path(home, "mwb.xml")
prefs.write_text(f"<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map><string name=\"ip\">10.0.2.2</string><string name=\"key\">{KEY}</string><string name=\"name\">phone</string></map>")
adb("push", str(prefs), "/data/local/tmp/mwb.xml")
sh(f"mkdir -p {d}/shared_prefs && cp /data/local/tmp/mwb.xml {d}/shared_prefs/ && chown -R $(stat -c %u:%g {d}) {d}/shared_prefs && chmod 771 {d}/shared_prefs && chmod 660 {d}/shared_prefs/mwb.xml && restorecon -R {d}/shared_prefs")
sh(f"settings put secure enabled_accessibility_services {PKG}/{PKG}.MwbService; settings put secure accessibility_enabled 1")
try:
    upgrade(2, sdk)
    time.sleep(40)  # 안드로이드는 30초 안에 또 바꾸면 확인 창을 띄운다 실제 배포는 그보다 뜸하다
    upgrade(3, sdk)  # 두 번째는 이 앱 자신이 설치한 앱을 다시 바꾸는 경우다
    sleep_and_wake()
except BaseException:
    print(adb("logcat", "-d", "-t", "4000", "PackageInstaller:V", "PackageInstallerSession:V", "PackageManager:W", "AndroidRuntime:E", "*:S")[-4000:])
    print(adb("logcat", "-d", "ActivityManager:E", "*:S")[-3000:])
    print(sh("cat $(ls -t /data/anr/* | head -1) | grep -A45 '\"main\" prio'")[:6000])  # 앱이 멈췄으면 멈춘 자리를 남긴다
    raise
print("android ok")
