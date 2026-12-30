package kr.usb.mwb;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.provider.OpenableColumns;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

/** 다른 앱의 공유 버튼에서 받은 파일이나 여기서 고른 폴더를 모든 기기로 보낸다. 다 보낼 때까지 창을 두어야 읽기 권한이 유지된다. */
public class SendActivity extends Activity {
    static final String DIR = "kr.usb.mwb.DIR";
    private TextView t;
    private int last = -1;
    private String to;  // 고른 기기. 비어 있으면 모든 기기

    @Override
    @SuppressWarnings("deprecation")
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        if (b != null) {  // 되살아난 창이 같은 파일을 또 보내지 않게 한다
            finish();
            return;
        }
        CharSequence text = Intent.ACTION_PROCESS_TEXT.equals(getIntent().getAction()) ? getIntent().getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT)
                : getIntent().hasExtra(Intent.EXTRA_STREAM) ? null : getIntent().getCharSequenceExtra(Intent.EXTRA_TEXT);
        if (text != null) {
            boolean ok = MwbService.inst != null && MwbService.inst.copyText(text.toString());
            Toast.makeText(getApplicationContext(), ok ? "모든 기기에 복사했습니다\n" + text.toString().substring(0, Math.min(text.length(), 60)) : "복사하지 못했습니다 연결 상태를 확인하세요", Toast.LENGTH_SHORT).show();
            finish();
            return;
        }
        t = new TextView(this);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        t.setPadding(pad, pad, pad, pad);
        t.setTextSize(16);
        t.setText("보내는 중");
        setContentView(t);
        setFinishOnTouchOutside(false);
        if (DIR.equals(getIntent().getAction())) {
            t.setText("보낼 폴더를 고르세요");
            try {
                startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), 1);
            } catch (android.content.ActivityNotFoundException e) {
                done("이 기기에는 폴더를 고르는 화면이 없습니다");
            }
            return;
        }
        ArrayList<Uri> all = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(getIntent().getAction())) {
            ArrayList<Uri> l = getIntent().getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (l != null) all.addAll(l);
        } else {
            Uri u = getIntent().getParcelableExtra(Intent.EXTRA_STREAM);
            if (u != null) all.add(u);
        }
        choose(() -> {
            int ok = 0;
            // file 주소는 받지 않는다 다른 앱이 이 앱의 내부 파일을 보내게 할 수 있다
            for (Uri u : all) if ("content".equals(u.getScheme()) && file(u)) ok++;
            done(all.isEmpty() ? "파일만 보낼 수 있습니다" : ok == all.size() ? "전송 완료 " + ok + "개"
                    : "전송 실패 " + (all.size() - ok) + "개 연결 상태를 확인하세요");
        });
    }

    @Override
    protected void onActivityResult(int req, int res, Intent d) {
        if (t == null || res != RESULT_OK || d == null || d.getData() == null) {
            finish();
            return;
        }
        t.setText("폴더를 살펴보는 중");
        choose(() -> {
            try {
                Uri tree = d.getData();
                String id = DocumentsContract.getTreeDocumentId(tree), top = "폴더";
                try (Cursor c = getContentResolver().query(DocumentsContract.buildDocumentUriUsingTree(tree, id),
                        new String[]{DocumentsContract.Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
                    if (c != null && c.moveToFirst()) top = Folder.clean(c.getString(0));
                }
                List<Folder.Item> all = new ArrayList<>();
                long size = walk(tree, id, top + "/", all);
                done(send(top + ".zip", top, size, true, o -> Folder.pack(all, o)) ? "전송 완료 " + top : "전송 실패 연결 상태를 확인하세요");
            } catch (Exception e) {  // 읽지 못한 것이 있으면 빠뜨리지 않고 실패로 알린다
                done("전송 실패 " + (e.getMessage() == null ? e : e.getMessage()));
            }
        });
    }

    // 다른 기기가 둘 이상이면 어디로 보낼지 고르게 하고 하나뿐이면 바로 보낸다
    private void choose(Runnable go) {
        List<String> l = MwbService.inst == null ? new ArrayList<>() : MwbService.inst.names;
        if (l.size() < 2) {
            new Thread(go).start();
            return;
        }
        List<String> all = new ArrayList<>(l);
        all.add(0, "모든 기기");
        new android.app.AlertDialog.Builder(this).setTitle("보낼 곳")
                .setItems(all.toArray(new String[0]), (d, i) -> {
                    to = i == 0 ? null : all.get(i);
                    new Thread(go).start();
                })
                .setOnCancelListener(d -> finish()).show();
    }

    // 폴더 안을 모두 훑어 목록에 넣고 크기 합을 돌려준다
    private long walk(Uri tree, String id, String path, List<Folder.Item> all) throws IOException {
        all.add(new Folder.Item(path) {
            InputStream open() {
                return null;
            }
        });
        long size = 0;
        try (Cursor c = getContentResolver().query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), new String[]{
                DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_SIZE}, null, null, null)) {
            if (c == null) throw new IOException(path + " 를 읽지 못했습니다");
            while (c.moveToNext()) {
                String kid = c.getString(0), name = path + Folder.clean(c.getString(1));
                if (DocumentsContract.Document.MIME_TYPE_DIR.equals(c.getString(2))) {
                    size += walk(tree, kid, name + "/", all);
                    continue;
                }
                size += c.getLong(3);
                Uri u = DocumentsContract.buildDocumentUriUsingTree(tree, kid);
                all.add(new Folder.Item(name) {
                    InputStream open() throws IOException {
                        return SendActivity.this.open(u, name);
                    }
                });
            }
        }
        return size;
    }

    private InputStream open(Uri u, String name) throws IOException {
        InputStream in;
        try {
            in = getContentResolver().openInputStream(u);
        } catch (Exception e) {
            throw new IOException(name + " 를 읽지 못했습니다", e);
        }
        if (in == null) throw new IOException(name + " 를 읽지 못했습니다");
        return in;
    }

    private boolean file(Uri u) {
        String n = "file";
        long size = 0;
        try (Cursor c = getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                if (c.getString(0) != null) n = c.getString(0);
                size = c.getLong(1);
            }
        } catch (Exception ignored) {
        }
        try (InputStream in = open(u, n)) {
            return send(n, n, size, false, o -> MwbService.copy(in, o));
        } catch (Exception e) {
            return false;
        }
    }

    private boolean send(String n, String show, long size, boolean dir, Box.Src src) throws Exception {
        MwbService s = MwbService.inst;
        return s != null && s.give(n, size, dir, to, src, v -> {
            int pc = size > 0 ? (int) Math.min(v * 100 / size, 100) : 0;
            if (pc != last) {
                last = pc;
                runOnUiThread(() -> t.setText("보내는 중 " + show + " " + pc + "%"));
            }
        });
    }

    private void done(String m) {
        runOnUiThread(() -> {
            Toast.makeText(getApplicationContext(), m, Toast.LENGTH_LONG).show();
            finish();
        });
    }
}
