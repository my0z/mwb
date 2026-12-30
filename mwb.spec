# 한 번 분석해서 호스트와 클라이언트 exe 를 만든다. 쓰지 않는 부품은 뺀다
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["launcher.py"],
    datas=[("ui", "ui"), ("MouseWithoutBorders.apk", "."), ("app.ver", "."), ("update.pub", ".")]
    + collect_data_files("tkinterdnd2", includes=["tkdnd/win-x64/*"]),
    hiddenimports=["pynput.keyboard._win32", "pynput.mouse._win32", "win32clipboard", "pystray._win32", "pycaw.pycaw", "tkinterdnd2"],
    excludes=["PIL._avif", "PIL._webp", "PIL._imagingft", "PIL._imagingcms",  # 클립보드 이미지는 BMP 와 PNG 만 쓴다
              "setuptools", "pkg_resources", "_distutils_hack", "PyInstaller", "pefile", "pydoc_data", "cffi", "pycparser"],
)
skip = ("_tcl_data/tzdata/", "_tcl_data/msgs/", "_tk_data/images/", "_tk_data/demos/")
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith(skip)]
pyz = PYZ(a.pure)
for name in "MouseWithoutBorders", "MouseWithoutBordersClient":
    datas = [d for d in a.datas if not (name.endswith("Client") and d[0].endswith(".apk"))]  # 안드로이드 앱은 호스트만 나눠 준다
    EXE(pyz, a.scripts, a.binaries, datas, name=name, console=False, upx=False)
