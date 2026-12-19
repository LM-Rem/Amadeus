package org.amadeus.motion;

import java.util.HashSet;
import java.util.Set;

/** One coordinator session. All calls are serialized on the control/render thread.
 * Lease grants must already have been authenticated by the transport.
 */
public final class PlaybackGate {
    private static final float[] SILENT = {};
    private final String session;
    private final Set<String> started = new HashSet<>();
    private String device, turn;
    private long epoch, played, confirmed, duration;
    private boolean progressed;
    private float[] curve = SILENT;

    public PlaybackGate(String session) {
        if (session == null || session.isEmpty()) throw new IllegalArgumentException();
        this.session = session;
    }

    public boolean grant(String sessionId, String owner, long generation) {
        if (!session.equals(sessionId) || owner == null || owner.isEmpty() || generation <= epoch)
            return false;
        stop();
        device = owner;
        epoch = generation;
        return true;
    }

    private boolean owns(String sessionId, String owner, long generation) {
        return device != null && epoch == generation && device.equals(owner) && session.equals(sessionId);
    }

    public boolean begin(String sessionId, String owner, long generation, String id,
                         float[] envelope, long durationMs) {
        if (!owns(sessionId,owner,generation) || turn != null || id == null || id.isEmpty()
                || started.contains(id) || envelope == null || durationMs <= 0 || durationMs > 120000
                || (durationMs+9)/10 != envelope.length) return false;
        for (float value : envelope)
            if (Float.isNaN(value) || value < 0 || value > 1) return false;
        curve = envelope.clone();
        started.add(id);
        turn = id;
        duration = durationMs;
        played = 0;
        progressed = false;
        return true;
    }

    public boolean progress(String sessionId, String owner, long generation, String id, long position) {
        if (!owns(sessionId,owner,generation) || turn == null || !turn.equals(id)
                || position < played || position > duration) return false;
        played = position;
        progressed = true;
        return true;
    }

    public void stop() {
        if (turn != null) confirmed = played;
        turn = null;
        curve = SILENT;
    }

    public long lastConfirmedMs() { return confirmed; }

    public boolean render(int seed, long elapsed, int idleMode, float[] affect, float[] out) {
        boolean audible = turn != null && progressed && played < duration;
        return NativeMotion.sample(seed,elapsed,audible ? played : -1,
                audible ? NativeMotion.SPEAK : idleMode,affect,curve,out);
    }
}
