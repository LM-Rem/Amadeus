package org.amadeus.p9tls;

import android.util.JsonReader;
import android.util.JsonToken;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.StringReader;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;

/** Bounded non-secret input for the one fixed, named loopback fixture. */
public final class TrialProfile {
    static final String NAME = "amadeus-editor.test";
    private static final String MODE = "named-loopback-editor-fixture-v1";
    private static final String PRIVATE_MODE = "private-editor-synthetic-v1";
    private static final int LIMIT = 4096;
    public final int port;
    public final String address, lineage, caSha256;

    private TrialProfile(String address, int port, String lineage, String caSha256) {
        this.address = address;
        this.port = port;
        this.lineage = lineage;
        this.caSha256 = caSha256;
    }

    static TrialProfile read(InputStream stream) throws IOException {
        return read(stream, false);
    }

    public static TrialProfile read(InputStream stream, boolean privateTrial) throws IOException {
        if (stream == null) throw new IOException();
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] block = new byte[512];
        int read;
        while ((read = stream.read(block, 0, Math.min(block.length, LIMIT + 1 - output.size()))) > 0) {
            output.write(block, 0, read);
            if (output.size() > LIMIT) throw new IOException();
        }
        if (read != -1 || output.size() == 0) throw new IOException();
        String text = StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(output.toByteArray())).toString();
        String lineage = null, digest = null;
        String address = privateTrial ? null : "127.0.0.1";
        int port = 0;
        Set<String> keys = new HashSet<>();
        try (JsonReader json = new JsonReader(new StringReader(text))) {
            json.setLenient(false);
            json.beginObject();
            while (json.hasNext()) {
                String name = json.nextName();
                if (!keys.add(name)) throw new IOException();
                switch (name) {
                    case "schema":
                        if (!"1".equals(token(json, JsonToken.NUMBER))) throw new IOException();
                        break;
                    case "mode":
                        String expected = privateTrial ? PRIVATE_MODE : MODE;
                        if (!expected.equals(token(json, JsonToken.STRING))) throw new IOException();
                        break;
                    case "server_name":
                        if (!NAME.equals(token(json, JsonToken.STRING))) throw new IOException();
                        break;
                    case "address":
                        if (!privateTrial) throw new IOException();
                        address = token(json, JsonToken.STRING);
                        if (!privateAddress(address)) throw new IOException();
                        break;
                    case "port":
                        String raw = token(json, JsonToken.NUMBER);
                        if (!raw.matches("[1-9][0-9]{3,4}")) throw new IOException();
                        port = Integer.parseInt(raw);
                        if (port < 1024 || port > 65535) throw new IOException();
                        break;
                    case "lineage":
                        lineage = token(json, JsonToken.STRING);
                        if (!lineage.matches("[a-f0-9]{32}")) throw new IOException();
                        break;
                    case "ca_sha256":
                        digest = token(json, JsonToken.STRING);
                        if (!digest.matches("[a-f0-9]{64}")) throw new IOException();
                        break;
                    default:
                        throw new IOException();
                }
            }
            json.endObject();
            if (keys.size() != (privateTrial ? 7 : 6) || json.peek() != JsonToken.END_DOCUMENT) throw new IOException();
        } catch (IllegalStateException e) {
            throw new IOException();
        }
        return new TrialProfile(address, port, lineage, digest);
    }

    static boolean privateAddress(String value) {
        if (value == null || value.length() < 7 || value.length() > 15) return false;
        String[] fields = value.split("\\.", -1);
        if (fields.length != 4) return false;
        int[] parts = new int[4];
        for (int i = 0; i < fields.length; i++) {
            String field = fields[i];
            if (!field.matches("0|[1-9][0-9]{0,2}")) return false;
            parts[i] = Integer.parseInt(field);
            if (parts[i] > 255) return false;
        }
        return parts[0] == 10 || (parts[0] == 172 && parts[1] >= 16 && parts[1] <= 31)
                || (parts[0] == 192 && parts[1] == 168);
    }

    private static String token(JsonReader json, JsonToken expect) throws IOException {
        if (json.peek() != expect) throw new IOException();
        return json.nextString();
    }
}
