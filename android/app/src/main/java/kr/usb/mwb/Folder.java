package kr.usb.mwb;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** 폴더를 압축 없는 zip 으로 묶는다. 받는 쪽(folder.py)은 압축된 zip 을 풀지 않는다. */
final class Folder {
    static abstract class Item {
        final String name;  // zip 안의 경로. 폴더는 / 로 끝난다

        Item(String name) {
            this.name = name;
        }

        abstract InputStream open() throws IOException;
    }

    // shortcut: 압축 없는 항목은 크기와 검사값을 먼저 적어야 해서 파일을 두 번 읽는다. 큰 파일이 느리면 직접 만든 zip 기록기로 바꾼다
    static void pack(List<Item> all, OutputStream o) throws IOException {
        ZipOutputStream z = new ZipOutputStream(o);
        byte[] buf = new byte[1 << 18];
        for (Item i : all) {
            CRC32 crc = new CRC32();
            long size = 0;
            boolean dir = i.name.endsWith("/");
            if (!dir) {
                try (InputStream in = i.open()) {
                    for (int r; (r = in.read(buf)) >= 0; size += r) crc.update(buf, 0, r);
                }
            }
            ZipEntry e = new ZipEntry(i.name);
            e.setMethod(ZipEntry.STORED);
            e.setSize(size);
            e.setCompressedSize(size);
            e.setCrc(crc.getValue());
            z.putNextEntry(e);
            if (!dir) {
                try (InputStream in = i.open()) {
                    for (int r; (r = in.read(buf)) >= 0; ) z.write(buf, 0, r);
                }
            }
            z.closeEntry();  // 읽는 사이 파일이 바뀌었으면 여기서 오류가 나 전송이 취소된다
        }
        z.finish();
    }

    /** 경로로 해석될 이름을 막는다. */
    static String clean(String n) {
        n = n == null ? "" : n.replace('/', '_').replace('\\', '_');
        return n.isEmpty() || n.equals(".") || n.equals("..") ? "_" : n;
    }
}
