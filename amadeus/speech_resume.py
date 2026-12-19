"""Same-window replay plan based solely on drained utterance receipts."""


class Resume:
    def __init__(self):
        self.reset()

    def reset(self, capture=False):
        self.capture = capture
        self.complete = False
        self.paused = False
        self.blocks = []
        self.confirmed = set()

    def add(self, index, text):
        if self.capture:
            if len(self.blocks) >= 8:
                self.reset()
            else:
                self.blocks.append((index,text))

    def finish(self):
        if self.capture and self.blocks:
            self.complete = True
        else:
            self.reset()

    def remaining(self):
        return tuple(block for block in self.blocks if block[0] not in self.confirmed)

    def pause(self, receipts):
        if not self.complete or receipts is None:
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
