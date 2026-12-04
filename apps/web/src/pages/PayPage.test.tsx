// The optional UPI pay page (H-33): a button to the UPI app, and for when none opens, the UPI ID to copy and a QR code.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("qrcode", () => ({ default: { toDataURL: vi.fn(async () => "data:image/png;base64,AA==") } }));
vi.mock("../api", async (original) => {
  const real = await original<typeof import("../api")>();
  return { ...real, api: { ...real.api, payInfo: vi.fn() } };
});

import QRCode from "qrcode";
import { ApiError, api, type Schemas } from "../api";
import PayPage from "./PayPage";

const URI = "upi://pay?pa=test.shop@okaxis&pn=Test%20Shop&am=2.40&cu=INR&tn=AutoPrint%20PGSW";
const info = (extra: Partial<Schemas["PayInfo"]> = {}): Schemas["PayInfo"] => ({
  shop_name: "Test Shop", pickup_code: "PGSW", open: true, upi_id: "test.shop@okaxis", total_paise: 240, upi_uri: URI, ...extra,
});
const payInfo = vi.mocked(api.payInfo);
const toDataURL = vi.mocked(QRCode.toDataURL) as unknown as ReturnType<typeof vi.fn>;

async function open() {
  render(<MemoryRouter initialEntries={["/pay/0b0e6b9e-0000-4000-8000-000000000001"]}><Routes><Route path="/pay/:orderId" element={<PayPage />} /></Routes></MemoryRouter>);
  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
}

beforeEach(() => { payInfo.mockReset(); toDataURL.mockClear(); });
afterEach(() => { cleanup(); });

describe("UPI pay page", () => {
  it("opens the UPI app with the shop, amount and pickup code, and says paying is optional", async () => {
    payInfo.mockResolvedValue(info());
    await open();
    expect(payInfo).toHaveBeenCalledWith("0b0e6b9e-0000-4000-8000-000000000001");
    const button = screen.getByRole("link", { name: "Pay ₹2.40 with a UPI app" });
    expect(button.getAttribute("href")).toBe(URI);
    expect(screen.getByText(/Paying now is optional/)).toBeTruthy();
  });

  it("when no app opens: the UPI ID to copy and a QR of the same payment", async () => {
    payInfo.mockResolvedValue(info());
    const writeText = vi.fn(async () => undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    await open();
    expect(screen.getByText("test.shop@okaxis")).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Copy UPI ID" })); });
    expect(writeText).toHaveBeenCalledWith("test.shop@okaxis");
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
    expect(toDataURL.mock.calls[0][0]).toBe(URI);
    expect(screen.getByRole("img", { name: "UPI QR code to pay ₹2.40 to Test Shop" })).toBeTruthy();
  });

  it("a shop without the link, or a closed order, shows no UPI details", async () => {
    payInfo.mockResolvedValue(info({ upi_id: null, total_paise: null, upi_uri: null }));
    await open();
    expect(screen.getByText("Pay at the counter")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /UPI app/ })).toBeNull();
    cleanup();
    payInfo.mockResolvedValue(info({ open: false, upi_id: null, total_paise: null, upi_uri: null }));
    await open();
    expect(screen.getByText("This order is closed.")).toBeTruthy();
    expect(toDataURL).not.toHaveBeenCalled();
  });

  it("an unknown link says so", async () => {
    payInfo.mockRejectedValue(new ApiError("order_not_found", "Not found."));
    await open();
    expect(screen.getByRole("alert").textContent).toBe("This link is not valid. Check the link in your WhatsApp chat.");
  });
});
