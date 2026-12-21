"""Same-window replay plan based solely on drained utterance receipts."""


class LocalDelivery:
    """In-memory software evidence for the current saved local reply, not a hearing record."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.turn_id = self.ticket = None
        self.total = self.prefix = 0

    def begin(self, turn_id, ticket, indices):
        ordered = tuple(indices)
        if (self.turn_id is None and turn_id and ticket is not None and 0 < len(ordered) <= 8
                and ordered == tuple(range(1, len(ordered) + 1))):
            self.turn_id, self.ticket = turn_id, ticket
            self.total, self.prefix = len(ordered), 0

    def observe(self, ticket, receipts):
        if self.ticket is not None and ticket is self.ticket and receipts is not None:
            while self.prefix < self.total and self.prefix + 1 in receipts:
                self.prefix += 1

    def seal(self, ticket, receipts):
        if self.ticket is not None and ticket is self.ticket:
            self.observe(ticket, receipts)
            self.ticket = None

    def rebind(self, ticket, indices):
        # Only an explicit replay of exactly this reply's remaining suffix can add evidence.
        if (self.turn_id and self.ticket is None and ticket is not None
                and self.prefix < self.total
                and tuple(indices) == tuple(range(self.prefix + 1, self.total + 1))):
            self.ticket = ticket


class Resume:
    def __init__(self):
        self.reset()

    def reset(self, capture=False):
        self.capture = capture
        self.follow_captions = capture
        self.complete = False
        self.paused = False
        self.failed = False
        self.blocks = []
        self.captions = {}
        self.confirmed = set()

    def add(self, index, text, caption=None):
        # Playback can continue past the eight-block *replay* limit. Keep only
        # the current output plus the speaker's eight pending caption pairs.
        if self.follow_captions and caption is not None:
            self.captions[index] = caption
            if len(self.captions) > 9:
                del self.captions[next(iter(self.captions))]
        if self.capture:
            if len(self.blocks) >= 8:
                self.capture = False
                self.blocks.clear()
                self.confirmed.clear()
                self.complete = self.paused = self.failed = False
            else:
                self.blocks.append((index,text))

    def finish(self):
        if self.capture and self.blocks:
            self.complete = True
        elif not self.follow_captions or self.capture:
            self.reset()

    def remaining(self):
        return tuple(block for block in self.blocks if block[0] not in self.confirmed)

    def fail(self, receipts):
        if not self.capture or receipts is None:
            self.reset()
        else:
            self.confirmed.update(receipts)
            self.failed = True
            self.paused = False

    def can_retry(self):
        return self.failed and self.complete and bool(self.remaining())

    def take_retry(self, receipts):
        if not self.can_retry() or receipts is None:
            self.reset()
            return ()
        self.confirmed.update(receipts)
        self.failed = False
        return self.remaining()

    def pause(self, receipts):
        if self.failed or not self.complete or receipts is None:
            self.reset()
        elif not self.paused:
            self.confirmed.update(receipts)
            self.paused = bool(self.remaining())
            if not self.paused:
                self.reset()

    def take(self):
        if not self.paused:
            return ()
        self.paused = False
        return self.remaining()
