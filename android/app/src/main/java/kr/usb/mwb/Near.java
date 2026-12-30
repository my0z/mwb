package kr.usb.mwb;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothServerSocket;
import android.bluetooth.BluetoothSocket;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.SystemClock;
import java.io.Closeable;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.UUID;

/** 와이파이가 없어도 짝지은 메인 컴퓨터가 가까이서 부르면 블루투스 통로를 연다. 기다리기만 하므로 배터리를 거의 쓰지 않는다 */
final class Near extends Thread {
    private static final UUID ID = UUID.fromString("6d776200-7573-4b62-8d77-6d6f75736531");  // 호스트의 bt.py 와 같은 값
    private final MwbService s;
    private volatile BluetoothServerSocket door;
    private volatile boolean stop;

    Near(MwbService s) {
        this.s = s;
        setDaemon(true);
    }

    static boolean allowed(Context c) {
        return Build.VERSION.SDK_INT < 31 || c.checkSelfPermission(android.Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
    }

    void end() {
        stop = true;
        shut(door);
    }

    @Override
    public void run() {
        BluetoothAdapter a = s.getSystemService(BluetoothManager.class) == null ? null : s.getSystemService(BluetoothManager.class).getAdapter();
        while (a != null && !stop) {
            try {
                if (allowed(s) && a.isEnabled()) {
                    door = a.listenUsingRfcommWithServiceRecord("mwb", ID);
                    while (!stop) carry(door.accept());
                }
            } catch (Exception ignored) {  // 블루투스를 끄면 여기로 온다
            }
            shut(door);
            SystemClock.sleep(10000);
        }
    }

    // 앱의 암호화 연결을 이 통로로 흘려 보낸다. 통로 안의 내용은 와이파이일 때와 똑같이 인증하고 암호화한다
    private void carry(BluetoothSocket b) {
        try (BluetoothSocket bt = b; ServerSocket in = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
            in.setSoTimeout(5000);
            s.near(in.getLocalPort());
            try (Socket c = in.accept()) {
                c.setTcpNoDelay(true);
                Thread t = new Thread(() -> flow(bt, c, true));
                t.start();
                flow(bt, c, false);
                t.join();
            }
        } catch (Exception ignored) {  // 이미 와이파이로 붙어 있으면 아무도 들어오지 않는다
        }
    }

    private static void flow(BluetoothSocket bt, Socket c, boolean up) {
        try {
            InputStream i = up ? c.getInputStream() : bt.getInputStream();
            OutputStream o = up ? bt.getOutputStream() : c.getOutputStream();
            byte[] q = new byte[4096];
            for (int n; (n = i.read(q)) > 0; ) o.write(q, 0, n);
        } catch (Exception ignored) {
        }
        shut(bt);
        shut(c);
    }

    private static void shut(Closeable c) {
        try {
            if (c != null) c.close();
        } catch (Exception ignored) {
        }
    }
}
