import { parseShopSign } from "./shopSign";

describe("a shop sign", () => {
  it.each([
    ["https://autoprint-v4.vercel.app/s/TST001", "TST001"],
    ["http://autoprint-v4.vercel.app/s/TST001", "TST001"],
    ["https://autoprint-v4.vercel.app/s/TST001/", "TST001"],
    ["https://autoprint-v4.vercel.app/s/TST001///", "TST001"],
    ["https://autoprint-v4.vercel.app/s/tst001", "TST001"],
    ["HTTPS://AUTOPRINT-V4.VERCEL.APP/S/TST001", "TST001"],
    ["https://autoprint-v4.vercel.app/s/TST001?utm_source=sign&x=1", "TST001"],
    ["https://autoprint-v4.vercel.app/s/TST001/?from=qr#top", "TST001"],
    ["https://autoprint-v4.vercel.app/s/TST001#print", "TST001"],
    ["  https://autoprint-v4.vercel.app/s/TST001\n", "TST001"],
    ["https://autoprint-v4.vercel.app//s//TST001", "TST001"],
    ["https://autoprint-v4.vercel.app/s/%54ST001", "TST001"],
  ])("reads the shop link %s", (text, code) => { expect(parseShopSign(text)).toBe(code); });

  it.each([
    ["https://example.com/s/ABC123", "ABC123"],
    ["https://autoprint-preview-xyz.vercel.app/s/ABC123", "ABC123"],
    ["http://192.168.1.23:8000/s/ABC123", "ABC123"],
    ["http://localhost:5173/s/abc123", "ABC123"],
    ["autoprint-v4.vercel.app/s/ABC123", "ABC123"],
    ["www.example.co.in/s/ABC123/", "ABC123"],
  ])("accepts any host: %s", (text, code) => { expect(parseShopSign(text)).toBe(code); });

  it.each([
    ["autoprint://s/TST001", "TST001"],
    ["autoprint://s/tst001/", "TST001"],
    ["autoprint:///s/TST001", "TST001"],
    ["AutoPrint://s/TST001?x=1", "TST001"],
  ])("reads the app's own link %s", (text, code) => { expect(parseShopSign(text)).toBe(code); });

  it.each([
    ["TST001", "TST001"],
    ["tst001", "TST001"],
    [" TST001 ", "TST001"],
    ["TST-001", "TST001"],
    ["TST 001", "TST001"],
  ])("reads a bare code %s", (text, code) => { expect(parseShopSign(text)).toBe(code); });

  it.each([
    "",
    "   ",
    "hello",
    "HELLO1",                                             // typing corrections would make this HEL101
    "TSTOO1",                                             // a printed sign has no slips: letters where digits belong
    "TST0011",
    "TST00",
    "123456",
    "T-S-T-0-0-1",
    "https://autoprint-v4.vercel.app/",
    "https://autoprint-v4.vercel.app/s/",
    "https://autoprint-v4.vercel.app/s",
    "https://autoprint-v4.vercel.app/s/TST001/extra",
    "https://autoprint-v4.vercel.app/app/s/TST001",
    "https://autoprint-v4.vercel.app/s/TST0011",
    "https://autoprint-v4.vercel.app/s/HELLO1",
    "https://autoprint-v4.vercel.app/shop",
    "https://autoprint-v4.vercel.app/o/2f1c7c0e-8f0a-4c56-9a53-0f6d1f1f7a11",      // an order link is not a shop sign
    "https://autoprint-v4.vercel.app/?s=TST001",
    "https://autoprint-v4.vercel.app/x?next=/s/TST001",
    "https://autoprint-v4.vercel.app/#/s/TST001",
    "https://autoprint-v4.vercel.app/s/%E0%A4%A",          // a broken escape
    "https:///s/TST001",
    "https://user@evil.example/s/TST001",
    "autoprint://o/2f1c7c0e-8f0a-4c56-9a53-0f6d1f1f7a11",
    "autoprint://TST001",
    "autoprint://s",
    "ftp://example.com/s/TST001",
    "javascript://s/TST001",
    "upi://pay?pa=shop@upi&pn=Shop&am=10",                // a payment QR on the same counter
    "upi://s/TST001",
    "WIFI:T:WPA;S:ShopWifi;P:secret;;",
    "BEGIN:VCARD\nVERSION:3.0\nN:Shop\nEND:VCARD",
    "mailto:shop@example.com",
    "tel:+919999999999",
    "https://wa.me/919999999999",
    "https://www.youtube.com/watch?v=abc123",
    "00020101021126580014A000000677010111",               // an EMV payment code
    "8901234567890",
  ])("refuses %j", (text) => { expect(parseShopSign(text)).toBeNull(); });

  it("refuses what is not text, and anything very long", () => {
    expect(parseShopSign(undefined)).toBeNull();
    expect(parseShopSign(null)).toBeNull();
    expect(parseShopSign(42)).toBeNull();
    expect(parseShopSign(`https://example.com/s/TST001?${"x".repeat(400)}`)).toBeNull();
  });
});
