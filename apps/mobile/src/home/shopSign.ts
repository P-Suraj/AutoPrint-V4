// What a scanned QR code says, turned into a shop code or nothing.
// A shop's sign holds the shop link (https://autoprint-v4.vercel.app/s/TST001). Also read: the same path on any
// host (a preview or a local server), the app's own link (autoprint://s/TST001), and the bare code.
// A printed sign has no typing slips, so the code must already be three letters then three digits: the forgiving
// corrections of normalizeShopCode (O for 0 and so on) are for fingers, and here they would turn another app's
// QR code ("HELLO1") into a shop that does not exist. normalizeShopCode still has the last word.
import { normalizeShopCode } from "../shared/shopCode";

const CODE = /^[A-Za-z]{3}[ -]?[0-9]{3}$/;
const LINK = /^([a-z][a-z0-9+.-]*):\/\/([^/?#]*)([^?#]*)/i;
const NO_SCHEME = /^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(\/[^?#]*)/i;
const MAX_LENGTH = 300;

function strict(raw: string): string | null {
  let text = raw;
  try { text = decodeURIComponent(raw); } catch { return null; }
  text = text.trim();
  if (!CODE.test(text)) return null;
  const { code, valid } = normalizeShopCode(text);
  return valid ? code : null;
}

/** The parts of a path between slashes, without the empty ones ("/s/TST001/" gives ["s", "TST001"]). */
const parts = (path: string) => path.split("/").filter((p) => p !== "");

function fromParts(p: string[]): string | null {
  return p.length === 2 && p[0].toLowerCase() === "s" ? strict(p[1]) : null;
}

/** The shop code a QR code points to ("TST001"), or null when it is not an AutoPrint shop sign. */
export function parseShopSign(scanned: unknown): string | null {
  if (typeof scanned !== "string" || scanned.length > MAX_LENGTH) return null;
  const text = scanned.trim();
  if (text === "") return null;

  const link = LINK.exec(text);
  if (link) {
    const scheme = link[1].toLowerCase();
    const host = link[2];
    const path = parts(link[3]);
    if (scheme === "http" || scheme === "https") return host === "" || host.includes("@") ? null : fromParts(path);
    // autoprint://s/TST001 (the "s" sits where a host would be) and autoprint:///s/TST001
    if (scheme === "autoprint") return fromParts(host === "" ? path : [host, ...path]);
    return null;
  }

  // a link printed without "https://"
  const bare = NO_SCHEME.exec(text);
  if (bare) return fromParts(parts(bare[3]));

  return strict(text);
}
