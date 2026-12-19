package org.amadeus.preview;

/** Client stops well before the server's 4 s lease. Never extend from receipt time. */
public final class LeaseWatch {
    private long epoch, deadline;
    private boolean active;

    public synchronized boolean grant(long next, long sent, long now) {
        if (active || next <= epoch || sent > now || now - sent >= 2000) return false;
        epoch = next;
        deadline = sent + 2000;
        active = true;
        return true;
    }

    public synchronized boolean renew(long generation, long sent, long now) {
        if (!valid(generation, now) || sent > now || sent + 2000 <= deadline) return false;
        deadline = sent + 2000;
        return true;
    }

    public synchronized boolean valid(long generation, long now) {
        if (now >= deadline) active = false;
        return active && generation == epoch;
    }

    public synchronized void stop() { active = false; }
}
