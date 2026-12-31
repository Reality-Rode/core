import crypto from "node:crypto";
import net from "node:net";

// Browsers refuse certificates that are valid for longer than about 13 months.
const VALID_DAYS = 397;

function der(tag: number, ...parts: Buffer[]): Buffer {
  const body = Buffer.concat(parts);
  const size: number[] = [];
  for (let left = body.length; left; left >>= 8) size.unshift(left & 255);
  return Buffer.concat([Buffer.from(body.length < 128 ? [tag, body.length] : [tag, 128 + size.length, ...size]), body]);
}
const list = (...parts: Buffer[]) => der(0x30, ...parts);
const hex = (value: string) => Buffer.from(value, "hex");
const time = (value: Date) => der(0x17, Buffer.from(value.toISOString().replace(/^..|\.\d+|[-:T]/g, "")));
const bits = (value: Buffer) => der(0x03, Buffer.from([0]), value);
const extension = (oid: string, value: Buffer, critical = false) =>
  list(hex(oid), ...(critical ? [hex("0101ff")] : []), der(0x04, value));

/** A self-signed server certificate for these IPv4 addresses. It can't sign other certificates. */
export function selfSignedCertificate(addresses: string[], from = new Date()) {
  const { privateKey, publicKey } = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
  const signedWith = list(hex("06082a8648ce3d040302")); // ecdsa-with-SHA256
  const name = list(der(0x31, list(hex("0603550403"), der(0x0c, Buffer.from("RealityRode phone approvals")))));
  const expires = new Date(from.getTime() + VALID_DAYS * 86_400_000);
  const serial = crypto.randomBytes(16);
  serial[0] = (serial[0] & 0x7f) | 0x40; // Positive, and never padded.
  const body = list(
    der(0xa0, hex("020102")), der(0x02, serial), signedWith, name, list(time(from), time(expires)), name,
    publicKey.export({ type: "spki", format: "der" }),
    der(0xa3, list(
      extension("0603551d13", list(), true), // Not a certificate authority.
      extension("0603551d25", list(hex("06082b06010505070301"))), // Server sign-in only.
      extension("0603551d11", list(...addresses.filter(net.isIPv4).map(address =>
        der(0x87, Buffer.from(address.split(".").map(Number)))))),
    )),
  );
  const certificate = list(body, signedWith, bits(crypto.sign("sha256", body, privateKey)));
  return {
    key: privateKey.export({ type: "pkcs8", format: "pem" }) as string,
    cert: `-----BEGIN CERTIFICATE-----\n${certificate.toString("base64").replace(/.{1,64}/g, "$&\n")}-----END CERTIFICATE-----\n`,
    expires: expires.getTime(),
  };
}
