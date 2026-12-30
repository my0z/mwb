"""폰이 네트워크를 떠나면 재생 중인 미디어를 멈추고 PC 를 재운다. 돌아오면 우리가 멈추고 재운 것만 되돌린다 (윈도 전용)"""
import ctypes, sys, threading, time

paused, napped, back = [False], [False], threading.Event()


def playing():
    """스피커에서 소리가 나는지 본다 알 수 없으면 거짓이라 아무것도 건드리지 않는다"""
    try:
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        from comtypes import CLSCTX_ALL
        d = AudioUtilities.GetSpeakers()
        d = getattr(d, "_dev", d)
        m = d.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(IAudioMeterInformation)
        for _ in range(8):  # 순간 값이라 잠깐 여러 번 잰다
            if m.GetPeakValue() > 0.001:
                return True
            time.sleep(0.05)
    except Exception:
        pass
    return False


def tap():
    k = ctypes.windll.user32.keybd_event
    k(0xB3, 0, 0, 0)  # 재생 일시정지 키
    k(0xB3, 0, 2, 0)


def pause():
    if sys.platform == "win32" and not paused[0] and playing():
        tap()
        paused[0] = True


def battery():
    """배터리 (퍼센트 충전 중인지) 를 준다. 배터리가 없는 PC 면 None"""
    if sys.platform != "win32":
        return None
    b = (ctypes.c_ubyte * 12)()  # SYSTEM_POWER_STATUS 의 앞 세 칸이 전원 연결과 배터리 상태와 퍼센트다
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(b)) or b[1] & 128 or b[2] > 100:
        return None
    return b[2], b[0] == 1


def last_input():
    """마지막으로 키보드나 마우스를 쓴 시각"""
    v = (ctypes.c_uint * 2)(8, 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(v))
    return v[1]


def suspend():
    p = ctypes.windll.powrprof
    p.IsPwrSuspendAllowed.restype = p.SetSuspendState.restype = ctypes.c_ubyte
    ctypes.windll.ntdll.RtlAdjustPrivilege(19, 1, 0, ctypes.byref(ctypes.c_ubyte()))  # 재우려면 종료 권한을 켜야 한다
    if not p.IsPwrSuspendAllowed() or not p.SetSuspendState(ctypes.c_ubyte(0), ctypes.c_ubyte(0), ctypes.c_ubyte(0)):
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)  # 최신 대기 모드 노트북은 화면을 끄면 잠든다


def nap(say, wait=60):
    """1분 전에 알리고 그사이 누가 PC 를 쓰거나 폰이 돌아오면 재우지 않는다"""
    if sys.platform != "win32":
        return
    back.clear()
    if back.wait(min(1, wait)):  # 방금 보낸 일시정지 키가 사용한 것으로 잡히지 않게 한다
        return
    t = last_input()
    say("폰이 나가서 1분 뒤 잠자기에 들어갑니다\n마우스를 움직이면 취소합니다")
    if back.wait(wait) or last_input() != t:
        return
    napped[0] = True
    suspend()


def light():
    """화면을 켠다. 원격으로 깨어난 PC 는 화면이 꺼져 있고 2분 뒤 다시 잠들어서 쓰는 중으로 알린다"""
    napped[0] = False
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(3)
        ctypes.windll.user32.mouse_event(1, 0, 0, 0, 0)


def resume():
    back.set()
    if sys.platform == "win32" and napped[0]:
        light()
    if sys.platform == "win32" and paused[0]:
        paused[0] = False
        tap()
