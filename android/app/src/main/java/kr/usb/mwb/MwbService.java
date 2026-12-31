package kr.usb.mwb;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.media.AudioManager;
import android.view.KeyEvent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.Socket;
import java.util.concurrent.TimeUnit;

import javax.net.SocketFactory;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;

/** 호스트가 보낸 마우스와 키보드 입력을 이 기기에서 실행한다. */
public class MwbService extends AccessibilityService {
    static MwbService inst;
    static volatile String status = "대기";

    // 작은 패킷이 Nagle 알고리즘에 붙잡혀 끊겨 보이지 않도록 지연 없이 보낸다
    private static class NoDelay extends SocketFactory {
        private final SocketFactory d = SocketFactory.getDefault();
        private Socket t(Socket s) throws IOException { s.setTcpNoDelay(true); return s; }
        @Override public Socket createSocket() throws IOException { return t(d.createSocket()); }
        @Override public Socket createSocket(String h, int p) throws IOException { return t(d.createSocket(h, p)); }
        @Override public Socket createSocket(String h, int p, InetAddress a, int lp) throws IOException { return t(d.createSocket(h, p, a, lp)); }
        @Override public Socket createSocket(InetAddress h, int p) throws IOException { return t(d.createSocket(h, p)); }
        @Override public Socket createSocket(InetAddress h, int p, InetAddress a, int lp) throws IOException { return t(d.createSocket(h, p, a, lp)); }
    }

    // 전체 화면 투명 창에 직접 그려서 창 위치를 옮기는 비용 없이 화면 주사율에 맞춰 갱신한다
    private class Cur extends View {
        float x, y, tx, ty, sc = 1f;
        long last;
        final float d = getResources().getDisplayMetrics().density;
        final Path arrow = new Path();
        final Paint halo = new Paint(Paint.ANTI_ALIAS_FLAG), ring = new Paint(Paint.ANTI_ALIAS_FLAG),
                fill = new Paint(Paint.ANTI_ALIAS_FLAG), line = new Paint(Paint.ANTI_ALIAS_FLAG);

        Cur(Context c) {
            super(c);
            ring.setStyle(Paint.Style.STROKE);
            fill.setColor(Color.WHITE);
            line.setColor(Color.BLACK);
            line.setStyle(Paint.Style.STROKE);
            line.setStrokeJoin(Paint.Join.ROUND);
            scale(getSharedPreferences("mwb", MODE_PRIVATE).getInt("cs", 100) / 100f);
            halo.setColor(0x550067C0);
            ring.setColor(0xFFFF4081);
        }

        // 크기 배율을 바꾸면 화살표 모양과 선 굵기를 다시 만든다
        void scale(float v) {
            sc = v;
            float k = 1.9f * d * sc;
            arrow.reset();
            arrow.moveTo(0, 0);
            arrow.lineTo(0, 17 * k);
            arrow.lineTo(4.5f * k, 13 * k);
            arrow.lineTo(8 * k, 20 * k);
            arrow.lineTo(10.5f * k, 19 * k);
            arrow.lineTo(7 * k, 12 * k);
            arrow.lineTo(12.5f * k, 12 * k);
            arrow.close();
            ring.setStrokeWidth(2.5f * d * Math.max(sc, 0.6f));
            line.setStrokeWidth(3.5f * d * Math.max(sc, 0.6f));
            postInvalidateOnAnimation();
        }

        @Override
        protected void onDraw(Canvas c) {
            // 목표 위치로 프레임 시간에 맞춰 따라간다 패킷이 고르지 않아도 부드럽게 보인다
            long now = System.nanoTime();
            float dt = Math.min((now - last) / 1e9f, 0.05f);
            last = now;
            float dx = tx - x, dy = ty - y;
            if (dx * dx + dy * dy > 40000 * d * d) {  // 멀리 뛰면 그냥 이동한다
                x = tx;
                y = ty;
            } else {
                float a = 1f - (float) Math.exp(-dt / 0.015f);
                x += dx * a;
                y += dy * a;
                if (Math.abs(tx - x) < 0.3f && Math.abs(ty - y) < 0.3f) {
                    x = tx;
                    y = ty;
                } else {
                    postInvalidateOnAnimation();
                }
            }
            c.drawCircle(x, y, 16 * d * sc, halo);
            c.drawCircle(x, y, 16 * d * sc, ring);
            c.save();
            c.translate(x, y);
            c.drawPath(arrow, line);
            c.drawPath(arrow, fill);
            c.restore();
        }
    }

    private final OkHttpClient http = Box.https(new OkHttpClient.Builder().socketFactory(new NoDelay()).connectTimeout(3, TimeUnit.SECONDS).pingInterval(5, TimeUnit.SECONDS)).build();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private WebSocket ws;
    private volatile Box box;  // 바꾸는 것은 화면 스레드에서만 한다
    static volatile boolean badKey;  // 저장된 보안 키가 호스트와 달라 새로 연결해야 한다
    private WindowManager wm;
    private Cur cursor;
    private WindowManager.LayoutParams lp;
    private String host, key, name;
    private boolean want, active, shown;
    private android.net.wifi.WifiManager.WifiLock wl;
    private String came = "";  // 들어온 가장자리
    private long cool, downT, seen, measured;
    private int tries;
    private volatile boolean up;
    private float cx, cy, downX, downY;

    // 내비게이션 바까지 포함한 실제 화면 크기
    private android.graphics.Rect screen() {
        if (Build.VERSION.SDK_INT >= 30) return wm.getMaximumWindowMetrics().getBounds();
        DisplayMetrics m = new DisplayMetrics();
        wm.getDefaultDisplay().getRealMetrics(m);
        return new android.graphics.Rect(0, 0, m.widthPixels, m.heightPixels);
    }

    private int sw, sh;

    private void measure() {
        android.graphics.Rect r = screen();
        sw = r.width();
        sh = r.height();
    }

    private String told = "";  // 호스트에 마지막으로 알린 화면

    // 화면의 픽셀 수와 긴 쪽 길이(밀리미터)를 적는다
    private JSONObject size(JSONObject o) throws Exception {
        DisplayMetrics m = new DisplayMetrics();
        wm.getDefaultDisplay().getRealMetrics(m);
        told = sw + "x" + sh;
        return o.put("w", sw).put("h", sh).put("mm", Math.round(25.4f * Math.max(m.widthPixels / Math.max(m.xdpi, 1), m.heightPixels / Math.max(m.ydpi, 1))));
    }

    // 눕히거나 세우거나 접으면 배치도 따라가게 알린다
    private void turned() {
        measure();
        if (told.equals(sw + "x" + sh)) return;
        try {
            say(size(new JSONObject().put("t", "size")));
        } catch (Exception ignored) {
        }
    }

    private int W() { return sw; }
    private int H() { return sh; }

