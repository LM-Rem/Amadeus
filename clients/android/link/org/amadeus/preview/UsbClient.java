package org.amadeus.preview;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

/** Only talks to the local endpoint of a user-configured USB reverse tunnel. */
public final class UsbClient {
    private final String code;
    private final int port;

    public UsbClient(String code, int port) {
        if (!code.matches("[a-f0-9]{16}")) throw new IllegalArgumentException();
        this.code = code;
        this.port = port;
    }

    public static final class Response {
        public final String status, text;
        public final long version;
        public final byte[] audio;

        Response(String[] fields, byte[] audio) {
            status = fields[0];
            version = Long.parseLong(fields[1]);
            text = fields[2];
            this.audio = audio;
        }
    }

    public Response call(String op, long version, String key, String text) throws IOException {
        byte[] request = (code+"\t"+op+"\t"+version+"\t"+key+"\t"+text).getBytes(StandardCharsets.UTF_8);
        if (request.length > 12500) throw new IOException("request size");
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress("127.0.0.1", port), 900);
            socket.setSoTimeout(op.equals("audio") || op.equals("next_audio") ? 60000 : 1800);
            DataOutputStream out = new DataOutputStream(socket.getOutputStream());
            out.writeInt(request.length);
            out.write(request);
            out.flush();
            DataInputStream in = new DataInputStream(socket.getInputStream());
            int size = in.readInt();
            if (size <= 0 || size > 1048576) throw new IOException("message size");
            byte[] buffer = new byte[size];
            in.readFully(buffer);
            String[] fields = new String(buffer, StandardCharsets.UTF_8).split("\t", 3);
            if (fields.length != 3) throw new IOException("fields");
            int length = in.readInt();
            if (length < 0 || length > 44100*90 || length%2 != 0) throw new IOException("audio size");
            byte[] pcm = new byte[length];
            in.readFully(pcm);
            return new Response(fields, pcm);
        }
    }
}
