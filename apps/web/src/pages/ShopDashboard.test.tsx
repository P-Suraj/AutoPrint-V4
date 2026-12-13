// The optional UPI pay link on the shopkeeper's page (H-33): off by default, needs a UPI ID like name@bank.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api", async (original) => {
  const real = await original<typeof import("../api")>();
  return { ...real, shopApi: { ...real.shopApi, me: vi.fn(), devices: vi.fn(), settings: vi.fn(), saveSettings: vi.fn() } };
});

import { shopApi, type Schemas } from "../api";
import ShopDashboard from "./ShopDashboard";

const table: Schemas["RateTable"] = { simplex: [{ from_sides: 1, to_sides: null, paise_per_side: 200 }], duplex: [{ from_sides: 1, to_sides: null, paise_per_side: 150 }] };
const settings = (extra: Partial<Schemas["ShopSettings"]> = {}): Schemas["ShopSettings"] => ({
  shop_code: "TST001", shop_name: "Test Shop", color_enabled: true, bw: table, color: table, rate_card_version: 1,
  upi_id: null, upi_link_enabled: false, ...extra,
});
const saveSettings = vi.mocked(shopApi.saveSettings);
const choice = (label: string) => within(screen.getByRole("radiogroup", { name: "Pay link on WhatsApp" })).getByRole("radio", { name: label }) as HTMLInputElement;
const upiInput = () => screen.getByLabelText(/UPI ID/) as HTMLInputElement;
const save = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save" })); });

async function open(s: Schemas["ShopSettings"]) {
  vi.mocked(shopApi.settings).mockResolvedValue(s);
  render(<MemoryRouter><ShopDashboard /></MemoryRouter>);
  await act(async () => { await Promise.resolve(); });
  await screen.findByRole("radiogroup", { name: "Pay link on WhatsApp" });
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("ap_shop_key", "a".repeat(64));
  vi.mocked(shopApi.me).mockResolvedValue({ shop_code: "TST001", shop_name: "Test Shop" });
  vi.mocked(shopApi.devices).mockResolvedValue({ devices: [] });
  saveSettings.mockReset();
  saveSettings.mockImplementation(async (_key, body) => settings({ upi_id: body.upi_id || null, upi_link_enabled: !!body.upi_link_enabled }));
});
afterEach(() => { cleanup(); });

describe("UPI pay link on the shop dashboard", () => {
  it("is off by default: pay at the counter is chosen and saving sends no UPI ID and the link off", async () => {
    await open(settings());
    expect(choice("Pay at the counter").checked).toBe(true);
    expect(screen.getByText(/^Customers pay at the counter, or scan your QR there/)).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ upi_id: "", upi_link_enabled: false });
  });

  it("switching on needs a UPI ID like name@bank, and saves it trimmed in lower case", async () => {
    await open(settings());
    fireEvent.click(choice("Also send a UPI pay link"));
    await save();
    expect(saveSettings).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Enter your UPI ID to switch on the pay link.");

    fireEvent.change(upiInput(), { target: { value: "ravi prints" } });
    await save();
    expect(saveSettings).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Enter your UPI ID like name@bank, as your UPI app shows it.");

    fireEvent.change(upiInput(), { target: { value: " Ravi.Prints@OKAXIS " } });
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ upi_id: "ravi.prints@okaxis", upi_link_enabled: true });
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(screen.getByText(/they also get a link to pay you the price by UPI/)).toBeTruthy();
  });

  it("takes the text of a business QR as it is, and shows the merchant code once saved", async () => {
    await open(settings());
    saveSettings.mockImplementation(async (_key, body) => settings({ upi_id: "ravi.prints@ybl", upi_link_enabled: !!body.upi_link_enabled, upi_mc: "7338" }));
    expect(screen.getByText(/warn customers about pay links to a personal UPI ID/)).toBeTruthy();
    fireEvent.change(upiInput(), { target: { value: " upi://pay?pa=Ravi.Prints@ybl&pn=Ravi%20Prints&mc=7338 " } });
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ upi_id: "upi://pay?pa=Ravi.Prints@ybl&pn=Ravi%20Prints&mc=7338" });
    expect(screen.getByText(/merchant code 7338/)).toBeTruthy();
    expect(upiInput().value).toBe("ravi.prints@ybl");
  });

  it("shows a saved UPI ID and the link as they are", async () => {
    await open(settings({ upi_id: "test.shop@okaxis", upi_link_enabled: true }));
    expect(upiInput().value).toBe("test.shop@okaxis");
    expect(choice("Also send a UPI pay link").checked).toBe(true);
  });
});
