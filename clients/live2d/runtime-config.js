// The pinned browser UMD build reads process.env.NODE_ENV once.
globalThis.process = Object.freeze({env: Object.freeze({NODE_ENV: "production"})});
