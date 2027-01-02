// Read a push message as a browser does (RFC 8291) and check its signature as a push service does (RFC 8292).
"use strict";
const assert = require("node:assert");
const crypto = require("node:crypto");
const bytes = (text) => Buffer.from(text, "base64url");
const { body, authorization, privateKey, publicKey, auth } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

const all = bytes(body), salt = all.subarray(0, 16), sender = all.subarray(21, 86);
assert.deepEqual([all.readUInt32BE(16), all[20]], [4096, 65]);
const own = crypto.createECDH("prime256v1");
own.setPrivateKey(bytes(privateKey));
assert.equal(own.getPublicKey("base64url"), publicKey);
const mac = (key, ...parts) => crypto.createHmac("sha256", key).update(Buffer.concat(parts.map((p) => Buffer.from(p)))).digest();
// HKDF by hand, in the steps of Appendix A, and not with the function that the program uses.
const ikm = mac(mac(bytes(auth), own.computeSecret(sender)), "WebPush: info\0", bytes(publicKey), sender, [1]);
const prk = mac(salt, ikm);
const opened = crypto.createDecipheriv("aes-128-gcm", mac(prk, "Content-Encoding: aes128gcm\0", [1]).subarray(0, 16), mac(prk, "Content-Encoding: nonce\0", [1]).subarray(0, 12));
opened.setAuthTag(all.subarray(-16));
const plain = Buffer.concat([opened.update(all.subarray(86, -16)), opened.final()]);
assert.equal(plain.at(-1), 2);
const out = { text: plain.subarray(0, -1).toString() };
if (authorization) {
  const [, token, key] = /^vapid t=([\w.-]+), k=([\w-]{87})$/.exec(authorization);
  const [head, claims, signature] = token.split("."), point = bytes(key);
  const jwk = { kty: "EC", crv: "P-256", x: point.subarray(1, 33).toString("base64url"), y: point.subarray(33).toString("base64url") };
  out.signed = crypto.verify("sha256", Buffer.from(`${head}.${claims}`), { key: crypto.createPublicKey({ key: jwk, format: "jwk" }), dsaEncoding: "ieee-p1363" }, bytes(signature));
  Object.assign(out, { key, head: JSON.parse(bytes(head)), claims: JSON.parse(bytes(claims)) });
}
process.stdout.write(JSON.stringify(out));
