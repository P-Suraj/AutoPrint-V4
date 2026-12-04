// The one AutoPrint WhatsApp number (H-25, G-46): a wa.me link opens a chat with the shop code already typed, so the
// customer only taps send and then sends the PDF. The number comes from the shop answer (`whatsapp_number`) and is
// shown only when the platform has one set.

/** `https://wa.me/<digits>?text=<SHOP CODE>`, or null when there is no usable number. */
export function whatsappLink(number: string | null | undefined, shopCode: string): string | null {
  const digits = (number ?? "").replace(/\D/g, "");
  // wa.me wants the full international number without "+", spaces or a leading 00; E.164 numbers are at most 15 digits.
  const bare = digits.startsWith("00") ? digits.slice(2) : digits;
  if (bare.length < 8 || bare.length > 15) return null;
  const code = shopCode.trim();
  return code ? `https://wa.me/${bare}?text=${encodeURIComponent(code)}` : `https://wa.me/${bare}`;
}
