"""탐색기 복사 붙여넣기에 쓰는 클립보드 형식을 진짜 윈도에서 확인한다 (빌드할 때 돈다)"""
import pathlib, subprocess, tempfile
import clipimg

top = pathlib.Path(tempfile.mkdtemp())
(top / "가 나.txt").write_text("a")
(top / "폴더").mkdir()
want = [str(top / "가 나.txt"), str(top / "폴더")]
clipimg.put_files(want)
assert clipimg.files() == want, clipimg.files()
# 우리 코드가 아니라 윈도 자체 기능으로 읽고 쓴다
r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", "(Get-Clipboard -Format FileDropList).Count"], capture_output=True, text=True).stdout.strip()
assert r == "2", r
subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", f"Set-Clipboard -LiteralPath '{want[0]}'"], check=True)
assert clipimg.files() == want[:1], clipimg.files()
mine = top / ".mwb-send"
mine.mkdir()
(mine / "b").write_text("b")
clipimg.put_files([mine / "b"])
assert clipimg.files() == []  # 다른 기기에서 받은 것은 다시 퍼뜨리지 않는다
print("clip ok")
