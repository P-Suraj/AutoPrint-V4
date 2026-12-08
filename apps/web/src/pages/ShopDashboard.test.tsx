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
  upi_id: null, upi_link_enabled: false, payments_available: false, online_payments: false, print_mode: "manual",
  auto_available: false, payments_can_be_set_up: false, ...extra,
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
    expect(screen.getByText("Customers pay at the counter.")).toBeTruthy();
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

  it("shows a saved UPI ID and the link as they are", async () => {
    await open(settings({ upi_id: "test.shop@okaxis", upi_link_enabled: true }));
    expect(upiInput().value).toBe("test.shop@okaxis");
    expect(choice("Also send a UPI pay link").checked).toBe(true);
  });
});

describe("Customers pay online first on the shop dashboard", () => {
  const onlineChoice = (label: string) => within(screen.getByRole("radiogroup", { name: "Customers pay online first" })).getByRole("radio", { name: label }) as HTMLInputElement;
  const echo = () => saveSettings.mockImplementation(async (_key, body) => settings({ payments_available: true, online_payments: !!body.online_payments, print_mode: body.print_mode ?? "manual" }));
  const NOT_SET_UP = "Online payment is not set up for your shop yet. Ask AutoPrint to switch it on.";

  it("is off by default when available: counter is chosen and saving sends online_payments false", async () => {
    echo();
    await open(settings({ payments_available: true }));
    expect(onlineChoice("Off: pay at the counter").checked).toBe(true);
    expect(onlineChoice("On").checked).toBe(false);
    expect(screen.getByText("Customers pay you at the counter, as now.")).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: false, print_mode: "manual" });
  });

  it("when not set up, shows the note, cannot be switched on and saving sends nothing about it", async () => {
    await open(settings({ payments_available: false, payments_can_be_set_up: true }));
    expect(screen.getByText(NOT_SET_UP)).toBeTruthy();
    expect(onlineChoice("On").disabled).toBe(true);
    expect(onlineChoice("Off: pay at the counter").disabled).toBe(true);
    fireEvent.click(onlineChoice("On"));
    expect(screen.getByText(NOT_SET_UP)).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).not.toHaveProperty("online_payments");
    expect(saveSettings.mock.calls[0][1]).not.toHaveProperty("print_mode");
  });

  it("when available, switching On and saving sends online_payments true and shows the On note", async () => {
    echo();
    await open(settings({ payments_available: true }));
    expect(screen.queryByText(NOT_SET_UP)).toBeNull();
    fireEvent.click(onlineChoice("On"));
    expect(screen.getByText(/You see only paid requests/)).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: true, print_mode: "manual" });
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(onlineChoice("On").checked).toBe(true);
    expect(screen.getByText(/the customer gets the money back automatically/)).toBeTruthy();
  });

  it("shows a saved On state as checked", async () => {
    await open(settings({ payments_available: true, online_payments: true }));
    expect(onlineChoice("On").checked).toBe(true);
    expect(screen.getByText(/Customers pay online \(UPI, card or netbanking, through Razorpay\)/)).toBeTruthy();
  });
});
