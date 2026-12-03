import { describe, expect, it } from "vitest";
import { whatsappLink } from "./whatsapp";

describe("whatsappLink", () => {
  it("links the number with the shop code typed in", () => {
    expect(whatsappLink("919876543210", "TST001")).toBe("https://wa.me/919876543210?text=TST001");
  });

  it.each([
    ["+91 98765 43210", "919876543210"],
    ["+91-98765-43210", "919876543210"],
    ["(91) 9876 543 210", "919876543210"],
    ["0091 9876543210", "919876543210"],
  ])("keeps digits only: %j", (input, digits) => {
    expect(whatsappLink(input, "TST001")).toBe(`https://wa.me/${digits}?text=TST001`);
  });

  it("encodes the text", () => {
    expect(whatsappLink("919876543210", "TST 001&x=1")).toBe("https://wa.me/919876543210?text=TST%20001%26x%3D1");
  });

  it.each([null, undefined, "", "   ", "+", "abc", "1234567", "1234567890123456"])("no usable number (%j): nothing", (input) => {
    expect(whatsappLink(input, "TST001")).toBeNull();
  });

  it("no code: plain chat link", () => {
    expect(whatsappLink("919876543210", " ")).toBe("https://wa.me/919876543210");
  });
});
