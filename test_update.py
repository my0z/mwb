import base64, hashlib, http.server, json, threading, tempfile, pathlib, os
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import update

priv = rsa.generate_private_key(65537, 2048)
pub = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
d = tempfile.mkdtemp()
exe = b"x" * 1000
pathlib.Path(d, "exe").write_bytes(exe)
pathlib.Path(d, "client").write_bytes(b"y")


def publish(ver=5, **kw):
    sha = {"exe": hashlib.sha256(exe).hexdigest(), "client": "0" * 64}
    sig = priv.sign(f"mwb-update|{ver}|{sha['exe']}|{sha['client']}".encode(), padding.PKCS1v15(), hashes.SHA256())
    pathlib.Path(d, "ver").write_text(json.dumps({"ver": ver, "sha": sha, "sig": base64.b64encode(sig).decode(), **kw}))


os.chdir(d)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
get = lambda mine, name, pub=pub: update.latest(f"http://127.0.0.1:{srv.server_port}", mine=mine, name=name, pub=pub)[0]
publish()
assert get(5, "exe") is None  # 같은 버전이면 안 받는다
assert get(4, "exe") == exe
assert get(4, "client") is None  # 해시가 안 맞으면 버린다
assert get(4, "exe", None) is None  # 공개 키가 없으면 설치하지 않는다
publish(ver=9)
info = json.loads(pathlib.Path(d, "ver").read_text())
publish(sig=info["sig"])  # 다른 버전의 서명을 옮겨 붙인 경우
assert get(4, "exe") is None
publish(sig="")
assert get(4, "exe") is None

# 어떤 이름과 폴더에서 켜도 자리는 하나다
box = pathlib.Path(d, "a")
box.mkdir()
(box / "mwb.exe").write_bytes(b"1")
got = pathlib.Path(d, "MouseWithoutBorders (3).exe")
assert update.spot(got, []) == pathlib.Path(d, "mwb.exe")
assert update.spot(got, [], str(box / "mwb.exe")) == box / "mwb.exe"
assert update.spot(got, [], str(box / "없음.exe")) == pathlib.Path(d, "mwb.exe")
assert update.spot(got, [str(box / "MouseWithoutBorders.exe")]) == box / "mwb.exe"
assert update.spot(pathlib.Path(d, "MouseWithoutBordersClient (1).exe"), [str(box / "MouseWithoutBordersClient.exe")]) == box / "MouseWithoutBordersClient.exe"

# 겹치는 파일은 덮어쓰고 다른 이름의 파일은 치운다
ran = []
update.subprocess = type("P", (), {"Popen": lambda a, **k: ran.append(a)})
update.os = type("O", (), {"_exit": lambda c: None, "environ": os.environ})
got.write_bytes(b"3")
update.replace_and_restart(b"3", box / "mwb.exe", (), {got, box / "mwb.exe"})
assert (box / "mwb.exe").read_bytes() == b"3" and not got.exists() and ran == [[str(box / "mwb.exe")]]
(box / "mwb.exe.older").write_bytes(b"")
update.sys = type("S", (), {"executable": str(box / "mwb.exe")})
update.tidy()
assert sorted(f.name for f in box.iterdir()) == ["mwb.exe", "mwb.exe.older"]
print("update ok")