    @Override
    protected void onServiceConnected() {
        announce(this);
        // 와이파이 절전을 막아 패킷 지연을 줄인다
        try {
            android.net.wifi.WifiManager wf = (android.net.wifi.WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            wl = wf.createWifiLock(android.net.wifi.WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mwb");  // LOW_LATENCY 는 앱이 화면에 떠 있을 때만 들어서 쓰지 않는다
            wl.setReferenceCounted(false);
        } catch (Exception e) {
            // 지원하지 않는 기기는 그냥 넘어간다
        }
        inst = this;
        status = "대기";
        wm = (WindowManager) getSystemService(Context.WINDOW_SERVICE);
        measure();
        cursor = new Cur(this);
        lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        if (Build.VERSION.SDK_INT >= 28) lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
        // 네트워크가 돌아오면 기다리지 않고 바로 다시 붙는다
        ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).registerDefaultNetworkCallback(new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network n) {
                ui.post(() -> { if (want && !up) { tries = 0; open(); } });
                wifi(n);
                if (sameNet(n)) wake(n);  // 집 네트워크에 들어오면 꺼진 기기를 깨운다
            }

            @Override
            public void onLinkPropertiesChanged(Network n, android.net.LinkProperties lp) {
                wifi(n);
                if (sameNet(n)) wake(n);  // 연결 직후에는 주소가 아직 비어 있을 수 있어 주소가 채워질 때 한 번 더 본다 30초 제한이 중복을 막는다
            }
        });
        ui.postDelayed(new Runnable() {  // 6초 동안 아무 소식이 없으면 끊긴 것으로 보고 즉시 다시 붙는다
            public void run() {
                if (want && up && System.currentTimeMillis() - seen > 6000 && ws != null) ws.cancel();
                if (up) turned();
                if (up && System.currentTimeMillis() - batAt > 10000) battery();
                if (up && bt && !active && ++onBt % 30 == 0) {  // 와이파이가 되는데도 블루투스에 남아 있지 않게 한다
                    Network n = ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).getActiveNetwork();
                    if (n != null) wifi(n);
                }
                if (up && !active && !bt) checkUpdate();  // 미뤄 둔 업데이트를 10분마다 다시 시도한다
                ui.postDelayed(this, 1000);
            }
        }, 1000);
        android.content.IntentFilter fl = new android.content.IntentFilter(checkAct);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(check, fl, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(check, fl);
        later();
        near = new Near(this);
        near.start();
        SharedPreferences p = getSharedPreferences("mwb", MODE_PRIVATE);
        if (!p.getString("ip", "").isEmpty()) {
            connect(p.getString("ip", ""), p.getString("key", ""), p.getString("name", Build.MODEL));
        }
    }

    private Near near;
    private int door;  // 블루투스 통로가 기다리는 포트. 한 번 쓰면 비운다
    private int onBt;
    private volatile boolean bt;  // 지금 블루투스로 붙어 있거나 붙는 중인지

    // 메인 컴퓨터가 블루투스로 불렀다
    void near(int port) {
        ui.post(() -> {
            if (!want || up) return;
            door = port;
            open();
        });
    }

    // 블루투스로 붙어 있다가 집 와이파이에 들어오면 더 빠른 와이파이로 옮긴다
    private void wifi(Network n) {
        if (!bt || !sameNet(n)) return;
        final String h = host;
        new Thread(() -> {
            try (Socket s = n.getSocketFactory().createSocket()) {
                s.connect(new java.net.InetSocketAddress(h, 24802), 2000);  // 와이파이로 정말 닿을 때만 옮긴다
            } catch (Exception e) {
                findHost();  // 호스트 주소가 바뀌었으면 다음번에 새 주소로 본다
                return;
            }
            ui.post(() -> { if (want && bt && !active) { tries = 0; open(); } });
        }).start();
    }

    private long batAt;
    private int bat = -1;

    // 배터리가 바뀌었으면 호스트에 알린다
    private void battery() {
        batAt = System.currentTimeMillis();
        android.content.Intent i = registerReceiver(null, new android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED));
        if (i == null || i.getIntExtra("level", -1) < 0) return;
        int p = i.getIntExtra("level", 0) * 100 / Math.max(i.getIntExtra("scale", 100), 1);
        boolean c = i.getIntExtra("plugged", 0) != 0;
        if (bat == (c ? p + 1000 : p)) return;
        bat = c ? p + 1000 : p;
        try {
            say(new JSONObject().put("t", "bat").put("p", p).put("c", c));
        } catch (Exception ignored) {
        }
    }

    private final String checkAct = "kr.usb.mwb.CHECK." + java.util.UUID.randomUUID();  // 안드로이드 12 이하에서 다른 앱이 이 신호를 흉내 내지 못하게 한다

    // 깊이 잠들면 재시도 시계도 멈춰서 메인 컴퓨터가 켜져도 모른다. 10분마다 잠깐 깨어 끊겼으면 다시 붙는다
    private final android.content.BroadcastReceiver check = new android.content.BroadcastReceiver() {
        @Override
        public void onReceive(Context c, android.content.Intent it) {
            later();
            if (!want || up && System.currentTimeMillis() - seen < 6000) return;
            Network n = ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).getActiveNetwork();
            if (n == null || !sameNet(n)) return;  // 밖에서는 배터리를 쓰지 않는다
            ((android.os.PowerManager) getSystemService(Context.POWER_SERVICE)).newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "mwb:check").acquire(10000);
            tries = 0;
            open();
        }
    };

    private android.app.PendingIntent checkIntent() {
        return android.app.PendingIntent.getBroadcast(this, 0, new android.content.Intent(checkAct).setPackage(getPackageName()), android.app.PendingIntent.FLAG_UPDATE_CURRENT | android.app.PendingIntent.FLAG_IMMUTABLE);
    }

    private void later() {
        ((android.app.AlarmManager) getSystemService(Context.ALARM_SERVICE)).setAndAllowWhileIdle(android.app.AlarmManager.ELAPSED_REALTIME_WAKEUP, android.os.SystemClock.elapsedRealtime() + 600000, checkIntent());
    }

    void connect(String h, String k, String n) {
        host = h;
        key = k;
        name = n;
        badKey = false;
        want = true;
        tries = 0;
        open();
    }

    private volatile boolean tls = true;

    private String base(String h) {
        return tls ? "https://" + h + ":24802" : "http://" + h + ":24800";
    }

    private volatile String pin = "";  // 보안 키로 확인한 호스트 인증서 지문

    // 파일은 확인된 인증서로만 주고받는다. 입력 연결과 따로라서 큰 파일을 보내도 포인터가 밀리지 않는다
    private OkHttpClient filer() {
        final String want = pin;
        return http.newBuilder().pingInterval(0, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).writeTimeout(60, TimeUnit.SECONDS)
                .hostnameVerifier((h, ss) -> {
                    try {
                        return want.equals(Box.hex(MessageDigest.getInstance("SHA-256").digest(ss.getPeerCertificates()[0].getEncoded())));
                    } catch (Exception e) {
                        return false;
                    }
                }).build();
    }

    private void toast(String m) {
        ui.post(() -> android.widget.Toast.makeText(this, m, android.widget.Toast.LENGTH_LONG).show());
    }

    private static String clean(String n) {
        return n.replaceAll("[\\x00-\\x1f/\\\\:*?\"<>|]", "_");
    }

    // 다운로드 폴더 아래 sub 에 새 파일을 만든다. 다 쓸 때까지 다른 앱에 보이지 않는다
    @android.annotation.TargetApi(29)
    private void save(String sub, String n, InputStream in, java.util.List<android.net.Uri> made) throws IOException {
        String type = android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(n.substring(n.lastIndexOf('.') + 1).toLowerCase(java.util.Locale.ROOT));
        android.content.ContentValues v = new android.content.ContentValues();
        v.put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, n);
        v.put(android.provider.MediaStore.MediaColumns.RELATIVE_PATH, android.os.Environment.DIRECTORY_DOWNLOADS + sub);
        v.put(android.provider.MediaStore.MediaColumns.MIME_TYPE, type == null ? "application/octet-stream" : type);
        v.put(android.provider.MediaStore.MediaColumns.IS_PENDING, 1);
        android.net.Uri u = getContentResolver().insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
        if (u == null) throw new IOException(n);
        made.add(u);
        try (OutputStream out = getContentResolver().openOutputStream(u)) {
            copy(in, out);
        }
    }

    static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[1 << 18];
        for (int r; (r = in.read(buf)) >= 0; ) out.write(buf, 0, r);
    }

    // 폴더는 압축 없는 zip 으로 온다. 임시 파일로 받아 다운로드 폴더 아래에 같은 폴더로 푼다
    private void unpack(InputStream in, java.util.List<android.net.Uri> made) throws IOException {
        File f = File.createTempFile("dir", ".zip", getCacheDir());
        try {
            try (OutputStream out = new FileOutputStream(f)) {
                copy(in, out);
            }
            try (java.util.zip.ZipFile z = new java.util.zip.ZipFile(f)) {
                long all = 0;
                for (java.util.Enumeration<? extends java.util.zip.ZipEntry> l = z.entries(); l.hasMoreElements(); ) {
                    java.util.zip.ZipEntry e = l.nextElement();
                    if (e.isDirectory()) continue;
                    // 우리가 만든 zip 은 압축이 없다 압축된 것은 저장 공간을 채우는 폭탄일 수 있어 받지 않는다
                    // 여러 항목이 같은 데이터를 겹쳐 가리키는 폭탄은 크기 합이 zip 보다 커서 걸러진다
                    all += Math.max(e.getSize(), e.getCompressedSize());
                    if (e.getMethod() != java.util.zip.ZipEntry.STORED || e.getSize() < 0 || all < 0 || all > f.length()) throw new java.util.zip.ZipException("zip");
                    String[] p = e.getName().split("/");
                    StringBuilder sub = new StringBuilder();
                    for (int i = 0; i < p.length - 1; i++) {
                        if (p[i].isEmpty() || p[i].equals(".") || p[i].equals("..")) throw new java.util.zip.ZipException("zip");
                        sub.append('/').append(clean(p[i]));
                    }
                    try (InputStream one = z.getInputStream(e)) {
                        save(sub.toString(), clean(p[p.length - 1]), one, made);
                    }
                }
            }
        } finally {
            f.delete();
        }
    }

    // 다른 기기가 보낸 파일이나 폴더를 다운로드 폴더에 바로 저장한다
    @android.annotation.TargetApi(29)
    private boolean take(String path, String raw, boolean dir, boolean end) {
        String n = clean(raw);
        android.content.ContentResolver cr = getContentResolver();
        java.util.List<android.net.Uri> made = new java.util.ArrayList<>();
        try {
            try (Response a = filer().newCall(new Request.Builder().url("https://" + host + ":24802" + path).build()).execute();
                 InputStream in = a.body().byteStream()) {
                if (!a.isSuccessful()) {  // 보낸 쪽이 취소했다 다시 받아도 소용없다
                    end = true;
                    throw new IOException("" + a.code());
                }
                if (dir) unpack(in, made);
                else save("", n, in, made);
            }
            android.content.ContentValues v = new android.content.ContentValues();
            v.put(android.provider.MediaStore.MediaColumns.IS_PENDING, 0);
            for (android.net.Uri u : made) cr.update(u, v, null, null);
            toast("받은 " + (dir ? "폴더 " + n.replaceAll("\\.zip$", "") : "파일 " + n) + " 다운로드 폴더에 있습니다");
            return true;
        } catch (Exception e) {
            for (android.net.Uri u : made) cr.delete(u, null, null);  // 받다 만 파일은 남기지 않는다
            if (e instanceof java.util.zip.ZipException) end = true;  // 내용이 잘못된 것이라 다시 받아도 같다
            if (end) toast("파일을 받지 못했습니다 " + n);
            return end;
        }
    }

    boolean ready() {
        return up && box != null;
    }

    // 공유 버튼으로 고른 파일이나 고른 폴더를 모든 기기로 보낸다
    boolean give(String n, long size, boolean dir, String to, Box.Src src, java.util.function.LongConsumer sent) throws Exception {
        if (!ready()) return false;
        JSONObject o = new JSONObject();
        if (to != null) o.put("to", new org.json.JSONArray().put(to));
        String meta = o.put("k", "file").put("name", n).put("size", size).put("from", name).put("dir", dir).toString();
        return Box.upload(tls ? filer() : http, base(host), key, meta, src, sent);
    }

    private void open() {
        if (ws != null) ws.cancel();
        status = "연결 중";
        up = false;
        bt = door != 0;
        String at = "https://127.0.0.1:" + door;
        door = 0;
        tls = bt || tries % 3 != 2;  // https 로 두 번 안 되면 포트가 막힌 것으로 보고 http 포트로 한 번 시도한다 내용은 어느 쪽이든 암호화된다
        Request r = new Request.Builder().url((bt ? at : base(host)) + "/ws").build();
        final String[] fp = {""};
        OkHttpClient c = http.newBuilder().hostnameVerifier((h, ss) -> {
            try {
                fp[0] = Box.hex(MessageDigest.getInstance("SHA-256").digest(ss.getPeerCertificates()[0].getEncoded()));
                return true;
            } catch (Exception e) {
                return false;
            }
        }).build();
        box = null;
        final String k = key;
        ws = c.newWebSocket(r, new WebSocketListener() {
            private volatile Box b;
            private Box.Pair me;

            @Override
            public void onOpen(WebSocket s, Response resp) {
                try {
                    me = new Box.Pair();
                    s.send(new JSONObject().put("t", "hi").put("n", me.n).put("p", me.pub).put("b", fp[0].isEmpty() ? 0 : 1).toString());
                } catch (Exception e) {
                    s.cancel();
                }
            }

            // 호스트가 보안 키를 아는지 확인한 뒤에만 기기 정보를 암호화해 보낸다
            @Override
            public void onMessage(WebSocket s, String text) {
                if (b != null) return;
                try {
                    JSONObject d = new JSONObject(text);
                    if (!d.optString("t").equals("ch") || !Box.hostOk(k, me, d.optString("n"), d.optString("p"), fp[0], d.optString("mac"))) {
                        badKey = true;
                        s.cancel();
                        return;
                    }
                    badKey = false;
                    b = Box.session(k, me, d.optString("n"), d.optString("p"));
                    JSONObject o = new JSONObject();
                    o.put("t", "hello").put("share", !fp[0].isEmpty()).put("files", !fp[0].isEmpty() && Build.VERSION.SDK_INT >= 29).put("name", name).put("kind", "tablet").put("ko", true).put("phone", getResources().getConfiguration().smallestScreenWidthDp < 600).put("ver", getPackageManager().getPackageInfo(getPackageName(), 0).versionCode);
                    s.send(okio.ByteString.of(b.seal(size(o).toString().getBytes("UTF-8"))));
                    final Box ready = b;
                    ui.post(() -> { if (s == ws) { box = ready; pin = fp[0]; } });
                } catch (Exception e) {
                    s.cancel();
                }
            }

            @Override
            public void onMessage(WebSocket s, okio.ByteString bytes) {
                final String text;
                try {
                    text = new String(b.open(bytes.toByteArray()), "UTF-8");
                } catch (Exception e) {  // 변조된 메시지를 받으면 끊고 새로 붙는다
                    s.cancel();
                    return;
                }
                ui.post(() -> {
                    if (s != ws) return;
                    seen = System.currentTimeMillis();
                    try {
                        on(new JSONObject(text));
                    } catch (Exception e) {
                        status = "오류 " + e;  // 한 번의 오류로 연결을 끊지 않는다
                    }
                });
            }

            @Override
            public void onClosed(WebSocket s, int code, String reason) {
                lost(s);
            }

            @Override
            public void onFailure(WebSocket s, Throwable t, Response resp) {
                lost(s);
            }
        });
    }

    private void lost(WebSocket s) {
        ui.post(() -> {
            if (s != ws) return;
            hide();
            active = false;
            up = false;
            copied = false;
            names = new java.util.ArrayList<>();
            if (want) {
                status = badKey ? "보안 키가 맞지 않거나 호스트가 옛 버전입니다 호스트에서 새 기기 연결 허용을 누르고 이 앱을 열어 두세요" : "끊김 다시 시도합니다";
                long[] wait = {0, 200, 500, 1000, 2000};  // 처음엔 바로 다시 붙고 점점 늘린다
                if (tries > 0 && tries % 3 == 0) findHost();  // 호스트 IP가 바뀌었는지 보안 키로 서명해서 묻는다
                Network an = ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).getActiveNetwork();
                boolean here = an != null && sameNet(an);
                if (tries == 3 && here) wake(an);  // 세 번 연속 안 붙으면 호스트가 꺼진 것으로 보고 깨워 본다
                long w = tries > 3 && !here ? 15000 : wait[Math.min(tries, 4)];  // 밖에서는 배터리와 데이터를 아낀다 와이파이에 들어오거나 블루투스로 부르면 바로 붙는다
                tries++;
                ui.postDelayed(() -> { if (want && s == ws) open(); }, w);
            }
        });
    }

    private void on(JSONObject d) throws Exception {
        long now = System.currentTimeMillis();
        if (now - measured > 1000) {  // 회전을 따라가도록 1초에 한 번만 읽는다
            measure();
            measured = now;
        }
        String t = d.optString("t");
        if (t.equals("ready")) {
            status = bt ? "블루투스로 연결됨 파일은 와이파이에서 받습니다" : "연결됨";
            up = true;
            tries = 0;
            bat = -1;  // 새 연결은 배터리를 모르므로 다시 알린다
            battery();
        } else if (t.equals("macs")) {
            JSONObject mm = d.optJSONObject("m");
            if (mm != null) getSharedPreferences("mwb", MODE_PRIVATE).edit().putString("macs", mm.toString()).apply();
        } else if (t.equals("app")) {
            if (d.optInt("ver") != newVer) lastCheck = fails = 0;  // 새 버전이면 10분 대기를 건너뛴다
            newVer = d.optInt("ver");
            newSha = d.optString("sha");
            checkUpdate();
        } else if (t.equals("update")) {
            updateNow();
        } else if (t.equals("rekey")) {  // 호스트가 키를 바꿨다 곧 끊기므로 새 키로 다시 붙는다
            key = d.getString("key");
            getSharedPreferences("mwb", MODE_PRIVATE).edit().putString("key", key).apply();
        } else if (t.equals("file")) {
            final String p = d.getString("p"), n = d.getString("name");
            final boolean dir = d.optBoolean("dir");
            if (!pin.isEmpty() && p.startsWith("/f/")) new Thread(() -> {
                for (int i = 0; !take(p, n, dir, i == 3) && i < 3; i++) android.os.SystemClock.sleep(1000 + 2000 * i);  // 와이파이가 잠깐 끊긴 것이면 다시 받는다
            }).start();
        } else if (t.equals("deny")) {
            status = "이 기기 이름이 호스트와 같습니다 이름을 바꾸세요";
            want = false;
            ws.close(1000, null);
        } else if (t.equals("enter")) {
            String side = d.optString("side");
            active = true;
            ctrl = alt = held = drag = false;
            pick = -1;
            cool = System.currentTimeMillis() + 50;
            came = side;
            status = "이 기기를 조작 중";
            float q = (float) d.optDouble("p", d.optDouble("y", 0.5));
            switch (side) {
                case "left": cx = 2; cy = in(q * H(), H()); break;
                case "right": cx = W() - 3; cy = in(q * H(), H()); break;
                case "up": cy = 2; cx = in(q * W(), W()); break;
                case "down": cy = H() - 3; cx = in(q * W(), W()); break;
                default: cx = W() / 2f; cy = H() / 2f;
            }
            show();
            stir();
        } else if (t.equals("near")) {
            awake();
        } else if (t.equals("wakeup")) {  // 메인 컴퓨터가 켜졌다
            ui.removeCallbacks(nap);
            light();
        } else if (t.equals("presence")) {
            boolean home = d.optBoolean("home");
            media(home);
            away = !home;
            ui.removeCallbacks(nap);
            if (home && napped) {
                light();
            } else if (!home && d.optBoolean("sleep") && Build.VERSION.SDK_INT >= 28 && screenOn()) {
                android.widget.Toast.makeText(this, "폰이 나가서 1분 뒤 화면을 끕니다", android.widget.Toast.LENGTH_LONG).show();
                ui.postDelayed(nap, 60000);
            }
        } else if (t.equals("leave")) {
            status = "연결됨";
            active = false;
            hide();
        } else if (t.equals("names")) {
            java.util.List<String> l = new java.util.ArrayList<>();
            org.json.JSONArray a = d.getJSONArray("l");
            for (int i = 0; i < a.length(); i++) l.add(a.getString(i));
            names = l;
        } else if (t.equals("clipfiles")) {
            copied = d.optBoolean("on");
        } else if (t.equals("clip")) {
            copied = false;
            ((ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("mwb", d.optString("text")));
        } else if (!active) {
            return;
        } else {
            stir();
            input(t, d);
        }
    }

    private long lit;

    // 포인터를 움직이는 것은 안드로이드가 사용으로 치지 않아 화면이 꺼지고 포인터도 안 보인다. 쓰는 동안 화면을 켜 둔다
    private void stir() {
        long now = System.currentTimeMillis();
        if (now - lit < 5000 && screenOn()) return;
        lit = now;
        light();
    }

    private void input(String t, JSONObject d) throws Exception {
        if (t.equals("move")) {
            cx = Math.min(Math.max(cx + (float) d.optDouble("dx"), 0), W() - 1);
            cy = Math.min(Math.max(cy + (float) d.optDouble("dy"), 0), H() - 1);
            place();
            edge();
        } else if (t.equals("btn")) {
            button(d.optInt("b", 1), d.optBoolean("down"));
        } else if (t.equals("scroll")) {
            float dy = (float) d.optDouble("dy") * 250;
            swipe(cx, cy, cx, Math.min(Math.max(cy + dy, 1), H() - 2), 150);
        } else if (t.equals("ko")) {
            toast(d.optBoolean("on") ? "한글 입력" : "영문 입력");
        } else if (t.equals("key")) {
            String k = d.optString("k");
            int vk = d.optInt("vk");  // 한글 상태에서도 같은 단축키로 알아듣게 글자보다 키 번호를 먼저 본다
            if (k.startsWith("ctrl")) ctrl = d.optBoolean("down");
            else if (k.startsWith("alt")) {
                alt = d.optBoolean("down");
                if (!alt) switchApp();
            } else if (alt && k.equals("Tab")) {
                if (d.optBoolean("down")) nextApp();
            }
            else if (d.optBoolean("down") && ctrl && (vk >= 65 && vk <= 90 || d.optString("c").length() == 1)) combo(vk >= 65 && vk <= 90 ? String.valueOf((char) (vk + 32)) : d.optString("c").toLowerCase(java.util.Locale.ROOT));
            else if (d.optBoolean("down")) type(k, d.optString("c"), d.optString("del"));
        }
    }

    private void show() {
        if (!shown) {
            cursor.x = cx;  // 지난번에 나간 자리에서 미끄러져 오지 않게 한다
            cursor.y = cy;
            wm.addView(cursor, lp);
            shown = true;
            if (wl != null) wl.acquire();  // 배터리를 아끼려고 조종받는 동안만 와이파이 절전을 막는다
        }
        place();
    }

    // 설정 화면에서 크기를 바꾸면 바로 적용하고 연결 중이 아니어도 2초 동안 화면 가운데에 보여 준다
    void setScale(float v) {
        cursor.scale(v);
        if (!active) {
            cx = sw / 2f;
            cy = sh / 2f;
            cursor.x = cx;
            cursor.y = cy;
            show();
            ui.removeCallbacks(hideLater);
            ui.postDelayed(hideLater, 2000);
        }
    }

    private final Runnable hideLater = new Runnable() {
        public void run() {
            if (!active) hide();
        }
    };

    private void hide() {
        if (shown) {
            wm.removeView(cursor);
            shown = false;
            awake();
        }
    }

    private final Runnable calm = () -> {
        if (!shown && wl != null && wl.isHeld()) wl.release();
    };

    // 곧 다시 넘어올 수 있어 10초 동안 와이파이를 깨워 둔다
    private void awake() {
        if (wl == null || !screenOn()) {
            calm.run();
            return;
        }
        wl.acquire();
        ui.removeCallbacks(calm);
        ui.postDelayed(calm, 10000);
    }

    private void place() {
        if (!shown) return;
        cursor.tx = cx;
        cursor.ty = cy;
        cursor.postInvalidateOnAnimation();  // 화면 갱신 때 한 번만 그린다
    }

    private static float in(float v, float max) {  // 모서리로 들어와도 옆 가장자리에 닿지 않게 한다
        return Math.min(Math.max(v, 2), max - 3);
    }

    private boolean held, drag;  // 단추를 누르고 있는지와 누른 채 가장자리까지 끌고 왔는지

    private void edge() {
        String s = cx <= 0 ? "left" : cx >= W() - 1 ? "right" : cy <= 0 ? "up" : cy >= H() - 1 ? "down" : null;
        if (s == null) drag = false;
        else if (held) drag = true;  // 끄는 중에 넘어가면 끌기가 끝나지 않는다 한 번 떨어졌다 다시 닿아야 넘어간다
        if (s == null || drag || System.currentTimeMillis() < cool + (s.equals(came) ? 150 : 0)) return;  // 방금 들어온 쪽으로만 잠깐 더 막는다
        cool = System.currentTimeMillis() + 100; // 이웃이 없으면 leave 가 안 오므로 계속 제어한다
        try {
            say(new JSONObject().put("t", "edge").put("side", s).put("p", s.equals("left") || s.equals("right") ? cy / H() : cx / W()));
        } catch (Exception ignored) {
        }
    }

    // 화면 스레드에서만 부른다 암호 번호가 순서대로 나가야 한다
    private boolean say(JSONObject o) throws Exception {
        return box != null && ws.send(okio.ByteString.of(box.seal(o.toString().getBytes("UTF-8"))));
    }

    // 글을 모든 기기의 클립보드에 넣는다. 호스트가 받는 한도를 넘으면 연결이 끊기므로 보내지 않는다
    boolean copyText(String s) {
        try {
            JSONObject o = new JSONObject().put("t", "clip").put("text", s);
            return o.toString().getBytes("UTF-8").length < 1900000 && say(o);
        } catch (Exception e) {
            return false;
        }
    }

    private final java.util.LinkedList<String> apps = new java.util.LinkedList<>();  // 최근에 쓴 앱이 앞에 온다
    private int pick = -1;
    private boolean alt;
    private android.widget.Toast label;

    // Alt 를 누른 채 Tab 을 칠 때마다 다음 앱을 고르고 이름을 보여 준다
    private void nextApp() {
        AccessibilityNodeInfo r = getRootInActiveWindow();
        if (pick < 0 && r != null && !apps.isEmpty() && apps.get(0).contentEquals(String.valueOf(r.getPackageName()))) pick = 0;  // 홈 화면이면 방금 쓰던 앱부터 고른다
        if (apps.size() < (pick < 0 ? 1 : 2)) {  // 켠 지 얼마 안 돼 아는 앱이 없으면 최근 앱 화면을 연다
            pick = -1;
            performGlobalAction(GLOBAL_ACTION_RECENTS);
            return;
        }
        pick = (pick + 1) % apps.size();
        if (label != null) label.cancel();
        android.content.pm.PackageManager pm = getPackageManager();
        CharSequence s = apps.get(pick);
        try {
            s = pm.getApplicationLabel(pm.getApplicationInfo(apps.get(pick), 0));
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            // 이름을 모르면 패키지 이름을 보여 준다
        }
        label = android.widget.Toast.makeText(this, s, android.widget.Toast.LENGTH_SHORT);
        label.show();
    }

    private void switchApp() {
        if (pick < 0) return;
        String p = apps.get(Math.min(pick, apps.size() - 1));
        pick = -1;
        Intent i = getPackageManager().getLaunchIntentForPackage(p);
        if (i == null) apps.remove(p);  // 지운 앱
        else startActivity(i);
    }

    private boolean ctrl, copied;  // 조종하는 키보드의 Ctrl 과 다른 기기에 복사해 둔 파일이 있는지
    volatile java.util.List<String> names = new java.util.ArrayList<>();  // 파일을 보낼 수 있는 기기들

    // 글자가 선택된 칸을 찾는다. 입력 칸이 아닌 글도 선택돼 있으면 찾는다
    private AccessibilityNodeInfo selected(AccessibilityNodeInfo n, int[] left) {
        if (n == null || left[0]-- <= 0) return null;
        if (n.getText() != null && n.getTextSelectionStart() >= 0 && n.getTextSelectionEnd() > n.getTextSelectionStart()) return n;
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo r = selected(n.getChild(i), left);
            if (r != null) return r;
        }
        return null;
    }

    // Ctrl+C X V A 를 기기 사이에서도 되게 한다
    private void combo(String c) throws Exception {
        AccessibilityNodeInfo n = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (c.equals("c") || c.equals("x")) {
            if (n == null || n.getTextSelectionEnd() == n.getTextSelectionStart()) n = selected(getRootInActiveWindow(), new int[]{500});
            if (n == null) {
                toast("선택한 글을 찾지 못했습니다 글을 길게 눌러 나오는 메뉴에서 모든 기기로 복사를 고르세요");
                return;
            }
            if (n.isPassword() || n.getText() == null) return;
            int a = Math.min(n.getTextSelectionStart(), n.getTextSelectionEnd()), z = Math.max(n.getTextSelectionStart(), n.getTextSelectionEnd());
            if (a < 0 || a >= z || z > n.getText().length()) return;
            String s = n.getText().subSequence(a, z).toString();
            if (c.equals("x")) n.performAction(AccessibilityNodeInfo.ACTION_CUT);
            else ((ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("mwb", s));
            copied = false;
            copyText(s);
        } else if (c.equals("v")) {
            if (copied) {
                copied = false;  // 누르고 있어도 한 번만 받는다
                toast("복사한 파일을 받는 중");
                say(new JSONObject().put("t", "paste"));
            } else if (n != null) n.performAction(AccessibilityNodeInfo.ACTION_PASTE);
        } else if (c.equals("a") && n != null && n.getText() != null) {
            putAt = 0;
            select(n, 0, n.getText().length());
        }
    }

    // 왼쪽 단추는 누르기와 떼기 사이를 탭이나 끌기로 바꾸고 오른쪽은 뒤로 가운데는 홈이다
    private void button(int b, boolean down) {
        putAt = 0;  // 눌러서 커서를 옮겼을 수 있다
        if (b == 1) {
            held = down;
            if (down) {
                downX = cx;
                downY = cy;
                downT = System.currentTimeMillis();
            } else {
                long dur = Math.min(Math.max(System.currentTimeMillis() - downT, 50), 2000);
                swipe(downX, downY, cx, cy, dur);
            }
        } else if (!down) {
            performGlobalAction(b == 3 ? GLOBAL_ACTION_BACK : GLOBAL_ACTION_HOME);
        }
    }

    private void swipe(float x1, float y1, float x2, float y2, long dur) {
        Path p = new Path();
        p.moveTo(x1, y1);
        if (Math.abs(x2 - x1) > 24 || Math.abs(y2 - y1) > 24) p.lineTo(x2, y2);
        dispatchGesture(new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(p, 0, dur)).build(), null, null);
    }

    private String put = "";  // 방금 넣은 내용과 커서 자리와 시각
    private int putPos;
    private long putAt;

    private void type(String k, String c, String del) {
        AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        int media = k.equals("media_play_pause") ? KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
                : k.equals("media_next") ? KeyEvent.KEYCODE_MEDIA_NEXT
                : k.equals("media_previous") ? KeyEvent.KEYCODE_MEDIA_PREVIOUS : 0;
        if (k.equals("media_volume_up") || k.equals("media_volume_down") || k.equals("media_volume_mute")) {
            am.adjustStreamVolume(AudioManager.STREAM_MUSIC, k.endsWith("up") ? AudioManager.ADJUST_RAISE
                    : k.endsWith("down") ? AudioManager.ADJUST_LOWER : AudioManager.ADJUST_TOGGLE_MUTE, AudioManager.FLAG_SHOW_UI);
            return;
        }
        if (media != 0) {
            am.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, media));
            am.dispatchMediaKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, media));
            return;
        }
        if (k.equals("print_screen")) {
            performGlobalAction(GLOBAL_ACTION_TAKE_SCREENSHOT);
            return;
        }
        if (k.equals("Escape")) {
            performGlobalAction(GLOBAL_ACTION_BACK);
            return;
        }
        AccessibilityNodeInfo n = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (n == null) return;
        n.refresh();  // 빨리 치면 바로 앞에 넣은 글자가 빠진 옛 내용을 받을 수 있다
        String s = n.getText() == null || n.isShowingHintText() ? "" : n.getText().toString();
        int a = Math.max(n.getTextSelectionStart(), 0), z = Math.max(n.getTextSelectionEnd(), 0);
        if (n.getTextSelectionStart() < 0) a = z = s.length();
        a = Math.min(a, s.length());
        z = Math.min(Math.max(z, a), s.length());
        // 느린 기기의 브라우저는 몇 초 뒤에도 커서가 맨 앞이라고 답한다 글이 우리가 넣은 그대로이고 누른 적이 없으면 우리가 둔 자리가 맞다
        if (!put.isEmpty() && System.currentTimeMillis() - putAt < (a == 0 && z == 0 && s.equals(put) ? 5000 : 1000)) {  // 빨리 치면 글자는 들어갔는데 커서 자리는 옛 값으로 와서 순서가 섞인다
            if (s.equals(put)) a = z = putPos;
            else if (putPos == put.length() && s.startsWith(put) && isUrl(n)) {  // 주소줄이 뒤를 자동으로 채운 것은 이어 친 글자로 덮는다
                a = putPos;
                z = s.length();
            }
        }
        String ins = null;
        if (a == z && s.substring(0, a).endsWith(del)) a -= del.length();  // 모으던 한글을 바꿔 넣는다
        if (!c.isEmpty() && c.charAt(0) >= ' ') {
            ins = c;
        } else if (k.equals("space")) {
            ins = " ";
        } else if (k.equals("Return")) {
            boolean url = isUrl(n);
            // 웹 입력칸은 진짜 엔터를 받아 여러 줄 칸이면 스스로 줄을 바꾸고 검색칸이면 검색한다
            boolean go = url || !n.isMultiLine() || n.getExtras().containsKey("AccessibilityNodeInfo.chromeRole");
            boolean done = go && Build.VERSION.SDK_INT >= 30 && n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId());
            if (!done && url) open(s.trim(), n.getPackageName());
            else if (!done && n.isMultiLine()) ins = "\n";
        } else if (k.equals("BackSpace")) {
            if (a == z && a > 0) a--;
            ins = "";
        } else if (k.equals("Left") || k.equals("Right")) {
            int pos = Math.min(Math.max(k.equals("Left") ? a - 1 : z + 1, 0), s.length());
            put = s;
            putPos = pos;
            putAt = System.currentTimeMillis();
            select(n, pos, pos);
            return;
        }
        if (ins == null) return;
        Bundle args = new Bundle();
        put = s.substring(0, a) + ins + s.substring(z);
        putPos = a + ins.length();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, put);
        n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
        select(n, a + ins.length(), a + ins.length());
        putAt = System.currentTimeMillis();  // 느린 기기는 넣는 데도 오래 걸려서 다 넣은 뒤부터 잰다
    }

    // 주소줄은 브라우저에 따라 여러 줄 칸이라고 답하기도 해서 주소용 칸인지와 이름으로 알아본다
    private static boolean isUrl(AccessibilityNodeInfo n) {
        String id = String.valueOf(n.getViewIdResourceName());
        int t = n.getInputType();
        return id.endsWith("/url_bar") || id.contains("/location_bar") || id.contains("url_edit") || id.contains("url_view")
                || (t & InputType.TYPE_MASK_CLASS) == InputType.TYPE_CLASS_TEXT && (t & InputType.TYPE_MASK_VARIATION) == InputType.TYPE_TEXT_VARIATION_URI
                && !n.getExtras().containsKey("AccessibilityNodeInfo.chromeRole");
    }

    // 안드로이드 10 이하에는 이동을 누르는 기능이 없어서 같은 브라우저에 주소를 열라고 시킨다
    private void open(String s, CharSequence pkg) {
        if (s.isEmpty()) return;
        boolean web = s.startsWith("http://") || s.startsWith("https://");
        String u = web ? s : s.contains(" ") || !s.contains(".") ? "https://www.google.com/search?q=" + Uri.encode(s) : "https://" + s;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(u)).setPackage(String.valueOf(pkg)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (Exception e) {
            toast("이 앱에서는 엔터로 이동할 수 없습니다");
        }
    }

    private void select(AccessibilityNodeInfo n, int a, int z) {
        Bundle args = new Bundle();
        args.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, a);
        args.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, z);
        n.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, args);
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent e) {
        if (e.getEventType() != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED || e.getPackageName() == null || e.getClassName() == null || pick >= 0) return;
        String p = e.getPackageName().toString();
        try {
            getPackageManager().getActivityInfo(new android.content.ComponentName(p, e.getClassName().toString()), 0);  // 키보드나 알림창은 앱 화면이 아니다
        } catch (android.content.pm.PackageManager.NameNotFoundException x) {
            return;
        }
        if (getPackageManager().getLaunchIntentForPackage(p) == null) return;
        apps.remove(p);
        apps.addFirst(p);
        if (apps.size() > 10) apps.removeLast();
    }

    @Override
    public void onInterrupt() {
    }

    // 업데이트로 새로 뜬 앱이면 설치 완료를 한 번 알린다
    static void announce(final Context c) {
        try {
            SharedPreferences sp = c.getSharedPreferences("mwb", MODE_PRIVATE);
            int now = c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionCode, old = sp.getInt("ver", 0);
            sp.edit().putInt("ver", now).apply();
            if (old != 0 && old != now) {
                new Handler(Looper.getMainLooper()).post(new Runnable() {
                    public void run() {
                        android.widget.Toast.makeText(c, "업데이트 설치 완료", android.widget.Toast.LENGTH_LONG).show();
                    }
                });
            }
        } catch (Exception e) {
            // 알림을 못 띄워도 동작에는 영향이 없다
        }
    }

    // 앱을 열면 기다리지 않고 바로 다시 시도하고 전에 취소한 확인 창도 다시 띄운다
    void retryUpdate() {
        getSharedPreferences("mwb", MODE_PRIVATE).edit().remove("askedVer").apply();
        lastCheck = 0;
    }

    // 단추로 시킨 업데이트는 10분 대기와 조종 중인지를 따지지 않고 결과를 꼭 알린다
    void updateNow() {
        try {
            int mine = getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
            toast(newVer == 0 ? "호스트에서 새 버전을 받지 못했습니다" : newVer <= mine ? "호스트와 같은 버전입니다 버전 " + mine : "버전 " + newVer + " 업데이트를 받습니다");
        } catch (Exception ignored) {
        }
        retryUpdate();
        checkUpdate();
    }

    private volatile long lastCheck;
    private volatile int fails;
    private boolean updating;
    private int newVer;
    private String newSha = "";

    // 호스트의 앱이 더 새것이면 내려받아 설치한다 암호화된 연결로 받은 해시가 맞아야만 설치한다
    private void checkUpdate() {
        long now = System.currentTimeMillis();
        if (newVer == 0 || updating || now - lastCheck < 600000) return;
        lastCheck = now;
        updating = true;
        final String h = host, sha = newSha;
        final int ver = newVer;
        new Thread(new Runnable() {
            public void run() {
                try {
                    String base = base(h);
                    int mine = getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
                    if (ver <= mine) return;
                    if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
                        status = "연결됨 업데이트 허용이 필요합니다 앱을 열어 주세요";
                        return;
                    }
                    status = "업데이트 내려받는 중";
                    Response a = http.newCall(new Request.Builder().url(base + "/app.apk").build()).execute();
                    if (!a.isSuccessful()) throw new IOException("" + a.code());
                    File f = new File(getCacheDir(), "u.apk");
                    MessageDigest md = MessageDigest.getInstance("SHA-256");
                    InputStream in = a.body().byteStream();
                    OutputStream out = new FileOutputStream(f);
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        md.update(buf, 0, n);
                        out.write(buf, 0, n);
                    }
                    out.close();
                    if (!Box.hex(md.digest()).equals(sha)) {
                        f.delete();
                        status = "연결됨 업데이트 파일이 맞지 않아 나중에 다시 받습니다";
                        return;
                    }
                    install(f, ver);
                } catch (Exception e) {
                    status = "업데이트 실패 " + e;
                    lastCheck = System.currentTimeMillis() - 600000 + Math.min(30000L << Math.min(fails++, 5), 600000);  // 잠깐 끊긴 것이면 30초 뒤에 다시 받고 계속 안 되면 점점 늘린다
                } finally {
                    updating = false;
                }
            }
        }).start();
    }

    private void install(File f, final int ver) throws IOException {
        final android.content.pm.PackageInstaller pi = getPackageManager().getPackageInstaller();
        android.content.pm.PackageInstaller.SessionParams p = new android.content.pm.PackageInstaller.SessionParams(android.content.pm.PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        if (Build.VERSION.SDK_INT >= 31) p.setRequireUserAction(android.content.pm.PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        if (Build.VERSION.SDK_INT >= 34) p.setRequestUpdateOwnership(true);  // 다음 업데이트부터 확인 창 없이 설치되게 한다
        final int id = pi.createSession(p);
        android.content.pm.PackageInstaller.Session se = pi.openSession(id);
        OutputStream o = se.openWrite("u", 0, f.length());
        InputStream i = new java.io.FileInputStream(f);
        byte[] buf = new byte[65536];
        int n;
        while ((n = i.read(buf)) > 0) o.write(buf, 0, n);
        i.close();
        se.fsync(o);
        o.close();
        android.content.BroadcastReceiver rx = new android.content.BroadcastReceiver() {
            public void onReceive(Context c, android.content.Intent it) {
                int st = it.getIntExtra(android.content.pm.PackageInstaller.EXTRA_STATUS, 0);
                SharedPreferences sp = getSharedPreferences("mwb", MODE_PRIVATE);
                if (st == android.content.pm.PackageInstaller.STATUS_PENDING_USER_ACTION && sp.getInt("askedVer", 0) != ver) {
                    // 안드로이드 12부터는 여기로 오지 않는다 그보다 옛것은 확인을 꼭 요구하므로 버전마다 한 번만 띄운다
                    sp.edit().putInt("askedVer", ver).apply();
                    android.content.Intent go = (android.content.Intent) it.getParcelableExtra(android.content.Intent.EXTRA_INTENT);
                    if (go != null) c.startActivity(go.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK));
                    return;
                }
                unregisterReceiver(this);
                if (st == android.content.pm.PackageInstaller.STATUS_PENDING_USER_ACTION) pi.abandonSession(id);
                if (st == android.content.pm.PackageInstaller.STATUS_PENDING_USER_ACTION || st == android.content.pm.PackageInstaller.STATUS_FAILURE_ABORTED) status = "연결됨 업데이트하려면 앱을 다시 여세요";
                else if (st != android.content.pm.PackageInstaller.STATUS_SUCCESS) status = "업데이트 실패 " + it.getStringExtra(android.content.pm.PackageInstaller.EXTRA_STATUS_MESSAGE);
            }
        };
        final String act = "kr.usb.mwb.INSTALL." + java.util.UUID.randomUUID();  // 다른 앱이 결과를 흉내 내거나 앞선 시도의 결과와 섞이지 않게 한다
        android.content.IntentFilter fl = new android.content.IntentFilter(act);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(rx, fl, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(rx, fl);
        android.content.Intent it = new android.content.Intent(act).setPackage(getPackageName());
        int fg = android.app.PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? android.app.PendingIntent.FLAG_MUTABLE : 0);
        status = "업데이트 설치 중";
        se.commit(android.app.PendingIntent.getBroadcast(this, id, it, fg).getIntentSender());
        se.close();
    }

    private volatile boolean away;
    private boolean napped;
    // 들고 다니는 폰이 나가면 화면을 끄고 돌아오면 우리가 끈 것만 다시 켠다
    private final Runnable nap = () -> {
        if (away && !active && screenOn()) napped = performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN);
    };

    private android.os.PowerManager.WakeLock bulb;  // 붙들고 있지 않으면 정리되면서 먼저 풀린다

    private void light() {
        napped = false;
        bulb();
        if (!screenOn()) ui.postDelayed(this::bulb, 1000);  // 드물게 한 번으로는 켜지지 않는다 켜진 뒤 사람이 끈 것은 다시 켜지 않는다
    }

    private void bulb() {
        bulb = ((android.os.PowerManager) getSystemService(Context.POWER_SERVICE)).newWakeLock(android.os.PowerManager.SCREEN_BRIGHT_WAKE_LOCK | android.os.PowerManager.ACQUIRE_CAUSES_WAKEUP | android.os.PowerManager.ON_AFTER_RELEASE, "mwb:home");
        bulb.acquire(3000);
    }

    private boolean screenOn() {
        return ((android.os.PowerManager) getSystemService(Context.POWER_SERVICE)).isInteractive();
    }

    private boolean mediaPaused;

    // 폰이 떠나면 재생 중인 미디어를 멈추고 돌아오면 우리가 멈춘 것만 다시 재생한다
    private void media(boolean home) {
        android.media.AudioManager am = (android.media.AudioManager) getSystemService(Context.AUDIO_SERVICE);
        int key;
        if (home && mediaPaused) {
            mediaPaused = false;
            key = android.view.KeyEvent.KEYCODE_MEDIA_PLAY;
        } else if (!home && !mediaPaused && am.isMusicActive()) {
            mediaPaused = true;
            key = android.view.KeyEvent.KEYCODE_MEDIA_PAUSE;
        } else {
            return;
        }
        am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_DOWN, key));
        am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_UP, key));
    }

    // 보안 키로 서명해 방송하면 호스트가 키를 알려주지 않고 새 주소만 답한다
    private void findHost() {
        final String k = key, old = host;
        new Thread(new Runnable() {
            public void run() {
                try (DatagramSocket sk = new DatagramSocket()) {
                    sk.setBroadcast(true);
                    sk.setSoTimeout(300);
                    String nonce = Long.toHexString(new java.security.SecureRandom().nextLong());
                    javax.crypto.Mac mac = javax.crypto.Mac.getInstance("HmacSHA256");
                    mac.init(new javax.crypto.spec.SecretKeySpec(k.getBytes("UTF-8"), "HmacSHA256"));
                    StringBuilder hx = new StringBuilder();
                    for (byte b : mac.doFinal(nonce.getBytes("UTF-8"))) hx.append(String.format("%02x", b));
                    byte[] q = ("MWB!" + nonce + " " + hx).getBytes("UTF-8");
                    DatagramPacket r = new DatagramPacket(new byte[1024], 1024);
                    for (int i = 0; i < 3; i++) {
                        sk.send(new DatagramPacket(q, q.length, InetAddress.getByName("255.255.255.255"), 24801));
                        try {
                            sk.receive(r);
                        } catch (java.net.SocketTimeoutException e) {
                            continue;
                        }
                        JSONObject jo = new JSONObject(new String(r.getData(), 0, r.getLength()));
                        final String ip = jo.optString("ip");
                        mac.init(new javax.crypto.spec.SecretKeySpec(k.getBytes("UTF-8"), "HmacSHA256"));
                        StringBuilder tg = new StringBuilder();
                        for (byte b : mac.doFinal(("MWB-reply|" + nonce + "|" + ip + "|" + jo.opt("port")).getBytes("UTF-8"))) tg.append(String.format("%02x", b));
                        // 키를 아는 호스트만 만들 수 있는 서명이 맞고 IPv4 주소 형식일 때만 받는다 가짜 답은 버린다
                        if (!java.security.MessageDigest.isEqual(tg.toString().getBytes("UTF-8"), jo.optString("mac").getBytes("UTF-8")) || !ip.matches("\\d{1,3}(\\.\\d{1,3}){3}")) {
                            continue;
                        }
                        if (!ip.isEmpty() && !ip.equals(old)) {
                            getSharedPreferences("mwb", MODE_PRIVATE).edit().putString("ip", ip).apply();
                            ui.post(new Runnable() {
                                public void run() {
                                    host = ip;
                                    status = "호스트 주소가 바뀌어 다시 연결합니다";
                                }
                            });
                        }
                        return;
                    }
                } catch (Exception e) {
                    // 못 찾으면 다음 재시도 때 다시 묻는다
                }
            }
        }).start();
    }

    private long lastWake;

    // 이 네트워크가 호스트와 같은 대역인지 본다
    private boolean sameNet(Network n) {
        try {
            String h = getSharedPreferences("mwb", MODE_PRIVATE).getString("ip", "");
            if (h.isEmpty()) return false;
            byte[] hb = InetAddress.getByName(h).getAddress();
            android.net.LinkProperties lp2 = ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).getLinkProperties(n);
            if (lp2 == null || hb.length != 4) return false;
            for (android.net.LinkAddress la : lp2.getLinkAddresses()) {
                byte[] ob = la.getAddress().getAddress();
                if (ob.length != 4) continue;
                int bits = la.getPrefixLength(), i = 0;
                boolean same = true;
                for (; bits > 0 && i < 4; i++, bits -= 8) {
                    int mask = bits >= 8 ? 0xFF : (0xFF << (8 - bits)) & 0xFF;
                    if ((hb[i] & mask) != (ob[i] & mask)) same = false;
                }
                if (same) return true;
            }
        } catch (Exception e) {
            // 알 수 없으면 깨우지 않는다
        }
        return false;
    }

    // 저장된 맥 주소로 깨우기 신호(매직 패킷)를 보낸다 꺼진 PC는 바이오스와 랜카드의 절전 해제 설정이 켜져 있어야 켜진다
    private void wake(final Network n) {
        long now = System.currentTimeMillis();
        if (away || now - lastWake < 30000) return;  // 집에 남은 기기가 와이파이에 다시 붙었다고 재운 PC 를 깨우지 않는다
        lastWake = now;
        new Thread(new Runnable() {
            public void run() {
                try {
                    JSONObject o = new JSONObject(getSharedPreferences("mwb", MODE_PRIVATE).getString("macs", "{}"));
                    java.util.List<InetAddress> to = new java.util.ArrayList<>();
                    to.add(InetAddress.getByName("255.255.255.255"));
                    for (android.net.LinkAddress la : ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).getLinkProperties(n).getLinkAddresses()) {
                        byte[] b = la.getAddress().getAddress();
                        if (b.length != 4) continue;
                        int bits = la.getPrefixLength();
                        for (int i = 0; i < 4; i++) {
                            int mask = bits >= 8 ? 0xFF : bits <= 0 ? 0 : (0xFF << (8 - bits)) & 0xFF;
                            b[i] = (byte) (b[i] | (~mask & 0xFF));
                            bits -= 8;
                        }
                        to.add(InetAddress.getByAddress(b));
                    }
                    DatagramSocket sk = new DatagramSocket();
                    sk.setBroadcast(true);
                    n.bindSocket(sk);
                    java.util.Iterator<String> it = o.keys();
                    while (it.hasNext()) {
                        String k = it.next();
                        if (k.equals(name)) continue;
                        String[] hx = o.getString(k).split(":");
                        if (hx.length != 6) continue;
                        byte[] pk = new byte[102];
                        for (int i = 0; i < 6; i++) pk[i] = (byte) 0xFF;
                        for (int r = 0; r < 16; r++)
                            for (int i = 0; i < 6; i++) pk[6 + r * 6 + i] = (byte) Integer.parseInt(hx[i], 16);
                        for (InetAddress a : to) sk.send(new DatagramPacket(pk, pk.length, a, 9));
                    }
                    sk.close();
                } catch (Exception e) {
                    // 깨우기에 실패해도 다른 동작은 계속한다
                }
            }
        }).start();
    }

    @Override
    public void onDestroy() {
        want = false;
        if (near != null) near.end();
        try {
            unregisterReceiver(check);
            ((android.app.AlarmManager) getSystemService(Context.ALARM_SERVICE)).cancel(checkIntent());
        } catch (IllegalArgumentException ignored) {  // 연결되기 전에 꺼지면 등록한 적이 없다
        }
        if (wl != null && wl.isHeld()) wl.release();
        if (ws != null) ws.cancel();
        hide();
        inst = null;
        super.onDestroy();
    }
}
