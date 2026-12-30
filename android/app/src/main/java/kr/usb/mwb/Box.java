package kr.usb.mwb;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.X509EncodedKeySpec;

import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** 호스트와의 암호화. secure.py 와 같은 규칙이라 바꿀 때는 함께 바꾼다. */
final class Box {
    private final SecretKeySpec out, in;
    private long no, ni;

    Box(byte[] out, byte[] in) {
        this.out = new SecretKeySpec(out, "AES");
        this.in = new SecretKeySpec(in, "AES");
    }

    private static byte[] run(int mode, SecretKeySpec k, long n, byte[] d) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(mode, k, new GCMParameterSpec(128, ByteBuffer.allocate(12).putInt(0).putLong(n).array()));
        return c.doFinal(d);
    }

    byte[] seal(byte[] d) throws Exception {
        return run(Cipher.ENCRYPT_MODE, out, no++, d);
    }

    byte[] open(byte[] d) throws Exception {
        byte[] r = run(Cipher.DECRYPT_MODE, in, ni, d);
        ni++;
        return r;
    }

    static byte[] prf(byte[] key, String... p) throws Exception {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key, "HmacSHA256"));
        return m.doFinal(("mwb2|" + String.join("|", p)).getBytes(StandardCharsets.UTF_8));
    }

    /** me 는 이 접속에만 쓰는 일회용 키와 난수다. 나중에 보안 키가 새도 엿들어 둔 옛 대화는 풀리지 않는다. */
    static Box session(String key, Pair me, String ns, String ps) throws Exception {
        byte[] k = key.getBytes(StandardCharsets.UTF_8);
        String z = hex(me.shared(ps));
        return new Box(prf(k, "c2s", me.n, me.pub, ns, ps, z), prf(k, "s2c", me.n, me.pub, ns, ps, z));
    }

    static boolean hostOk(String key, Pair me, String ns, String ps, String fp, String mac) throws Exception {
        byte[] k = key.getBytes(StandardCharsets.UTF_8);
        return same(hex(fp.isEmpty() ? prf(k, "host", me.n, me.pub, ns, ps) : prf(k, "host", me.n, me.pub, ns, ps, fp)), mac);
    }

    static boolean same(String a, String b) {
        return MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }

    /** 호스트 인증서는 기관이 서명하지 않으므로 여기서는 받아들이고 접속 직후 보안 키로 지문을 확인한다 (hostOk 의 fp). */
    static okhttp3.OkHttpClient.Builder https(okhttp3.OkHttpClient.Builder b) {
        javax.net.ssl.X509TrustManager t = new javax.net.ssl.X509TrustManager() {
            public void checkClientTrusted(java.security.cert.X509Certificate[] c, String a) {}
            public void checkServerTrusted(java.security.cert.X509Certificate[] c, String a) {}
            public java.security.cert.X509Certificate[] getAcceptedIssuers() { return new java.security.cert.X509Certificate[0]; }
        };
        try {
            javax.net.ssl.SSLContext x = javax.net.ssl.SSLContext.getInstance("TLS");
            x.init(null, new javax.net.ssl.TrustManager[]{t}, null);
            return b.sslSocketFactory(x.getSocketFactory(), t).hostnameVerifier((h, s) -> true);
        } catch (java.security.GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** 보낼 내용을 쓰는 쪽. 도중에 오류를 내면 전송이 끊기고 받는 쪽은 받다 만 것을 버린다. */
    interface Src {
        void write(java.io.OutputStream o) throws java.io.IOException;
    }

    /** 파일을 조각마다 암호화해 읽는 대로 올린다. secure.py 의 frames 와 같은 형식이다. */
    static boolean upload(okhttp3.OkHttpClient c, String base, String key, String meta, Src src, java.util.function.LongConsumer sent) throws Exception {
        String t;
        try (okhttp3.Response r = c.newCall(new okhttp3.Request.Builder().url(base + "/ticket").build()).execute()) {
            if (!r.isSuccessful()) return false;
            t = r.body().string();
        }
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("\"([np])\": ?\"([0-9a-f]+)\"").matcher(t);
        String n = "", ps = "";
        while (m.find()) if (m.group(1).equals("n")) n = m.group(2); else ps = m.group(2);
        Pair me = new Pair();
        byte[] k = prf(key.getBytes(StandardCharsets.UTF_8), "file", n, ps, me.pub, hex(me.shared(ps)));
        final Box b = new Box(k, k);
        okhttp3.RequestBody body = new okhttp3.RequestBody() {
            @Override public okhttp3.MediaType contentType() { return null; }
            @Override public boolean isOneShot() { return true; }
            private void frame(okio.BufferedSink o, byte[] d, int len, String last) throws java.io.IOException {
                try {
                    Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
                    x.init(Cipher.ENCRYPT_MODE, b.out, new GCMParameterSpec(128, ByteBuffer.allocate(12).putInt(0).putLong(b.no++).array()));
                    x.updateAAD(last.getBytes(StandardCharsets.UTF_8));
                    byte[] e = x.doFinal(d, 0, len);
                    o.writeInt(e.length).write(e);
                } catch (java.security.GeneralSecurityException e) {
                    throw new java.io.IOException(e);
                }
            }
            @Override public void writeTo(okio.BufferedSink o) throws java.io.IOException {
                byte[] h = meta.getBytes(StandardCharsets.UTF_8);
                frame(o, h, h.length, "0");
                o.flush();  // 내용을 읽기 전에 먼저 알려 다른 기기가 바로 받기 시작하게 한다
                java.io.OutputStream cut = new java.io.OutputStream() {
                    long all;
                    @Override public void write(int x) throws java.io.IOException {
                        write(new byte[]{(byte) x}, 0, 1);
                    }
                    @Override public void write(byte[] d, int at, int len) throws java.io.IOException {
                        for (int n; len > 0; at += n, len -= n) {
                            n = Math.min(len, 1 << 18);
                            frame(o, java.util.Arrays.copyOfRange(d, at, at + n), n, "0");
                            sent.accept(all += n);
                        }
                    }
                };
                java.io.OutputStream buf = new java.io.BufferedOutputStream(cut, 1 << 18);  // 작은 파일이 많아도 조각 수가 늘지 않게 모은다
                src.write(buf);
                buf.flush();
                frame(o, h, 0, "1");
            }
        };
        try (okhttp3.Response r = c.newCall(new okhttp3.Request.Builder().url(base + "/box?n=" + n + "&p=" + me.pub).post(body).build()).execute()) {
            return r.isSuccessful();
        }
    }

    static String nonce() {
        byte[] b = new byte[16];
        new SecureRandom().nextBytes(b);
        return hex(b);
    }

    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(Character.forDigit(x >> 4 & 15, 16)).append(Character.forDigit(x & 15, 16));
        return s.toString();
    }

    static byte[] unhex(String s) {
        byte[] b = new byte[s.length() / 2];
        for (int i = 0; i < b.length; i++) b[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return b;
    }

    static byte[] sha(String s) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(("mwb2|" + s).getBytes(StandardCharsets.UTF_8));
    }

    /** 새 기기 연결의 기기 쪽. 양쪽 화면에 같은 코드가 보여야 중간에 낀 사람이 없는 것이다. */
    static final class Pair {
        private final KeyPair kp;
        final String pub, n = nonce();
        String code;
        private byte[] k;

        Pair() throws Exception {
            KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
            g.initialize(new ECGenParameterSpec("secp256r1"));
            kp = g.generateKeyPair();
            pub = hex(kp.getPublic().getEncoded());
        }

        String commit() throws Exception {
            return hex(sha("commit|" + pub + "|" + n));
        }

        byte[] shared(String pb) throws Exception {
            KeyAgreement a = KeyAgreement.getInstance("ECDH");
            a.init(kp.getPrivate());
            a.doPhase(KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(unhex(pb))), true);
            return a.generateSecret();
        }

        void agree(String pb, String nb) throws Exception {
            k = prf(shared(pb), "pair", pub, n, pb, nb);
            long v = ByteBuffer.wrap(sha("code|" + pub + "|" + n + "|" + pb + "|" + nb)).getInt() & 0xFFFFFFFFL;
            code = String.format(java.util.Locale.ROOT, "%06d", v % 1000000);
        }

        String key(String box) throws Exception {
            return new String(new Box(k, k).open(unhex(box)), StandardCharsets.UTF_8);
        }
    }
}
