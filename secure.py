"""기기와 호스트 사이의 암호화. 보안 키는 어떤 메시지에도 그대로 싣지 않는다.

접속: 기기가 난수와 일회용 공개 키를 보내면 호스트가 자기 것과 함께 보안 키를 안다는 증거를 돌려준다. 그 뒤로는 일회용 키
교환값과 보안 키로 만든 방향별 AES-256-GCM 키로 모든 메시지를 암호화한다. 기기는 첫 암호문으로 키를 안다는 것을 증명한다.
안드로이드의 Box.java 와 ui/tablet.html 도 같은 규칙을 쓰므로 바꿀 때는 함께 바꾼다."""
import datetime, hashlib, hmac, json, os, secrets, struct
from cryptography import x509
from cryptography.exceptions import InvalidTag  # noqa: F401 쓰는 쪽에서 secure.InvalidTag 로 잡는다
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CHUNK = 1 << 20


def nonce():
    return secrets.token_hex(16)


def prf(key, *parts):
    key = key if isinstance(key, bytes) else key.encode()
    return hmac.new(key, "|".join(("mwb2",) + parts).encode(), hashlib.sha256).digest()


class Box:
    """순서대로 오가는 메시지를 암호화한다. 번호를 난스로 써서 빠지거나 다시 보내거나 순서가 바뀐 메시지는 열리지 않는다"""

    def __init__(self, out, inn):
        self.o, self.i = AESGCM(out), AESGCM(inn)
        self.no = self.ni = 0

    def seal(self, data, aad=None):
        n, self.no = self.no, self.no + 1
        return self.o.encrypt(n.to_bytes(12, "big"), data, aad)

    def open(self, data, aad=None):
        r = self.i.decrypt(self.ni.to_bytes(12, "big"), data, aad)
        self.ni += 1
        return r


def host_proof(key, nc, pc, ns, ps, *fp):
    """fp 는 https 로 붙었을 때의 인증서 지문이다. 공인 인증서가 아니어도 중간에 낀 가짜 인증서를 알아챈다"""
    return prf(key, "host", nc, pc, ns, ps, *fp).hex()


def fingerprint(der):
    return hashlib.sha256(der).hexdigest()


def self_cert(path):
    """https 인증서를 한 번만 만들어 계속 쓴다 (파일 하나에 개인 키와 인증서). 지문을 돌려준다"""
    try:
        return fingerprint(x509.load_pem_x509_certificate(path.read_bytes()).public_bytes(serialization.Encoding.DER))
    except (OSError, ValueError):
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Mouse Without Borders")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=3650)).sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM)
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(pem)
    os.replace(tmp, path)
    return fingerprint(cert.public_bytes(serialization.Encoding.DER))


def shared(priv, other):
    return priv.exchange(ec.ECDH(), serialization.load_der_public_key(bytes.fromhex(other)))


def session(key, z, nc, pc, ns, ps, host):
    """z 는 일회용 키 교환값이다. 나중에 보안 키가 새도 엿들어 둔 옛 대화와 그 안에서 건넨 새 키는 풀리지 않는다"""
    c, s = (prf(key, way, nc, pc, ns, ps, z.hex()) for way in ("c2s", "s2c"))
    return Box(s, c) if host else Box(c, s)


class Channel:
    """웹 소켓을 감싸 문자열을 암호문으로 보낸다"""

    def __init__(self, ws, box):
        self.ws, self.box = ws, box

    async def send_str(self, s):
        await self.ws.send_bytes(self.box.seal(s.encode()))  # 암호화와 전송 사이에 다른 작업이 끼지 않아 번호 순서가 지켜진다

    async def send_json(self, m):
        await self.send_str(json.dumps(m, separators=(",", ":")))

    async def close(self):
        await self.ws.close()

    def read(self, data):
        return json.loads(self.box.open(data))


# 파일과 이미지: 호스트가 준 일회용 난수와 양쪽 일회용 키의 교환값으로 키를 만들어 조각마다 암호화한다 마지막 조각 표시로 잘린 파일을 알아챈다
def file_key(key, z, n, ps, pc):
    return prf(key, "file", n, ps, pc, z.hex())


def frames(k, meta, chunks):
    b = Box(k, k)

    def frame(data, last):
        c = b.seal(data, b"1" if last else b"0")
        return struct.pack(">I", len(c)) + c

    yield frame(json.dumps(meta).encode(), False)
    for c in chunks:
        yield frame(c, False)
    yield frame(b"", True)


async def unframe(k, content):
    """조각을 하나씩 풀어 돌려준다 변조되면 InvalidTag 이고 끝까지 오지 않으면 IncompleteReadError 다"""
    b = Box(k, k)
    while True:
        size = struct.unpack(">I", await content.readexactly(4))[0]
        if not 16 <= size <= CHUNK + 16:
            raise ValueError("조각 크기")
        c = await content.readexactly(size)
        if size == 16:  # 빈 조각은 마지막 표시다
            b.open(c, b"1")
            return
        yield b.open(c, b"0")


# 새 기기 연결: 일회용 키를 교환하고 양쪽 화면에 같은 여섯 자리 코드를 보여 준다. 기기가 자기 값을 먼저 약속(해시)해 두므로
# 중간에 낀 사람이 코드가 같아지도록 값을 골라 낼 수 없다
def keypair():
    p = ec.generate_private_key(ec.SECP256R1())
    return p, p.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo).hex()


def commit(pub, n):
    return hashlib.sha256(f"mwb2|commit|{pub}|{n}".encode()).hexdigest()


def agree(priv, other, pa, na, pb, nb):
    """(화면에 보일 코드 와 보안 키를 감쌀 키). other 는 상대 공개 키이고 a 는 기기 b 는 호스트다"""
    z = shared(priv, other)
    code = int.from_bytes(hashlib.sha256("|".join(("mwb2", "code", pa, na, pb, nb)).encode()).digest()[:4], "big") % 1000000
    return f"{code:06d}", prf(z, "pair", pa, na, pb, nb)
