package kr.usb.mwb;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private TextView st;
    private EditText ipF, keyF, nameF;
    private volatile boolean finding, got;
    private boolean asked;
    private final Handler h = new Handler(Looper.getMainLooper());

    private EditText field(String hint, String value) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setText(value);
        e.setSingleLine();
        e.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        return e;
    }

    // 저장된 화면 크기 배율을 밀도에 곱해 앱 전체의 글자와 여백을 한꺼번에 키우고 줄인다
    @Override
    protected void attachBaseContext(Context b) {
        int ui = b.getSharedPreferences("mwb", MODE_PRIVATE).getInt("ui", 100);
        android.content.res.Configuration c = new android.content.res.Configuration(b.getResources().getConfiguration());
        c.densityDpi = Math.round(c.densityDpi * ui / 100f);
        super.attachBaseContext(b.createConfigurationContext(c));
    }

    private Button near;

    @Override
    public void onRequestPermissionsResult(int c, String[] p, int[] g) {
        near.setVisibility(Near.allowed(this) ? android.view.View.GONE : android.view.View.VISIBLE);
        if (near.getVisibility() == android.view.View.VISIBLE) {  // 두 번 거절하면 창이 더 뜨지 않으므로 설정을 연다
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.parse("package:" + getPackageName())));
        }
    }

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        MwbService.announce(this);
        SharedPreferences p = getSharedPreferences("mwb", MODE_PRIVATE);
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        l.setPadding(pad, pad, pad, pad);
        TextView t = new TextView(this);
        t.setText("Mouse Without Borders");
        t.setTextSize(22);
        final EditText ip = field("호스트 IP", p.getString("ip", ""));
        final EditText key = field("보안 키", p.getString("key", ""));
        ipF = ip;
        keyF = key;
        EditText name = field("이 기기 이름", p.getString("name", android.os.Build.MODEL));
        nameF = name;
        Button go = new Button(this);
        go.setText("연결");
        Button acc = new Button(this);
        acc.setText("접근성 설정 열기");
        Button dir = new Button(this);
        dir.setText("폴더 보내기");
        Button up = new Button(this);
        up.setText("지금 업데이트");
        final TextView sl = new TextView(this);
        final android.widget.SeekBar sb = new android.widget.SeekBar(this);
        sb.setMax(55);  // 25퍼센트부터 300퍼센트까지 5퍼센트 단위
        sb.setProgress((p.getInt("cs", 100) - 25) / 5);
        sl.setText("포인터 크기 " + p.getInt("cs", 100) + "%");
        sb.setOnSeekBarChangeListener(new android.widget.SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(android.widget.SeekBar s, int v, boolean user) {
                int pc = 25 + v * 5;
                sl.setText("포인터 크기 " + pc + "%");
                if (!user) return;
                p.edit().putInt("cs", pc).apply();
                if (MwbService.inst != null) MwbService.inst.setScale(pc / 100f);
            }
            public void onStartTrackingTouch(android.widget.SeekBar s) {}
            public void onStopTrackingTouch(android.widget.SeekBar s) {}
        });
        final TextView ul = new TextView(this);
        final android.widget.SeekBar ub = new android.widget.SeekBar(this);
        ub.setMax(30);  // 50퍼센트부터 200퍼센트까지 5퍼센트 단위
        ub.setProgress((p.getInt("ui", 100) - 50) / 5);
        ul.setText("앱 화면 크기 " + p.getInt("ui", 100) + "%");
        ub.setOnSeekBarChangeListener(new android.widget.SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(android.widget.SeekBar s, int v, boolean user) {
                ul.setText("앱 화면 크기 " + (50 + v * 5) + "%");
            }
            public void onStartTrackingTouch(android.widget.SeekBar s) {}
            public void onStopTrackingTouch(android.widget.SeekBar s) {  // 손을 떼면 저장하고 화면을 다시 그린다
                p.edit().putInt("ui", 50 + s.getProgress() * 5).apply();
                recreate();
            }
        });
        Button bl = new Button(this);
        bl.setText("와이파이 없이 블루투스로 연결 허용");
        bl.setVisibility(Near.allowed(this) ? android.view.View.GONE : android.view.View.VISIBLE);
        bl.setOnClickListener(v -> { if (android.os.Build.VERSION.SDK_INT >= 31) requestPermissions(new String[]{android.Manifest.permission.BLUETOOTH_CONNECT}, 1); });
        near = bl;
        st = new TextView(this);
        st.setTextSize(16);
        for (android.view.View v : new android.view.View[]{t, ip, key, name, go, acc, bl, dir, up, sl, sb, ul, ub, st}) {
            l.addView(v, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        }
        android.widget.ScrollView sv = new android.widget.ScrollView(this);  // 작은 화면에서 아래 단추가 잘리지 않게 한다
        sv.addView(l);
        setContentView(sv);

        go.setOnClickListener(v -> {
            String a = ip.getText().toString().trim(), k = key.getText().toString().trim(), n = name.getText().toString().trim();
            if (a.isEmpty() || k.isEmpty() || n.isEmpty()) {
                Toast.makeText(this, "호스트 IP와 보안 키와 이름을 넣으세요", Toast.LENGTH_SHORT).show();
                return;
            }
            pairMsg = null;
            got = false;
            p.edit().putString("ip", a).putString("key", k).putString("name", n).apply();
            if (MwbService.inst == null) {
                Toast.makeText(this, "접근성에서 Mouse Without Borders 를 켠 뒤 다시 누르세요", Toast.LENGTH_LONG).show();
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
            } else {
                MwbService.inst.connect(a, k, n);
            }
        });
        dir.setOnClickListener(v -> {
            if (MwbService.inst == null || !MwbService.inst.ready()) Toast.makeText(this, "먼저 호스트에 연결하세요", Toast.LENGTH_SHORT).show();
            else startActivity(new Intent(this, SendActivity.class).setAction(SendActivity.DIR));
        });
        up.setOnClickListener(v -> {
            if (MwbService.inst == null || !MwbService.inst.ready()) Toast.makeText(this, "먼저 호스트에 연결하세요", Toast.LENGTH_SHORT).show();
            else if (android.os.Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) allow();
            else MwbService.inst.updateNow();
        });
        acc.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
    }

    private void allow() {
        startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, android.net.Uri.parse("package:" + getPackageName())));
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 자동 업데이트에 필요한 설치 허용이 없으면 앱을 열 때마다 한 번 묻는다
        if (android.os.Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls() && !asked) {
            asked = true;
            allow();
        }
        if (MwbService.inst != null) MwbService.inst.retryUpdate();
        h.post(new Runnable() {
            public void run() {
                st.setText(pairMsg != null ? pairMsg : MwbService.inst == null ? "접근성 꺼짐" : MwbService.status);
                if (!finding && !got && (keyF.getText().length() == 0 || MwbService.badKey)) find();
                h.postDelayed(this, 500);
            }
        });
    }

    private volatile String pairMsg;

    // 같은 네트워크에서 연결을 허용 중인 호스트를 찾아 보안 키를 암호화해 받는다. 양쪽 화면의 코드가 같아야 진짜 호스트다
    private void find() {
        finding = true;
        new Thread(() -> {
            try (java.net.DatagramSocket s = new java.net.DatagramSocket()) {
                s.setBroadcast(true);
                s.setSoTimeout(300);
                byte[] q = "MWB?".getBytes();
                java.net.DatagramPacket r = new java.net.DatagramPacket(new byte[1024], 1024);
                // 방송 한 번이 사라져도 기다리지 않게 0.3초마다 세 번 보내고 첫 답을 쓴다
                for (int i = 0; ; i++) {
                    s.send(new java.net.DatagramPacket(q, q.length, java.net.InetAddress.getByName("255.255.255.255"), 24801));
                    try {
                        s.receive(r);
                        break;
                    } catch (java.net.SocketTimeoutException e) {
                        if (i >= 2) throw e;
                    }
                }
                pair(r.getAddress().getHostAddress(), new org.json.JSONObject(new String(r.getData(), 0, r.getLength(), "UTF-8")).optInt("tls"));
            } catch (Exception ignored) {
            }
            try {
                Thread.sleep(300);
            } catch (InterruptedException ignored) {
            }
            finding = false;
        }).start();
    }

    private void pair(String ip, int tls) throws Exception {
        final Box.Pair p = new Box.Pair();
        final String me = nameF.getText().toString().trim();
        final java.util.concurrent.CountDownLatch end = new java.util.concurrent.CountDownLatch(1);
        okhttp3.OkHttpClient c = Box.https(new okhttp3.OkHttpClient.Builder()).build();
        okhttp3.WebSocket w = c.newWebSocket(new okhttp3.Request.Builder().url(tls > 0 ? "https://" + ip + ":" + tls + "/pair" : "http://" + ip + ":24800/pair").build(), new okhttp3.WebSocketListener() {
            @Override
            public void onOpen(okhttp3.WebSocket s, okhttp3.Response x) {
                try {
                    s.send(new org.json.JSONObject().put("name", me).put("c", p.commit()).toString());
                } catch (Exception e) {
                    end.countDown();
                }
            }

            @Override
            public void onMessage(okhttp3.WebSocket s, String text) {
                try {
                    org.json.JSONObject d = new org.json.JSONObject(text);
                    if (d.has("pub") && p.code == null) {
                        p.agree(d.getString("pub"), d.getString("n"));
                        pairMsg = "코드 " + p.code + "\n호스트 화면에도 같은 코드가 보이면 거기서 예를 누르세요";
                        s.send(new org.json.JSONObject().put("pub", p.pub).put("n", p.n).toString());
                    } else if (d.has("box") && p.code != null) {
                        final String k = p.key(d.getString("box"));
                        pairMsg = "코드 " + p.code + "\n호스트에서 같은 코드를 허용했으면 연결을 누르세요";
                        runOnUiThread(() -> {
                            ipF.setText(ip);
                            keyF.setText(k);
                        });
                        got = true;
                        end.countDown();
                    } else {
                        pairMsg = null;
                        end.countDown();
                    }
                } catch (Exception e) {
                    end.countDown();
                }
            }

            @Override
            public void onClosed(okhttp3.WebSocket s, int code, String why) {
                end.countDown();
            }

            @Override
            public void onFailure(okhttp3.WebSocket s, Throwable t, okhttp3.Response x) {
                end.countDown();
            }
        });
        end.await(75, java.util.concurrent.TimeUnit.SECONDS);
        if (!got) pairMsg = null;
        w.cancel();
        c.dispatcher().executorService().shutdown();
    }

    @Override
    protected void onPause() {
        super.onPause();
        h.removeCallbacksAndMessages(null);
    }
}
