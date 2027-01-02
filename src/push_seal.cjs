// Make the keys of push messages, or encrypt (RFC 8291) and sign (RFC 8292) some. push.py starts it and writes to its
// standard input, because a command line or a variable with the private key could be read by others. All of the
// arithmetic is that of Node, which setup needs anyway.
"use strict";
const crypto = require("node:crypto");

const bytes = (text) => Buffer.from(text, "base64url");
// Apple refuses a token without a contact. This one names the program and not its user.
const CONTACT = "https://github.com/seunggabi/second-brain-github";

function seal({ p256dh, auth }, text) {
  const once = crypto.createECDH("prime256v1"), mine = once.generateKeys(), theirs = bytes(p256dh);
  const info = Buffer.concat([Buffer.from("WebPush: info\0"), theirs, mine]);
  const shared = crypto.hkdfSync("sha256", once.computeSecret(theirs), bytes(auth), info, 32);
  const salt = crypto.randomBytes(16);
  const derive = (name, size) => Buffer.from(crypto.hkdfSync("sha256", Buffer.from(shared), salt, `Content-Encoding: ${name}\0`, size));
  const cipher = crypto.createCipheriv("aes-128-gcm", derive("aes128gcm", 16), derive("nonce", 12));
  // The size of a record (4096), then the length of the key. 2 marks the last record.
  return Buffer.concat([salt, Buffer.from([0, 0, 16, 0, mine.length]), mine, cipher.update(`${text}\x02`), cipher.final(), cipher.getAuthTag()]);
}

function token(key, endpoint) {
  const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const claims = { aud: new URL(endpoint).origin, exp: Math.floor(Date.now() / 1000) + 12 * 3600, sub: CONTACT };
  const signed = `${part({ typ: "JWT", alg: "ES256" })}.${part(claims)}`;
  return `${signed}.${crypto.sign("sha256", Buffer.from(signed), { key: crypto.createPrivateKey({ key, format: "jwk" }), dsaEncoding: "ieee-p1363" }).toString("base64url")}`;
}

const { key, public: open, browsers, text } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
let out;
if (key) {
  out = browsers.map((browser) => {
    // One browser with a wrong key must not keep the others from being told.
    try {
      return { body: seal(browser, text).toString("base64url"), authorization: `vapid t=${token(key, browser.endpoint)}, k=${open}` };
    } catch {
      return null;
    }
  });
} else {
  const made = crypto.generateKeyPairSync("ec", { namedCurve: "prime256v1" }).privateKey.export({ format: "jwk" });
  out = { key: made, public: Buffer.concat([Buffer.from([4]), bytes(made.x), bytes(made.y)]).toString("base64url") };
}
process.stdout.write(JSON.stringify(out));
