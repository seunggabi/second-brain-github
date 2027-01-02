// Encrypt the notes of a phone copy. phone_copy.py starts it and writes to its standard input, because others could read
// a passphrase in a command line. src/phone_copy.html opens the result with the Web Crypto of the browser.
"use strict";
const crypto = require("node:crypto");

const { passphrase, about, text } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const salt = crypto.randomBytes(16), iv = crypto.randomBytes(12);
// Computers and phones write the same Korean letters in different ways.
const key = crypto.pbkdf2Sync(passphrase.normalize("NFC"), salt, JSON.parse(about).rounds, 32, "sha256");
const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
// The dates stay readable, and nobody can change them without the passphrase.
cipher.setAAD(Buffer.from(about));
const data = Buffer.concat([cipher.update(text, "utf8"), cipher.final(), cipher.getAuthTag()]);
process.stdout.write(JSON.stringify({ about, salt: salt.toString("base64"), iv: iv.toString("base64"), data: data.toString("base64") }));
